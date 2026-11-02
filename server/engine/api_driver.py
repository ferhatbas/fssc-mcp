"""API sürücüsü: MCP istemcisi olmadan koşuyu sunucunun kendisi bir model API'siyle (varsayılan Meta Model API) üretir.

Koşu motoru `mcp_client` olarak kalır; böylece doğrulama, düzeltme turu, onay kapıları ve commit mantığı Claude Desktop / Muse Code ile
birebir aynıdır. Sürücü yalnızca istemcinin rolünü oynar: `next_step` → model çağrısı → `submit_result`; onay/duraklatmada `wait_approval` bekler.
Anahtar yalnızca `MODEL_API_KEY` ortam değişkeninden gelir (`server/llm/model_api.py`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

from .. import i18n as I18N
from ..i18n import N_, translate as tx
from ..llm.model_api import (DEFAULT_MODEL, Completion, ModelApiClient, ModelApiError, api_key, sanitize_base_url)

log = logging.getLogger("fssc.api_driver")

CLIENT = {"name": "FS-SC API driver", "version": "1"}
MAX_REJECTS = 3                 # aynı adım için en çok bu kadar model çağrısı; dolunca koşu duraklar (para yakan döngüye karşı)
MIN_OUTPUT_TOKENS = 16384       # başlangıç çıktı sınırı en az bu kadar (sınır yalnızca üst limittir; kullanılmayan token ücretlenmez)
MAX_OUTPUT_TOKENS = 32768       # kesilen çıktıda sınır bu değere kadar katlanır; yine kesilirse koşu duraklar
MAX_STEPS_PER_RUN = 2000        # kaçak döngüye karşı üst sınır
STOP_STATUSES = {"RUN_COMPLETE", "CANCELLED", "BLOCKED", "SESSION_BOUNDARY"}

API_INSTRUCTIONS = N_(
    "Bu adımda `system_prompt` içindeki rolü üstlen, kullanıcı bağlamını oku ve YALNIZCA çıktı sözleşmesinde tanımlanan JSON zarfını üret "
    "(tek bir ```json bloğu, zarf dışında metin yok). Dosyaları sen yazmazsın: içeriği `payload.files[].content` içinde TAM olarak ver. "
    "Kullanıcıya soru sorma; belirsizlikte makul varsayımla ilerle ve varsayımı `summary` / `questions` alanına yaz. "
    "'Yönetici notları' bölümü öncelikli talimattır."
)

_tasks: Dict[str, "asyncio.Task[Any]"] = {}
last_error: Dict[str, str] = {}          # run_id -> son hata (durum ucu gösterir)
usage: Dict[str, Dict[str, Any]] = {}    # run_id -> canlı kullanım ve durum (panoda gösterilir)
_step_calls: Dict[str, Dict[tuple, int]] = {}   # run_id -> {adım kimliği: bu sürücü oturumundaki çağrı sayısı}; kimlik = (sıra, tür, düzeltme turu, ajan, imleç): görev, düzeltme ve yeniden kapsamlama AYNI sırayı paylaşır


_last_sig: Dict[str, Dict[tuple, str]] = {}      # run_id -> {adım kimliği: son red imzası}; duraklatıp sürdürmede de korunur (aynı hata = aynı iş tekrarı)


def _sig(errors: str) -> str:
    """Hata imzası: ilk satır, sayılar ve boşluklar atılmış (aynı nedenin farklı sayılarla tekrarı aynı sayılır)."""
    import re
    first = (errors or "").strip().splitlines()[0] if (errors or "").strip() else ""
    return re.sub(r"[\d\s]+", " ", first).strip().lower()[:160]


def _u(run_id: str) -> Dict[str, Any]:
    return usage.setdefault(run_id, {"calls": 0, "tokens_in": 0, "tokens_out": 0, "rejected": 0, "step_order": None,
                                     "state": "idle", "last_reject": None, "started_at": time.time(), "updated_at": time.time()})


def _lang(hub, project_id: Optional[str]) -> str:
    """Koşunun projesinin dili: durum/hata metinleri aktif proje değil koşunun projesi diliyle yazılır."""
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
    return {"enabled": s.get("execution_driver") == "api", "base_url": sanitize_base_url(s.get("api_base_url")),
            "model": str(s.get("api_model") or "").strip()}


def resolve_model(hub, project_id: Optional[str]) -> str:
    """Proje sağlayıcısı Meta ise panoda seçilen model; değilse `api_model` ayarı; yoksa varsayılan."""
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
    """Adım kimliği: aynı `order`'ı görev, düzeltme turları ve yeniden kapsamlama paylaşır; sayaçlar adım başına tutulur (aksi hâlde önceki adımın çağrıları sonrakinin hakkından düşer)."""
    return (int(step.get("order") or 0), str(step.get("kind") or ""), int(step.get("fix_round") or 0), str(step.get("agent_id") or step.get("role") or ""), int(getattr(run, "cursor", 0) or 0))


