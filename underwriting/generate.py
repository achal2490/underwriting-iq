"""Build the analytical source database from fictional declarations and actual execution."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

import duckdb

from .config import SCREENS, configuration
from .engine import Aggregation, execute, select_rule_set

INSURER = "Juniper Lantern Life (fictional)"
PRODUCTS = ("Term Life", "Whole Life", "Critical Illness")
CHANNELS = ("Broker", "Direct Web", "Phone", "Partner", "Tied Advisor")
REGIONS = ("North", "East", "South", "West")
ORIGIN = datetime(2026, 1, 1)
AGGREGATION = Aggregation()


def encoded(value):
    return None if value is None else json.dumps(value, separators=(",", ":"), sort_keys=True)


def insert(connection, table, rows):
    if not rows:
        return
    placeholders = "(" + ",".join("?" for _ in rows[0]) + ")"
    for offset in range(0, len(rows), 250):
        batch = rows[offset:offset + 250]
        sql = f"INSERT INTO {table} VALUES " + ",".join([placeholders] * len(batch))
        connection.execute(sql, [item for row in batch for item in row])


def write_config(db, sets):
    rules = {rule.id: rule for item in sets for rule in item.rules}
    questions = {node.question.id: node.question for rule in rules.values()
                 for node in rule.nodes.values() if node.question}
    insert(db, "rule_sets", [(item.id, item.product, "Illustrative underwriting", item.version,
                             item.start, item.end, "effective", AGGREGATION.model_dump_json()) for item in sets])
    insert(db, "rules", [(rule.id, rule.key, rule.name, rule.category,
                         f"Fictional {rule.name.lower()} screening", rule.version,
                         rule.node_id(rule.root), "configured") for rule in rules.values()])
    insert(db, "rule_set_members", [(item.id, rule.id, i, item.activation_conditions[rule.key].model_dump_json()
                                     if rule.key in item.activation_conditions else None)
                                    for item in sets for i, rule in enumerate(item.rules, 1)])
    categories = {node.question.id: rule.category for rule in rules.values()
                  for node in rule.nodes.values() if node.question}
    insert(db, "questions", [(q.id, q.key, q.text, categories[q.id], q.kind, q.version,
                              encoded({"max_text_length": 160} if q.kind == "text" else
                                      {"min": 0, "max": 1000000} if q.kind == "numeric" else {}))
                             for q in questions.values()])
    insert(db, "question_options", [(f"{q.id}/{value}", q.id, value, value.title())
                                   for q in questions.values() for value in q.options])
    insert(db, "decision_tree_nodes", [
        (rule.node_id(key), rule.id, node.kind, node.question.id if node.question else None,
         encoded(node.calculation), node.outcome.action if node.outcome else None,
         encoded(node.outcome.model_dump(exclude={"action"})) if node.outcome else None)
        for rule in rules.values() for key, node in rule.nodes.items()
    ])
    insert(db, "decision_tree_edges", [
        (f"{rule.node_id(key)}/{i}", rule.id, rule.node_id(key), rule.node_id(edge.target),
         edge.when.model_dump_json() if edge.when else None, i, edge.when is None)
        for rule in rules.values() for key, node in rule.nodes.items() for i, edge in enumerate(node.edges, 1)
    ])


def declarations(rng):
    values = {}
    field_worker = rng.random() < .145
    hobby = rng.random() < (.18 if field_worker else .075)
    values["activity_types"] = ["walking", "other"] if hobby else ["walking", "swimming"]
    if hobby:
        values["activity_description"] = rng.choices(
            ["indoor bouldering", "guided hill walking", "wingsuit training", "seasonal activity"],
            [29, 48, 13, 10]
        )[0]
    values["occupation_types"] = ["field"] if field_worker else ["office"]
    if field_worker:
        values["occupation_description"] = rng.choices(
            ["ground-level inventory checks", "site measurements", "industrial rope access", "varied field duties"],
            [47, 26, 14, 13]
        )[0]
    for key, category, _, _, threshold, _, options in SCREENS:
        chance = .13 if key == "nicotine" else .032
        if key == "eligibility":
            chance = .007
        if key == "heights" and values.get("occupation_description") == "industrial rope access":
            chance = .90
        values[f"{key}_gate"] = rng.random() < chance
        high = rng.random() < (.20 if key == "pending_tests" else .28)
        if key == "heights" and values.get("occupation_description") == "industrial rope access":
            high = rng.random() < .85
        values[f"{key}_measure"] = threshold + rng.randint(0, 4) if high else rng.randrange(threshold)
        values[f"{key}_qualifier"] = rng.choice(options)
    return values


def run_seed(db, count, seed):
    from .manual import manual_outcome

    rng, manual_rng = Random(seed), Random(seed ^ 0x1EAF)
    sets = configuration()
    db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    insert(db, "agencies", [(i, f"Lantern Distribution {i}", "brokerage", "IE", "active") for i in range(1, 6)])
    insert(db, "distribution_agents", [(i, 1 + (i-1)//10, f"Agent Fiction {i:02}", "advisor",
                                       date(2020, 1, 1), REGIONS[(i-1)%4], "active")
                                      for i in range(1, 51)])
    insert(db, "distribution_channels", list(enumerate(CHANNELS, 1)))
    insert(db, "insurance_products", [(i, name, name.lower().replace(" ", "_"), "IE", "active")
                                      for i, name in enumerate(PRODUCTS, 1)])
    customer_count = max(1, int(count*.9))
    given = ("Aven", "Elvi", "Orla", "Neri", "Miro", "Sela", "Tavin", "Iona")
    family = ("Ashmere", "Dunleaf", "Fernwick", "Wrenford", "Valehart", "Keelmere")
    insert(db, "customers", [(i, rng.choice(given), rng.choice(family),
                             date(1958, 1, 1)+timedelta(days=rng.randrange(17000)), "IE",
                             rng.choice(REGIONS), datetime(2025, 1, 1))
                            for i in range(1, customer_count+1)])
    write_config(db, sets)
    previous = {}
    response_id = event_id = run_id = 0
    for offset in range(0, count, 100):
        rows = defaultdict(list)
        for app_id in range(offset+1, min(count, offset+100)+1):
            customer = app_id if app_id <= customer_count else 1 + (app_id-customer_count-1)%customer_count
            product = rng.choices([1, 2, 3], [60, 18, 22])[0]
            channel = rng.choices([1, 2, 3, 4, 5], [36, 30, 9, 11, 14])[0]
            agent = rng.randrange(1, 51) if channel in (1, 4, 5) else None
            submitted = ORIGIN + timedelta(minutes=(app_id-1)*181*1440//count)
            assured = rng.randrange(5, 101)*5000
            values = declarations(rng)
            config = select_rule_set(sets, product, submitted.date())
            repeat = rng.random() < .045
            incomplete = rng.random() < .012
            final = None
            for number in range(1, 3 if repeat else 2):
                run_id += 1
                start = submitted + timedelta(minutes=number*12)
                omit = number == 1 if repeat else incomplete
                result = execute(config, lambda question: None if omit and question.key == "blood_pressure_gate"
                                 else values[question.key], AGGREGATION, {"sum_assured": assured})
                completed = start + timedelta(seconds=len(result.events)+1) if result.decision else None
                rows["underwriting_runs"].append((run_id, app_id, config.id, number, start, completed,
                                                 "completed" if completed else "incomplete"))
                event_times = {event[1]: start+timedelta(seconds=i) for i, event in enumerate(result.events, 1)}
                for seq, (node_id, question, answer) in enumerate(result.responses, 1):
                    response_id += 1
                    option = f"{question.id}/{answer}" if question.kind == "single" and answer is not None else None
                    rows["application_responses"].append((response_id, app_id, run_id, question.id, node_id,
                        option, encoded(answer), event_times[node_id] if answer is not None else None, seq))
                reasons = set()
                for seq, (rule_id, node_id, edge_id, value, reason) in enumerate(result.events, 1):
                    event_id += 1
                    if reason:
                        reasons.add(reason)
                    rows["rule_execution_events"].append((event_id, run_id, rule_id, node_id, edge_id, seq,
                        encoded(value) if value is not None else "null", reason, start+timedelta(seconds=seq)))
                if result.decision is None:
                    continue
                decision, loading = result.decision.action, result.decision.loading
                rows["automated_decisions"].append((run_id, run_id, app_id, decision, loading, None, completed))
                if decision == "refer":
                    simulated = manual_outcome(manual_rng, reasons, values)
                    if simulated is None:
                        continue
                    decision, loading, delay = simulated
                    final = completed + timedelta(days=delay)
                    source = "manual"
                else:
                    final, source = completed, "automated"
                premium = round(assured / 1000 * (1 + loading/100), 2) if decision in ("standard","rated") else None
                rows["final_underwriting_decisions"].append(
                    (run_id, app_id, run_id, decision, loading, premium, None, source, final))
            prior = previous.get(customer)
            previous[customer] = app_id
            app = (app_id, customer, product, agent, channel, submitted, assured,
                   rng.choice([10, 15, 20, 25, 30]), "EUR", "completed" if final else "open", prior, final)
            # DuckDB checks self-references against already inserted rows.
            if prior is None:
                rows["applications"].append(app)
            else:
                rows["repeat_applications"].append(app)
        insert(db, "applications", rows.pop("applications", []))
        for app in rows.pop("repeat_applications", []):
            insert(db, "applications", [app])
        for table, data in rows.items():
            insert(db, table, data)


def generate(destination: Path, count: int = 1000, seed: int = 417):
    if not 1 <= count <= 300000:
        raise ValueError("Count must be between 1 and 300000")
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(prefix="underwriting-", dir=destination.parent) as directory:
        temporary = Path(directory) / "history.duckdb"
        with duckdb.connect(str(temporary)) as db:
            db.execute("BEGIN TRANSACTION")
            run_seed(db, count, seed)
            db.execute("COMMIT")
        # Exclusive publication on the same filesystem. A concurrent generator cannot replace it.
        destination.hardlink_to(temporary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--applications", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=417)
    args = parser.parse_args()
    generate(args.database, args.applications, args.seed)
