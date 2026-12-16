# ADR 0001: Rules for the Classification-data service

- **Status:** accepted
- **Date:** 2026-11-30 (rules stated 2026-11-25, "Stated rules for cls-data dated 11.25.26")
- **Branch:** `New_relationships`

## Context

The service reads curtain-wall catalogues (tables, single-component profile pages, assembly details) and
publishes two deliverables keyed by `profile_id`: `article_db.json` and `relation_db.json`. The same value is
often printed several times, in different units, on different kinds of page, and sometimes differently. These
rules fix how values are read, chosen and published, so the output is predictable and every choice can be
reviewed.

## Decision

### 1. Units

| Rule | Implementation |
|---|---|
| 1.1 The catalogue's base unit is read from its intro pages ("all dimensions in mm"); every value follows it unless stated otherwise; mm when none is printed. | The first pages' native or OCR text is matched against `knowledge/catalogue_unit.json`; the unit is recorded in `data/internal/catalogue_unit.json`. |
| 1.2 Every value is converted to mm in the output. | Every length field (`knowledge/printed_size.json`: the size and length properties, plus depth, edge_spacing, spacing) is in mm: a printed unit is converted, a number without a unit takes the catalogue unit, an offset without its own unit takes its value's. Other units (g/m, cm⁴, degrees), counts and codes stay as printed. |
| 1.3 Every number in the output is positive; signs are used only inside calculations (offset direction). | abs() on every published number. |
| 1.4 A calculation that gives 0 is kept, with a question. | `zero_value` question for depth, E/C after its offset, and converted values. |

### 2. Sources

| Rule | Implementation |
|---|---|
| 2.1 Order veto: tables → single component → assembly component → else. On a conflict, the higher source wins, with a question. | Applied inside a detail (`assembly._pick`) and across the catalogue (`deliverables._merge`). Two different values from the **same** level on two pages: `null`, with a question (no source wins), also when one page prints several values (2026-12-08). A lower source printing another value on the same page is a question too; the higher source's value is kept (2026-12-08). The pages are those the values are printed on (their evidence), not the page of the detail that read them. |
| 2.2 IDs match exactly ("A100" is not "A1001"). | IDs are keys; only spacing inside a printed number ("32 466" = "32466") is normalised. A footnote mark is part of the ID. |
| 2.3 Every match of an ID is a reference, in a dedicated JSON. | `data/references.json`: per `profile_id`, every place the model read it (page, detail or table, view, label). |

### 3. Identity

