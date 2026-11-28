"""Deterministic investigation and evidence-backed candidate materialization."""
from __future__ import annotations

from collections.abc import Callable
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .tools import Cohort, Count, Filter, Identifier, Impact, Period, Typed

MIN_COMPLETED = 12
MIN_STANDARD_SHARE = .85
MAX_MISSING_SHARE = .25
OBJECTIVE = "Investigate historical manual underwriting referrals and find evidence-backed STP candidates."


class Candidate(Typed):
    rule: Identifier
    pattern: Filter


class Opportunity(Typed):
    opportunity_id: str
    investigation_id: str
    title: str
    referral_rules: list[str]
    response_pattern: Filter
    historical_cohort_size: Count
    final_decision_distribution: dict[str, Count]
    premium_rating_distribution: dict[int, Count]
    single_trigger_evidence: dict[str, Count]
    coverage_gap: str
    proposed_amendment: str
    additional_referral_triggers: dict[str, Count]
    potential_stp: Impact
    evidence_references: list[str] = Field(min_length=1)
    evidence_limitations: list[str]
    policy_alignment: Literal["unknown"] = "unknown"
    expert_review: Literal["required"] = "required"


class Report(Typed):
    investigation_id: str
    mode: Literal["baseline", "mock", "openai"]
    objective: str
    status: Literal["completed", "abstained", "unavailable", "limited", "failed"]
    findings: list[Opportunity]
    message: str
    elapsed_seconds: float
    tool_trace: list[dict]
    agent_trace: list[dict] = Field(default_factory=list)
    model_identifier: str | None = None
    input_tokens: Count = 0
    output_tokens: Count = 0
    estimated_cost_usd: float | None = None
    total_impact: Impact | None = None


def read(call, name, parameters, refs):
    response = call(name, parameters)
    if "error" in response:
        raise ValueError(response["error"])
    refs.append(response["evidence_ref"])
    return response["data"]


def opportunity(call: Callable, candidate: Candidate, period: Period, investigation_id: str):
    refs = []
    args = Cohort(**period.model_dump(), rule=candidate.rule, pattern=candidate.pattern).model_dump(mode="json")
    decisions = read(call, "cohort_outcomes", args, refs)
    count = decisions["size"]
    isolated = read(call, "cohort_outcomes", {**args, "trigger_scope": "single"}, refs)
    missing = isolated["decisions"].get("missing", 0)
    completed = isolated["size"] - missing
    standard = isolated["decisions"].get("standard", 0)
    if (completed < MIN_COMPLETED or standard / completed < MIN_STANDARD_SHARE
            or missing / isolated["size"] > MAX_MISSING_SHARE):
        return None
    rules = read(call, "rule_definition", {"rule": candidate.rule}, refs)["rows"]
    questions = read(call, "questionnaire", {"question": candidate.pattern.question}, refs)["rows"]
    question_ids = {row["question_id"] for row in questions if row["response_type"] == "text"}
    if not rules or not all(any(node["question_id"] in question_ids for node in row["nodes"]) for row in rules):
        return None
    # Require a direct default route from the text question to a referral in each
    # represented version. This narrow detector abstains on more complex trees.
    for row in rules:
        text_nodes = {node["node_id"] for node in row["nodes"] if node["question_id"] in question_ids}
        refers = {node["node_id"] for node in row["nodes"] if node["outcome_action"] == "refer"}
        routes = [edge for edge in row["edges"] if edge["source_node_id"] in text_nodes]
        if not routes or not all(edge["is_default"] and edge["target_node_id"] in refers for edge in routes):
            return None
    overlap = read(call, "overlapping_referrals", args, refs)["rows"]
    impact = read(call, "candidate_stp_impact",
                  {**period.model_dump(mode="json"), "proposals": [args]}, refs)
    if not impact["convertible"]:
        return None
    refs_from_text = read(call, "recurring_text", {**args, "limit": 20}, refs)["rows"]
    if not any(row["question"] == candidate.pattern.question and row["value"] == candidate.pattern.text
               and row["applications"] == count for row in refs_from_text):
        return None
    ref_key = refs[0]
    return Opportunity(
        opportunity_id=f"{investigation_id}-{ref_key}", investigation_id=investigation_id,
        title=f"Review a specific option under {rules[0]['name']}", referral_rules=[candidate.rule],
        response_pattern=candidate.pattern, historical_cohort_size=count,
        final_decision_distribution=decisions["decisions"], premium_rating_distribution=decisions["ratings"],
        single_trigger_evidence=isolated["decisions"],
        coverage_gap="Each inspected version requests free text and routes the answer to referral by default.",
        proposed_amendment="Prototype a dedicated structured option for the observed declaration. "
                           "Keep unknown, ambiguous and concurrent risk triggers on their existing paths, "
                           "and replay the proposal before any underwriting decision is changed.",
        additional_referral_triggers={row["rule"]: row["applications"] for row in overlap},
        potential_stp=impact, evidence_references=refs,
        evidence_limitations=[
            "Exact normalized-text matching does not establish that declarations describe equivalent risks.",
            "Manual decisions and ratings do not establish rationale or actuarial safety.",
            "Qualification uses only single-trigger cases. The full cohort above includes overlaps. "
            "Missing outcomes and selection effects can alter the apparent consistency.",
            "Historical candidate estimate only. Insurer policy and deterministic replay are outstanding.",
        ],
    )


def union_impact(call, findings, period):
    if not findings:
        return None
    args = [Cohort(**period.model_dump(), rule=o.referral_rules[0], pattern=o.response_pattern)
            .model_dump(mode="json") for o in findings]
    response = call("candidate_stp_impact", {**period.model_dump(mode="json"), "proposals": args})
    return response.get("data")


def baseline(tools, period=Period(), objective=OBJECTIVE):
    start, investigation_id = perf_counter(), f"baseline-{uuid4().hex[:10]}"
    findings = []
    status, message = "abstained", "No scoped cohorts passed the evidence thresholds."
    try:
        args = period.model_dump(mode="json")
        refs = []
        read(tools.call, "performance", args, refs)
        rules = read(tools.call, "referral_distribution", args, refs)["rows"]
        for rule in rules[:8]:
            if rule["applications"] < MIN_COMPLETED:
                break
            text = read(tools.call, "recurring_text", {**args, "rule": rule["rule"], "limit": 12}, refs)["rows"]
            for row in text:
                if row["applications"] < MIN_COMPLETED:
                    continue
                candidate = Candidate(rule=rule["rule"], pattern=Filter(question=row["question"], text=row["value"]))
                found = opportunity(tools.call, candidate, period, investigation_id)
                if found:
                    findings.append(found)
                if len(findings) == 8:
                    break
            if len(findings) == 8:
                break
        if findings:
            status, message = "completed", "Scoped historical candidates passed the evidence thresholds."
    except ValueError as error:
        status, message = "failed", str(error)
    total = union_impact(tools.call, findings, period)
    return Report(investigation_id=investigation_id, mode="baseline", objective=objective,
                  status=status, findings=findings, message=message, total_impact=total,
                  elapsed_seconds=round(perf_counter()-start, 6), estimated_cost_usd=0,
                  tool_trace=tools.trace)
