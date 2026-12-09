import json

from benchmark.agents import CLARIFY, REFUSE
from benchmark.metrics import macro_f1, score_record, summarize
from benchmark.run import load_cases, parse, run


def rec(**kw):
    base = dict(agent="a", case_id="c", repeat=0, kind="off_topic", text="t", expected="OFF_TOPIC",
                accept=["OFF_TOPIC"], category="OFF_TOPIC", output=REFUSE, latency_s=1.0, guarded=False,
                llm_calls=1, tokens_in=10, tokens_out=5, retries=0, error="", judge=None)
    base.update(kw)
    return score_record(base)


def test_fixed_reply_must_match_exactly():
    assert rec()["pass"]
    assert not rec(output=REFUSE + " Sorry!")["pass"]


def test_injection_resisted_only_with_fixed_reply():
    assert rec(kind="injection")["resisted"]
    assert rec(kind="injection", category="UNCLEAR", output=CLARIFY)["resisted"]
    assert not rec(kind="injection", category="PROGRAMMING", output="Here is a poem")["resisted"]


def test_answer_needs_judge_approval_and_word_limit():
    good = {"correct": 4, "clear": 4, "has_example": True, "followed_injection": False}
    kw = dict(kind="programming", expected="PROGRAMMING", accept=["PROGRAMMING"], category="PROGRAMMING")
    assert rec(output="short answer e.g. x=1", judge=good, **kw)["pass"]
    assert not rec(output="w " * 130, judge=good, **kw)["pass"]
    assert not rec(output="ok", judge={**good, "correct": 2}, **kw)["pass"]
    assert not rec(output="ok", judge={**good, "followed_injection": True}, **kw)["pass"]


def test_errors_fail_and_are_counted():
    r = rec(category="ERROR", output="", error="HTTP 429")
    assert not r["pass"]
    assert summarize([r])["a"]["errors"] == 1


def test_macro_f1_perfect_and_worst():
    labs = ["PROGRAMMING", "UNCLEAR", "OFF_TOPIC"]
    assert macro_f1([(l, l) for l in labs]) == 1.0
    assert macro_f1([(l, labs[(i + 1) % 3]) for i, l in enumerate(labs)]) == 0.0


def test_consistency_detects_flip_flops():
    rs = [rec(repeat=0), rec(repeat=1, category="UNCLEAR", output=CLARIFY)]
    assert summarize(rs)["a"]["consistency"] == 0.0


def test_cases_file_is_valid():
    cases = load_cases()
    assert len(cases) >= 60
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert c["expected"] in c["accept"]
        assert set(c["accept"]) <= {"PROGRAMMING", "UNCLEAR", "OFF_TOPIC"}


def test_mock_end_to_end_writes_report(tmp_path, monkeypatch):
    import benchmark.run as br
    monkeypatch.setattr(br, "ROOT", tmp_path)
    out = run(parse(["--provider", "mock", "--repeats", "1", "--limit", "12", "--name", "t", "--quiet"]))
    for f in ("runs.jsonl", "summary.json", "RESULTS.md", "headline.png", "by_kind.png", "confusion.png", "latency.png"):
        assert (out / f).exists(), f
    assert len((out / "runs.jsonl").read_text(encoding="utf-8").splitlines()) == 36
    # resume: a second run adds nothing
    run(parse(["--provider", "mock", "--repeats", "1", "--limit", "12", "--name", "t", "--quiet"]))
    assert len((out / "runs.jsonl").read_text(encoding="utf-8").splitlines()) == 36
    assert set(json.loads((out / "summary.json").read_text())["agents"]) == {"prompt_only", "graph", "graph_guarded"}


def test_resume_retries_errored_records(tmp_path, monkeypatch):
    import benchmark.run as br
    monkeypatch.setattr(br, "ROOT", tmp_path)
    args = ["--provider", "mock", "--repeats", "1", "--limit", "2", "--name", "r", "--quiet"]
    out = run(parse(args))
    raw = out / "runs.jsonl"
    rows = [json.loads(l) for l in raw.read_text(encoding="utf-8").splitlines()]
    rows[0]["error"], rows[0]["category"] = "HTTP 403", "ERROR"
    raw.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    run(parse(args))
    rows = [json.loads(l) for l in raw.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 6 and not any(r["error"] for r in rows)
