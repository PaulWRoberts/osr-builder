"""Hiring tables for retainers (DPB p134, Applicants: Adventurers).

A pack's optional ``retainers.yaml``: an applicant is of the dominant kindred
(the pack's default race) on ``dominant_chance``-in-``dominant_die``, else
rolled on the ``kindred_die`` table; their class is rolled on their kindred's
``class_die`` row. Weights are the number of faces a result spans (a d12 1-3
is weight 3). The loader checks each table's weights sum to its die and every
id names a race or class (``aose/data/loader.py``).
"""
from pydantic import BaseModel, ConfigDict, PositiveInt


class WeightedRace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    race: str
    weight: PositiveInt


class WeightedClass(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: str
    weight: PositiveInt


class HiringTables(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: str
    dominant_chance: int = 4
    dominant_die: PositiveInt = 6
    kindred_die: PositiveInt
    kindred: list[WeightedRace]
    class_die: PositiveInt
    classes_by_kindred: dict[str, list[WeightedClass]]
