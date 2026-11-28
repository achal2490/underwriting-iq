from datetime import date

import duckdb
import pytest

from evaluation.compare import assess
from iq.agent import investigate
from iq.inspect import inspect_summary, journey
from iq.investigate import baseline
from iq.tools import REGISTRY, Tools
from underwriting.generate import generate


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("investigation")/"history.duckdb"
    generate(path)
    return path


@pytest.mark.parametrize(("name", "args"), [
    ("performance", {"grouping":"month"}),
    ("referral_distribution", {}),
    ("referral_applications", {"rule":"occupation","limit":3}),
    ("structured_responses", {"rule":"occupation"}),
    ("recurring_text", {"rule":"activity"}),
    ("cohort_outcomes", {"rule":"occupation"}),
    ("rule_definition", {"rule":"occupation:v2"}),
    ("questionnaire", {"question":"occupation_types"}),
    ("overlapping_referrals", {"rule":"occupation"}),
    ("candidate_stp_impact", {"proposals":[{"rule":"occupation"}]}),
])
def test_tool_contract(database, name, args):
    with Tools(database) as tools:
        response = tools.call(name, args)
        assert response["evidence_ref"] == "E001", response
        _, output, _ = REGISTRY[name]
        parsed = output.model_validate(response["data"]).model_dump()
        assert parsed.get("rows", True)
        assert tools.trace[0]["parameters"]


def test_read_only_and_reject_invalid_input(database):
    with Tools(database) as tools:
        assert tools.call("referral_applications", {"limit":1000})["error"]
        assert tools.call("performance", {"start":"2026-06-01","end":"2026-01-01"})["error"]
        assert tools.call("sql", {"query":"DROP TABLE applications"})["error"]
        assert tools.call("referral_applications", {"rule":"occupation OR 1=1"})["error"]
        assert len(tools.trace) == 4
        with pytest.raises(duckdb.Error):
            tools.rows("DELETE FROM applications")


def test_impact_is_deduplicated_and_date_scoped(database):
    cohort = {"rule":"occupation"}
    with Tools(database) as tools:
        once = tools.call("candidate_stp_impact", {"proposals":[cohort]})["data"]
        twice = tools.call("candidate_stp_impact", {"proposals":[cohort,cohort]})["data"]
        assert once == twice
        assert once["convertible"] > 0
        assert once["percentage_points"] == pytest.approx(100*once["convertible"]/once["eligible"])
        none = tools.call("candidate_stp_impact", {"proposals":[cohort], "start":"2050-01-01"})["data"]
        assert none["eligible"] == none["convertible"] == 0
        assert none["percentage_points"] is None


def test_summary_and_journeys(database):
    with Tools(database) as tools:
        report = inspect_summary(tools)
        performance = report["performance"]["overall"][0]
        assert report["counts"]["applications"] == 1000
        assert report["counts"]["overlapping_referrals"] > 0
        assert report["counts"]["unanswered_responses"] > 0
        assert .70 <= performance["rate"] <= .80
        for group in ("month","product","channel"):
            assert sum(row["eligible"] for row in report["performance"][group]) == performance["eligible"]
        journeys = report["representative_journeys"]
        rerun = journey(tools, journeys["incomplete_then_rerun"])
        assert len(rerun["runs"]) > 1
        assert rerun["runs"][0]["automated"] is None
        assert any(row["answered_at"] is None for row in rerun["runs"][0]["responses"])
        referred = journey(tools, journeys["manual_multiple_triggers"])["runs"][-1]
        assert referred["automated"]["decision"] == "refer"
        assert referred["final"]["decision_source"] == "manual"
        assert len({row["referral_reason_code"] for row in referred["events"] if row["referral_reason_code"]}) > 1


def test_baseline_and_scripted_agent(database, monkeypatch):
    with Tools(database) as tools:
        conventional = baseline(tools)
    assert conventional.status == "completed", conventional.message
    score = assess(database, conventional)
    assert score["correct"] >= 1
    assert all(item["numeric_counts_match"] and item["evidence_references_resolve"]
               for item in score["candidate_checks"])
    with Tools(database) as tools:
        scripted = investigate(tools, mock=True)
    assert scripted.status in ("completed","abstained")
    assert scripted.mode == "mock" and scripted.input_tokens == 0 and scripted.estimated_cost_usd == 0
    assert [item["tool"] for item in scripted.tool_trace[:3]] == [
        "referral_distribution", "recurring_text", "cohort_outcomes"]
    with Tools(database) as tools:
        limited = investigate(tools, mock=True, max_iterations=1, max_tool_calls=1)
    assert limited.status == "limited" and len(limited.tool_trace) == 1
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with Tools(database) as tools:
        unavailable = investigate(tools)
    assert unavailable.status == "unavailable" and unavailable.tool_trace == []


def test_openai_adapter_usage_and_cost_without_network(database, monkeypatch):
    from iq import agent

    calls = []
    scripted = agent.ScriptedModel()

    class Gateway:
        def __init__(self, **kwargs):
            assert kwargs["model"] == "adapter-test"
            assert kwargs["max_retries"] == 0

        def bind_tools(self, definitions, **kwargs):
            assert len(definitions) == len(REGISTRY) + 1
            assert kwargs["parallel_tool_calls"] is False
            return self

        def invoke(self, messages):
            calls.append(messages)
            result = scripted.invoke(messages)
            result.usage_metadata = {"input_tokens":100, "output_tokens":20, "total_tokens":120}
            return result

    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(agent, "ChatOpenAI", Gateway)
    with Tools(database) as tools:
        report = agent.investigate(tools, model_name="adapter-test", input_price=1, output_price=3)
    assert report.model_identifier == "adapter-test" and len(calls) == 6
    assert report.input_tokens == 600 and report.output_tokens == 120
    assert report.estimated_cost_usd == pytest.approx(.00096)
    assert report.status in ("completed", "abstained")
