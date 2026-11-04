"""API driver: without an MCP client, the server itself produces the run through a model API (default Meta Model API).

The run engine stays `mcp_client`; so verification, fix rounds, approval gates and commit logic are identical to Claude Desktop / Muse Code.
The driver only plays the client's role: `next_step` → model call → `submit_result`; on approval/pause it waits with `wait_approval`.
The key comes only from the `MODEL_API_KEY` environment variable (`server/llm/model_api.py`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

from .. import i18n as I18N
from ..i18n import N_, translate as tx
from ..llm.model_api import (DEFAULT_MODEL, EFFORTS, Completion, ModelApiClient, ModelApiError, api_key, parse_allowed_hosts, sanitize_base_url)

log = logging.getLogger("fssc.api_driver")

CLIENT = {"name": "FS-SC API driver", "version": "1"}
MAX_REJECTS = 3                 # at most this many model calls for the same step; once reached the run pauses (against a money-burning loop)
MIN_OUTPUT_TOKENS = 16384       # the initial output limit is at least this much (the limit is only a ceiling; unused tokens are not charged)
MAX_OUTPUT_TOKENS = 32768       # on truncated output the limit doubles up to this value; if it is still truncated the run pauses
MIN_BUDGET_OUTPUT_TOKENS = 4096 # a call is only made if at least this much output still fits in the token budget (that call's cap is shrunk to what fits)
EST_CHARS_PER_TOKEN = 3         # conservative local estimate of the input size (no tokenizer dependency)
CALLS_LOG_MAX = 200             # per-call telemetry kept per run (ring buffer)
DEFAULT_REJECT_CONTEXT_CHARS = 6000
MAX_STEPS_PER_RUN = 2000        # upper bound against a runaway loop
STOP_STATUSES = {"RUN_COMPLETE", "CANCELLED", "BLOCKED", "SESSION_BOUNDARY"}

API_INSTRUCTIONS = N_(
    "Bu adımda `system_prompt` içindeki rolü üstlen, kullanıcı bağlamını oku ve YALNIZCA çıktı sözleşmesinde tanımlanan JSON zarfını üret "
    "(tek bir ```json bloğu, zarf dışında metin yok). Dosyaları sen yazmazsın: içeriği `payload.files[].content` içinde TAM olarak ver. "
    "Kullanıcıya soru sorma; belirsizlikte makul varsayımla ilerle ve varsayımı `summary` / `questions` alanına yaz. "
    "'Yönetici notları' bölümü öncelikli talimattır."
)

_tasks: Dict[str, "asyncio.Task[Any]"] = {}
last_error: Dict[str, str] = {}          # run_id -> last error (the status endpoint shows it)
usage: Dict[str, Dict[str, Any]] = {}    # run_id -> live usage and state (shown on the dashboard)
_step_calls: Dict[str, Dict[tuple, int]] = {}   # run_id -> {step id: number of calls in this driver session}; id = (order, kind, fix round, agent, cursor): task, fix and re-scoping SHARE THE SAME order


_last_sig: Dict[str, Dict[tuple, str]] = {}      # run_id -> {step id: last reject signature}; preserved across pause and resume (same error = repeat of the same work)


def _sig(errors: str) -> str:
    """Error signature: first line, with numbers and whitespace dropped (the same cause repeating with different numbers counts as the same)."""
    import re
    first = (errors or "").strip().splitlines()[0] if (errors or "").strip() else ""
    return re.sub(r"[\d\s]+", " ", first).strip().lower()[:160]


def _u(run_id: str) -> Dict[str, Any]:
    return usage.setdefault(run_id, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "rejected": 0, "truncated": 0, "step_order": None,
                                     "state": "idle", "last_reject": None, "calls_log": [], "started_at": time.time(), "updated_at": time.time()})


def _estimate_input_tokens(messages: List[Dict[str, str]]) -> int:
    """Conservative local estimate (chars / 3 + a small overhead): used only to decide whether a call can still fit in the token budget."""
    return sum(len(str(m.get("content") or "")) for m in messages) // EST_CHARS_PER_TOKEN + 64


def _clip(text: str, cap: int) -> str:
    """Rejected output fed back to the model: clipped to `cap` chars (0 = whole text). The error list, not the old output, tells the model what to fix."""
    if cap <= 0 or len(text) <= cap:
        return text
    return text[:cap] + f"\n[... {len(text) - cap} chars clipped]"


def _effort_for(st: Dict[str, Any], step: Dict[str, Any]) -> Optional[str]:
    """Reasoning level for a step: the per-role table `api_reasoning_by_role` first, then the global `api_reasoning_effort` (both empty = API default)."""
    import re
    table = st.get("api_reasoning_by_role")
    role = re.sub(r"[^A-Z0-9_]", "", str(step.get("agent_id") or step.get("role") or "").upper())
    by_role = table.get(role) if isinstance(table, dict) else None
    return (by_role if by_role in EFFORTS else None) or (str(st.get("api_reasoning_effort") or "") or None)


def _persist_usage(hub, run, u: Dict[str, Any]) -> None:
    """Keeps the driver's counters (rejected/truncated calls included) on the run record so a server restart does not refill the token budget."""
    try:
        run.api_usage = {k: int(u.get(k) or 0) for k in ("tokens_in", "tokens_out", "calls", "rejected", "truncated")}
        hub.mark_dirty()
    except Exception:       # noqa: BLE001 - bookkeeping must never stop a run
        log.debug("api usage could not be persisted", exc_info=True)


