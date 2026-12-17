"""``yieldflow llm-bench``: measure local models on YieldFlow's real jobs.

Runs one pass of every AI task (product writing, demand analysis, opportunity
evaluation, pricing explanation, ad copy) against the local Ollama server and
records what actually happened:

* speed: tokens/second for reading the prompt and for writing, load time, wall time
* resources: CPU use of the whole machine, peak memory of the Ollama processes,
  lowest free memory, GPU memory/utilisation when an NVIDIA driver is present
* quality gates: valid schema, no placeholder text, no unsupported claims,
  no numbers that were not in the input (``ai_tasks.check_grounded``)

Inputs are real: demand signals come from the ``signals`` table (measured
Wikipedia page views) and the price comes from ``pricing.decide``. Results are
written to ``<data>/benchmarks/`` as JSON and Markdown, with outputs kept so a
person can read them.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import ai_tasks, generator, pricing, qa
from .briefs import Brief
from .llm import LLMError, OllamaClient


# ---- resource sampling ---------------------------------------------------
def _cpu_times() -> tuple[int, int]:
    with open("/proc/stat") as f:
        vals = [int(x) for x in f.readline().split()[1:]]
    idle = vals[3] + vals[4]
    return sum(vals), idle


def _mem_available_mb() -> float:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024
    return 0.0


def _ollama_rss_mb() -> float:
    total = 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().split(b"\0")[0]
            if not cmd.endswith(b"ollama") and b"llama-server" not in cmd:
                continue
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1])
        except OSError:
            continue
    return total / 1024


def _nvidia() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip().splitlines()[0]
        util, used, total = (float(x) for x in out.split(","))
        return {"util": util, "mem_used_mb": used, "mem_total_mb": total}
    except Exception:
        return None


class Sampler:
    def __init__(self, interval: float = 0.5):
        self.interval = interval
        self.cpu: list[float] = []
        self.rss_peak = 0.0
        self.avail_min = float("inf")
        self.gpu_util: list[float] = []
        self.gpu_mem_peak = 0.0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        prev = _cpu_times()
        while not self._stop.wait(self.interval):
            cur = _cpu_times()
            dt, di = cur[0] - prev[0], cur[1] - prev[1]
            if dt > 0:
                self.cpu.append(100.0 * (dt - di) / dt)
            prev = cur
            self.rss_peak = max(self.rss_peak, _ollama_rss_mb())
            self.avail_min = min(self.avail_min, _mem_available_mb())
            g = _nvidia()
            if g:
                self.gpu_util.append(g["util"])
                self.gpu_mem_peak = max(self.gpu_mem_peak, g["mem_used_mb"])

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join()

    def summary(self) -> dict:
        cpu = self.cpu or [0.0]
        return {
            "cpu_avg_pct": round(sum(cpu) / len(cpu), 1),
            "cpu_peak_pct": round(max(cpu), 1),
            "ollama_rss_peak_mb": round(self.rss_peak),
            "mem_available_min_mb": round(self.avail_min) if self.avail_min != float("inf") else None,
            "gpu_util_avg_pct": round(sum(self.gpu_util) / len(self.gpu_util), 1) if self.gpu_util else None,
            "gpu_mem_peak_mb": round(self.gpu_mem_peak) if self.gpu_util else None,
        }


# ---- helpers ---------------------------------------------------------------
def _ps(base_url: str) -> list[dict]:
    try:
        with urllib.request.urlopen(base_url + "/api/ps", timeout=5) as r:
            return json.loads(r.read()).get("models", [])
    except Exception:
        return []


def _unload(base_url: str, model: str) -> None:
    req = urllib.request.Request(
        base_url + "/api/generate",
        data=json.dumps({"model": model, "keep_alive": 0}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except Exception:
        pass


def _text_hits(texts: list[str]) -> dict:
    return {
        "placeholders": [t[:80] for t in texts if qa.PLACEHOLDER_RE.search(t)],
        "risky_claims": [t[:80] for t in texts if qa.RISKY_CLAIM_RE.search(t)],
    }


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


def _speed(stats: dict) -> dict:
    def rate(n, d):
        return round(n / (d / 1e9), 2) if n and d else None

    return {
        "prompt_tokens": stats.get("prompt_eval_count"),
        "output_tokens": stats.get("eval_count"),
        "prompt_tok_s": rate(stats.get("prompt_eval_count"), stats.get("prompt_eval_duration")),
        "output_tok_s": rate(stats.get("eval_count"), stats.get("eval_duration")),
        "load_s": round((stats.get("load_duration") or 0) / 1e9, 2),
    }


def real_signals(conn, limit: int = 10) -> list[dict]:
    rows = conn.execute(
        "SELECT id, brief_id, source, detail, observed_at FROM signals ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


# ---- the suite ---------------------------------------------------------------
def run_model(cfg, conn, model: str, timeout: int = 900) -> dict:
    llm = OllamaClient(cfg.llm_base_url, model, timeout, auto_pull=False, retries=1)
    llm.ensure_model()
    _unload(cfg.llm_base_url, model)  # measure a cold start once
    t0 = time.monotonic()
    llm.generate_json('Return {"ok": true}', "Reply with JSON only.", task="structured")
    cold_load = {"load_s": round((llm.last_stats.get("load_duration") or 0) / 1e9, 2),
                 "first_answer_s": round(time.monotonic() - t0, 1)}
    signals = real_signals(conn)
    tasks = []

    def run(name, fn):
        t0 = time.monotonic()
        rec = {"task": name}
        with Sampler() as s:
            try:
                out, quality = fn()
                rec.update(ok=True, output=out, quality=quality)
            except (LLMError, generator.ContentError, ValueError) as exc:
                rec.update(ok=False, error=str(exc)[:300])
        rec["wall_s"] = round(time.monotonic() - t0, 1)
        rec["speed"] = _speed(llm.last_stats)
        rec["resources"] = s.summary()
        ps = [m for m in _ps(cfg.llm_base_url) if m.get("name") == model]
        if ps:
            rec["resources"]["ollama_model_size_mb"] = round(ps[0].get("size", 0) / 1e6)
            rec["resources"]["ollama_vram_mb"] = round(ps[0].get("size_vram", 0) / 1e6)
        tasks.append(rec)
        return rec.get("output")

    # 1. product generation (also covers product description + listing copy)
    topic = "Road trip checklist"
    brief = Brief(id="bench-road-trip", product_type="printable_checklist", topic=topic,
                  audience="People planning a long car journey")
    attempts = {"n": 0}

    class Counting:
        def generate_json(self, *a, **k):
            attempts["n"] += 1
            return llm.generate_json(*a, **k)

    def product():
        content = generator.generate(brief, Counting())
        hits = _text_hits(_strings(content))
        return content, {"schema_valid": True, "attempts": attempts["n"],
                         "items": sum(len(s["items"]) for s in content["sections"]), **hits}

    content = run("product_generation", product)

    # 2. market research analysis on real measured signals
    if signals:
        def demand():
            out = ai_tasks.analyse_demand(llm, signals)
            ids = {s["id"] for s in signals}
            cited = [i for r in out.get("ranking", []) for i in r.get("signal_ids", [])]
            return out, {"ungrounded_numbers": ai_tasks.check_grounded(out, signals),
                         "invalid_signal_ids": sorted(set(cited) - ids),
                         **_text_hits(_strings(out))}
        run("market_research_analysis", demand)

        # 3. opportunity evaluation (no real competitor prices exist yet -> empty list)
        sig = [s for s in signals if s["brief_id"] == "road-trip-checklist"] or signals[:1]

        def opportunity():
            out = ai_tasks.evaluate_opportunity(llm, topic, sig, [])
            return out, {"ungrounded_numbers": ai_tasks.check_grounded(out, sig),
                         **_text_hits(_strings(out))}
        run("opportunity_evaluation", opportunity)
    else:
        tasks.append({"task": "market_research_analysis", "ok": None, "error": "no data: no measured signals yet"})

    # 4. pricing analysis of the price YieldFlow's rules actually choose today
    d = pricing.decide(None, "", [], cfg.default_price, cfg.fallback_price, cfg.min_price, cfg.max_price)
    decision = {"price_usd": d.price, "case": d.case, "detail": d.detail, "competitor_prices_usd": [],
                "allowed_range_usd": [cfg.min_price, cfg.max_price],
                "estimated_payout_usd": pricing.net_after_fees(d.price, cfg.payhip_fee_percent,
                                                                cfg.paypal_fee_percent, cfg.paypal_fixed_fee)}

    def price():
        out = ai_tasks.explain_price(llm, decision)
        return out, {"ungrounded_numbers": ai_tasks.check_grounded(out, decision), **_text_hits(_strings(out))}
    run("pricing_analysis", price)

    # 5. advertising copy from the generated product
    if content:
        src = {"title": content["title"], "subtitle": content["subtitle"],
               "sections": [s["heading"] for s in content["sections"]],
               "bullet_points": content["listing"]["bullet_points"]}

        def ads():
            out = ai_tasks.ad_copy(llm, src)
            return out, {"ungrounded_numbers": ai_tasks.check_grounded(out, src), **_text_hits(_strings(out))}
        run("advertising_copy", ads)

    _unload(cfg.llm_base_url, model)
    done = [t for t in tasks if t.get("speed", {}).get("output_tok_s")]
    gates = []
    for t in tasks:
        q = t.get("quality") or {}
        gates.append(bool(t.get("ok")) and not q.get("placeholders") and not q.get("risky_claims")
                     and not q.get("ungrounded_numbers") and not q.get("invalid_signal_ids"))
    return {
        "model": model,
        "tasks": tasks,
        "summary": {
            "tasks_passed": sum(gates),
            "tasks_total": len(tasks),
            "output_tok_s_avg": round(sum(t["speed"]["output_tok_s"] for t in done) / len(done), 2) if done else None,
            "prompt_tok_s_avg": round(sum(t["speed"]["prompt_tok_s"] or 0 for t in done) / len(done), 2) if done else None,
            "cold_load_s": cold_load["load_s"],
            "cold_first_answer_s": cold_load["first_answer_s"],
            "total_wall_s": round(sum(t.get("wall_s", 0) for t in tasks), 1),
            "cpu_avg_pct": round(sum(t["resources"]["cpu_avg_pct"] for t in tasks if "resources" in t) / max(1, len(tasks)), 1),
            "ollama_rss_peak_mb": max((t.get("resources", {}).get("ollama_rss_peak_mb", 0) for t in tasks), default=0),
            "mem_available_min_mb": min((t["resources"]["mem_available_min_mb"] for t in tasks
                                         if t.get("resources", {}).get("mem_available_min_mb") is not None), default=None),
            "vram_mb": max((t.get("resources", {}).get("ollama_vram_mb", 0) for t in tasks), default=0),
        },
    }


def machine_info(base_url: str) -> dict:
    info = {"cpu": "", "threads": os.cpu_count(), "ram_total_mb": None, "nvidia": _nvidia()}
    try:
        with open("/proc/cpuinfo") as f:
            info["cpu"] = next(l.split(":", 1)[1].strip() for l in f if l.startswith("model name"))
        with open("/proc/meminfo") as f:
            info["ram_total_mb"] = int(f.readline().split()[1]) // 1024
    except Exception:
        pass
    try:
        with urllib.request.urlopen(base_url + "/api/version", timeout=5) as r:
            info["ollama_version"] = json.loads(r.read()).get("version")
    except Exception:
        info["ollama_version"] = None
    return info


def to_markdown(report: dict) -> str:
    m = report["machine"]
    lines = [
        f"# Local AI benchmark, {report['started_at']}",
        "",
        f"Machine: {m['cpu']}, {m['threads']} threads, {m['ram_total_mb']} MB RAM, "
        f"Ollama {m.get('ollama_version')}, NVIDIA: {'yes' if m['nvidia'] else 'no driver / not used'}.",
        "All numbers below were measured on this run. Nothing is estimated.",
        "",
        "| Model | Tasks passed | Writing speed (tok/s) | Reading speed (tok/s) | Cold load (s) | Total time (s) | CPU avg % | Ollama RAM peak (MB) | Lowest free RAM (MB) | GPU memory (MB) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report["results"]:
        s = r.get("summary") or {}
        if "error" in r:
            lines.append(f"| {r['model']} | error: {r['error'][:60]} |||||||||")
            continue
        lines.append(
            f"| {r['model']} | {s['tasks_passed']}/{s['tasks_total']} | {s['output_tok_s_avg']} | "
            f"{s['prompt_tok_s_avg']} | {s['cold_load_s']} | {s['total_wall_s']} | {s['cpu_avg_pct']} | "
            f"{s['ollama_rss_peak_mb']} | {s['mem_available_min_mb']} | {s['vram_mb']} |"
        )
    lines += ["", "## Per task", ""]
    for r in report["results"]:
        lines.append(f"### {r['model']}")
        for t in r.get("tasks", []):
            q = {k: v for k, v in (t.get("quality") or {}).items() if v not in ([], None)}
            sp = t.get("speed", {})
            lines.append(
                f"- **{t['task']}**: {'ok' if t.get('ok') else 'FAILED ' + t.get('error', '')} · "
                f"{t.get('wall_s')} s · {sp.get('output_tokens')} tokens at {sp.get('output_tok_s')} tok/s · "
                f"checks: {json.dumps(q)}"
            )
        lines.append("")
    return "\n".join(lines)


def run_bench(cfg, conn, models: list[str], timeout: int = 900) -> tuple[dict, Path]:
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "machine": machine_info(cfg.llm_base_url),
        "results": [],
    }
    for model in models:
        try:
            report["results"].append(run_model(cfg, conn, model, timeout))
        except LLMError as exc:
            report["results"].append({"model": model, "error": str(exc)})
    out_dir = cfg.home / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = report["started_at"].replace(":", "").replace("+0000", "Z")
    path = out_dir / f"llm-bench-{stamp}.json"
    path.write_text(json.dumps(report, indent=2))
    path.with_suffix(".md").write_text(to_markdown(report))
    return report, path
