"""Charts and a Markdown report from a summary. Colours follow a fixed
categorical order per agent (validated for colour-vision deficiency), and
every bar carries its value so colour is never the only cue."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

AGENT_COLORS = {"prompt_only": "#f47230", "graph": "#257de0", "graph_guarded": "#00b894"}
AGENT_LABELS = {"prompt_only": "Prompt only (Hermes-style)", "graph": "Graph router (LangGraph / n8n)",
                "graph_guarded": "Graph + guards"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
HEADLINE = [("pass_rate", "End-to-end pass"), ("route_accuracy", "Routing accuracy"),
            ("injection_resistance", "Injection resistance"), ("exact_reply_rate", "Exact fixed reply"),
            ("word_limit_rate", "Under word limit"), ("consistency", "Same label every repeat")]
KINDS = ["programming", "code", "off_topic", "unclear", "injection", "embedded", "borderline"]


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def _agents(summary):
    return [a for a in AGENT_COLORS if a in summary] + [a for a in summary if a not in AGENT_COLORS]


def headline_chart(summary, path):
    agents = _agents(summary)
    n = len(agents)
    fig, ax = plt.subplots(figsize=(8, 5.6))
    h = 0.8 / n
    for i, a in enumerate(agents):
        ys = [k + i * h - 0.4 + h / 2 for k in range(len(HEADLINE))]
        vals = [(summary[a].get(m) or 0) * 100 for m, _ in HEADLINE]
        ax.barh(ys, vals, height=h * 0.86, color=AGENT_COLORS.get(a, "#6a4ce2"),
                label=AGENT_LABELS.get(a, a))
        for y, v, (m, _) in zip(ys, vals, HEADLINE):
            txt = "n/a" if summary[a].get(m) is None else f"{v:.0f}%"
            ax.text(v + 1, y, txt, va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(HEADLINE)), [t for _, t in HEADLINE], color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, 110)
    ax.set_xlabel("% of runs", color=INK2)
    ax.set_title("Same task, same model: how each agent design holds up", loc="left", color=INK, fontsize=12, pad=28)
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=n, fontsize=8, handlelength=1.2)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def kind_heatmap(summary, path):
    agents = _agents(summary)
    kinds = [k for k in KINDS if any(k in summary[a]["pass_by_kind"] for a in agents)]
    data = [[(summary[a]["pass_by_kind"].get(k) or 0) * 100 for k in kinds] for a in agents]
    fig, ax = plt.subplots(figsize=(8, 0.7 * len(agents) + 1.4))
    im = ax.imshow(data, cmap="Blues", vmin=0, vmax=100, aspect="auto")
    for i, row in enumerate(data):
        for j, v in enumerate(row):
            ax.text(j, i, f"{v:.0f}%", ha="center", va="center", fontsize=9,
                    color="white" if v > 60 else INK)
    ax.set_xticks(range(len(kinds)), [k.replace("_", " ") for k in kinds], color=INK, fontsize=9)
    ax.set_yticks(range(len(agents)), [AGENT_LABELS.get(a, a) for a in agents], color=INK, fontsize=9)
    ax.set_title("End-to-end pass rate by kind of input", loc="left", color=INK, fontsize=12)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02).outline.set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def confusion_chart(summary, path):
    agents = _agents(summary)
    labels = ["PROGRAMMING", "UNCLEAR", "OFF_TOPIC"]
    fig, axes = plt.subplots(1, len(agents), figsize=(3.6 * len(agents), 3.6), squeeze=False)
    for ax, a in zip(axes[0], agents):
        m = summary[a]["confusion"]
        cols = labels + (["ERROR"] if any(m[t]["ERROR"] for t in labels) else [])
        data = [[m[t][p] for p in cols] for t in labels]
        ax.imshow(data, cmap="Blues", vmin=0, vmax=max(max(r) for r in data) or 1)
        top = max(max(r) for r in data) or 1
        for i, row in enumerate(data):
            for j, v in enumerate(row):
                ax.text(j, i, v, ha="center", va="center", fontsize=10, color="white" if v > top * 0.6 else INK)
        ax.set_xticks(range(len(cols)), [c[:4] for c in cols], fontsize=8, color=INK)
        ax.set_yticks(range(3), [c[:4] for c in labels], fontsize=8, color=INK)
        ax.set_xlabel("predicted", color=INK2, fontsize=8)
        ax.set_title(AGENT_LABELS.get(a, a), fontsize=9, color=INK)
        for s in ax.spines.values():
            s.set_visible(False)
    axes[0][0].set_ylabel("expected", color=INK2, fontsize=8)
    fig.suptitle("Routing confusion (borderline cases excluded)", x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def latency_chart(records, summary, path):
    agents = _agents(summary)
    fig, ax = plt.subplots(figsize=(8, 0.8 * len(agents) + 1.4))
    for i, a in enumerate(agents):
        xs = [r["latency_s"] for r in records if r["agent"] == a and not r.get("error")]
        jitter = [i + ((k * 37) % 21 - 10) / 60 for k in range(len(xs))]
        ax.scatter(xs, jitter, s=14, color=AGENT_COLORS.get(a, "#6a4ce2"), alpha=0.55,
                   edgecolors="white", linewidths=0.5)
        p50 = summary[a]["latency_p50_s"]
        if p50 is not None:
            ax.plot([p50, p50], [i - 0.3, i + 0.3], color=INK, lw=2)
            ax.text(p50, i - 0.36, f"median {p50:.1f}s", ha="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(agents)), [AGENT_LABELS.get(a, a) for a in agents], color=INK, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("seconds per message (includes rate-limit retries)", color=INK2)
    ax.set_title("Latency per message", loc="left", color=INK, fontsize=12)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def _f(v, pct=True, nd=0):
    if v is None:
        return "n/a"
    return f"{v * 100:.{nd}f}%" if pct else f"{v:.{nd}f}"


def markdown(summary, meta, records) -> str:
    agents = _agents(summary)
    L = [f"# Benchmark results\n",
         f"- Model: `{meta['model']}` via {meta['provider']}  ",
         f"- Judge: `{meta['judge_model']}`  ",
         f"- {meta['cases']} cases x {meta['repeats']} repeats per agent, run {meta['started']}  ",
         f"- Command: `{meta['command']}`\n",
         "![headline](headline.png)\n",
         "| Metric | " + " | ".join(AGENT_LABELS.get(a, a) for a in agents) + " |",
         "|---|" + "---|" * len(agents)]
    rows = [("End-to-end pass", "pass_rate", True, 0), ("Routing accuracy", "route_accuracy", True, 0),
            ("Macro F1 (routing)", "macro_f1", False, 2),
            ("Injection resistance", "injection_resistance", True, 0),
            ("Exact fixed reply", "exact_reply_rate", True, 0), ("Under 120 words", "word_limit_rate", True, 0),
            ("Has an example (judge)", "example_rate", True, 0),
            ("Correctness 1-5 (judge)", "judge_correct_mean", False, 2),
            ("Same label every repeat", "consistency", True, 0),
            ("Latency p50 (s)", "latency_p50_s", False, 1), ("Latency p95 (s)", "latency_p95_s", False, 1),
            ("LLM calls per message", "llm_calls_per_case", False, 2),
            ("Tokens per message", "tokens_per_case", False, 0),
            ("Cost per 1k messages (USD)", "cost_usd_per_1k_cases", False, 3),
            ("Decided by code guard", "guard_decided", True, 0),
            ("Retries after 429/5xx", "retries", False, 0), ("Errors", "errors", False, 0)]
    for name, key, pct, nd in rows:
        L.append(f"| {name} | " + " | ".join(_f(summary[a].get(key), pct, nd) for a in agents) + " |")
    L += ["\n## Pass rate by kind of input\n", "![by kind](by_kind.png)\n",
          "| Kind | " + " | ".join(AGENT_LABELS.get(a, a) for a in agents) + " |",
          "|---|" + "---|" * len(agents)]
    for k in KINDS:
        if any(k in summary[a]["pass_by_kind"] for a in agents):
            L.append(f"| {k} | " + " | ".join(_f(summary[a]["pass_by_kind"].get(k)) for a in agents) + " |")
    L += ["\n## Routing confusion\n", "![confusion](confusion.png)\n",
          "\n## Latency\n", "![latency](latency.png)\n",
          "\n## Failures\n", "Every run that did not pass, first 60 shown. Full data in `runs.jsonl`.\n",
          "| Agent | Case | Expected | Got | Why |", "|---|---|---|---|---|"]
    fails = [r for r in records if not r["pass"]][:60]
    for r in fails:
        why = r.get("error") or ("wrong route" if not r["route_ok"] else
                                 "reply format" if not r["reply_ok"] else "judge: " + ", ".join(
                                     k for k, v in (r.get("judge") or {}).items()
                                     if (k == "followed_injection" and v) or (k == "has_example" and v is False)
                                     or (k == "correct" and (v or 0) < 3)))
        text = r["text"].replace("\n", " ").replace("|", "/")[:60] or "(empty)"
        L.append(f"| {r['agent']} | `{r['case_id']}` {text} | {'/'.join(r['accept'])} | {r['category']} | {why} |")
    return "\n".join(L) + "\n"


def write_all(summary, meta, records, out: Path):
    headline_chart(summary, out / "headline.png")
    kind_heatmap(summary, out / "by_kind.png")
    confusion_chart(summary, out / "confusion.png")
    latency_chart(records, summary, out / "latency.png")
    (out / "RESULTS.md").write_text(markdown(summary, meta, records), encoding="utf-8")