def _log_call(u: Dict[str, Any], *, order: int, kind: str, model: str, effort: Optional[str], cap: int, comp: Completion, latency_s: float) -> None:
    """Per-call telemetry (bounded ring buffer): what was asked, what came back, how long it took. Local bookkeeping only."""
    log_ = u.setdefault("calls_log", [])
    log_.append({"n": u["calls"], "at": round(time.time(), 1), "order": order, "kind": kind, "model": model, "effort": effort or "", "max_tokens": cap,
                 "latency_s": round(latency_s, 2), "attempts": int(getattr(comp, "attempts", 1) or 1), "finish_reason": comp.finish_reason,
                 "tokens_in": comp.tokens_in, "tokens_out": comp.tokens_out, "reasoning_tokens": comp.reasoning_tokens})
    if len(log_) > CALLS_LOG_MAX:
        del log_[:len(log_) - CALLS_LOG_MAX]


def _lang(hub, project_id: Optional[str]) -> str:
    """The run's project language: status/error texts are written in the language of the run's project, not the active project."""
    try:
        return I18N.normalize(((hub.projects.get(project_id) or {}).get("settings") or {}).get("project_language") or I18N.project_lang(hub))
    except Exception:
        return I18N.DEFAULT_LANG


def _set(run_id: str, **kw: Any) -> None:
    u = _u(run_id)
    u.update(kw)
    u["updated_at"] = time.time()


def settings_of(hub) -> Dict[str, Any]:
    s = hub.get_settings() or {}
    return {"enabled": s.get("execution_driver") == "api", "base_url": sanitize_base_url(s.get("api_base_url"), parse_allowed_hosts(s.get("api_allowed_hosts"))),
            "model": str(s.get("api_model") or "").strip(), "allowed_hosts": parse_allowed_hosts(s.get("api_allowed_hosts"))}


def resolve_model(hub, project_id: Optional[str]) -> str:
    """If the project provider is Meta, the model selected on the dashboard; otherwise the `api_model` setting; otherwise the default."""
    cfg = hub.get_model_config(project_id) or {}
    if str(cfg.get("provider", "")).lower() == "meta" and cfg.get("model_id"):
        return str(cfg["model_id"])
    return settings_of(hub)["model"] or DEFAULT_MODEL


def status(hub) -> Dict[str, Any]:
    s = settings_of(hub)
    return {"enabled": s["enabled"], "base_url": s["base_url"], "model": resolve_model(hub, None), "key_present": bool(api_key()),
            "running": [rid for rid, t in _tasks.items() if not t.done()], "errors": dict(last_error), "usage": {k: dict(v) for k, v in usage.items()},
            "token_budget": int((hub.get_settings() or {}).get("api_token_budget") or 0)}


def build_messages(step: Dict[str, Any]) -> List[Dict[str, str]]:
    contract = step.get("output_contract")
    contract = contract if isinstance(contract, str) else str(contract or "")
    system = f"{step.get('system_prompt') or ''}\n\n{tx(API_INSTRUCTIONS)}".strip()
    user = f"{step.get('user_context') or ''}\n\n{tx('## Çıktı sözleşmesi')}\n{contract}".strip()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def step_key(step: Dict[str, Any], run=None) -> tuple:
    """Step id: task, fix rounds and re-scoping share the same `order`; counters are kept per step (otherwise the previous step's calls would eat into the next one's allowance)."""
    return (int(step.get("order") or 0), str(step.get("kind") or ""), int(step.get("fix_round") or 0), str(step.get("agent_id") or step.get("role") or ""), int(getattr(run, "cursor", 0) or 0))


