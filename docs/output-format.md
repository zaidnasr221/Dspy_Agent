# Output format

A run publishes four files under `<run-id>/data/`. The JSON Schemas of the two deliverables are in
`schemas/` (generated from `contracts/published_schema.py`).

| File | For |
|---|---|
| `article_db.json` | One record per printed `profile_id`. |
| `relation_db.json` | One record per detail, by page: its system, its relations (ID with ID, ID with name, or name with name when every part is named in print), and its printed angles. |
| `questions.json` | What the reviewer must answer: conflicts, missing fields, zero values, open model questions. |
| `references.json` | Every place each `profile_id` was read. |

Everything under `data/internal/` is intermediate (with `CWC_INTERMEDIATE_FILES=1`, also the full records the deliverables
come from, with evidence). `coverage.json`, beside `data/`, says what the run covers: pages read and missing, 3D views not
read, scanned pages checked by OCR, relations still without their check (`relations_not_checked`), and whether the two
databases could be built (status `deliverables_failed` when not).

## Values

Every value is **as found** in the catalogue, in mm. Every text is lowercase (one word is never two values);
`profile_id` stays exactly as printed.

| Printed | Published |
|---|---|
| `5 mm`, `0.5 cm`, `Ø8` | `5`, `5`, `8` |
| `6-7 mm` | `[6, 7]` |
| `max 300 mm` / `min 130 mm` | `[null, 300]` / `[130, null]` |
| `12-15 mm` printed as one text | `[12, 15]` |
| `approx 150 mm` | `"approx 150 mm"` (text) |
| `d`, `n.d`, `L - 92` (a rule) | `"d"`, `"n.d"`, `"L - 92"` (text) |
| `5 mm (for 6mm glass)` | `"5 mm (for 6mm glass)"` (text with its condition) |
| `-12` | `12` (every number is positive; signs are used only in calculations) |
| `20 x 16` (a section size, in `other`) | `{"width": 20, "height": 16}` |

## article_db.json

Every article has the same fields in the same order; a field not printed is `null`. The values that matter come
first; `placements` holds where each value is placed (page, detail, rail, condition), for tools that draw
conclusions from it.

```json
{
  "profile_id": "A100",
  "printed_role": "sgu insert",
  "profile_role": null,
  "depth": 60,
  "constraint": null,
  "infill_constraint": [6, 8],
  "constraint_angle": null,
  "edge_spacing": [{"x0": [70, "d/2 - 30"], "x1": [130, "d/2 + 30"]}, {"x0": [130, 180], "x1": [130, 180]}],
  "spacing": "d",
  "quantity": [2, null],
  "material": null, "finish": null, "color": "black",
  "placements": [
    {"page": 23, "detail": "single glazing", "rail": "top", "condition": "single glazing",
     "edge_spacing": {"x0": [130, 180], "x1": [130, 180]},
     "spacing": "d", "quantity": null}
  ],
  "other": {"quantity_basis": "side", "length": "50 mm",
            "quantity_rule": "as per toggle distribution"},
  "pages": [22, 23, 24, 25]
}
```

