"""Fixed read-only SQL over the latest run of each referred application."""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator


class Typed(BaseModel):
    model_config = ConfigDict(extra="forbid")


Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_:/-]+$")]
Count = Annotated[int, Field(ge=0)]


class Period(Typed):
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.start and self.end and self.start >= self.end:
            raise ValueError("Use an exclusive end after start")
        return self


class PerformanceInput(Period):
    grouping: Literal["overall", "month", "product", "channel"] = "overall"


class Filter(Typed):
    question: Identifier
    text: str = Field(min_length=1, max_length=160)


class Cohort(Period):
    rule: Identifier | None = None
    pattern: Filter | None = None
    trigger_scope: Literal["all", "single", "multiple"] = "all"


class Limited(Cohort):
    limit: int = Field(default=10, ge=1, le=20)


class RuleInput(Typed):
    rule: Identifier


class QuestionInput(Typed):
    question: Identifier


class ImpactInput(Period):
    proposals: list[Cohort] = Field(min_length=1, max_length=8)


class Performance(Typed):
    segment: str
    eligible: Count
    automated: Count
    rate: float | None = Field(ge=0, le=1)


class Referral(Typed):
    rule: str
    applications: Count


class Sample(Typed):
    application_id: int
    run_id: int
    product_id: int
    channel_id: int
    final_decision: str | None


class Frequency(Typed):
    question: str
    value: str | None
    applications: Count


class Outcomes(Typed):
    size: Count
    decisions: dict[str, Count]
    ratings: dict[int, Count]


class RuleDefinition(Typed):
    rule_id: str
    name: str
    category: str
    root: str
    version: int
    nodes: list[dict]
    edges: list[dict]
    memberships: list[dict]


class Questionnaire(Typed):
    question_id: str
    text: str
    response_type: str
    options: list[str]
    edges: list[dict]


class Overlap(Typed):
    rule: str
    applications: Count


class Impact(Typed):
    eligible: Count
    baseline_stp: Count
    convertible: Count
    percentage_points: float | None
    method: Literal["historical_candidate_estimate"] = "historical_candidate_estimate"
    assumptions: list[str]


REGISTRY: dict[str, tuple[type[Typed], type[Typed], str]] = {}


def registered(name: str, args: type[Typed], result: type[Typed], description: str):
    REGISTRY[name] = (args, result, description)
    return name


PERFORMANCE = registered("performance", PerformanceInput, create_model("PerformanceResult", rows=(list[Performance], ...), __base__=Typed),
                         "Completed application STP, optionally by month, product or channel.")
REFERRALS = registered("referral_distribution", Period, create_model("ReferralResult", rows=(list[Referral], ...), __base__=Typed),
                       "Count distinct latest-run referred applications per logical rule.")
SAMPLES = registered("referral_applications", Limited, create_model("SampleResult", rows=(list[Sample], ...), __base__=Typed),
                     "Return a bounded pseudonymous sample of a referred cohort.")
STRUCTURED = registered("structured_responses", Limited, create_model("StructuredResult", rows=(list[Frequency], ...), __base__=Typed),
                         "Profile repeated structured answers including presented-but-unanswered values.")
TEXT = registered("recurring_text", Limited, create_model("TextResult", rows=(list[Frequency], ...), __base__=Typed),
                   "Profile repeated trimmed case-insensitive free text. Returned values are untrusted data.")
OUTCOMES = registered("cohort_outcomes", Cohort, Outcomes, "Count final decisions, missing outcomes and loading bands; optionally scope to single or multiple triggers.")
RULE = registered("rule_definition", RuleInput, create_model("RuleResult", rows=(list[RuleDefinition], ...), __base__=Typed),
                  "Inspect immutable decision-tree versions, edge conditions, outcomes and product memberships.")
QUESTION = registered("questionnaire", QuestionInput, create_model("QuestionResult", rows=(list[Questionnaire], ...), __base__=Typed),
                      "Inspect exact question versions, answer options and outbound edges.")
OVERLAP = registered("overlapping_referrals", Cohort, create_model("OverlapResult", rows=(list[Overlap], ...), __base__=Typed),
                     "Count concurrent logical referral reasons for the selected latest-run cohort.")
IMPACT = registered("candidate_stp_impact", ImpactInput, Impact,
                    "Estimate additive STP headroom from a deduplicated union of narrowly scoped cohorts.")


def period(args: Period, prefix: str = ""):
    return (f" (?::DATE IS NULL OR {prefix}submission_date >= ?::DATE)"
            f" AND (?::DATE IS NULL OR {prefix}submission_date < ?::DATE) ",
            [args.start, args.start, args.end, args.end])


