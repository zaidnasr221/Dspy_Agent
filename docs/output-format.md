# Output format

A run publishes four files under `<run-id>/data/`. The JSON Schemas of the two deliverables are in
`schemas/` (generated from `contracts/published_schema.py`).

| File | For |
|---|---|
| `article_db.json` | One record per printed `profile_id`. |
| `assembly_db.json` | One record per verified relation with at least one numbered part. |
| `questions.json` | What the reviewer must answer: conflicts, missing fields, zero values, open model questions. |
| `references.json` | Every place each `profile_id` was read. |

Everything under `data/internal/` is intermediate (the full records the deliverables come from, with evidence).

## Values

Every value is **as found** in the catalogue, in mm:

| Printed | Published |
|---|---|
| `5 mm`, `0.5 cm`, `Ø8` | `5`, `5`, `8` |
| `6-7 mm` | `[6, 7]` |
| `max 300 mm` / `min 130 mm` | `[null, 300]` / `[130, null]` |
| `approx 150 mm` | `"approx 150 mm"` (text) |
| `d`, `n.d`, `L - 92` (a rule) | `"d"`, `"n.d"`, `"L - 92"` (text) |
| `5 mm (for 6mm glass)` | `"5 mm (for 6mm glass)"` (text with its condition) |
| `-12` | `12` (every number is positive; signs are used only in calculations) |

## article_db.json

```json
{
  "profile_id": "LA026",
  "printed_role": "SGU insert",
  "depth": 60,
  "constraint": null,
  "material": null, "finish": null, "color": "Black",
  "placements": [
    {"page": 23, "detail": "SINGLE GLAZING", "rail": "top", "condition": "SINGLE GLAZING", "constraint": null,
     "edge_spacing": {"x0": [130, 180], "x1": [130, 180]},
     "spacing": "d", "spacing_span": "n.d", "quantity": null, "quantity_basis": null},
    {"page": null, "detail": null, "rail": null, "condition": "SINGLE GLAZING; for each side", "constraint": null,
     "edge_spacing": null, "spacing": null, "spacing_span": null,
     "quantity": [2, null], "quantity_basis": "side"}
  ],
  "other": {"infill_mm": "6mm glass or composite sh. mm | 8 mm", "length": "50 mm"},
  "pages": [22, 23, 24, 25]
}
```

| Field | Meaning |
|---|---|
| `profile_id` | The article ID exactly as printed (a string). A part with no printed ID has no record. |
| `printed_role` | The name printed in the article table, else on a single-component (profile) page; never a drawing label. `null` when neither prints one. Names printed on one page are joined `a \| b`. |
| `depth` | The piece's size along the rail: a depth printed as a depth ("Depth 50 mm"), else 2 × \|edge offset\|, else `null`. |
| `constraint` | A size printed on the part that limits its use: a gasket's `5` or `[6, 7]`, `Ø8` → `8`. When the details print different sizes, each placement carries its own. |
| `material`, `finish`, `color` | As printed; several printed names are joined `EPDM \| rubber`. |
| `placements` | One per detail, rail and printed condition. `edge_spacing` is end-to-centre (E/C) per rail end (`x0`, `x1`), the printed offset added; an end printed alone holds for both. `spacing` is centre to centre. `spacing_span` is the printed repeat span. `quantity` is a printed count with its `quantity_basis` (`2` per `transom`), or a printed rule as text. |
| `other` | Every other printed value, by name; lengths in mm. Values that differ on one page (rows of one table) are joined `a \| b`. |
| `pages` | PDF pages where the article appears. |

## assembly_db.json

```json
{
  "relation": "insertion",
  "participants": [
    {"profile_id": "LA024", "name": null, "role": "inserted_part"},
    {"profile_id": null, "name": "secondary sealant of the IGU", "role": "host"}
  ],
  "fastener": null,
  "system": "SG",
  "page": 22,
  "note": "before the silicone curing"
}
```

- `relation`: `clamped`, `bonded`, `fixed`, `supported`, `movement`, `insertion` or `other: <clarification>`.
- A part without a printed ID appears only inside a relation, by its printed name (or the drawn kind, e.g.
  "glass"). A relation is published when at least one part has an ID.
- `fastener` only for `fixed`.
- `system`: `CC` when the detail shows a pressure plate or cover cap, else `SG`.

## questions.json

```json
{"category": "conflict", "message": "SG011: printed_role: Central gasket (p25) | Central gasket for wet finishing (p58)",
 "provenance": {"pdf_page": 25}}
```

Main categories: `conflict` (one field, two values on two pages), `missing_information` (fields not printed),
`zero_value` (a calculation gave 0), `article_variant_unresolved`, `unresolved_reference`, and the model's open
questions about a page.

## references.json

```json
{"profile_id": "411406", "references": [
  {"page": 23, "detail": "Reducer between toggles on mullion nose", "view": "assembly_orthographic", "label": "411406"},
  {"page": 25, "detail": "PROFILES", "view": "table", "label": "Reducer 411406"}
]}
```

## answers.json (written by the reviewer)

Put `answers.json` in the results folder (beside `publication.json`). On the next run (a replay is enough),
each answer fills its field and the questions about that field of that article are closed.

```json
[
  {"profile_id": "JM010", "field": "constraint", "value": 6},
  {"profile_id": "SG011", "field": "printed_role", "value": "Central gasket"},
  {"profile_id": "LA025", "field": "spacing", "value": [null, 300], "page": 23, "rail": "top"}
]
```

With `page` and/or `rail`, the answer sets that field in the matching placements; without them, it sets the
article's field (or an `other` value). A `--reuse` run carries the reused folder's `answers.json` along.
