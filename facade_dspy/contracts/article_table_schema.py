from typing import Literal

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
    profile_id: str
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
    quantity_rule: str | None
    conflicts: list[str]
    pages: list[int]


class ArticleTable(Record):
    catalogue: str
    articles: list[ArticleTableRow]
