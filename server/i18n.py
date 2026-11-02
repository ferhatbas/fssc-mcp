"""Project language: the message catalog for server texts and the output-language directive for agents.

The language is per project (`settings.project_language`: `tr` default | `en`); the dashboard language is a separate preference (dashboard/src/i18n).
The source language is Turkish: code writes `_("Türkçe cümle")` (a Turkish sentence), which returns unchanged for `tr` and is looked up in the catalog (`server/locales/en_*.py`) for `en`;
text with no counterpart stays Turkish and is reported through `missing()` (test: tests/test_i18n.py).
Active language: `use_lang()` context > the hub's active project setting > the `AGY_PROMPT_LANG` environment variable.
"""
from __future__ import annotations

import contextlib
import contextvars
import importlib
import os
import pkgutil
from typing import Any, Callable, Dict, Iterator, List, Optional

SUPPORTED = ("tr", "en")
DEFAULT_LANG = "tr"
LANG_NAMES = {"tr": "Türkçe", "en": "English"}

_current: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("fssc_project_lang", default=None)
_resolver: Optional[Callable[[], Optional[str]]] = None
_catalog_en: Optional[Dict[str, str]] = None
_seen_missing: Dict[str, int] = {}


def normalize(lang: Any) -> str:
    value = str(lang or "").strip().lower()[:2]
    return value if value in SUPPORTED else DEFAULT_LANG


def set_resolver(fn: Optional[Callable[[], Optional[str]]]) -> None:
    """Function that supplies the language when no context is set (hub: the active project's `project_language` setting)."""
    global _resolver
    _resolver = fn


def current() -> str:
    lang = _current.get()
    if lang:
        return normalize(lang)
    if _resolver is not None:
        try:
            got = _resolver()
            if got:
                return normalize(got)
        except Exception:
            pass
    return normalize(os.environ.get("AGY_PROMPT_LANG", DEFAULT_LANG))


@contextlib.contextmanager
def use_lang(lang: Optional[str]) -> Iterator[str]:
    token = _current.set(normalize(lang) if lang else None)
    try:
        yield current()
    finally:
        _current.reset(token)


def project_lang(hub: Any) -> str:
    try:
        return normalize((hub.get_settings() or {}).get("project_language"))
    except Exception:
        return DEFAULT_LANG


def _load_catalog() -> Dict[str, str]:
    global _catalog_en
    if _catalog_en is None:
        merged: Dict[str, str] = {}
        try:
            from . import locales
            for info in pkgutil.iter_modules(locales.__path__):
                if info.name.startswith("en_"):
                    mod = importlib.import_module(f"{locales.__name__}.{info.name}")
                    merged.update(getattr(mod, "EN", {}))
        except Exception:
            pass
        _catalog_en = merged
    return _catalog_en


def reload_catalog() -> None:
    global _catalog_en
    _catalog_en = None


def translate(text: str, lang: Optional[str] = None, /, **kw: Any) -> str:
    """Translates the given Turkish source text into the given (or active) language; fills `{ad}` placeholders with `kw`."""
    if lang is None and "lang" in kw and "{lang}" not in text:        # `tx(text, lang=...)` calls pass the language as a keyword
        lang = kw.pop("lang")
    lg = normalize(lang) if lang else current()
    out = text
    if lg == "en":
        cat = _load_catalog()
        if text in cat:
            out = cat[text]
        else:
            _seen_missing[text] = _seen_missing.get(text, 0) + 1
    if kw:
        try:
            out = out.format(**kw)
        except (KeyError, IndexError, ValueError):
            pass
    return out


_ = translate
tx = translate      # short name: in modules `from ..i18n import translate as tx, N_` (a bare `_` clashes with loop variables, do not use it)


def N_(text: str) -> str:
    """Translation key marker (gettext `N_`): the text is not translated now, it is registered as a key in a constant/list definition; translated at the use site with `_(variable)`."""
    return text


def variants(text: str, **kw: Any) -> List[str]:
    """The forms of the text in all languages (for matching): code that looks for/compares the Turkish source text inside something must accept the form in every language."""
    return list(dict.fromkeys(translate(text, lg, **kw) for lg in SUPPORTED))


def matches(value: str, text: str, **kw: Any) -> bool:
    """Is `value` the same as `text` in any language form?"""
    return str(value) in variants(text, **kw)


def missing() -> List[str]:
    """Turkish source texts for which `en` was requested in this process but not found in the catalog (remaining translation work)."""
    return sorted(_seen_missing)


_DIRECTIVE = {
    "tr": ("## Çıktı dili\nBu projenin dili **Türkçe**. Ürettiğin tüm metni Türkçe yaz: belgeler (PRD, ADR, mimari, toplantı notları, raporlar, README), "
           "Jira başlıkları ve kabul kriterleri, özet (`summary`), devir notları, sorular ve commit mesajları. Kod, dosya yolları, API alanları ve teknik "
           "tanımlayıcılar özgün adlarıyla kalır."),
    "en": ("## Output language\nThe language of this project is **English**. Write ALL text you produce in English, even though parts of this context are in another "
           "language: documents (PRD, ADRs, architecture, meeting notes, reports, README), Jira titles and acceptance criteria, the summary (`summary`), handoff notes, "
           "questions, thinking notes and commit messages. Do not copy Turkish headings or sentences from this context into your output; translate them. "
           "Code, file paths, API fields and technical identifiers keep their original names."),
}


def directive(lang: Optional[str] = None) -> str:
    return _DIRECTIVE[normalize(lang) if lang else current()]
