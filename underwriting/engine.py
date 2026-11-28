"""Fictional underwriting trees with a constrained predicate language."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Scalar = bool | int | float | str
Answer = Scalar | list[str] | None
Action = Literal["continue", "standard", "rated", "refer", "decline", "postpone"]


class Predicate(Model):
    field: str
    op: Literal["eq", "gte", "contains", "missing"]
    value: Scalar | None = None

    @model_validator(mode="after")
    def check_operand(self):
        if self.op == "gte" and type(self.value) not in (int, float):
            raise ValueError("gte requires a numeric operand")
        if self.op == "contains" and not isinstance(self.value, str):
            raise ValueError("contains requires a string operand")
        if (self.op == "missing") != (self.value is None):
            raise ValueError("missing alone takes no operand")
        return self

    def matches(self, context: dict[str, Answer]) -> bool:
        value = context.get(self.field)
        if self.op == "missing":
            return value is None
        if self.op == "gte":
            return type(value) in (int, float) and value >= self.value
        if self.op == "contains":
            return isinstance(value, list) and self.value in value
        return type(value) is type(self.value) and value == self.value


class Question(Model):
    key: str
    text: str
    kind: Literal["boolean", "numeric", "text", "single", "multi"]
    options: tuple[str, ...] = ()
    version: int = Field(default=1, gt=0)

    @model_validator(mode="after")
    def check_options(self):
        if bool(self.options) != (self.kind in ("single", "multi")) or len(set(self.options)) != len(self.options):
            raise ValueError("select questions require distinct options")
        return self

    @property
    def id(self):
        return f"{self.key}:v{self.version}"

    def validate_answer(self, answer: Answer) -> Answer:
        if answer is None:
            return None
        valid = {
            "boolean": lambda: type(answer) is bool,
            "numeric": lambda: type(answer) in (int, float) and 0 <= answer <= 1000000,
            "text": lambda: isinstance(answer, str) and 0 < len(answer.strip()) <= 160,
            "single": lambda: isinstance(answer, str) and answer in self.options,
            "multi": lambda: isinstance(answer, list) and all(
                isinstance(item, str) and item in self.options for item in answer
            ) and len(set(answer)) == len(answer),
        }
        if not valid[self.kind]():
            raise ValueError(f"Invalid answer to {self.id}")
        if self.kind == "multi":
            return sorted(answer)
        return answer


class Outcome(Model):
    action: Action
    loading: int = Field(default=0, ge=0, le=300)
    reason: str | None = None

    @model_validator(mode="after")
    def check_action(self):
        if (self.action == "rated") != (self.loading > 0):
            raise ValueError("Only rated outcomes require positive loading")
        if (self.action == "refer") != bool(self.reason):
            raise ValueError("Only referral outcomes require a referral reason")
        return self


class Edge(Model):
    target: str
    when: Predicate | None = None


class Node(Model):
    kind: Literal["question", "condition", "calculation", "outcome"]
    question: Question | None = None
    outcome: Outcome | None = None
    # A documented integer multiplication, with an explicit source and destination.
    calculation: tuple[str, str, int] | None = None
    edges: tuple[Edge, ...] = ()

    @model_validator(mode="after")
    def check_shape(self):
        for kind, payload in (("question", self.question), ("outcome", self.outcome), ("calculation", self.calculation)):
            if (self.kind == kind) != (payload is not None):
                raise ValueError(f"Invalid {kind} payload")
        defaults = [edge.when is None for edge in self.edges]
        if self.kind == "outcome":
            if self.edges:
                raise ValueError("Outcome nodes are terminal")
        elif not defaults or not defaults[-1] or any(defaults[:-1]):
            raise ValueError("Exactly one last default edge is required")
        return self


class Rule(Model):
    key: str
    name: str
    category: str
    version: int = Field(default=1, gt=0)
    root: str
    nodes: dict[str, Node]

    @property
    def id(self):
        return f"{self.key}:v{self.version}"

    def node_id(self, key: str):
        return f"{self.id}/{key}"

    @model_validator(mode="after")
    def check_graph(self):
        active, visited = set(), set()

        def visit(key):
            if key in active:
                raise ValueError("Decision tree cycle")
            if key not in self.nodes:
                raise ValueError(f"Unknown node {key}")
            if key in visited:
                return
            active.add(key)
            for edge in self.nodes[key].edges:
                visit(edge.target)
            active.remove(key)
            visited.add(key)

        visit(self.root)
        if visited != set(self.nodes):
            raise ValueError("Unreachable decision tree nodes")
        return self


class RuleSet(Model):
    product: int
    version: int = Field(gt=0)
    start: date
    end: date | None = None
    rules: tuple[Rule, ...]
    activation_conditions: dict[str, Predicate] = Field(default_factory=dict)

    @property
    def id(self):
        return f"product-{self.product}:v{self.version}"

    @model_validator(mode="after")
    def check_window(self):
        if self.end is not None and self.end <= self.start:
            raise ValueError("Invalid rule set window")
        if len({rule.key for rule in self.rules}) != len(self.rules):
            raise ValueError("Multiple versions of a rule in one rule set")
        if set(self.activation_conditions) - {rule.key for rule in self.rules}:
            raise ValueError("Activation supplied for a rule outside the rule set")
        return self


def select_rule_set(config: tuple[RuleSet, ...], product: int, submitted: date) -> RuleSet:
    matches = [item for item in config if item.product == product and item.start <= submitted
               and (item.end is None or submitted < item.end)]
    if len(matches) != 1:
        raise ValueError("Expected exactly one effective rule set")
    return matches[0]


class Aggregation(Model):
    precedence: tuple[Action, ...] = ("decline", "postpone", "refer", "rated", "standard", "continue")
    rating_mode: Literal["sum", "max"] = "sum"
    cap: int = Field(default=100, ge=1, le=300)

    @model_validator(mode="after")
    def check_precedence(self):
        if len(self.precedence) != 6 or set(self.precedence) != {"decline", "postpone", "refer", "rated", "standard", "continue"}:
            raise ValueError("Precedence must contain every action once")
        if self.precedence[-1] != "continue":
            raise ValueError("Continue must have lowest priority")
        return self


def aggregate(outcomes: list[Outcome], config: Aggregation) -> Outcome:
    for action in config.precedence:
        applied = [item for item in outcomes if item.action == action]
        if not applied:
            continue
        if action == "rated":
            loadings = [item.loading for item in applied]
            loading = sum(loadings) if config.rating_mode == "sum" else max(loadings)
            return Outcome(action="rated", loading=min(config.cap, loading))
        if action != "continue":
            return applied[0]
    return Outcome(action="standard")


class Execution(Model):
    responses: list[tuple[str, Question, Answer]]
    events: list[tuple[str, str, str | None, Answer, str | None]]
    decision: Outcome | None


def execute(config: RuleSet, provider: Callable[[Question], Answer],
            aggregation: Aggregation = Aggregation(),
            application: dict[str, Answer] | None = None) -> Execution:
    responses, events, outcomes = [], [], []
    incomplete = False
    for rule in config.rules:
        activation = config.activation_conditions.get(rule.key)
        if activation is not None and not activation.matches(application or {}):
            continue
        context: dict[str, Answer] = {}
        key = rule.root
        while True:
            node = rule.nodes[key]
            node_id = rule.node_id(key)
            result, reason, selected = None, None, None
            if node.question:
                result = node.question.validate_answer(provider(node.question))
                context[node.question.key] = result
                responses.append((node_id, node.question, result))
                incomplete |= result is None
            if node.calculation:
                source, target, factor = node.calculation
                value = context.get(source)
                result = value * factor if type(value) in (int, float) else None
                context[target] = result
            if node.outcome:
                outcomes.append(node.outcome)
                result, reason = node.outcome.action, node.outcome.reason
            if node.edges:
                priority, edge = next((i, edge) for i, edge in enumerate(node.edges, 1)
                                      if edge.when is None or edge.when.matches(context))
                selected = f"{node_id}/{priority}"
                key = edge.target
            events.append((rule.id, node_id, selected, result, reason))
            if not node.edges:
                break
    return Execution(responses=responses, events=events,
                     decision=None if incomplete else aggregate(outcomes, aggregation))
