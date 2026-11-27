from datetime import date
import json

import duckdb
import pytest
from pydantic import ValidationError

from underwriting.config import configuration
from underwriting.engine import Aggregation, Edge, Node, Outcome, Rule, aggregate, execute, select_rule_set
from underwriting.generate import declarations, generate
from random import Random


def test_historical_version_selection():
    sets = configuration()
    assert select_rule_set(sets, 1, date(2026, 3, 31)).version == 1
    assert select_rule_set(sets, 1, date(2026, 4, 1)).version == 2
    with pytest.raises(ValueError):
        select_rule_set(sets + sets, 1, date(2026, 4, 1))


def test_branching_multiselect_and_multiple_reasons():
    values = declarations(Random(51))
    for key in values:
        if key.endswith("_gate"):
            values[key] = False
    values.update(activity_types=["walking", "other"], activity_description="guided hill walking",
                  occupation_types=["field"], occupation_description="site measurements")
    config = select_rule_set(configuration(), 1, date(2026, 1, 1))
    result = execute(config, lambda q: values[q.key])
    assert result.decision.action == "refer"
    assert {event[-1] for event in result.events if event[-1]} == {"activity", "occupation"}
    assert any(answer == ["other", "walking"] for _, _, answer in result.responses)
    assert all(q.key != "blood_pressure_measure" for _, q, _ in result.responses)
    incomplete = execute(config, lambda q: None if q.key == "blood_pressure_gate" else values[q.key])
    assert incomplete.decision is None
    assert any(q.key == "blood_pressure_gate" and a is None for _, q, a in incomplete.responses)
    values.update(activity_types=["walking", "walking"])
    with pytest.raises(ValueError):
        execute(config, lambda q: values[q.key])


@pytest.mark.parametrize("target", ["root", "missing", "end"])
def test_invalid_cycle_dangling_or_unreachable(target):
    with pytest.raises(ValidationError):
        Rule(key="r", name="R", category="test", root="root", nodes={
            "root": Node(kind="condition", edges=(Edge(target=target),)),
            "end": Node(kind="outcome", outcome=Outcome(action="continue")),
            "unused": Node(kind="outcome", outcome=Outcome(action="continue")),
        })


def test_aggregation():
    ratings = [Outcome(action="rated", loading=n) for n in (20, 30)]
    assert aggregate(ratings, Aggregation()).loading == 50
    assert aggregate(ratings, Aggregation(rating_mode="max")).loading == 30
    assert aggregate(ratings, Aggregation(cap=25)).loading == 25
    assert aggregate(ratings + [Outcome(action="refer", reason="r")], Aggregation()).action == "refer"
    assert aggregate(ratings + [Outcome(action="decline")], Aggregation()).action == "decline"


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    folder = tmp_path_factory.mktemp("history")
    first, second = folder/"first.duckdb", folder/"second.duckdb"
    generate(first, 160)
    generate(second, 160)
    return first, second


def test_reproducibility_and_integrity(history):
    first, second = history
    with duckdb.connect(str(first), read_only=True) as a, duckdb.connect(str(second), read_only=True) as b:
        for table, key in (("applications","application_id"), ("application_responses","response_id"),
                           ("rule_execution_events","event_id"), ("final_underwriting_decisions","run_id")):
            sql = f"SELECT * FROM {table} ORDER BY {key}"
            assert a.execute(sql).fetchall() == b.execute(sql).fetchall()
        assert a.execute("SELECT count(*) FROM underwriting_runs WHERE run_number>1").fetchone()[0] > 0
        assert a.execute("SELECT count(*) FROM automated_decisions WHERE decision='rated'").fetchone()[0] > 0
        assert a.execute("SELECT count(*) FROM final_underwriting_decisions WHERE decision_source='manual'").fetchone()[0] > 0
        n, automatic = a.execute("SELECT count(*), count(*) FILTER (WHERE stp) FROM stp_eligible").fetchone()
        assert automatic < n < 160
        assert n == a.execute("SELECT count(*) FROM final_underwriting_decisions").fetchone()[0]
    with duckdb.connect(str(first)) as db:
        with pytest.raises(duckdb.ConstraintException):
            db.execute("INSERT INTO distribution_channels VALUES (1, 'Duplicate')")
        with pytest.raises(duckdb.ConstraintException):
            db.execute("INSERT INTO distribution_agents VALUES (999, 999, 'No agency', 'advisor', DATE '2020-01-01', 'East', 'active')")


def test_historical_replay(history):
    with duckdb.connect(str(history[0]), read_only=True) as db:
        run_id, rule_set_id, action, loading = db.execute("""
            SELECT r.run_id, r.rule_set_id, d.decision, d.premium_loading_pct
            FROM underwriting_runs r JOIN automated_decisions d USING(run_id)
            ORDER BY r.run_id DESC LIMIT 1
        """).fetchone()
        config = next(item for item in configuration() if item.id == rule_set_id)
        answers = {key: json.loads(value) for key, value in db.execute("""
            SELECT question_id, response_value FROM application_responses WHERE run_id=?""", [run_id]
        ).fetchall()}
        actual = execute(config, lambda q: answers[q.id])
        assert (actual.decision.action, actual.decision.loading) == (action, loading)
        assert [e[2] for e in actual.events] == [r[0] for r in db.execute("""
            SELECT selected_edge_id FROM rule_execution_events WHERE run_id=? ORDER BY execution_sequence
        """, [run_id]).fetchall()]
