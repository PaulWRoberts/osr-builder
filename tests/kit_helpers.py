"""Shared helpers for the starting-kit tests."""
from aose.engine import quick_equipment as qe
from aose.models import CharacterSpec, RuleSet


class Dice:
    """A stand-in RNG: each die shows the next value given."""
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


def part(step, **tables):
    return qe.KitPart(key=f"test.{step.id}", step=step, tables=tables)


def kit_spec(**rules):
    return CharacterSpec(name="K", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", classes=[{"class_id": "fighter"}], alignment="neutral",
                         ruleset=RuleSet(**rules))