async def _stuck(hub, run, order: int, reason: str, detail: str, message: str) -> None:
    """The driver will not try this step any more: opens a question with options for the manager, then raises the error that pauses the run."""
    try:
        from .. import stuck as ST
        cur = run.current_step
        rec = cur if cur is not None and cur.order == order else next((s for s in reversed(run.steps) if s.order == order), None)
        if rec is not None:
            await ST.raise_question(hub, run, rec, reason, detail)
    except Exception as e:      # noqa: BLE001 - the run pauses even if the question cannot be opened
        log.warning("takılan görev sorusu açılamadı: %s", e)
    raise ModelApiError(message + " " + tx("Sorular bölümünde seçenekli bir soru açıldı."), fatal=True)


async def _produce(api, hub, run, step: Dict[str, Any], llm: ModelApiClient) -> None:
    """A single step: generate, submit; if REJECTED, retry in the same conversation with the error list. The number of calls and the token budget are bounded."""
    cfg = hub.get_model_config(run.project_id) or {}
    max_tokens = min(max(int(cfg.get("max_tokens") or 0), MIN_OUTPUT_TOKENS), MAX_OUTPUT_TOKENS)     # a configured value above the upper limit must not break the doubling logic
    temperature = cfg.get("temperature")
    order = int(step["order"])
    key = step_key(step, run)
    st = hub.get_settings() or {}
    budget = int(st.get("api_token_budget") or 0)
    effort = _effort_for(st, step)
    reject_chars = int(DEFAULT_REJECT_CONTEXT_CHARS if st.get("api_reject_context_chars") is None else st.get("api_reject_context_chars"))
    calls = _step_calls.setdefault(run.run_id, {})
    messages = build_messages(step)
    errs = ""
    while True:
        u = _u(run.run_id)
        used = u["tokens_in"] + u["tokens_out"]
        call_cap, shrunk = max_tokens, False
        if budget:
            if used >= budget:
                raise ModelApiError(tx("Token bütçesi doldu ({used}/{budget}); model penceresinden bütçeyi artırıp koşuyu sürdürün.", used=used, budget=budget), fatal=True)
            room = budget - used - _estimate_input_tokens(messages)      # what the budget still allows for this call's output
            if room < MIN_BUDGET_OUTPUT_TOKENS:
                raise ModelApiError(tx("Token bütçesi bu çağrıya yetmiyor (kullanılan {used}, bütçe {budget}, gereken en az {need}); model penceresinden bütçeyi artırıp koşuyu sürdürün.",
                                       used=used, budget=budget, need=used + MIN_BUDGET_OUTPUT_TOKENS), fatal=True)
            if room < call_cap:
                call_cap, shrunk = room, True            # the call can no longer overshoot the budget by its output ceiling
        if calls.get(key, 0) >= MAX_REJECTS:
            first_err = errs.splitlines()[0] if errs else tx("bilinmeyen neden")
            await _stuck(hub, run, order, "rejected", first_err, tx("Adım #{n} {m} denemede kabul edilmedi: {err}", n=order, m=MAX_REJECTS, err=first_err))
        calls[key] = calls.get(key, 0) + 1
        _set(run.run_id, step_order=order, call_started_at=time.time(), state=tx("model çağrılıyor (adım #{n}, deneme {k}/{m})", n=order, k=calls[key], m=MAX_REJECTS))
        t0 = time.monotonic()
        comp: Completion = await llm.complete(messages, max_tokens=call_cap, temperature=temperature, reasoning_effort=effort)
        u = _u(run.run_id)
        u["calls"] += 1
        u["reasoning"] = int(u.get("reasoning") or 0) + comp.reasoning_tokens
        u["tokens_in"] += comp.tokens_in
        u["tokens_out"] += comp.tokens_out
        _log_call(u, order=order, kind=str(step.get("kind") or ""), model=getattr(llm, "model", ""), effort=effort, cap=call_cap, comp=comp,
                  latency_s=float(getattr(comp, "latency_s", 0) or (time.monotonic() - t0)))
        _persist_usage(hub, run, u)
        if comp.finish_reason == "length":
            # Truncated output cannot be valid JSON: sending it to the server and feeding the truncated text back burns tokens/minutes for nothing.
            # Do not send; double the limit and ask again with the same prompt. If it is still truncated at the upper limit, the run pauses.
            u["rejected"] += 1
            u["truncated"] += 1
            _persist_usage(hub, run, u)
            if shrunk:      # cut because the budget left no more room: doubling the limit would only be shrunk again, so stop instead of paying for another cut
                raise ModelApiError(tx("Çıktı, bütçeye sığdırılan {n} token sınırında kesildi; bütçeyi artırıp koşuyu sürdürün.", n=call_cap), fatal=True)
            errs = tx("Çıktı {n} token sınırında kesildi", n=max_tokens)
            if comp.reasoning_tokens:
                errs += " " + tx("(bunun {r} token'ı görünmeyen akıl yürütme)", r=comp.reasoning_tokens)
            _set(run.run_id, last_reject={"order": order, "errors": errs, "output_chars": len(comp.text), "finish_reason": "length"})
            if max_tokens >= MAX_OUTPUT_TOKENS:
                await _stuck(hub, run, order, "output_truncated", "", tx("Çıktı {n} token sınırında kesildi; görevi küçültün (daha az dosya) ya da farklı bir model seçin.", n=max_tokens))
            max_tokens = min(max_tokens * 2, MAX_OUTPUT_TOKENS)
            if effort != "minimal" and comp.reasoning_tokens * 2 >= comp.tokens_out:
                effort = "minimal"          # more than half of the output budget went to reasoning: lowest level when retrying
            messages = build_messages(step) + [{"role": "user", "content": tx("Önceki yanıt token sınırında kesildi. Dosyaları kısa tut (gereksiz yorum, tekrar ve uzun örnek verme) ve tüm teslimi tek yanıtta tamamla.")}]
            continue
        _set(run.run_id, state=tx("sonuç gönderiliyor (adım #{n})", n=order))
        res = await api.submit_result(run.run_id, order, comp.text, comp.tokens_in, comp.tokens_out, CLIENT)
        if res.get("status") != "REJECTED":
            _last_sig.get(run.run_id, {}).pop(key, None)
            _set(run.run_id, state=tx("adım #{n} kabul edildi", n=order), last_reject=None)
            return
        errs = chr(10).join(f"- {e}" for e in (res.get("validation_errors") or [])[:5]) or str(res.get("message") or "")
        if res.get("context_reply"):
            # the model asked for more context and got it: not a rejection, and not one of the step's attempts (the server caps the asks at 2 per step)
            calls[key] = max(0, calls.get(key, 1) - 1)
            messages = messages + [{"role": "assistant", "content": _clip(comp.text, reject_chars)},
                                   {"role": "user", "content": errs + chr(10) + tx("Şimdi teslimi yalnızca tek bir ```json bloğu ile gönder.")}]
            continue
        u["rejected"] += 1
        _persist_usage(hub, run, u)
        sigs = _last_sig.setdefault(run.run_id, {})
        sig = _sig(errs)
        if sig and sigs.get(key) == sig:
            # The same cause repeatedly: sending the model the same request a third time gives the same result. Stop, leave it to the human.
            _set(run.run_id, last_reject={"order": order, "errors": errs[:600], "output_chars": len(comp.text), "finish_reason": comp.finish_reason})
            await _stuck(hub, run, order, "same_error", errs.splitlines()[0][:160],
                         tx("Aynı hata art arda tekrarlandı ({err}); aynı isteği yinelemek yerine koşu duraklatıldı. Görevi ya da modeli değiştirip sürdürün.", err=errs.splitlines()[0][:160]))
        sigs[key] = sig
        _set(run.run_id, last_reject={"order": order, "errors": errs[:600], "output_chars": len(comp.text), "finish_reason": comp.finish_reason})
        extra = (" " + tx("Çıktı token sınırında kesildi; daha kısa ve eksiksiz ver.")) if comp.finish_reason == "length" else ""
        messages = messages + [{"role": "assistant", "content": _clip(comp.text, reject_chars)},
                               {"role": "user", "content": tx("Çıktın reddedildi:") + chr(10) + errs + extra + chr(10) + tx("Düzeltip yalnızca tek bir ```json bloğu ile yeniden gönder.")}]


