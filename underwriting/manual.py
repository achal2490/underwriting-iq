"""Offline simulator. Runtime investigation tools consume final decisions only."""
from random import Random


def manual_outcome(rng: Random, reasons: set[str], answers: dict):
    if rng.random() < .075:
        return None
    standard, rated, decline, postpone = 50, 28, 12, 10
    if reasons == {"activity"} and answers.get("activity_description") == "guided hill walking":
        standard, rated, decline, postpone = 98, 1, 0, 1
    elif reasons == {"occupation"} and answers.get("occupation_description") == "ground-level inventory checks":
        standard, rated, decline, postpone = 95, 4, 0, 1
    elif len(reasons) > 1:
        standard, rated, decline, postpone = 28, 38, 18, 16
    elif reasons & {"cardiac", "neurology", "diabetes"}:
        standard, rated, decline, postpone = 20, 36, 24, 20
    decision = rng.choices(("standard", "rated", "decline", "postpone"),
                           (standard, rated, decline, postpone))[0]
    return decision, rng.choice((15, 25, 40, 60)) if decision == "rated" else 0, rng.randint(1, 12)