async def _stuck(hub, run, order: int, reason: str, detail: str, message: str) -> None:
    """Sürücü bu adımda daha fazla denemeyecek: yöneticiye seçenekli soru açar, sonra koşuyu duraklatan hatayı fırlatır."""
    try:
        from .. import stuck as ST
        cur = run.current_step
        rec = cur if cur is not None and cur.order == order else next((s for s in reversed(run.steps) if s.order == order), None)
        if rec is not None:
            await ST.raise_question(hub, run, rec, reason, detail)
    except Exception as e:      # noqa: BLE001 - soru açılamasa da koşu yine duraklar
        log.warning("takılan görev sorusu açılamadı: %s", e)
    raise ModelApiError(message + " " + tx("Sorular bölümünde seçenekli bir soru açıldı."), fatal=True)


async def _produce(api, hub, run, step: Dict[str, Any], llm: ModelApiClient) -> None:
    """Tek adım: üret, gönder; REJECTED gelirse hata listesiyle aynı konuşmada yeniden dene. Çağrı sayısı ve token bütçesi sınırlıdır."""
    cfg = hub.get_model_config(run.project_id) or {}
    max_tokens = max(int(cfg.get("max_tokens") or 0), MIN_OUTPUT_TOKENS)
    temperature = cfg.get("temperature")
    order = int(step["order"])
    key = step_key(step, run)
    budget = int((hub.get_settings() or {}).get("api_token_budget") or 0)
    effort = str((hub.get_settings() or {}).get("api_reasoning_effort") or "") or None
    calls = _step_calls.setdefault(run.run_id, {})
    messages = build_messages(step)
    errs = ""
    while True:
        u = _u(run.run_id)
        if budget and u["tokens_in"] + u["tokens_out"] >= budget:
            raise ModelApiError(tx("Token bütçesi doldu ({used}/{budget}); model penceresinden bütçeyi artırıp koşuyu sürdürün.", used=u['tokens_in'] + u['tokens_out'], budget=budget), fatal=True)
        if calls.get(key, 0) >= MAX_REJECTS:
            first_err = errs.splitlines()[0] if errs else tx("bilinmeyen neden")
            await _stuck(hub, run, order, "rejected", first_err, tx("Adım #{n} {m} denemede kabul edilmedi: {err}", n=order, m=MAX_REJECTS, err=first_err))
        calls[key] = calls.get(key, 0) + 1
        _set(run.run_id, step_order=order, state=tx("model çağrılıyor (adım #{n}, deneme {k}/{m})", n=order, k=calls[key], m=MAX_REJECTS))
        comp: Completion = await llm.complete(messages, max_tokens=max_tokens, temperature=temperature, reasoning_effort=effort)
        u = _u(run.run_id)
        u["calls"] += 1
        u["reasoning"] = int(u.get("reasoning") or 0) + comp.reasoning_tokens
        u["tokens_in"] += comp.tokens_in
        u["tokens_out"] += comp.tokens_out
        if comp.finish_reason == "length":
            # Kesik çıktı geçerli JSON olamaz: sunucuya göndermek ve kesik metni geri beslemek boşa token/dakika yakar.
            # Gönderme; sınırı katla ve aynı istemle yeniden iste. Üst sınırda hâlâ kesiliyorsa koşu duraklar.
            u["rejected"] += 1
            errs = tx("Çıktı {n} token sınırında kesildi", n=max_tokens)
            if comp.reasoning_tokens:
                errs += " " + tx("(bunun {r} token'ı görünmeyen akıl yürütme)", r=comp.reasoning_tokens)
            _set(run.run_id, last_reject={"order": order, "errors": errs, "output_chars": len(comp.text), "finish_reason": "length"})
            if max_tokens >= MAX_OUTPUT_TOKENS:
                await _stuck(hub, run, order, "output_truncated", "", tx("Çıktı {n} token sınırında kesildi; görevi küçültün (daha az dosya) ya da farklı bir model seçin.", n=max_tokens))
            max_tokens = min(max_tokens * 2, MAX_OUTPUT_TOKENS)
            if effort != "minimal" and comp.reasoning_tokens * 2 >= comp.tokens_out:
                effort = "minimal"          # çıkış bütçesinin yarıdan fazlası akıl yürütmeye gitti: yeniden denerken en düşük düzey
            messages = build_messages(step) + [{"role": "user", "content": tx("Önceki yanıt token sınırında kesildi. Dosyaları kısa tut (gereksiz yorum, tekrar ve uzun örnek verme) ve tüm teslimi tek yanıtta tamamla.")}]
            continue
        _set(run.run_id, state=tx("sonuç gönderiliyor (adım #{n})", n=order))
        res = await api.submit_result(run.run_id, order, comp.text, comp.tokens_in, comp.tokens_out, CLIENT)
        if res.get("status") != "REJECTED":
            _last_sig.get(run.run_id, {}).pop(key, None)
            _set(run.run_id, state=tx("adım #{n} kabul edildi", n=order), last_reject=None)
            return
        errs = chr(10).join(f"- {e}" for e in (res.get("validation_errors") or [])[:5]) or str(res.get("message") or "")
        u["rejected"] += 1
        sigs = _last_sig.setdefault(run.run_id, {})
        sig = _sig(errs)
        if sig and sigs.get(key) == sig:
            # Aynı neden art arda: modele aynı isteği üçüncü kez göndermek aynı sonucu verir. Dur, insana bırak.
            _set(run.run_id, last_reject={"order": order, "errors": errs[:600], "output_chars": len(comp.text), "finish_reason": comp.finish_reason})
            await _stuck(hub, run, order, "same_error", errs.splitlines()[0][:160],
                         tx("Aynı hata art arda tekrarlandı ({err}); aynı isteği yinelemek yerine koşu duraklatıldı. Görevi ya da modeli değiştirip sürdürün.", err=errs.splitlines()[0][:160]))
        sigs[key] = sig
        _set(run.run_id, last_reject={"order": order, "errors": errs[:600], "output_chars": len(comp.text), "finish_reason": comp.finish_reason})
        extra = (" " + tx("Çıktı token sınırında kesildi; daha kısa ve eksiksiz ver.")) if comp.finish_reason == "length" else ""
        messages = messages + [{"role": "assistant", "content": comp.text},
                               {"role": "user", "content": tx("Çıktın reddedildi:") + chr(10) + errs + extra + chr(10) + tx("Düzeltip yalnızca tek bir ```json bloğu ile yeniden gönder.")}]


