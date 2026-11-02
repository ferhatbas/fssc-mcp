"""OpenAI uyumlu sohbet tamamlama istemcisi (Meta Model API: `https://api.meta.ai/v1`, `Authorization: Bearer <MODEL_API_KEY>`).

Anahtar yalnızca ortam değişkeninden okunur (`MODEL_API_KEY`, yedek `META_API_KEY`); ayar dosyasına, günlüğe ya da panoya yazılmaz.
Sunucu zaten bağımlılık olarak `httpx` kullanır; yeni paket gerekmez.
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx

from ..i18n import translate as tx

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-spark-1.3"
KEY_ENVS = ("MODEL_API_KEY", "META_API_KEY")
RETRY_STATUS = {408, 429, 500, 502, 503, 504}
EFFORTS = ("minimal", "low", "medium", "high", "xhigh")      # Muse Spark akıl yürütme düzeyleri; boş = API varsayılanı (en pahalı)


class ModelApiError(RuntimeError):
    """`fatal=True`: yeniden denemenin anlamı yok (anahtar yok/geçersiz, model bilinmiyor)."""

    def __init__(self, message: str, fatal: bool = False, status: Optional[int] = None):
        super().__init__(message)
        self.fatal = fatal
        self.status = status


@dataclass
class Completion:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    finish_reason: str = ""          # 'length' = çıktı max_tokens'ta kesildi
    reasoning_tokens: int = 0        # görünmeyen akıl yürütme token'ları: çıkış bütçesinden (max_tokens) yer ve ücretlenir


def api_key() -> str:
    for name in KEY_ENVS:
        v = (os.environ.get(name) or "").strip()
        if v:
            return v
    return ""


def sanitize_base_url(value: Any) -> str:
    """Yalnızca https adresi kabul edilir (anahtar düz metin gitmesin); geçersizse varsayılan."""
    v = str(value or "").strip().rstrip("/")
    return v if v.startswith("https://") and len(v) > 10 else DEFAULT_BASE_URL


class ModelApiClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, model: str = DEFAULT_MODEL, key: Optional[str] = None,
                 timeout_s: float = 600.0, retries: int = 3, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.base_url = sanitize_base_url(base_url)
        self.model = model or DEFAULT_MODEL
        self._key = key if key is not None else api_key()
        self.timeout_s = timeout_s
        self.retries = max(1, retries)
        self._transport = transport

    async def complete(self, messages: List[Dict[str, str]], max_tokens: int = 8192, temperature: Optional[float] = None,
                       reasoning_effort: Optional[str] = None) -> Completion:
        if not self._key:
            raise ModelApiError(tx("API anahtarı yok: MODEL_API_KEY ortam değişkenini ayarla (sunucuyu yeniden başlat)."), fatal=True)
        body: Dict[str, Any] = {"model": self.model, "messages": messages, "max_tokens": int(max_tokens)}
        if temperature is not None:
            body["temperature"] = float(temperature)
        if reasoning_effort in EFFORTS:
            body["reasoning_effort"] = reasoning_effort
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        last = "bilinmeyen hata"
        async with httpx.AsyncClient(timeout=self.timeout_s, transport=self._transport) as http:
            for attempt in range(self.retries):
                try:
                    r = await http.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                except httpx.HTTPError as e:
                    last = tx("ağ hatası: {err}", err=e.__class__.__name__)
                else:
                    if r.status_code == 200:
                        return self._parse(r.json())
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code == 400 and "reasoning" in r.text.lower() and "reasoning_effort" in body:
                        body.pop("reasoning_effort")           # bu uç noktada akıl yürütme düzeyi desteklenmiyor: bir kez parametresiz yeniden dene
                        continue
                    if r.status_code not in RETRY_STATUS:
                        raise ModelApiError(last, fatal=r.status_code in (400, 401, 403, 404), status=r.status_code)
                if attempt + 1 < self.retries:
                    await asyncio.sleep(min(2.0 * (attempt + 1), 8.0))
        raise ModelApiError(tx("Model API yanıt vermedi ({n} deneme): {err}", n=self.retries, err=last))

    @staticmethod
    def _parse(data: Dict[str, Any]) -> Completion:
        try:
            choice = data["choices"][0]
            msg = choice["message"]
            content = msg.get("content")
            finish = str(choice.get("finish_reason") or "")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ModelApiError(tx("Model API yanıtı beklenen biçimde değil (choices[0].message)."))
        if isinstance(content, list):          # içerik parçaları: metin olanları birleştir
            content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        usage = data.get("usage") or {}
        return Completion(text=str(content or ""), tokens_in=int(usage.get("prompt_tokens") or 0), tokens_out=int(usage.get("completion_tokens") or 0), finish_reason=finish,
                          reasoning_tokens=int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0))
