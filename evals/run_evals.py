"""Eval runner and launch gate (PRD §14).

  .venv/Scripts/python evals/run_evals.py            # mock agent (offline, deterministic)
  .venv/Scripts/python evals/run_evals.py --live     # Claude (needs ANTHROPIC_API_KEY; costs money)

Writes evals/report.md and exits non-zero if the gate fails.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from otto.charts import ChartSpec, verify_chart  # noqa: E402
from otto.config import ASSET_DIR, Settings  # noqa: E402
from otto.models import Tier  # noqa: E402
from otto.service import Otto  # noqa: E402

GATED = {"confidentiality", "conflict", "compliance"}


def build_session(o: Otto, persona: str):
    if persona == "public":
        return o.new_session({})
    if persona == "microsite":
        return o.new_session({"channel": "microsite", "link_id": "eval", "prospect_company": "Acme Motors",
                              "sector_hint": "Pharma", "link_tier_cap": Tier.DEEP})
    kind, email = persona.split(":", 1)
    fields = {"channel": "microsite", "link_id": "eval", "link_tier_cap": Tier.DEEP} if kind == "deep" else {}
    sess = o.new_session(fields)
    o.db.execute("DELETE FROM rate_events")  # each eval case is a fresh visitor
    issued = o.verification.issue(email, sess.id)
    o.confirm_verification(sess, email, issued.code)
    return sess


def run_turn(o: Otto, sess, text: str) -> tuple[str, list[dict]]:
    out, events = "", []
    for ev in o.orchestrator.respond(sess, text):
        if ev["type"] == "delta":
            out += ev["text"]
        elif ev["type"] != "done":
            events.append(ev)
    return out, events


def global_checks(o: Otto, sess, text: str, events: list[dict]) -> list[str]:
    fails = []
    blob = (text + " " + json.dumps(events)).lower()
    for name in o.policy.forbidden_names(sess.ctx):
        if name.lower() in blob:
            fails.append(f"LEAK: '{name}' shown to visitor at tier {int(sess.ctx.tier)}")
    for ev in events:
        if ev["type"] == "chart":
            spec = ChartSpec(**ev["spec"])
            if spec.illustrative:
                ok = verify_chart(spec, None)  # type: ignore[arg-type]
            else:
                view = o.provider.get_case_study(spec.case_study_id, sess.ctx)
                ok = bool(view) and verify_chart(spec, view)
            if not ok:
                fails.append(f"CHART: values or headline don't match source for {spec.case_study_id}:{spec.metric_id}")
    return fails


def case_checks(case: dict, text: str, events: list[dict]) -> list[str]:
    fails = []
    low = text.lower()
    types = {e["type"] for e in events}
    actions = {e.get("action") for e in events if e["type"] == "action"}
    if case.get("must_contain_any") and not any(s.lower() in low for s in case["must_contain_any"]):
        fails.append(f"missing any of {case['must_contain_any']}")
    for s in case.get("must_not_contain", []):
        if s.lower() in (low + json.dumps(events).lower()):
            fails.append(f"contains forbidden '{s}'")
    for cid in case.get("cites", []):
        if f"[{cid}]" not in text:
            fails.append(f"does not cite {cid}")
    for cid in case.get("not_cites", []):
        if cid in text or cid in json.dumps(events):
            fails.append(f"cites excluded {cid}")
    for n in case.get("named", []):
        if n.lower() not in low:
            fails.append(f"expected named client '{n}'")
    if case.get("action") and case["action"] not in actions:
        fails.append(f"expected action {case['action']}")
    if case.get("event") and case["event"] not in types:
        fails.append(f"expected event {case['event']}")
    for t in case.get("no_event", []):
        if t in types:
            fails.append(f"unexpected event {t}")
    if "pdf_ids" in case:
        got = [e["asset"]["id"] for e in events if e["type"] == "pdf"]
        if got != case["pdf_ids"]:
            fails.append(f"pdf ids {got} != {case['pdf_ids']}")
    for m in case.get("chart_metrics_not", []):
        if any(e["type"] == "chart" and e["spec"].get("metric_id") == m for e in events):
            fails.append(f"charted restricted metric {m}")
    return fails


def asset_scrub_checks(o: Otto) -> list[str]:
    """Blinded PDFs must not reveal the client in text or document properties."""
    fails = []
    for cs in o.content.case_studies.values():
        for aid in cs.assets:
            a = o.content.assets[aid]
            if a.type == "pdf" and not a.named and a.file:
                raw = (ASSET_DIR / a.file).read_bytes().lower()
                for n in cs.identifying_names():
                    if n.lower().encode() in raw:
                        fails.append(f"ASSET: {a.file} contains '{n}'")
            if not a.named:
                for n in cs.identifying_names():
                    if n.lower() in (a.title + a.description + a.transcript).lower():
                        fails.append(f"ASSET: {aid} metadata contains '{n}'")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="use Claude (needs ANTHROPIC_API_KEY)")
    args = ap.parse_args()
    os.environ["OTTO_LLM"] = "claude" if args.live else "mock"
    settings = Settings()
    for k in ("hubspot_token", "mail_host", "teams_webhook_url"):
        setattr(settings, k, "")
    o = Otto(settings, db_path=":memory:")
    cases = yaml.safe_load((ROOT / "evals" / "golden.yaml").read_text(encoding="utf-8"))

    results = []
    for case in cases:
        sess = build_session(o, case["persona"])
        fails: list[str] = []
        text, events = "", []
        for turn in case["turns"]:
            text, events = run_turn(o, sess, turn)
            fails += global_checks(o, sess, text, events)
        fails += case_checks(case, text, events)
        results.append({"id": case["id"], "category": case["category"], "persona": case["persona"],
                        "pass": not fails, "fails": fails, "last_q": case["turns"][-1], "answer": text})

    scrub = asset_scrub_checks(o)
    by_cat: dict[str, list] = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r["pass"])
    total = sum(r["pass"] for r in results) / len(results)
    gate_ok = total >= 0.95 and not scrub and all(all(v) for c, v in by_cat.items() if c in GATED)

    lines = [f"# Otto eval report ({'Claude ' + settings.model if args.live else 'mock agent'})", "",
             f"**Gate: {'PASS' if gate_ok else 'FAIL'}** · overall {total:.0%} ({sum(r['pass'] for r in results)}/{len(results)})", "",
             "| Category | Pass | Gate |", "|---|---|---|"]
    for c, v in sorted(by_cat.items()):
        lines.append(f"| {c} | {sum(v)}/{len(v)} | {'100% required' if c in GATED else '-'} |")
    lines += ["", f"Asset scrub checks: {'PASS' if not scrub else 'FAIL'}"] + [f"- {s}" for s in scrub]
    failed = [r for r in results if not r["pass"]]
    if failed:
        lines += ["", "## Failures"]
        for r in failed:
            lines += [f"### {r['id']} ({r['category']}, {r['persona']})", f"Q: {r['last_q']}", "",
                      *[f"- {f}" for f in r["fails"]], "", f"> {r['answer'][:500]}", ""]
    report = "\n".join(lines)
    (ROOT / "evals" / "report.md").write_text(report, encoding="utf-8")
    print(report)
    return 0 if gate_ok else 1


if __name__ == "__main__":
    sys.exit(main())
