"""OpenAI-compatible chat completion client (Meta Model API: `https://api.meta.ai/v1`, `Authorization: Bearer <MODEL_API_KEY>`).

The key is read only from the environment variable (`MODEL_API_KEY`, fallback `META_API_KEY`); it is not written to the settings file, the log or the dashboard.
The server already uses `httpx` as a dependency; no new package is needed.
"""
from __future__ import annotations

import asyncio
import os
import random
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

import httpx

from ..i18n import translate as tx

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-spark-1.3"
KEY_ENVS = ("MODEL_API_KEY", "META_API_KEY")
RETRY_STATUS = {408, 429, 500, 502, 503, 504}
EFFORTS = ("minimal", "low", "medium", "high", "xhigh")      # Muse Spark reasoning levels; empty = API default (most expensive)
MAX_RETRY_AFTER_S = 60.0         # a server-requested wait is honoured up to this long
CONNECT_TIMEOUT_S = 10.0         # connecting must not eat the read budget
DEADLINE_MARGIN_S = 30.0         # overall deadline of one complete() call = timeout_s + this margin (all attempts together)
_sleep = asyncio.sleep           # indirection so tests can run without real waiting


class ModelApiError(RuntimeError):
    """`fatal=True`: retrying is pointless (key missing/invalid, model unknown)."""

    def __init__(self, message: str, fatal: bool = False, status: Optional[int] = None):
        super().__init__(message)
        self.fatal = fatal
        self.status = status


@dataclass
class Completion:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    finish_reason: str = ""          # 'length' = output was truncated at max_tokens
    reasoning_tokens: int = 0        # hidden reasoning tokens: take room from the output budget (max_tokens) and are billed
    attempts: int = 1                # HTTP requests used by this call (retries included)
    latency_s: float = 0.0           # wall time of the whole call including retries and waits


def api_key() -> str:
    for name in KEY_ENVS:
        v = (os.environ.get(name) or "").strip()
        if v:
            return v
    return ""


def parse_allowed_hosts(value: Any) -> List[str]:
    """`api_allowed_hosts` setting (comma/space separated host names) -> lower-case host list; empty = no restriction."""
    if isinstance(value, (list, tuple)):
        value = ",".join(str(x) for x in value)
    return [h for h in (p.strip().lower() for p in str(value or "").replace(";", ",").replace(" ", ",").split(",")) if h]


def sanitize_base_url(value: Any, allowed_hosts: Optional[Iterable[str]] = None) -> str:
    """Only https addresses are accepted (so the key is not sent in plain text); the default if invalid.
    With a non-empty `allowed_hosts` the host must be in the list as well (the key is only ever sent to hosts the owner named)."""
    v = str(value or "").strip().rstrip("/")
    if not (v.startswith("https://") and len(v) > 10):
        return DEFAULT_BASE_URL
    allowed = parse_allowed_hosts(list(allowed_hosts)) if allowed_hosts else []
    if allowed and (urlparse(v).hostname or "").lower() not in allowed:
        return DEFAULT_BASE_URL
    return v


def _retry_after_s(headers: Any) -> float:
    """`Retry-After` as seconds (number or HTTP date); 0 when absent or unreadable."""
    raw = str((headers or {}).get("retry-after") or "").strip() if headers is not None else ""
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0.0


class ModelApiClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, model: str = DEFAULT_MODEL, key: Optional[str] = None,
                 timeout_s: float = 600.0, retries: int = 3, transport: Optional[httpx.AsyncBaseTransport] = None,
                 deadline_s: Optional[float] = None, allowed_hosts: Optional[Iterable[str]] = None):
        self.base_url = sanitize_base_url(base_url, allowed_hosts)
        self.model = model or DEFAULT_MODEL
        self._key = key if key is not None else api_key()
        self.timeout_s = timeout_s
        self.retries = max(1, retries)
        self._transport = transport
        self.deadline_s = float(deadline_s) if deadline_s is not None else self.timeout_s + DEADLINE_MARGIN_S      # all attempts of one call together
        self.reasoning_rejected = False          # the endpoint refused `reasoning_effort` once: later calls of this client do not send it

    async def complete(self, messages: List[Dict[str, str]], max_tokens: int = 8192, temperature: Optional[float] = None,
                       reasoning_effort: Optional[str] = None) -> Completion:
        if not self._key:
            raise ModelApiError(tx("API anahtarı yok: MODEL_API_KEY ortam değişkenini ayarla (sunucuyu yeniden başlat)."), fatal=True)
        body: Dict[str, Any] = {"model": self.model, "messages": messages, "max_tokens": int(max_tokens)}
        if temperature is not None:
            body["temperature"] = float(temperature)
        if reasoning_effort in EFFORTS and not self.reasoning_rejected:
            body["reasoning_effort"] = reasoning_effort
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        last = "bilinmeyen hata"
        started = time.monotonic()
        deadline = started + self.deadline_s
        timeout = httpx.Timeout(connect=min(CONNECT_TIMEOUT_S, self.timeout_s), read=self.timeout_s, write=30.0, pool=CONNECT_TIMEOUT_S)
        requests = 0
        async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as http:
            for attempt in range(self.retries):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    last = tx("toplam süre sınırı doldu")
                    break
                wait = 0.0
                requests += 1
                try:
                    r = await asyncio.wait_for(http.post(f"{self.base_url}/chat/completions", json=body, headers=headers), timeout=remaining)
                except (httpx.HTTPError, asyncio.TimeoutError) as e:
                    last = tx("ağ hatası: {err}", err=e.__class__.__name__)
                else:
                    if r.status_code == 200:
                        comp = self._parse(self._json(r))
                        comp.attempts, comp.latency_s = requests, round(time.monotonic() - started, 3)
                        return comp
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code == 400 and "reasoning_effort" in body and "reasoning_effort" in r.text.lower():
                        body.pop("reasoning_effort")           # the endpoint names this parameter in its refusal: retry without it (and remember it)
                        self.reasoning_rejected = True
                        continue
                    if r.status_code not in RETRY_STATUS:
                        raise ModelApiError(last, fatal=r.status_code in (400, 401, 403, 404), status=r.status_code)
                    if r.status_code == 429:
                        wait = min(_retry_after_s(r.headers), MAX_RETRY_AFTER_S)
                if attempt + 1 < self.retries:
                    backoff = min(2.0 * (attempt + 1), 8.0)
                    pause = max(backoff, wait) + random.uniform(0.0, 0.5)      # never shorter than the old backoff; a little jitter on top
                    await _sleep(max(0.0, min(pause, deadline - time.monotonic())))
        raise ModelApiError(tx("Model API yanıt vermedi ({n} deneme): {err}", n=requests, err=last))

    @staticmethod
    def _json(r: httpx.Response) -> Dict[str, Any]:
        """HTTP 200 body as a dict. A 200 was most likely billed, so a broken body is reported, never retried."""
        try:
            data = r.json()
        except ValueError:
            raise ModelApiError(tx("Model API 200 döndü ama gövde JSON değil (yeniden denenmedi: yanıt ücretlenmiş olabilir)."))
        if isinstance(data, dict) and data.get("error") and not data.get("choices"):
            raise ModelApiError(tx("Model API 200 içinde hata döndürdü: {err}", err=str(data.get("error"))[:200]))
        return data

    @staticmethod
    def _parse(data: Dict[str, Any]) -> Completion:
        try:
            choice = data["choices"][0]
            msg = choice["message"]
            content = msg.get("content")
            finish = str(choice.get("finish_reason") or "")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ModelApiError(tx("Model API yanıtı beklenen biçimde değil (choices[0].message)."))
        if isinstance(content, list):          # content parts: join the ones that are text
            content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        usage = data.get("usage") or {}
        return Completion(text=str(content or ""), tokens_in=int(usage.get("prompt_tokens") or 0), tokens_out=int(usage.get("completion_tokens") or 0), finish_reason=finish,
                          reasoning_tokens=int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0))