async def drive(api, run_id: str, llm: Optional[ModelApiClient] = None) -> str:
    """Koşuyu bitene/bloke olana kadar sürer. Dönüş: son durum."""
    hub = api.hub
    run = api._run(run_id)
    llm = llm or ModelApiClient(base_url=settings_of(hub)["base_url"], model=resolve_model(hub, run.project_id))
    last = "STARTED"
    if run_id not in usage:      # sunucu yeniden başladıysa sayaç koşunun kayıtlı (kabul edilmiş) token toplamından başlar: bütçe yeniden dolmaz
        _set(run_id, tokens_in=sum(int(getattr(s, "tokens_in", 0) or 0) for s in run.steps), tokens_out=sum(int(getattr(s, "tokens_out", 0) or 0) for s in run.steps))
    lang_token = I18N._current.set(_lang(hub, run.project_id))      # bu görev boyunca metinler koşunun proje diliyle üretilir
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
                await api.pause_run(run_id, reason=("API: " + str(e))[:200])      # kullanıcı panoda görür; düzeltince "Devam" der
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
    """Ayar açıksa koşu için arka plan sürücüsü başlatır (aynı koşu için tek görev)."""
    if not settings_of(api.hub)["enabled"] or run.engine != "mcp_client":
        return False
    t = _tasks.get(run.run_id)
    if t is not None and not t.done():
        return False
    last_error.pop(run.run_id, None)
    _step_calls.pop(run.run_id, None)          # duraklatılıp sürdürülen koşuda deneme sayacı sıfırlanır (token toplamı kalır)
    with I18N.use_lang(_lang(api.hub, run.project_id)):
        _set(run.run_id, state=tx("başlıyor"), stopped=False)
    _tasks[run.run_id] = asyncio.get_running_loop().create_task(drive(api, run.run_id), name=f"api-driver-{run.run_id}")
    return True
