from typing import Literal
from pydantic import ConfigDict, model_validator

from facade_dspy.contracts.schema import ArticleType, ProfileRole, Record


class RailEnds(Record):
    x0: tuple[float | None, float | None] | None
    x1: tuple[float | None, float | None] | None


class RailEndRules(Record):
    x0: tuple[str | None, str | None] | None
    x1: tuple[str | None, str | None] | None


class UnknownRailEndRule(Record):
    unknown_end: str


class ArticleTableRow(Record):
    model_config = ConfigDict(json_schema_extra={
        'if': {'properties': {'profile_id': {'type': 'null'}}},
        'then': {'properties': {'profile_role': {'const': 'fixation_point'}}},
    })
    profile_id: str | None
    profile_role: ProfileRole
    article_type: ArticleType | None
    rail: str | None
    condition: str | None
    depth: float | None
    edge_spacing: RailEnds | None
    spacing: float | None
    spacing_bound: Literal['exact', 'max', 'min'] | None
    quantity: int | None
    quantity_bound: Literal['exact', 'min', 'max'] | None
    quantity_per: str | None
    quantity_source: Literal['explicit', 'derived', 'rule'] | None
    material: str | None
    finish: str | None
    color: str | None
    edge_spacing_rule: RailEndRules | UnknownRailEndRule | None
    spacing_rule: str | None
    spacing_span_rule: str | None
    quantity_rule: str | None
    conflicts: list[str]
    pages: list[int]
    evidence: list[str]

    @model_validator(mode='after')
    def numbered_except_fixation_points(self):
        if self.profile_id is None and self.profile_role != 'fixation_point':
            raise ValueError('profile_id is required except for fixation_point')
        return self


class ArticleTable(Record):
    catalogue: str
    articles: list[ArticleTableRow]
