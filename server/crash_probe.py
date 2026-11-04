"""A crashed test run is not a failed test.

Real run 2026-11-04 (#111, also #92 and the QA step of #6): the jest worker ran out of memory (4 GB heap), got killed, and every suite that was running showed
"Test suite failed to run". FS-SC read those as "tests broken by another item", spent no fix round, opened no diagnosis and the model never saw the memory error
(it sits at the top of a long log). Nothing was fixed for three sprints.

Here the server only collects facts (zero model tokens): it recognises the crash signature, runs the selected test files one by one with a small heap and a
time limit to find the file that blows up (`probe`), and writes both into the verification (`crash`). The decision what to do stays with the model: the evidence pack
and the fix prompt say "the run crashed, these suites are collateral, this file is the culprit"; the "broken by another item" and "attach to an open task"
shortcuts do not apply to a crash.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional

from .i18n import translate as tx

PROBE_HEAP_MB = 1536          # small heap: the culprit fails fast instead of eating 4 GB
PROBE_EACH_S = 75.0           # hard cap per file
PROBE_TOTAL_S = 300.0         # hard cap for the whole probe
PROBE_MAX_FILES = 12          # hard cap of files probed
PROBE_MAX_CULPRITS = 2        # stop after this many culprits

_SIGNS = (
    (re.compile(r"JavaScript heap out of memory|ERR_WORKER_OUT_OF_MEMORY|FATAL ERROR: .*(?:heap|allocation failed)|java\.lang\.OutOfMemoryError|MemoryError", re.IGNORECASE), "out_of_memory"),
    (re.compile(r"worker process.{0,80}terminated by another process|Jest worker encountered \d+ child process exceptions|call retries were exceeded", re.IGNORECASE), "worker_killed"),
)


def crash_signature(verification: Any) -> Optional[Dict[str, Any]]:
    """{kind, line, step} when a failed step's output shows that the test PROCESS died (out of memory, worker killed), else None."""
    if not isinstance(verification, dict):
        return None
    found: Optional[Dict[str, Any]] = None
    for r in verification.get("results") or []:
        if not isinstance(r, dict) or r.get("status") != "FAILED":
            continue
        if r.get("stopped"):
            return {"kind": "stopped_by_decision", "line": str(r.get("stopped"))[:200], "step": r.get("name")}        # the model decided the long run was stuck
        if r.get("timed_out"):
            return {"kind": "timeout", "line": tx("Zaman aşımı: test komutu süre sınırında bitmedi."), "step": r.get("name")}
        text = str(r.get("output") or "")
        for rx, kind in _SIGNS:
            m = rx.search(text)
            if m and (found is None or kind == "out_of_memory"):          # out of memory is the cause, a killed worker its symptom
                line = next((ln.strip() for ln in text.splitlines() if m.group(0) in ln), m.group(0))
                found = {"kind": kind, "line": line[:200], "step": r.get("name")}
    return found


