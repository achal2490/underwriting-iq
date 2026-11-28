"""Reconstruct the historical rule set from immutable stored identifiers."""
import argparse
import json
from pathlib import Path

import duckdb

from .engine import Aggregation, Edge, Node, Outcome, Predicate, Question, Rule, RuleSet, execute


def load_rule_set(db, rule_set_id):
    metadata = db.execute("""
        SELECT product_id, version, effective_from, effective_to
        FROM rule_sets WHERE rule_set_id=?
    """, [rule_set_id]).fetchone()
    if metadata is None:
        raise ValueError("Historical rule set does not exist")
    product, version, start, end = metadata
    definitions = db.execute("""
        SELECT r.rule_id, logical_rule_id, rule_name, rule_category, version, root_node_id, m.activation_condition
        FROM rule_set_members m JOIN rules r USING(rule_id)
        WHERE m.rule_set_id=? ORDER BY execution_order
    """, [rule_set_id]).fetchall()
    rules, activation = [], {}
    for rule_id, key, name, category, rule_version, root, condition in definitions:
        if condition:
            activation[key] = Predicate.model_validate_json(condition)
        nodes = {}
        entries = db.execute("""
            SELECT node_id, node_type, n.question_id, expression, outcome_action, outcome_parameters,
                   q.logical_question_id, q.question_text, q.response_type, q.version
            FROM decision_tree_nodes n LEFT JOIN questions q USING(question_id)
            WHERE rule_id=? ORDER BY node_id
        """, [rule_id]).fetchall()
        for entry in entries:
            node_id, kind, question_id, expression, action, parameters, logical, prompt, response, revision = entry
            question = None
            if question_id:
                options = db.execute("""
                    SELECT option_value FROM question_options WHERE question_id=? ORDER BY option_id
                """, [question_id]).fetchall()
                question = Question(key=logical, text=prompt, kind=response,
                                    options=tuple(row[0] for row in options), version=revision)
            outcome = Outcome(action=action, **json.loads(parameters)) if action else None
            branches = db.execute("""
                SELECT target_node_id, condition_expression FROM decision_tree_edges
                WHERE rule_id=? AND source_node_id=? ORDER BY priority
            """, [rule_id, node_id]).fetchall()
            relative = rule_id + "/"
            nodes[node_id.removeprefix(relative)] = Node(
                kind=kind, question=question, outcome=outcome,
                calculation=json.loads(expression) if expression else None,
                edges=tuple(Edge(target=target.removeprefix(relative),
                                 when=Predicate.model_validate_json(predicate) if predicate else None)
                            for target, predicate in branches),
            )
        rules.append(Rule(key=key,name=name,category=category,version=rule_version,
                          root=root.removeprefix(rule_id+"/"),nodes=nodes))
    return RuleSet(product=product,version=version,start=start,end=end,rules=tuple(rules),activation_conditions=activation)


def replay(db, run_id):
    run = db.execute("""
        SELECT r.rule_set_id, s.aggregation_config, a.sum_assured::DOUBLE
        FROM underwriting_runs r JOIN rule_sets s USING(rule_set_id)
        JOIN applications a ON a.application_id=r.application_id WHERE r.run_id=?
    """, [run_id]).fetchone()
    if run is None:
        raise ValueError("Run does not exist")
    config = load_rule_set(db, run[0])
    records = db.execute("""
        SELECT question_id, response_value FROM application_responses WHERE run_id=? ORDER BY response_sequence
    """, [run_id]).fetchall()
    answers = iter(records)

    def recorded_answer(question):
        key, value = next(answers, (None, None))
        if key != question.id:
            raise ValueError("Replay presented a different historical question sequence")
        return json.loads(value) if value is not None else None

    aggregation = Aggregation.model_validate_json(run[1])
    reconstructed = execute(config, recorded_answer, aggregation, {"sum_assured": run[2]})
    if next(answers, None) is not None:
        raise ValueError("Replay omitted at least one recorded question")
    return reconstructed


def verify(db, run_id):
    reconstructed = replay(db, run_id)
    recorded = db.execute("""
        SELECT rule_id,node_id,selected_edge_id,result,referral_reason_code
        FROM rule_execution_events WHERE run_id=? ORDER BY execution_sequence
    """, [run_id]).fetchall()
    actual_decision = db.execute("""
        SELECT decision,premium_loading_pct FROM automated_decisions WHERE run_id=?
    """, [run_id]).fetchone()
    decision = reconstructed.decision
    computed = (decision.action, decision.loading) if decision else None
    expected_events = [(rule, node, edge, json.loads(result), reason) for rule,node,edge,result,reason in recorded]
    return {"run_id":run_id, "decision_matches":computed == actual_decision,
            "events_match":reconstructed.events == expected_events,
            "automated_decision":computed, "events_checked":len(recorded)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("run_id", type=int)
    args = parser.parse_args()
    with duckdb.connect(str(args.database), read_only=True) as db:
        outcome = verify(db, args.run_id)
    print(json.dumps(outcome, indent=2))
    if not outcome["decision_matches"] or not outcome["events_match"]:
        raise SystemExit(1)
