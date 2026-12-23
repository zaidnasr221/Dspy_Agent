"""The two published deliverables: what is printed in the catalogue for each article and each assembly.

A value is a number in mm (or degrees), a range [min, max], or text where the catalogue prints a rule ('d/2') or a
condition. Conflicts, missing fields and evidence are not part of them: they go to questions.json for the reviewer.
"""

from pydantic import Field

from typing import Literal

from cwc_catalogue.contracts.schema import Record, SystemType

# A value as found (engineer): a number in mm, [min, max] with a missing limit null, or text as printed (a rule
# such as 'd', an approximate value, a value with its printed condition).
Size = int | float | list[int | float | None] | str
# A size printed for the two directions of a shape, the page naming them: each a number or [min, max] in mm.
WidthHeight = dict[Literal['width', 'height'], int | float | list[int | float | None]]
# End-to-centre per rail end, always a range [min, max]; a limit is a number in mm or a printed rule.
Edge = dict[Literal['x0', 'x1'], list[int | float | str | None] | None]
Count = int | float | list[int | float | None] | str

class Placement(Record):
    """Where and how an article is placed: one per detail, rail and printed condition."""

    page: int | None = Field(description='PDF page of the detail; null for a value printed for the article as a whole.')
    detail: str | None = Field(description='Title of the detail as printed.')
    rail: str | None = Field(description='Rail as printed, e.g. top, left; null when the value is for any rail.')
    condition: str | None = Field(description='Printed condition, e.g. the glazing type.')
    edge_spacing: Edge | None = Field(
        description='End-to-centre (E/C) per rail end, always a range [min, max]: rail end to the centre of the first '
        'piece, the printed offset added, e.g. {"x0": [130, 180], "x1": [100, "d/2"]}; a limit is a number in mm or '
        'a printed rule, a missing limit null; an end printed alone holds for both.'
    )
    spacing: Size | None = Field(description='Centre-to-centre spacing, e.g. [null, 300] (max 300) or a printed "d".')
    quantity: int | float | list[int | float | None] | str | None = Field(
        description='As printed in the catalogue: a count (2) or a range [2, 4]; null when none is printed (a printed '
        'rule is the article\'s other.quantity_rule).'
    )

class Article(Record):
    profile_id: str | None = Field(description='Article ID as printed; null only for a part printed without one.')
    printed_role: str | None = Field(
        description='The name as printed in the article table, else on a profile sheet; null when neither prints one.'
    )
    profile_role: str | None = Field(description='The class of the part; set by the classification service, else null.')
    depth: Size | None = Field(
        description="The piece's size along the rail in mm: as printed, else 2 x |edge offset|; null when neither."
    )
    constraint: Size | WidthHeight | None = Field(
        description='A size printed on the part that limits its use: 5, [6, 13], 8 (Ø8); a width and a height the '
        'page names as {"width": 12, "height": [6, 10]}; two sizes printed with no names as printed, "12 x 8 mm".'
    )
    infill_constraint: list[int | float | str] | None = Field(
        description='The infill (glass or panel) thicknesses the part is used with, from a selection table, each as '
        'printed: 6, 34.76, "9 (44.2)"; when no such table names the part, the glass thickness a drawing prints '
        'for it, else null.'
    )
    constraint_angle: Size | None = Field(
        description='An angle in degrees printed on the part that limits its use, in a table or on a profile sheet: '
        '90, [0, 15], or the angles of one page as text "90° | 135°".'
    )
    edge_spacing: Edge | list[Edge] | None = Field(
        description='End-to-centre (E/C) from a rail end (x0, x1) to the centre of the nearest piece, the offset of a '
        'dimension line added: one value, or the different values of the placements; rail and condition are there.'
    )
    spacing: Size | None = Field(
        description='Centre-to-centre spacing between neighbouring pieces on a rail: one value, or the different '
        'values of the placements as text joined "a | b".'
    )
    quantity: Count | None = Field(
        description='The printed count: one value ([min, max] for a printed range), or the different values of the '
        'placements as text joined "a | b", each with what it is per ("2 per side | 4 per transom"); null when no '
        'count is printed (a printed rule is other.quantity_rule).'
    )
    material: str | None
    finish: str | None
    color: str | None
    placements: list[Placement] = Field(description='The same values by page, detail, rail and condition.')
    other: dict[str, str | dict[str, int | float]] = Field(
        description='Any other printed value, by name; a section size width x height as {"width": .., "height": ..}.'
    )
    pages: list[int] = Field(description='Physical PDF pages where the article appears, sorted.')

class Participant(Record):
    profile_id: str | None = Field(description='Article ID; null for a part printed without one.')
    name: str | None = Field(description='Printed name when there is no article ID.')
    role: str

class Assembly(Record):
    relation: str = Field(
        description='clamped, bonded, fixed, supported, movement, insertion, sealed, composed, used_with or "other: ...".'
    )
    participants: list[Participant]
    fastener: str | None = Field(description="Fastener article or type; only for 'fixed'.")
    note: str | None = Field(description='Printed condition of the relation.')

class AnglePart(Record):
    profile_id: str | None = Field(description='Article ID; null for a part printed without one.')
    name: str | None = Field(description='Printed name when there is no article ID.')

class Angle(Record):
    value: Size = Field(description='The printed angle in degrees: 90, [0, 15], or text as printed.')
    between: list[AnglePart] | None = Field(
        description='The two parts its arms reach; null for an angle of the whole detail.'
    )

class Detail(Record):
    page: int
    detail_id: str
    detail_title: str | None = Field(description='Title of the detail as printed.')
    view_type: str | None
    position: str | None = Field(description='Mullion, Transom ... when printed or clearly shown.')
    system: SystemType | None
    relations: list[Assembly]
    assembly_constraint_angle: list[Angle] = Field(description='Every angle printed in the detail.')

class ArticleDB(Record):
    catalogue: str
    articles: list[Article]

class RelationDB(Record):
    catalogue: str
    details: list[Detail] = Field(description='By page, then detail: its system, relations and angles.')
