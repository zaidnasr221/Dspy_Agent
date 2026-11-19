from typing import Literal
from pydantic import ConfigDict, Field, model_validator

from facade_dspy.contracts.schema import ArticleType, Record

# One Literal for every bound field: two Literals with the same values in another order are the same
# type to typing's cache, so their order in the JSON Schema would depend on the Python version.
Bound = Literal['exact', 'min', 'max', 'approx']


class RailEnds(Record):
    x0: tuple[float | None, float | None] | None
    x1: tuple[float | None, float | None] | None


class RailEndRules(Record):
    x0: tuple[str | None, str | None] | None
    x1: tuple[str | None, str | None] | None


class ArticleTableRow(Record):
    model_config = ConfigDict(
        json_schema_extra={
            'if': {'properties': {'profile_id': {'type': 'null'}}},
            'then': {'properties': {'profile_role': {'const': 'fixation_point'}}},
        }
    )
    profile_id: str | None
    profile_role: str = Field(
        description='A role from knowledge/classes.json; a part with no class has its printed name; other when nothing printed names it.'
    )
    article_type: ArticleType | None
    rail: str | None
    condition: str | None
    depth: float | None
    depth_bound: Literal['approx'] | None = None
    constraint: float | tuple[float, float] | None = None
    edge_spacing: RailEnds | None
    edge_spacing_bound: dict[Literal['x0', 'x1'], Literal['approx']] | None = None
    # Rail ends whose end-to-centre result was negative and made positive (#179): the reading needs review.
    edge_spacing_abs_corrected: list[Literal['x0', 'x1']] | None = None
    spacing: float | None
    spacing_bound: Bound | None
    quantity: int | None
    quantity_bound: Bound | None
    quantity_per: str | None
    quantity_source: Literal['explicit', 'derived', 'rule'] | None
    material: str | None
    finish: str | None
    color: str | None
    edge_spacing_rule: RailEndRules | None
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


class SymbolDefinition(Record):
    """What a printed symbol (e.g. a spacing written as a letter) means, copied verbatim from the pages
    that define it. Nothing is computed: values are the printed options."""

    symbol: str
    used_on_pages: list[int]
    defined_on_pages: list[int]
    definition: list[str]
    formulas: list[str]
    printed_values: list[str]
    related_notes: list[str]


class ArticleTable(Record):
    catalogue: str
    articles: list[ArticleTableRow]
    symbol_definitions: list[SymbolDefinition] = []