def _probe_plan(verification: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The failed jest command split into the part before the file list and the files (jest `--runTestsByPath a b c`)."""
    for r in verification.get("results") or []:
        cmd = str(r.get("cmd") or "")
        if r.get("status") != "FAILED" or "--runTestsByPath" not in cmd:
            continue
        head, _, tail = cmd.partition("--runTestsByPath")
        tail = re.split(r"\s&&\s|\s--(?!runTestsByPath)\w", tail, maxsplit=1)[0]
        files = [f.strip().strip('"').strip("'") for f in tail.split() if f.strip()]
        if files:
            return {"prefix": head, "files": files}
    return None


def _q(p: str) -> str:
    return '"' + p.replace('"', "") + '"'


async def probe(project_dir: str, verification: Dict[str, Any], run_command, env: Dict[str, str]) -> List[Dict[str, Any]]:
    """Runs the selected test files one by one (`--runInBand`, small heap, time limit) and reports which one crashes or hangs. [] when the command is not a jest path list."""
    plan = _probe_plan(verification)
    if not plan:
        return []
    env = {**env, "NODE_OPTIONS": f"--max-old-space-size={PROBE_HEAP_MB}"}
    out: List[Dict[str, Any]] = []
    t_end = time.monotonic() + PROBE_TOTAL_S
    culprits = 0
    for f in plan["files"][:PROBE_MAX_FILES]:
        left = t_end - time.monotonic()
        if left < 10 or culprits >= PROBE_MAX_CULPRITS:
            break
        res = await run_command(f"{plan['prefix']}--runTestsByPath {_q(f)} --runInBand", project_dir, min(PROBE_EACH_S, left), env)
        sig = crash_signature({"results": [{"status": "FAILED", "name": "test", "output": res.get("output")}]})
        if res.get("timed_out"):
            status = "TIMEOUT"
        elif res.get("exit_code") == 0:
            status = "PASSED"
        elif sig:
            status = "CRASHED"
        else:
            status = "FAILED"
        culprits += status in ("CRASHED", "TIMEOUT")
        out.append({"file": f, "status": status, "seconds": round(int(res.get("duration_ms") or 0) / 1000, 1), "line": (sig or {}).get("line", "")})
    return out


def crash_history(run: Any, record: Any) -> Optional[Dict[str, Any]]:
    """The crash fact of this item's latest earlier step in the run (the crash that the current, passing delivery fixed), else None."""
    for s in reversed([x for x in getattr(run, "steps", []) if x is not record and getattr(x, "issue_id", None) == getattr(record, "issue_id", None)]):
        v = getattr(s, "verification", None)
        if isinstance(v, dict) and v.get("crash"):
            return v["crash"]
    return None


def culprit_files(crash: Optional[Dict[str, Any]]) -> List[str]:
    return [p["file"] for p in (crash or {}).get("probe") or [] if p.get("status") in ("CRASHED", "TIMEOUT")]


def crash_md(verification: Any) -> str:
    """Text for evidence packs and fix prompts: the run crashed; which suites are collateral; which file the probe found."""
    crash = verification.get("crash") if isinstance(verification, dict) else None
    if not crash:
        return ""
    nl = chr(10)
    if crash.get("kind") in ("stopped_by_decision", "timeout"):
        lines = [tx("Test koşusu bitmedi ({kind}): `{line}`. Test komutu uzun sürdüğü için durduruldu ya da süre sınırına takıldı; bu bir assert hatası değil, büyük olasılıkla bir döngü, takılma ya da sızıntı.",
                    kind=crash.get("kind"), line=crash.get("line"))]
    else:
        lines = [tx("Test koşusu ÇÖKTÜ ({kind}): `{line}`. Çöken işçinin yanında koşan diğer test dosyalarının «Test suite failed to run» hataları bir assert hatası değil, çökmenin yan etkisidir; "
                    "bunlar başka işin kırığı ya da bu testlerin hatası sayılmamalı.", kind=crash.get("kind"), line=crash.get("line"))]
    probe_rows = crash.get("probe") or []
    if probe_rows:
        lines.append(tx("Sunucu seçili test dosyalarını tek tek koştu (küçük bellek, süre sınırı):") + nl
                     + nl.join(f"- {p['file']}: {p['status']} ({p['seconds']} sn)" + (f" `{p['line']}`" if p.get("line") else "") for p in probe_rows))
        bad = culprit_files(crash)
        lines.append((tx("Çöken ya da takılan dosya(lar): {files}. Nedeni bu dosyada (ya da yüklediği kodda: sonsuz döngü, sızan zamanlayıcı/dinleyici, kontrolsüz büyüyen veri) ara.", files=", ".join(bad)))
                     if bad else tx("Tek tek koşuda hiçbir dosya çökmedi: bellek sorunu dosyaların birlikte koşmasından (paylaşılan durum, sızıntı) kaynaklanıyor olabilir."))
    lines.append(tx("Bir testte döngü ya da sızıntı oluşuyorsa hata ya testin kendisindedir ya da test ettiği kodda. İkisini de oku ve hangisi olduğuna karar ver: "
                    "test yanlış kurulmuşsa (hiç bitmeyen bekleme, temizlenmeyen sahte zamanlayıcı, sonuçsuz kalan söz, yanlış girdi) testi düzelt; test doğruysa ve kod bu girdiyle hiç bitmiyorsa "
                    "(çıkış koşulu eksik yineleme, büyüyen veri, temizlenmeyen dinleyici) kodu düzelt. Nedeni satırıyla göster, sonra kök nedeni düzelt; testi yalnızca yanlışsa düzelt, "
                    "geçmesi için silme ya da zayıflatma."))
    return nl.join(lines)