async def drive(api, run_id: str, llm: Optional[ModelApiClient] = None) -> str:
    """Runs the run until it finishes/is blocked. Returns: the final state."""
    hub = api.hub
    run = api._run(run_id)
    cfg_api = settings_of(hub)
    llm = llm or ModelApiClient(base_url=cfg_api["base_url"], model=resolve_model(hub, run.project_id), allowed_hosts=cfg_api["allowed_hosts"])
    last = "STARTED"
    if run_id not in usage:      # if the server restarted the counter starts from the run's recorded (accepted) token total: the budget does not refill
        saved = getattr(run, "api_usage", None) or {}      # counters saved by the previous process, rejected and truncated calls included
        accepted_in = sum(int(getattr(s, "tokens_in", 0) or 0) for s in run.steps)
        accepted_out = sum(int(getattr(s, "tokens_out", 0) or 0) for s in run.steps)
        _set(run_id, tokens_in=max(accepted_in, int(saved.get("tokens_in") or 0)), tokens_out=max(accepted_out, int(saved.get("tokens_out") or 0)),
             calls=int(saved.get("calls") or 0), rejected=int(saved.get("rejected") or 0), truncated=int(saved.get("truncated") or 0))
    lang_token = I18N._current.set(_lang(hub, run.project_id))      # for this task, texts are produced in the language of the run's project
    try:
        for _ in range(MAX_STEPS_PER_RUN):
            res = await api.next_step(run_id, CLIENT)
            last = str(res.get("status"))
            if last == "STEP":
                await api.report_thinking(run_id, str(res.get("agent_id") or ""), tx("API sürücüsü ({model}) adımı üretiyor.", model=llm.model))
                await _produce(api, hub, run, res, llm)
            elif last in ("WAITING_APPROVAL", "PAUSED"):
                w = await api.wait_approval(run_id, 30.0, CLIENT)
                if str(w.get("status")) == "CANCELLED":
                    return "CANCELLED"
            elif last in STOP_STATUSES:
                return last
            else:
                return last
            if run.is_terminal:
                return "RUN_COMPLETE" if run.status in ("COMPLETED", "FAILED") else run.status
        return "STEP_LIMIT"
    except asyncio.CancelledError:
        raise
    except ModelApiError as e:
        last_error[run_id] = str(e)
        _set(run_id, state=tx("durdu: {err}", err=str(e)[:160]), stopped=True)
        log.warning("API sürücüsü durdu (%s): %s", run_id, e)
        if not run.is_terminal and not run.paused:
            try:
                await api.pause_run(run_id, reason=("API: " + str(e))[:200])      # the user sees it on the dashboard; says "Continue" after fixing
            except Exception:
                pass
        return "ERROR"
    except Exception as e:  # noqa: BLE001 - an unexpected bug must surface as a visible pause, not a silently dead driver
        last_error[run_id] = f"{type(e).__name__}: {e}"[:300]
        _set(run_id, state=tx("durdu: {err}", err=last_error[run_id][:160]), stopped=True)
        log.exception("API driver crashed (%s)", run_id)
        if not run.is_terminal and not run.paused:
            try:
                await api.pause_run(run_id, reason=("Driver error: " + last_error[run_id])[:200])
            except Exception:
                pass
        return "ERROR"
    finally:
        _tasks.pop(run_id, None)
        I18N._current.reset(lang_token)
        log.info("API driver ended (%s): %s", run_id, last)
        _set(run_id, ended=str(last))
        if usage.get(run_id) and not usage[run_id].get("stopped"):
            _set(run_id, state=tx("bitti") if run.is_terminal else tx("bekliyor"))


def spawn(api, run) -> bool:
    """If the setting is on, starts a background driver for the run (a single task per run)."""
    if not settings_of(api.hub)["enabled"] or run.engine != "mcp_client":
        return False
    t = _tasks.get(run.run_id)
    if t is not None and not t.done():
        return False
    last_error.pop(run.run_id, None)
    _step_calls.pop(run.run_id, None)          # in a run that is paused and resumed, the attempt counter resets (the token total stays)
    with I18N.use_lang(_lang(api.hub, run.project_id)):
        _set(run.run_id, state=tx("başlıyor"), stopped=False)
    _tasks[run.run_id] = asyncio.get_running_loop().create_task(drive(api, run.run_id), name=f"api-driver-{run.run_id}")
    return True