| Rule | Implementation |
|---|---|
| 3.1 `profile_id` is a string. | Schema type `str`; a number returned by the model is converted. |
| 3.2 A part with no printed ID has no article record; it may appear in a relation by its printed name. | A relation with a numbered part is published once verified; the unnumbered part shows its printed name, else the drawn kind ("glass"). A relation with no numbered part (name with name) is published when every part is named in print, or is the infill (glass); it is not sent for verification and passes on the static rules alone; a drawn `other` or bare `contacts` between names is not published (2026-12-13), a printed one is. |
| 3.3 A base ID drawn with a size links to the one variant printed for that size ("A100" + 11.5 → "A100-11.5"). | `articles.link` / `linked_id`: the part is published under the matched variant's ID. |
| 3.4 No variant or several match: linked to the base ID, with a question; never dropped. | `article_variant_unresolved` / `variant not identified` question. |
| 3.5 How an article number is printed (2026-12-10). | A symbol beside the number that a legend or footnote on the page explains is not part of it: its meaning goes to material, finish, color, or `other.note` / `other.packing_unit`; an unexplained mark makes another part (as before). Brackets mean what the legend says: another system or variant is its own part with `other.system_variant` (published); without a legend, a number in brackets after a name is that part's. `A or B`: two parts, each with `other.alternative` (the other's number, as printed), never a relation (no alternative_to predicate, 2026-12-13); `A & B`: two parts; `(not shown)`: never related from the drawing. Text inside a shape is that shape's, unless it names another part with an outline of its own. A circled number is a step, never an article; a phone, fax, P.O. box, DIN / ISO, document or test report number is never an article (`non_article_words`). |
| 3.6 Printed relations outside drawings (2026-12-13, engineer). | A table pairing parts (transom → connector, cleat → mullions) and a part printed for another ('for <number>', 'zu <number>', an end cap with the parts it fits) are relations `other: used with` (explicit text, with the row's condition), published from a table page too. A compatibility matrix (● / x) is no relation: `other.applicability` per article. |

### 4. Role and system type

| Rule | Implementation |
|---|---|
| 4.1 `printed_role`: the name exactly as printed in a table or single component; `null` otherwise; a conflict follows 2.1. | One field per article (replaces `name`). Source: table Description, printed role or label without the number; then the profile page. A drawing label is never used. Case and spacing differences are the same name. |
| 4.1.1 How a printed name is read (2026-12-13). | A name printed in several languages: the English one; with no English, the first as printed; never translated. Without the part's own number. A pictogram-only column header names nothing (`null`). Text naming another part ('for <number>') stays in the name; a size or angle after it is not this part's. A material, finish or color in the name stays there and is also recorded in its field. Stacked labels name the part each one points at. |
| 4.1 `profile_role`: the class mapped from CWC-MASTER-CLS.xlsx (postprocessing). | **Postponed** (see below). |
| 4.2 `system_type` per detail: CC if a pressure plate or cover cap is present, else SG. Semi-SG (2026-12-16): a CC part and structural silicone together. | The model reads CC and semi-SG from the parts (`knowledge/system_profiles.json`): CC for a pressure plate or cover cap; semi-SG when the detail also shows structural silicone (structural silicone, sealant or bond only; a weather-seal silicone does not count); an assembly detail without CC parts is SG; views that are not an assembly (table, single component) are `null`. |
| 4.2.1 Detail metadata (2026-12-13). | The title keeps its section mark or circled number ('A - A: ...'); in several languages the English one. A zoom circle is the same detail (engineer). The key plan's mark gives the position only by its printed name. Page labels such as '44.1' or 'D-15' are read and matched as printed (a plain number keeps the offset inference). |
| 4.3 bar / piece / parameter is cancelled (cancels step 8 of #117); spacing is not limited to pieces. | Removed from the schema, code and prompts. |

### 5. Values

| Rule | Implementation |
|---|---|
| 5.1 Values are stored as found: a number or a range (min, max). | Numbers in mm or `[min, max]`; a single limit is `[null, max]` / `[min, null]`. Approximate values, printed rules (`d`, `L - 92`) and values printed with a condition stay as printed text. |
| 5.2 `edge_spacing` is end-to-centre: the printed value plus the signed offset of the dimension line; no offset on that side: the printed value is the E/C. Stored per end; one end printed holds for both; no end printed holds for both. | `{"x0": [min, max], "x1": [min, max]}`, always a range; a limit is a number in mm or a printed rule (`[100, "d/2"]`, a zero offset dropped); one calculation (`edge_spacing.edge_to_centre`); `as_printed` treats a missing offset as 0 for the E/C only; the offset itself stays unprinted (`null`), so it gives no depth (5.3). |
| 5.3 `depth` is the piece's size along the rail: as printed when stated, else 2 × \|offset\|, else `null`. | Stated = its printed text names it a depth (`knowledge/printed_size.json` `depth_markers`: "depth", "deep", and a piece length "long", "L="). A bare size beside the part ("JM001 9 mm") is its constraint (5.4). Only a printed offset gives a depth (2026-12-08). |
| 5.3.1 The reader marks a depth only by its words (2026-12-13). | The reading records `depth` only when the page prints 'depth' or 'deep' for the value (a profile's printed depth included, engineer); any other depth or size is `printed_size`, so the constraint. A piece's own length along its rail ('100 mm long', `L=50mm`) is its `depth` (engineer, 2026-12-13); a bar or cut length (`(4 m)`, `L - 92`) stays `length`. |
| 5.4 `constraint`: one field for any size printed on the part that limits its use: 5, [6, 13], Ø8 → 8. | Size properties in `knowledge/printed_size.json`. Only a table or a single component gives it, as a number or a range (`"5-7"` is `[5, 7]`); a size read only in an assembly drawing gives it only when no table or single component prints one (2026-12-13; before, it stayed in `other`). In each source, page by page, the size printed beside the drawn shape (`printed_size`, whatever the column header; the reader records it so; older readings' names are `printed_size.json` `beside_shape`) comes first, then a size not read from a printed name, then one in the printed name ("inner glazing gasket (8mm)"; the reader records it as `size_in_name`, also beside a size by the shape). The table wins: a single component's size equal to it, inside its range, or a range holding it agrees (the table's 8 and a profile's 7-9); another one is a question. The name's size against the size beside the shape is the same: it agrees or is a question (2026-12-09). Sizes that agree give the range when one of them is a range (8 and 7-9 give 7-9), else the one size. Two sizes of a shape (2026-12-09): a width and a height the page names are `printed_width` and `printed_height` (`width_in_name`, `height_in_name`), joined as one size `{"width", "height"}`; two sizes printed `a x b` with no names stay as printed, their order unknown. Two sizes agree direction by direction, either way round when the order is unknown; one size agrees with one of them; the more precise reading (named, then ranges) is kept. Sizes that only assembly drawings print raise no question beside a table's or a component's size. Sizes of one page are all kept, `a \| b`; the same sizes printed on each page agree (7.2). |
| 5.4.1 `constraint_angle` and `assembly_constraint_angle`: a printed angle (the number with the degree sign). | Angle properties in `knowledge/printed_angle.json`; an angle is never a length. An article's angle written as text for it (`angle`; an arc on its drawn shape is `drawn_angle`, 5.4.8) or in its printed name (`angle_in_name`), from a table or a profile page, is its `constraint_angle`, chosen like the constraint (2026-12-09). An angle printed in an assembly drawing is the detail's: one record per printed angle, `between` the two parts its arms reach, or null for the whole detail; a part that is not two parts of its detail is dropped with an unresolved note. `relation_db.json` lists each detail with its system, relations and angles. A tolerance (`180±10°`) and a list of allowed angles that are not each one angle (`10° 15° 22° (24°)`) stay as printed and agree only with the same text; angles that are each one angle (`90°, 135°`) are read one by one. A circle after an article number, one a legend explains, or `N°` is no angle; an angle in a column header is each article's in the column; two angles one above the other on one arc are one range; an angle printed as a relation (`0° ≤ A ≤ 5°`, `A max 7°`) takes its printed limits as they are, the letter in `datum` (2026-12-10). |
| 5.4.2 Review fixes (2026-12-09). | A value printed for both ends and another at one end of the same rail, on one page by one source, are both kept at that end (`a \| b`, 7.2); a reading printed at an end keeps that end when a value for both ends agrees with it. Each question on an installation value names its place (`edge_spacing (top, x0): ...`). A value at another place in one detail is a reading at that place, compared with the other details'. An article that breaks the contract is left out with its relations and a `deliverable_invalid` question, never the whole catalogue. A label starting with a step, drawing or page word (`POSITION 1`, `Detail 3`) is no article ID (`catalogue_conventions.json` `non_article_words`). |
| 5.4.3 One printed value written two ways is one value everywhere (2026-12-10). | `conflicts.value_key`: '2' and '2 pieces', 'stainless' and 'stainless steel', '16 mm' and '16', 'Black' and 'black' are one value when a value is chosen (in one detail and across pages and sources), when it is asked about, and when its question is merged. |
| 5.4.4 How a size is read (2026-12-13). | A size under a pictogram or legend icon is beside the shape. A column headed by a letter or size word with a unit (the letter marked on the part's drawing) is the row's `printed_size`; a column describing something outside the part (infill, glass thickness, opening) stays under its own name (pending the engineer's decision). A merged header gives the size to the article under it. Sizes marked with letters other than W/H, and three or more sizes around one shape, are each a `printed_size` (letter in condition): the constraint keeps them all, 'a | b | c' (engineer). Width/height only when named, or one horizontal and one vertical on the same shape. A tolerance is copied as printed. A length is never a size: a piece's own length on its rail (`L=`, `long`) is its depth (5.3.1), a bar or cut length `length`; a size after 'for' / 'suitable for' or another part's number is that part's. |
| 5.4.5 Angles of another part, and angle columns (2026-12-13). | An angle after 'for' / 'suitable for' or another part's number in a name is that part's, never this part's `constraint_angle`. A table column of angles with a printed limit ('Opening angle max.') is each row's angle with that bound: [null, 64]. An angle written beside the shape inside the name's range agrees with it; outside it is a question. An angle measured on the drawn shape by an arc is `drawn_angle` and never compared (5.4.8). |
| 5.4.6 Detail angles (2026-12-13). | An angle letter keeps its printed definition in datum ('A (cap rake angle)'). A word printed on an angle arc ('VARIABLE') is that angle, as printed text. |
| 5.4.7 General traps (2026-12-13). | Chart axis numbers and curve labels are no values (a printed symbol definition still is). A drawing scale (1:1, NTS) is no size or count. Performance pages (U-values, acoustic, fire, test results, forms) with no article number printed are metadata_index_only. |
| 5.4.8 An article's angle: specification or dimension (2026-12-13). | Only angles, not sizes. An angle written as text for the part (table cell, note, beside its number, in its name: '(40° - 45°)') is its `constraint_angle`. An angle measured on its drawn shape by a dimension arc ('35°') is read as `drawn_angle` only to keep it out of the constraint, and is never published, not even in `other` (2026-12-14). Assembly-drawing angles between parts stay `assembly_constraint_angle`. |
| 5.4.9 Sizes kept under other names, and sizes left in `other` (2026-12-13). | A size of the whole part the reader names in its own words is read by them (`printed_size.json` `size_words`, `whole_part_words`): `nominal_gasket_size` is `nominal_size`, `section_height` and `vertical_dimension` `printed_height`, `width` `printed_width`, `thickness` a size, so it gives `constraint` (engineer: gasket size, shape, width, height, thickness are the constraint). A size of one piece of the shape (`leg_thickness`), of another part (`glazing_thickness`) or of a gap (`glazing_joint_width`) keeps its name in `other`. A size left in `other` equal to `constraint` or inside its range is dropped (a nominal 6 mm beside 5-7 mm); another one stays. |
| 5.4.10 The PDF text layer and 3D views (2026-12-14). | The reader gets the region's text layer as lines with their boxes on the page (native.txt) and takes a printed article number or size from it as written; the image tells which part, leader or column each line belongs to. A scanned page has no text layer and is read from the image. A 3D view (assembly_isometric) is not read: no parts, sizes or relations from it; a table or text on its page giving a part's own information is read as usual. A page may hold 3D and 2D details: each is decided by its own drawing, and a doubtful one is 2D. Every 3D view not read is listed in coverage.json (views_not_read); one the PDF draws with almost no slanted line (under 10% of its line length) may be a 2D drawing and is asked about (view_not_read_looks_flat). |
| 5.4.11 Infill (2026-12-15). | A selection table by infill or glass thickness (a row per thickness naming the bead, gaskets or adaptor that fill the space the glass leaves): the row's infill is the infill_constraint of every part in the row, published as printed, one value per row (numbers in mm, '9 (44.2)' as text). The nominal space beside it is not a constraint and stays in other. The parts of a row are used together: relation other 'used with', condition the row's infill (reading.md). Engineer. |
| 5.5 `spacing` and `quantity` are stored as printed, together or alone. | No value is computed from the other. |
| 5.5.1 Placements: how they are read (2026-12-13). | A selection table of spacings and counts by conditions (a pane size, a wind load) is read whole: each spacing and count with the condition printed for it (a placement each). A packing unit (VE, pack, roll) is `other.packing_unit`, never a quantity. Counts for size conditions (W < 950: 1) are quantities with their condition. The start and the centre both dimensioned: the centre is the edge spacing. A bracketed layout dimension is a reference, an edge only when alone at its end. Machining dimensions (holes, slots) are no placements; worked-example numbers are no values. An edge printed at one end holds for both (engineer, 2026-12-13). |
| 5.6 A quantity is stored with its basis. | `quantity` (`2`, a printed range `[2, 4]`); what it is per, when printed, is `other.quantity_basis` (`transom`), not a main field (2026-12-07). `quantity` is a printed count only (a range printed as text, "2-4 per side", is `[2, 4]`; an approximate count stays as printed; counts of one page stay joined text, "2 per side \| 4 per transom"): a printed rule ("as per grids"), wherever it is printed, is `other.quantity_rule`, no rule is applied, and the quantity is then not asked for (2026-12-08). |

### 6. Material, finish, color

| Rule | Implementation |
|---|---|
| 6.1 Stored as printed; a conflict follows 2.1. | Like every field: the higher source wins with a question, the same level is `null` with a question, names printed on one page are joined `epdm \| rubber`. Case is not a difference ("EPDM" = "epdm"). |
| 6.1.1 How material, finish and color are read (2026-12-13). | A RAL code is a color. Colors printed under a row of numbers belong to the number above, as printed (never translated). A material word in a box beside a number is its material. A page-wide note ('Alloy used: ...') is the material of every aluminium profile on the page. A recommended color is `other.recommended_color`, a hardness `other.hardness`, a third-party maker `other.manufacturer`. A legend symbol or footnote mark beside a number gives that part's material, finish or color (3.5); one inside the name stays there and is also recorded (4.1.1). |
| 6.2 Equivalent names mapped to MaterialDB (postprocessing). | **Postponed** (see below). |
| 6.3 Other printed values (2026-12-13). | Length rules, also with an angle variable, are copied as printed; a bracketed value in a rule is another system's length (its condition) when the legend says so. Section properties (g/m, Ix, Iy, Wx), torque, radius and hole diameter are `other` by their own name and unit, never a size; a screw designation ('ST 5.5 x 13') is `other.designation`, as printed. |

### 7. Conflicts and questions

| Rule | Implementation |
|---|---|
| 7.1 Values are compared after unit conversion, role normalisation and splitting into placements; a different condition, side or wording is not a conflict. | Lengths compared in mm; text compared without letter case; values at another rail, rail end (x0 / x1) or condition go to their own placement, where they are compared by 2.1 too; a value printed with no rail end holds for both ends, so it is compared with each (2026-12-08). |
| 7.2 A real conflict is the same field of the same article or placement with two values on two pages; it follows 2.1. | Values differing on one page (rows of one table, e.g. infill per glass variation) are all kept, `a \| b`, with no question; so are the same values printed on each page (one table printed again), 2026-12-08. |
| 7.3 The reviewer's answers go to `answers.json`; on the next run an answered value fills its field and its question is closed. | `answers.json` in the results folder: `profile_id`, `field`, `value`, plus `page` / `rail` for one placement. Applied when the outputs are built, so a replay is enough; carried along with `--reuse`. An `other` value left out for its question can be answered; a placement answer updates the article's value of that field only. |
| 7.4 Every published text is lowercase, so one word is never two values; `profile_id` stays exactly as printed. | Applied last when the outputs are built (after the answers). Also kept as printed: a `fastener` (it can be an ID), the catalogue name and the system code (`SG` / `CC`). |

## Postponed

- **4.1 `profile_role`** (CWC-MASTER-CLS.xlsx mapping): the class list is not complete yet; it may be filled by
  the classification-geo service.
- **6.2 MaterialDB mapping**: MaterialDB is not available yet.

## Consequences

- The published values changed type: numbers and `[min, max]` instead of text such as `"100-150 mm"`;
  `edge_spacing` is an object per end; `name` became `printed_role`; the count's basis is `other.quantity_basis`. Consumers of
  `article_db.json` must read the new schema (`schemas/article_db.schema.json`).
- `data/references.json` is a new published file.
- 2026-12-08: an article's `quantity` for several placements is text (`"2 per side | 4 per transom"`), no
  longer a list; a placement's `quantity` is a count only (a printed rule is the article's `other.quantity_rule`);
  the placements follow the source order at each rail and condition (2.1); the pipeline's notes are questions of
  their own (`unresolved`).
- Fewer questions on tables: values printed per row (one page) are no longer conflicts.
- The rules are applied when the outputs are built, so saved runs are rebuilt with `--replay` at no model cost.
  Two changes of 2026-12-08 are read by the model and change the reading contracts: the size beside the drawn shape
  is named `printed_size` (reading.md), and the relation types have sharper definitions (knowledge/rules.py
  PREDICATES). They take effect in a new read; an existing `--out` folder is not resumed with them.
- Golden master results were refreshed with each rule, and the diffs were reviewed.