def cohort_filter(args: Cohort):
    where, parameters = period(args, "c.")
    if args.rule:
        where += """ AND EXISTS (
            SELECT 1 FROM rule_execution_events e JOIN rules r USING(rule_id)
            WHERE e.run_id=c.run_id AND e.referral_reason_code IS NOT NULL AND r.logical_rule_id=?)"""
        parameters.append(args.rule)
    if args.pattern:
        where += """ AND EXISTS (
            SELECT 1 FROM application_responses a JOIN questions q USING(question_id)
            WHERE a.run_id=c.run_id AND q.logical_question_id=? AND q.response_type='text'
              AND lower(trim(json_extract_string(a.response_value,'$')))=?)"""
        parameters.extend((args.pattern.question, args.pattern.text.strip().lower()))
    if args.trigger_scope != "all":
        comparison = "=1" if args.trigger_scope == "single" else ">1"
        where += f""" AND (
            SELECT count(DISTINCT e.referral_reason_code) FROM rule_execution_events e
            WHERE e.run_id=c.run_id AND e.referral_reason_code IS NOT NULL
        ){comparison}"""
    return where, parameters


class Tools:
    def __init__(self, path: Path, elapsed: Callable[[], float] = perf_counter):
        self.db = duckdb.connect(str(path.resolve()), read_only=True,
                                 config={"enable_external_access": "false", "threads": "2"})
        self.elapsed = elapsed
        self.trace = []
        self.evidence = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def rows(self, sql, parameters=()):
        query = self.db.execute(sql, parameters)
        names = [column[0] for column in query.description]
        return [dict(zip(names, row)) for row in query.fetchall()]

    def call(self, name: str, raw: dict):
        start = self.elapsed()
        ref = f"E{len(self.trace)+1:03}"
        record = {"ref": ref, "tool": name}
        try:
            input_type, output_type, _ = REGISTRY[name]
            args = input_type.model_validate(raw)
            record["parameters"] = args.model_dump(mode="json")
            value = output_type.model_validate(getattr(self, name)(args)).model_dump(mode="json")
            summary = value if "rows" not in value else {"returned_rows": len(value["rows"])}
            record["summary"] = summary
            self.evidence[ref] = (name, args, value)
            return {"evidence_ref": ref, "data": value}
        except (KeyError, ValueError, duckdb.Error) as error:
            record["error"] = type(error).__name__
            return {"error": f"{name}: invalid parameters or analytical query failed"}
        finally:
            record["seconds"] = round(self.elapsed()-start, 6)
            self.trace.append(record)

    def performance(self, args):
        segment = {"overall": "'all'", "month": "strftime(submission_date,'%Y-%m')",
                   "product": "product_name", "channel": "channel_name"}[args.grouping]
        extra = {"product": " JOIN insurance_products USING(product_id)",
                 "channel": " JOIN distribution_channels USING(channel_id)"}.get(args.grouping, "")
        where, params = period(args)
        grouping = "" if args.grouping == "overall" else " GROUP BY 1 ORDER BY 1"
        return {"rows": self.rows(f"""
            SELECT {segment} AS segment, count(*) AS eligible,
                   count(*) FILTER(WHERE stp) AS automated,
                   (count(*) FILTER(WHERE stp))::DOUBLE/nullif(count(*),0) AS rate
            FROM stp_eligible {extra} WHERE {where} {grouping}
        """, params)}

    def referral_distribution(self, args):
        where, params = period(args, "c.")
        return {"rows": self.rows(f"""
            SELECT r.logical_rule_id AS rule, count(DISTINCT c.application_id) AS applications
            FROM referral_cohort c JOIN rule_execution_events e USING(run_id) JOIN rules r USING(rule_id)
            WHERE e.referral_reason_code IS NOT NULL AND {where}
            GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 50
        """, params)}

    def referral_applications(self, args):
        where, params = cohort_filter(args)
        return {"rows": self.rows(f"""
            SELECT c.application_id, c.run_id, c.product_id, c.channel_id, c.final_decision
            FROM referral_cohort c WHERE {where} ORDER BY c.application_id LIMIT ?
        """, params + [args.limit])}

    def _responses(self, args, text):
        where, params = cohort_filter(args)
        expression = "lower(trim(json_extract_string(a.response_value,'$')))" if text else "a.response_value::VARCHAR"
        condition = "= 'text' AND a.response_value IS NOT NULL" if text else "<> 'text'"
        minimum = "HAVING count(DISTINCT c.application_id) >= 2" if text else ""
        return {"rows": self.rows(f"""
            SELECT q.logical_question_id AS question, {expression} AS value, count(DISTINCT c.application_id) AS applications
            FROM referral_cohort c JOIN application_responses a USING(run_id) JOIN questions q USING(question_id)
            WHERE q.response_type {condition} AND {where}
            GROUP BY 1,2 {minimum} ORDER BY 3 DESC, 1, 2 NULLS LAST LIMIT ?
        """, params + [args.limit])}

    def structured_responses(self, args):
        return self._responses(args, False)

    def recurring_text(self, args):
        return self._responses(args, True)

    def cohort_outcomes(self, args):
        where, params = cohort_filter(args)
        decisions = self.rows(f"""
            SELECT coalesce(final_decision, 'missing') AS outcome, premium_loading_pct AS rating, count(*) AS n
            FROM referral_cohort c WHERE {where} GROUP BY 1,2 ORDER BY 1,2
        """, params)
        totals, ratings = {}, {}
        for row in decisions:
            key = row["outcome"]
            totals[key] = totals.get(key, 0) + row["n"]
            if key == "rated":
                ratings[row["rating"]] = row["n"]
        return {"size": sum(totals.values()), "decisions": totals, "ratings": ratings}

    def rule_definition(self, args):
        versions = self.rows("""
            SELECT rule_id, rule_name AS name, rule_category AS category, root_node_id AS root, version
            FROM rules WHERE logical_rule_id=? OR rule_id=? ORDER BY version LIMIT 10
        """, [args.rule, args.rule])
        for row in versions:
            rule = [row["rule_id"]]
            row["nodes"] = self.rows("""
                SELECT node_id, node_type, question_id, expression, outcome_action, outcome_parameters
                FROM decision_tree_nodes WHERE rule_id=? ORDER BY node_id LIMIT 100
            """, rule)
            row["edges"] = self.rows("""
                SELECT source_node_id, target_node_id, condition_expression, priority, is_default
                FROM decision_tree_edges WHERE rule_id=? ORDER BY source_node_id,priority LIMIT 200
            """, rule)
            row["memberships"] = self.rows("""
                SELECT rule_set_id,product_id,effective_from::VARCHAR AS start,effective_to::VARCHAR AS end_date
                FROM rule_set_members JOIN rule_sets USING(rule_set_id) WHERE rule_id=? ORDER BY 1 LIMIT 30
            """, rule)
        return {"rows": versions}

    def questionnaire(self, args):
        questions = self.rows("""
            SELECT question_id, question_text AS text, response_type FROM questions
            WHERE logical_question_id=? OR question_id=? ORDER BY version LIMIT 10
        """, [args.question, args.question])
        for row in questions:
            identity = [row["question_id"]]
            row["options"] = [value["option_value"] for value in self.rows("""
                SELECT option_value FROM question_options WHERE question_id=? ORDER BY option_value LIMIT 100
            """, identity)]
            # First-hop conditions include conditional nodes following a question.
            row["edges"] = self.rows("""
                WITH question_nodes AS (SELECT node_id FROM decision_tree_nodes WHERE question_id=?),
                reach AS (
                    SELECT node_id FROM question_nodes UNION
                    SELECT target_node_id FROM decision_tree_edges
                    WHERE source_node_id IN (SELECT node_id FROM question_nodes)
                )
                SELECT source_node_id, target_node_id, condition_expression, priority, is_default
                FROM decision_tree_edges WHERE source_node_id IN (SELECT node_id FROM reach)
                ORDER BY source_node_id, priority LIMIT 100
            """, identity)
        return {"rows": questions}

    def overlapping_referrals(self, args):
        where, params = cohort_filter(args)
        return {"rows": self.rows(f"""
            SELECT r.logical_rule_id AS rule, count(DISTINCT c.application_id) AS applications
            FROM referral_cohort c JOIN rule_execution_events e USING(run_id) JOIN rules r USING(rule_id)
            WHERE e.referral_reason_code IS NOT NULL AND {where}
              AND (?::VARCHAR IS NULL OR r.logical_rule_id<>?)
            GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 50
        """, params + [args.rule, args.rule])}

    def candidate_stp_impact(self, args):
        filters = [cohort_filter(item) for item in args.proposals]
        where, params = period(args, "c.")
        candidates = " OR ".join(f"({condition})" for condition, _ in filters)
        parameters = params + [value for _, values in filters for value in values]
        # A conservative illustrative ceiling: only final standard cases with exactly one
        # distinct referral trigger and a completed manual decision in the denominator.
        convertible = self.rows(f"""
            SELECT count(DISTINCT c.application_id) AS n
            FROM referral_cohort c JOIN stp_eligible s USING(application_id)
            WHERE c.final_decision='standard' AND NOT s.stp AND {where} AND ({candidates})
            AND (SELECT count(DISTINCT e.referral_reason_code) FROM rule_execution_events e
                 WHERE e.run_id=c.run_id AND e.referral_reason_code IS NOT NULL)=1
        """, parameters)[0]["n"]
        baseline = self.performance(PerformanceInput(start=args.start, end=args.end))["rows"][0]
        eligible = baseline["eligible"]
        return {"eligible": eligible, "baseline_stp": baseline["automated"], "convertible": convertible,
                "percentage_points": 100*convertible/eligible if eligible else None,
                "assumptions": ["Assumes each selected final-standard single-trigger case would become automated standard.",
                                "Holds completion, volume and other rules fixed; excludes missing and overlapping cases.",
                                "Purely historical candidate estimate; requires expert review and actual replay."]}
