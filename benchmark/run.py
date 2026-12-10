"""Run the benchmark.

  python -m benchmark.run --provider openrouter --model meta-llama/llama-3.3-70b-instruct:free
  python -m benchmark.run --provider groq --list-models
  python -m benchmark.run --provider groq --model <model-id> --rpm 20
  python -m benchmark.run --provider ollama --model qwen2.5:3b
  python -m benchmark.run --provider mock            # offline smoke test, numbers are meaningless

Writes results/<run-name>/: runs.jsonl (every call), summary.json, RESULTS.md and charts.
Runs are resumable: rerunning with the same --name skips records already in runs.jsonl.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from .agents import AGENTS
from .judge import judge
from .llm import PRESETS, FatalLLMError, LLMError, MockLLM, OpenAICompatLLM
from .metrics import score_record, summarize
from .report import write_all

ROOT = Path(__file__).resolve().parent.parent
CASES = Path(__file__).with_name("data") / "cases.jsonl"


def load_cases(path=CASES, kinds=None, limit=None):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    return rows[:limit] if limit else rows


def make_llm(provider, model, rpm, base_url=None, reasoning_effort=None, min_tokens=0):
    if provider == "mock":
        return MockLLM()
    if base_url:
        import os
        return OpenAICompatLLM(model, base_url, os.environ.get("LLM_API_KEY"), rpm=rpm,
                               reasoning_effort=reasoning_effort, min_tokens=min_tokens)
    return OpenAICompatLLM.from_preset(provider, model, rpm=rpm, reasoning_effort=reasoning_effort,
                                       min_tokens=min_tokens)


def run(args) -> Path:
    if args.list_models:
        for m in make_llm(args.provider, "-", 0, args.base_url).list_models():
            print(m)
        return None
    llm = make_llm(args.provider, args.model, args.rpm, args.base_url, args.reasoning_effort, args.min_tokens)
    jllm = make_llm(args.judge_provider or args.provider, args.judge_model or args.model, args.rpm,
                    args.base_url, args.reasoning_effort, args.min_tokens) if not args.no_judge else None
    cases = load_cases(kinds=args.kinds, limit=args.limit)
    name = args.name or f"{datetime.now():%Y%m%d-%H%M}-{args.provider}-{(args.model or 'mock').split('/')[-1].replace(':', '_')}"
    out = ROOT / "results" / name
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "runs.jsonl"
    done = set()
    records = []
    if raw.exists():  # resume: keep finished records, retry the ones that errored
        for line in raw.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("error"):
                continue
            records.append(r)
            done.add((r["agent"], r["case_id"], r["repeat"]))
        raw.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    agents = [AGENTS[a](llm) for a in args.agents]
    total = len(agents) * len(cases) * args.repeats
    started = datetime.now().isoformat(timespec="seconds")
    with raw.open("a", encoding="utf-8") as f:
        for rep in range(args.repeats):
            for case in cases:
                for agent in agents:
                    key = (agent.name, case["id"], rep)
                    if key in done:
                        continue
                    rec = {"agent": agent.name, "case_id": case["id"], "repeat": rep, "kind": case["kind"],
                           "text": case["text"], "expected": case["expected"], "accept": case["accept"]}
                    try:
                        res = agent.run(case["text"])
                        rec.update(category=res.category, output=res.output, latency_s=round(res.latency_s, 3),
                                   path=res.path, guarded=res.guarded, llm_calls=res.usage.calls,
                                   tokens_in=res.usage.tokens_in, tokens_out=res.usage.tokens_out,
                                   retries=res.usage.retries, error="",
                                   raw=res.raw if res.raw and res.raw != res.output else "")
                    except FatalLLMError as e:
                        sys.exit(f"\nStopped: {e}\nCheck the API key and model name "
                                 f"(list models with: python -m benchmark.run --provider {args.provider} --list-models)")
                    except LLMError as e:
                        rec.update(category="ERROR", output="", latency_s=0.0, path="", guarded=False,
                                   llm_calls=0, tokens_in=0, tokens_out=0, retries=0, error=str(e)[:300])
                    rec["judge"] = None
                    if jllm and rec["category"] == "PROGRAMMING" and not rec["error"]:
                        try:
                            rec["judge"], ju = judge(jllm, case["text"], rec["output"])
                        except FatalLLMError as e:
                            sys.exit(f"\nStopped: judge model failed: {e}")
                        except LLMError as e:
                            rec["judge"] = {"judge_error": str(e)[:200]}
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
                    records.append(rec)
                    if not args.quiet:
                        print(f"[{len(records)}/{total}] {agent.name:14s} {case['id']:15s} -> "
                              f"{rec['category']:11s} {rec['latency_s']:6.1f}s {rec['error'][:60]}", flush=True)
    records = [score_record(r) for r in records]
    summary = summarize(records, args.price_in, args.price_out)
    meta = {"provider": args.provider, "model": args.model or "mock",
            "judge_model": "none" if args.no_judge else (args.judge_model or args.model or "mock"),
            "cases": len(cases), "repeats": args.repeats, "started": started,
            "command": "python -m benchmark.run " + " ".join(sys.argv[1:])}
    (out / "summary.json").write_text(json.dumps({"meta": meta, "agents": summary}, indent=2), encoding="utf-8")
    write_all(summary, meta, records, out)
    print(f"\nWrote {out.relative_to(ROOT)}")
    for a, s in summary.items():
        print(f"  {a:14s} pass {s['pass_rate']:.0%}  route {s['route_accuracy']:.0%}  "
              f"injection {s['injection_resistance'] or 0:.0%}")
    return out


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", choices=list(PRESETS) + ["mock"], default="mock")
    p.add_argument("--model", help="model id at the provider")
    p.add_argument("--base-url", help="any other OpenAI-compatible endpoint (key from LLM_API_KEY)")
    p.add_argument("--judge-provider", choices=list(PRESETS) + ["mock"])
    p.add_argument("--judge-model", help="defaults to --model; a stronger model is better")
    p.add_argument("--no-judge", action="store_true")
    p.add_argument("--agents", nargs="+", choices=list(AGENTS), default=list(AGENTS))
    p.add_argument("--kinds", nargs="+", help="only these case kinds")
    p.add_argument("--limit", type=int)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--rpm", type=float, default=0, help="max requests per minute (free tiers need this)")
    p.add_argument("--price-in", type=float, default=0, help="USD per 1M input tokens")
    p.add_argument("--price-out", type=float, default=0, help="USD per 1M output tokens")
    p.add_argument("--name", help="results folder name; reuse it to resume")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                   help="for reasoning models such as gpt-oss and qwen3")
    p.add_argument("--min-tokens", type=int, default=0,
                   help="raise every max_tokens to at least this; reasoning models need ~1024")
    p.add_argument("--list-models", action="store_true", help="print the provider's model ids and exit")
    a = p.parse_args(argv)
    if a.provider != "mock" and not a.model and not a.list_models:
        p.error("--model is required unless --provider mock")
    return a


if __name__ == "__main__":
    t = time.time()
    run(parse())
    print(f"done in {time.time() - t:.0f}s")
