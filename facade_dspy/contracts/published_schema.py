"""The two published deliverables: what is printed in the catalogue for each article and each assembly.

Values are text as printed (a number with its unit and bound, or a rule such as 'd/2'). Conflicts, missing
fields and evidence are not part of them: they go to questions.json for the reviewer.
"""

from pydantic import Field

from facade_dspy.contracts.schema import ArticleType, Record, SystemType


class Placement(Record):
    """Where and how a piece is placed: one per rail and printed condition."""

    rail: str | None = Field(description='Rail as printed, e.g. top, left; null when the value is for any rail.')
    condition: str | None = Field(description='Printed condition, e.g. the glazing type.')
    edge_spacing: str | None = Field(description='Rail end to the centre of the first piece, e.g. "100-150 mm".')
    offset: str | None = Field(
        default=None, description='Printed offset of the dimension line the edge_spacing runs to, e.g. "30 mm".'
    )
    spacing: str | None = Field(description='Centre-to-centre spacing, e.g. "max 300 mm" or a printed symbol "d".')
    spacing_span: str | None = Field(description='Printed repeat span, e.g. "n.d".')
    quantity: str | None = Field(
        description='As printed: a count ("2 per transom") or a printed rule; null when not printed. Never computed.'
    )


class Article(Record):
    profile_id: str | None = Field(description='Article ID as printed; null only for a part printed without one.')
    name: str | None = Field(description='Name or description as printed.')
    article_type: ArticleType | None = Field(description='bar, piece or parameter as printed; null when not settled.')
    depth: str | None
    constraint: str | None = Field(description='Printed size that is not the depth, e.g. a gasket "6-7 mm".')
    material: str | None
    finish: str | None
    color: str | None
    placements: list[Placement] = Field(description='Pieces only.')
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
