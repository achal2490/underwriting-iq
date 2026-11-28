"""Browse a fictional database and trace an application from the command line."""
import argparse
import json
from pathlib import Path

from .tools import Tools

BROWSE = {
    "customers": "customer_id", "applications": "application_id", "products": "product_id",
    "rule_sets": "rule_set_id", "rules": "rule_id", "questions": "question_id",
}
TABLES = {"products": "insurance_products"}
COUNTS = ("customers", "applications", "agencies", "distribution_agents", "distribution_channels",
          "insurance_products", "rule_sets", "rules", "questions", "underwriting_runs",
          "application_responses", "rule_execution_events")


def inspect_summary(tools):
    counts = {table: tools.rows(f"SELECT count(*) AS n FROM {table}")[0]["n"] for table in COUNTS}
    counts["logical_rules"] = tools.rows("SELECT count(DISTINCT logical_rule_id) AS n FROM rules")[0]["n"]
    counts["repeat_applications"] = tools.rows(
        "SELECT count(*) AS n FROM applications WHERE previous_application_id IS NOT NULL")[0]["n"]
    counts["rerun_applications"] = tools.rows(
        "SELECT count(*) AS n FROM latest_runs WHERE run_number>1")[0]["n"]
    counts["overlapping_referrals"] = tools.rows("""
        SELECT count(*) AS n FROM (
            SELECT run_id FROM referral_cohort JOIN rule_execution_events USING(run_id)
            WHERE referral_reason_code IS NOT NULL GROUP BY run_id
            HAVING count(DISTINCT referral_reason_code)>1
        )
    """)[0]["n"]
    counts["unanswered_responses"] = tools.rows("""
        SELECT count(*) AS n FROM application_responses WHERE answered_at IS NULL
    """)[0]["n"]
    return {
        "counts": counts,
        "months": tools.rows("SELECT min(submission_date) AS first, max(submission_date) AS last FROM applications")[0],
        "performance": {g: tools.call("performance", {"grouping": g})["data"]["rows"]
                        for g in ("overall", "month", "product", "channel")},
        "automated_decisions": tools.rows("""
            SELECT coalesce(d.decision, 'no automated decision') AS decision, count(*) AS n
            FROM latest_runs r LEFT JOIN automated_decisions d USING(run_id) GROUP BY 1 ORDER BY 1
        """),
        "final_decisions": tools.rows("""
            SELECT coalesce(f.decision_source,'unresolved') AS source,
                   coalesce(f.decision,'missing') AS decision, count(*) AS n
            FROM latest_runs r LEFT JOIN final_underwriting_decisions f USING(run_id) GROUP BY 1,2 ORDER BY 1,2
        """),
        "referrals": tools.call("referral_distribution", {})["data"]["rows"],
        "representative_journeys": {
            "automated_rated": tools.rows("""
                SELECT min(d.application_id) AS application_id FROM automated_decisions d
                JOIN latest_runs r USING(run_id) WHERE d.decision='rated'
            """)[0]["application_id"],
            "manual_multiple_triggers": tools.rows("""
                SELECT min(application_id) AS application_id FROM (
                    SELECT c.application_id FROM referral_cohort c JOIN rule_execution_events e USING(run_id)
                    WHERE c.final_decision IS NOT NULL AND e.referral_reason_code IS NOT NULL
                    GROUP BY 1 HAVING count(DISTINCT e.referral_reason_code)>1
                )
            """)[0]["application_id"],
            "incomplete_then_rerun": tools.rows("""
                SELECT min(application_id) AS application_id FROM latest_runs WHERE run_number>1
            """)[0]["application_id"],
            "referred_without_final": tools.rows("""
                SELECT min(application_id) AS application_id FROM referral_cohort WHERE final_decision IS NULL
            """)[0]["application_id"],
        },
    }


def journey(tools, application_id):
    application = tools.rows("SELECT * FROM applications WHERE application_id=?", [application_id])
    if not application:
        raise ValueError("Application does not exist")
    runs = tools.rows("SELECT * FROM underwriting_runs WHERE application_id=? ORDER BY run_number", [application_id])
    for run in runs:
        key = [run["run_id"]]
        run["responses"] = tools.rows("""
            SELECT a.*, q.question_text FROM application_responses a JOIN questions q USING(question_id)
            WHERE a.run_id=? ORDER BY response_sequence
        """, key)
        run["events"] = tools.rows("""
            SELECT e.*, r.logical_rule_id, n.node_type, d.target_node_id FROM rule_execution_events e
            JOIN rules r USING(rule_id) JOIN decision_tree_nodes n USING(node_id)
            LEFT JOIN decision_tree_edges d ON d.edge_id=e.selected_edge_id
            WHERE e.run_id=? ORDER BY execution_sequence
        """, key)
        for label, table in (("automated", "automated_decisions"), ("final", "final_underwriting_decisions")):
            run[label] = next(iter(tools.rows(f"SELECT * FROM {table} WHERE run_id=?", key)), None)
    return {"application": application[0], "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("summary")
    browse = sub.add_parser("browse")
    browse.add_argument("table", choices=BROWSE)
    browse.add_argument("--limit", type=int, choices=range(1, 101), default=15, metavar="1–100")
    browse.add_argument("--offset", type=int, default=0)
    viewer = sub.add_parser("journey")
    viewer.add_argument("application_id", type=int)
    rule = sub.add_parser("tree")
    rule.add_argument("rule")
    question = sub.add_parser("question")
    question.add_argument("question")
    args = parser.parse_args()
    with Tools(args.database) as tools:
        if args.command == "summary":
            result = inspect_summary(tools)
        elif args.command == "journey":
            result = journey(tools, args.application_id)
        elif args.command == "tree":
            result = tools.call("rule_definition", {"rule": args.rule})
        elif args.command == "question":
            result = tools.call("questionnaire", {"question": args.question})
        else:
            table = TABLES.get(args.table, args.table)
            result = tools.rows(f"SELECT * FROM {table} ORDER BY {BROWSE[args.table]} LIMIT ? OFFSET ?",
                                [args.limit, args.offset])
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
