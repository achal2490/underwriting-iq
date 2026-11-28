"""Fictional versioned rule configuration, independent of tree execution."""
from datetime import date

from .engine import Edge, Node, Outcome, Predicate, Question, Rule, RuleSet

# Each declaration supplies a screening question, a numeric follow-up and a
# structured qualifier. Exposure rates are defined separately in the generator.
SCREENS = (
    ("blood_pressure", "medical", "Have you reported elevated blood pressure?", "Recent systolic reading", 150, "rated", ("monitored", "unmonitored")),
    ("cardiac", "medical", "Have you had a cardiac diagnosis?", "Months since diagnosis", 18, "refer", ("stable", "under review")),
    ("diabetes", "medical", "Have you reported a blood glucose condition?", "Recent glucose reading", 155, "refer", ("managed", "recent")),
    ("respiratory", "medical", "Have you reported respiratory symptoms?", "Episodes in the past year", 8, "rated", ("seasonal", "persistent")),
    ("neurology", "medical", "Have you reported a neurological diagnosis?", "Episodes in the past year", 4, "refer", ("managed", "under review")),
    ("pending_tests", "medical", "Are any investigations pending?", "Number of pending investigations", 1, "postpone", ("scheduled", "awaiting results")),
    ("nicotine", "lifestyle", "Have you used nicotine in the past year?", "Days of use in the past month", 10, "rated", ("inhaled", "other")),
    ("alcohol", "lifestyle", "Do you regularly consume alcohol?", "Typical units per week", 22, "rated", ("weekly", "occasional")),
    ("aviation", "lifestyle", "Do you participate in private aviation?", "Annual flights", 12, "refer", ("passenger", "pilot")),
    ("heights", "occupation", "Do you regularly work at height?", "Typical working height in metres", 10, "refer", ("indoors", "outdoors")),
    ("shift", "occupation", "Do you routinely work overnight?", "Night shifts per month", 16, "rated", ("fixed", "rotating")),
    ("foreign_travel", "travel", "Do you expect extended international travel?", "Expected days abroad", 80, "refer", ("work", "personal")),
    ("residence", "travel", "Do you expect to change country of residence?", "Months until relocation", 8, "refer", ("permanent", "temporary")),
    ("cover_ratio", "financial", "Is the cover request above your normal planning range?", "Requested cover as a multiple of income", 18, "refer", ("personal", "business")),
    ("replacement", "financial", "Will the new policy replace existing cover?", "Existing policies affected", 3, "refer", ("partial", "full")),
    ("eligibility", "eligibility", "Will cover extend past the indicative maximum age?", "Projected age at end of term", 85, "decline", ("protection", "other")),
)


def screen_rule(spec, version=1):
    key, category, prompt, measure, threshold, action, options = spec
    gate = Question(key=f"{key}_gate", text=prompt, kind="boolean")
    quantity = Question(key=f"{key}_measure", text=measure, kind="numeric")
    qualifier = Question(key=f"{key}_qualifier", text="Which description applies?",
                         kind="single", options=options)
    measure_field = quantity.key
    calculation = {}
    next_node = "assess"
    if key == "cover_ratio":
        next_node, measure_field = "calculate", "cover_ratio_pct"
        threshold *= 100
        calculation[next_node] = Node(kind="calculation", calculation=(quantity.key, measure_field, 100),
                                      edges=(Edge(target="assess"),))
    outcome = Outcome(action=action, loading=20 if action == "rated" else 0,
                      reason=key if action == "refer" else None)
    return Rule(key=key, name=key.replace("_", " ").title(), category=category,
                version=version, root="screen", nodes={
        "screen": Node(kind="question", question=gate, edges=(
            Edge(target="measure", when=Predicate(field=gate.key, op="eq", value=True)),
            Edge(target="continue"))),
        "measure": Node(kind="question", question=quantity, edges=(Edge(target="qualifier"),)),
        "qualifier": Node(kind="question", question=qualifier, edges=(Edge(target=next_node),)),
        "assess": Node(kind="condition", edges=(
            Edge(target="trigger", when=Predicate(field=measure_field, op="gte", value=threshold)),
            Edge(target="continue"))),
        "trigger": Node(kind="outcome", outcome=outcome),
        "continue": Node(kind="outcome", outcome=Outcome(action="continue")),
        **calculation,
    })


def description_rule(key, name, category, prompt, labels, trigger, detail, version):
    categories = Question(key=f"{key}_types", text=prompt, kind="multi", options=labels,
                          version=version)
    notes = Question(key=f"{key}_description", text=detail, kind="text")
    return Rule(key=key, name=name, category=category, version=version, root="types", nodes={
        "types": Node(kind="question", question=categories, edges=(Edge(target="route"),)),
        "route": Node(kind="condition", edges=(
            Edge(target="description", when=Predicate(field=categories.key, op="contains", value=trigger)),
            Edge(target="clear"))),
        "description": Node(kind="question", question=notes, edges=(Edge(target="referral"),)),
        "referral": Node(kind="outcome", outcome=Outcome(action="refer", reason=key)),
        "clear": Node(kind="outcome", outcome=Outcome(action="standard")),
    })


def configuration():
    common = tuple(screen_rule(spec) for spec in SCREENS)
    activity = description_rule("activity", "Recreational activity coverage", "lifestyle",
        "Which recreational activities do you do?", ("walking", "swimming", "other"), "other",
        "Describe the other recreational activity.", 1)
    occupation = tuple(description_rule("occupation", "Occupation group", "occupation",
        "Which descriptors apply to your work?", options, "field",
        "Describe your main field duties.", version)
        for version, options in ((1, ("office", "field", "remote")),
                                 (2, ("office", "field", "remote", "hybrid"))))
    split = date(2026, 4, 1)
    return tuple(RuleSet(product=product, version=version,
                         start=date(2026, 1, 1) if version == 1 else split,
                         end=split if version == 1 else None,
                         rules=common + (activity, occupation[version - 1]),
                         activation_conditions={"cover_ratio": Predicate(
                             field="sum_assured", op="gte", value=25000)})
                 for product in (1, 2, 3) for version in (1, 2))
