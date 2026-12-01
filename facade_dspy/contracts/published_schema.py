"""The two published deliverables: what is printed in the catalogue for each article and each assembly.

Values are text as printed (a number with its unit and bound, or a rule such as 'd/2'). Conflicts, missing
fields and evidence are not part of them: they go to questions.json for the reviewer.
"""

from pydantic import Field

from typing import Literal

from facade_dspy.contracts.schema import Record, SystemType

# A value as found (engineer): a number in mm, [min, max] with a missing limit null, or text as printed (a rule
# such as 'd', an approximate value, a value with its printed condition).
Size = int | float | list[int | float | None] | str
# End-to-centre per rail end, always a range [min, max]; a limit is a number in mm or a printed rule.
Edge = dict[Literal['x0', 'x1'], list[int | float | str | None] | None]
Count = int | float | list[int | float | None] | str

class Placement(Record):
    """Where and how an article is placed: one per detail, rail and printed condition."""

    page: int | None = Field(description='PDF page of the detail; null for a value printed for the article as a whole.')
    detail: str | None = Field(description='Title of the detail as printed.')
    rail: str | None = Field(description='Rail as printed, e.g. top, left; null when the value is for any rail.')
    condition: str | None = Field(description='Printed condition, e.g. the glazing type.')
    constraint: Size | None = Field(
        description="This detail's printed size, when the details print different sizes; else the article's constraint."
    )
    edge_spacing: Edge | None = Field(
        description='End-to-centre (E/C) per rail end, always a range [min, max]: rail end to the centre of the first '
        'piece, the printed offset added, e.g. {"x0": [130, 180], "x1": [100, "d/2"]}; a limit is a number in mm or '
        'a printed rule, a missing limit null; an end printed alone holds for both.'
    )
    spacing: Size | None = Field(description='Centre-to-centre spacing, e.g. [null, 300] (max 300) or a printed "d".')
    spacing_span: str | None = Field(description='Printed repeat span, e.g. "n.d".')
    quantity: int | float | list[int | float | None] | str | None = Field(
        description='As printed in the catalogue: a count (2) or a printed rule; null when none is printed.'
    )
    quantity_basis: str | None = Field(description='What the count is per, as printed: side, transom, panel ...')

class Article(Record):
    profile_id: str | None = Field(description='Article ID as printed; null only for a part printed without one.')
    printed_role: str | None = Field(
        description='The name as printed in the article table, else on a profile sheet; null when neither prints one.'
    )
    profile_role: str | None = Field(description='The class of the part; set by the classification service, else null.')
    depth: Size | None = Field(
        description="The piece's size along the rail in mm: as printed, else 2 x |edge offset|; null when neither."
    )
    constraint: Size | None = Field(description='A size printed on the part that limits its use: 5, [6, 13], 8 (Ø8).')
    edge_spacing: Edge | list[Edge] | None = Field(
        description='End-to-centre (E/C) from a rail end (x0, x1) to the centre of the nearest piece, the offset of a '
        'dimension line added: one value, or the different values of the placements; rail and condition are there.'
    )
    spacing: Size | None = Field(
        description='Centre-to-centre spacing between neighbouring pieces on a rail: one value, or the different '
        'values of the placements as text joined "a | b".'
    )
    quantity: Count | list[Count] | None = Field(
        description='The printed count or rule: one value, or the different values of the placements.'
    )
    quantity_basis: str | list[str | None] | None = Field(
        description='What the count is per (side, transom, ...), in the order of quantity when it is a list.'
    )
    material: str | None
    finish: str | None
    color: str | None
    placements: list[Placement] = Field(description='The same values by page, detail, rail and condition.')
    other: dict[str, str] = Field(description='Any other printed value, by name.')
    pages: list[int] = Field(description='Physical PDF pages where the article appears, sorted.')

class Participant(Record):
    profile_id: str | None = Field(description='Article ID; null for a part printed without one.')
    name: str | None = Field(description='Printed name when there is no article ID.')
    role: str

class Assembly(Record):
    relation: str = Field(description='clamped, bonded, fixed, supported, movement, insertion or "other: ...".')
    participants: list[Participant]
    fastener: str | None = Field(description="Fastener article or type; only for 'fixed'.")
    system: SystemType | None
    page: int
    note: str | None = Field(description='Printed condition, position or sequence of the relation.')

class ArticleDB(Record):
    catalogue: str
    articles: list[Article]

class AssemblyDB(Record):
    catalogue: str
    assemblies: list[Assembly]