| Field | Meaning |
|---|---|
| `profile_id` | The article ID exactly as printed (a string). A part with no printed ID has no record. A variant keeps its printed size in its ID (`A100-4.5`: the article printed for that size, rule 3.3); this is the printed ID, not a size field. |
| `printed_role` | The name printed in the article table (its row's name, else the name of its column when that is the name of the part, "Inner gasket"), else on a single-component (profile) page; never a drawing label. `null` when neither prints one. Names printed on one page are joined `a \| b`. |
| `profile_role` | The class of the part: `null` here, set by the classification service. |
| `depth` | The piece's size along the rail: a depth printed as a depth ("Depth 50 mm") or as the piece's length along the rail ("100 mm long", "L=50mm"), else 2 × \|edge offset\| (a printed offset only), else `null`. |
| `constraint` | A size printed on the part that limits its use: `5`, `[6, 7]`, `Ø8` → `8`. From the article table, else a single-component (profile) page; from an assembly drawing only when neither prints one. A size the reader named in other words (`nominal_gasket_size`, `section_height`, `width`, `thickness`) counts too; a size left in `other` equal to it or inside its range is dropped. The size printed beside the drawn shape (`7-9` beside a gasket) comes first; the size in the name (`(8mm)`) only when none is printed beside it. A profile page's size inside the table's range agrees with it; another size is a question. Sizes printed on one page (rows of one table) are all kept, `"16.5 mm \| 20.5 mm"`. Two sizes of the shape: a width and a height the page names (W / H, or a horizontal and a vertical dimension) are `{"width": 12, "height": [6, 10]}`; two sizes printed `12 x 8` with no names stay as printed, `"12 x 8 mm"`. The same two sizes either way round, or a size or range agreeing with one of them, raise no question, and the more precise reading is kept. |
| `infill_constraint` | The infill (glass or panel) thicknesses the part is used with, from a selection table by infill or glass thickness: each row's value, as printed (`6`, `34.76`, `"9 (44.2)"`, a printed range `[6, 8]`), each once, from every table and page that names the part (never a conflict); a thickness a drawing prints for the part is looked up there (another one is a question), and is the value only when no such table names the part. Only a value holding a number is an infill: `infill_type: glass` stays in `other`. The nominal space printed beside it is not a constraint (it stays in `other`). |
| `constraint_angle` | An angle printed on the part that limits its use, in degrees: `90`, `[0, 15]`, or the angles of one page as text `"90° \| 135°"`; a tolerance or a list of allowed angles as printed, `"180±10°"`, `"10° 15° 22° (24°)"`. Chosen like `constraint`: from the article table, else a profile page, never from an assembly drawing alone; the angle beside the drawn shape first, the angle in the name agrees with it or is a question; a value inside an agreeing range gives the range. |
| `edge_spacing` | End-to-centre (E/C) from a rail end to the centre of the nearest piece, the offset of a dimension line added. Per end, always a range `[min, max]`; a limit is a number in mm or a printed rule (`[100, "d/2"]`); an end printed alone holds for both. One value, or the list of the different values of the placements. |
| `spacing` | Centre-to-centre spacing between neighbouring pieces on a rail. One value, or the different values as text `"max 300 mm \| max 400 mm"`. |
| `quantity` | A printed count (`2`, a range `[2, 4]`, also when printed as text "2-4"). One value, or the different values as text, each with what it is per: `"2 per side \| 4 per transom"`. What a single count is per (`side`, `transom`), when printed, is `other.quantity_basis`; a printed rule ("as per grids") is `other.quantity_rule` and the quantity stays `null`, with no question. |
| `material`, `finish`, `color` | As printed, in source order like every field (table first; same level that disagrees: `null` with a question); names printed on one page are joined `epdm \| rubber`. |
| `placements` | One per detail, rail and printed condition: `edge_spacing`, `spacing`, `quantity`. |
| `other` | Every other printed value, by name (a value printed under two names, or a main field's value again, is kept once); lengths in mm, a number printed with no unit in the catalogue's unit; two columns of a table told apart only by letter case, with different units (`A` in cm2, `a` in mm), are named with their unit (`a_cm2`, `a_mm`); a cell holding only dashes prints nothing; a section size width × height as `{"width": 20, "height": 16}`. `alternative` is the article printed as this one's alternative (`A or B`), as printed; `system_variant` the other system or variant a bracketed number belongs to; `note` and `packing_unit` what a legend symbol beside the number says. Values that differ on one page (rows of one table) are joined `a \| b`; values of the same source on two pages are left out, with a question. |
| `pages` | PDF pages where the article appears. |

## relation_db.json

```json
{
  "catalogue": "...",
  "details": [
    {
      "page": 22,
      "detail_id": "detail:...",
      "detail_title": "toggle on mullion nose",
      "view_type": "assembly_section_2d",
      "position": "mullion",
      "system": "SG",
      "relations": [
        {
          "relation": "insertion",
          "participants": [
            {"profile_id": "A101", "name": null, "role": "inserted_part"},
            {"profile_id": null, "name": "secondary sealant of the IGU", "role": "host"}
          ],
          "fastener": null,
          "note": "before the silicone curing"
        }
      ],
      "assembly_constraint_angle": [
        {"value": 90, "between": [{"profile_id": "M1", "name": null}, {"profile_id": "T1", "name": null}]},
        {"value": [90, 180], "between": null}
      ]
    }
  ]
}
```

- One record per detail with a published relation or a printed angle, by page.
- `system`: `CC` when the detail shows a pressure plate or cover cap; `semi-SG` when it also shows structural silicone; else `SG`.
- `relation`: `clamped`, `bonded`, `fixed`, `supported`, `movement`, `insertion`, `sealed` (a gasket or seal pressed
  against a part), `composed` (a composite article and the articles it is made of), `used_with` (parts printed as
  used together, e.g. a table row; its condition in `note`) or `other: <clarification>`.
- A part without a printed ID appears only inside a relation or an angle, by its printed name (or the drawn kind,
  e.g. "glass"). A relation is published when at least one part has an ID, or when every part is named in print
  (or is the infill) and the relation is not a drawn `other` / bare contact. The same relation read twice on one
  page (two views of one joint) is published once, in its first detail.
- `fastener` only for `fixed`.
- `assembly_constraint_angle`: every angle printed in the drawing, in degrees (a number, `[min, max]`, or text as
  printed). `between` is the two parts its arms reach, or `null` for an angle of the whole detail (printed as a
  note or title, or an arm on a centre line, grid line or the outline). The same value printed between two other
  parts is its own angle.

## questions.json

```json
{"category": "conflict", "message": "SG011: printed_role: Central gasket (p25) | Central gasket for wet finishing (p58)",
 "provenance": {"pdf_page": 25}}
```

Main categories: `conflict` (one field, two values on two pages), `missing_information` (fields not printed),
`unresolved` (what the pipeline could not settle, as its notes say: "fastener not identified", "spacing rail or
unit unresolved"), `zero_value` (a calculation gave 0), `scan_article_check` (an article number of a scanned page that a second reading by OCR does not confirm, or one it finds that was not read), `article_variant_unresolved`, `unresolved_reference`, and
the model's open questions about a page.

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
  {"profile_id": "A102", "field": "spacing", "value": [null, 300], "page": 23, "rail": "top"}
]
```

With `page` and/or `rail`, the answer sets that field in the matching placements; without them, it sets the
article's field (or an `other` value). A `--reuse` run carries the reused folder's `answers.json` along.
