"""Offline comparison. The runtime agent has no tool or import for this evaluator."""
import argparse
import json
from pathlib import Path
from time import perf_counter

from iq.agent import investigate
from iq.inspect import inspect_summary, journey
from underwriting.replay import verify
from iq.investigate import baseline
from iq.tools import Tools

# Designed candidate identity labels, not actuarial safety or guaranteed performance.
# Keep them outside prompts, tools, database files and the runtime import path.
EXPECTED = {
    ("occupation", "occupation_description", "ground-level inventory checks"),
    ("activity", "activity_description", "guided hill walking"),
}
NEGATIVE = {
    ("occupation", "occupation_description", "industrial rope access"),
    ("activity", "activity_description", "wingsuit training"),
    ("occupation", "occupation_description", "varied field duties"),
}


def assess(path, report):
    if report.status in ("unavailable", "failed", "limited"):
        return {"status": report.status, "scored": False, "message": report.message}
    keys, checks = set(), []
    refs = {item["ref"] for item in report.tool_trace if "summary" in item}
    with Tools(path) as reference:
        for item in report.findings:
            key = (item.referral_rules[0], item.response_pattern.question, item.response_pattern.text)
            keys.add(key)
            # Cross-check using application-level join and independent grouped counts.
            rows = reference.rows("""
                SELECT DISTINCT a.application_id, f.decision, f.premium_loading_pct,
                    (SELECT count(DISTINCT reasons.referral_reason_code) FROM rule_execution_events reasons
                     WHERE reasons.run_id=r.run_id AND reasons.referral_reason_code IS NOT NULL) AS triggers
                FROM applications a JOIN latest_runs r USING(application_id)
                JOIN automated_decisions d USING(run_id)
                LEFT JOIN final_underwriting_decisions f ON r.run_id=f.run_id
                JOIN rule_execution_events e ON r.run_id=e.run_id
                JOIN rules k ON k.rule_id=e.rule_id
                JOIN application_responses p ON p.run_id=r.run_id
                JOIN questions q ON q.question_id=p.question_id
                WHERE d.decision='refer' AND e.referral_reason_code IS NOT NULL
                  AND a.application_status<>'withdrawn' AND k.logical_rule_id=?
                  AND q.logical_question_id=? AND q.response_type='text'
                  AND lower(trim(json_extract_string(p.response_value,'$')))=?
            """, list(key))
            decisions, ratings, isolated = {}, {}, {}
            for row in rows:
                decision = row["decision"] or "missing"
                decisions[decision] = decisions.get(decision, 0) + 1
                if row["triggers"] == 1:
                    isolated[decision] = isolated.get(decision, 0) + 1
                if decision == "rated":
                    rating = row["premium_loading_pct"]
                    ratings[rating] = ratings.get(rating, 0) + 1
            checks.append({"candidate": key,
                           "numeric_counts_match": len(rows) == item.historical_cohort_size
                               and decisions == item.final_decision_distribution
                               and ratings == item.premium_rating_distribution
                               and isolated == item.single_trigger_evidence
                               and isolated.get("standard", 0) == item.potential_stp.convertible,
                           "evidence_references_resolve": set(item.evidence_references).issubset(refs)})
    return {
        "status": report.status, "scored": True, "discovered": len(keys),
        "correct": len(keys & EXPECTED), "false_positives": len(keys - EXPECTED),
        "missed": len(EXPECTED - keys), "negative_cases_not_proposed": len(NEGATIVE - keys),
        "negative_cases_total": len(NEGATIVE), "candidate_checks": checks,
        "checks_limit": "Counts and references are mechanically checked. Labels are design expectations, not validated underwriting policy.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs"))
    parser.add_argument("--model", default="gpt-4.1-mini")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--input-usd-per-million", type=float)
    parser.add_argument("--output-usd-per-million", type=float)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    def write(name, value):
        (args.out/f"{name}.json").write_text(json.dumps(value, indent=2, default=str)+"\n", encoding="utf-8")

    with Tools(args.database) as tools:
        summary = inspect_summary(tools)
        examples = {}
        for kind, app_id in summary["representative_journeys"].items():
            if app_id is None:
                continue
            detail = journey(tools, app_id)
            examples[kind] = {"application_id": app_id, "runs": [{
                "run_id": run["run_id"], "rule_set": run["rule_set_id"],
                "status": run["execution_status"],
                "presented": len(run["responses"]),
                "unanswered": sum(response["answered_at"] is None for response in run["responses"]),
                "referral_reasons": sorted({event["referral_reason_code"] for event in run["events"]
                                            if event["referral_reason_code"]}),
                "automated": run["automated"]["decision"] if run["automated"] else None,
                "final": run["final"]["decision"] if run["final"] else None,
                "final_source": run["final"]["decision_source"] if run["final"] else None,
                "historical_replay": verify(tools.db, run["run_id"]),
            } for run in detail["runs"]]}
        summary["journey_evidence"] = examples
    write("dataset", summary)
    with Tools(args.database) as tools:
        probe = [{"rule": rule, "question": question, "text": value, "outcomes": tools.call(
            "cohort_outcomes", {"rule": rule, "pattern": {"question": question, "text": value}}).get("data"),
            "isolated": tools.call("cohort_outcomes", {"rule": rule, "trigger_scope": "single",
                "pattern": {"question": question, "text": value}}).get("data"),
            "overlap": tools.call("overlapping_referrals",
                {"rule": rule, "pattern": {"question": question, "text": value}}).get("data")}
            for rule, question, value in sorted(EXPECTED | NEGATIVE)]
    write("benchmark-cohorts", probe)
    print("Offline benchmark cohort diagnostics", json.dumps(probe))
    summary_results = {}
    for mode in ("baseline", "mock", "openai"):
        started = perf_counter()
        with Tools(args.database) as tools:
            if mode == "baseline":
                report = baseline(tools)
            elif mode == "mock":
                report = investigate(tools, mock=True)
            elif args.live:
                report = investigate(tools, model_name=args.model, input_price=args.input_usd_per_million,
                                     output_price=args.output_usd_per_million)
            else:
                summary_results[mode] = {"status": "not_requested", "scored": False, "model_identifier": args.model}
                continue
        write(mode, report.model_dump(mode="json"))
        summary_results[mode] = {
            **assess(args.database, report), "execution_seconds": report.elapsed_seconds,
            "evaluation_seconds_including_verification": round(perf_counter()-started, 6),
            "input_tokens": report.input_tokens, "output_tokens": report.output_tokens,
            "estimated_cost_usd": report.estimated_cost_usd, "model_identifier": report.model_identifier,
            "tool_calls": len(report.tool_trace),
            "selected_tools": [row["tool"] for row in report.tool_trace],
            "agent_routes": [row["route"] for row in report.agent_trace],
            "total_impact": report.total_impact.model_dump() if report.total_impact else None,
            "findings": [{k: v for k, v in item.model_dump(mode="json").items() if k in (
                "response_pattern","historical_cohort_size","final_decision_distribution",
                "premium_rating_distribution","additional_referral_triggers","potential_stp","single_trigger_evidence")}
                for item in report.findings],
        }
    write("comparison", summary_results)
    print(json.dumps({"dataset": summary, "evaluation": summary_results}, default=str))


if __name__ == "__main__":
    main()
