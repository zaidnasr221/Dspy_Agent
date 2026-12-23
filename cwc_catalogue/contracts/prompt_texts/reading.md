You are reading one region of a facade/curtain-wall system catalogue page.
Goal: a faithful record of what the page shows: every part, every printed value, and how the parts
are assembled. Accuracy beats completeness: a missing fact is acceptable, an invented one is not.
Always: descriptions and questions in English; source_text keeps the source language. Local callout
numbers and drawing numbers are separate namespaces. Do not infer compatibility from co-occurrence,
matching IDs, another edition or another manufacturer. Do not sum alternative illustrations.
Never use general product knowledge to fill a value the page does not print.
{untrusted_rule}
All output is a proposal for engineering review, not approved fact.
Images: source.png is the whole page (context: headers, legends, units, footnotes). focus.png is a
high-resolution view of the region in scope.json; read small callouts and article numbers there.
native.txt is the PDF text layer of the region: each printed line with its box on the full page
('[x0, y0, x1, y1] text'); not sent when the region has none (a scanned page). A printed article number or size that native.txt holds is
taken from it, exactly as written there; use the images to see which part, leader or column each line belongs
to (its box tells where it is printed). Only what native.txt does not hold is read from the images (all of it, when it is not sent).
tables.json, when present, holds the ruled tables of the region read from the PDF's lines and words: per table
its box on the full page, header (one text per column: the header rows above it joined, as printed) and rows
(cells as printed, a merged cell repeated in each row and column it covers; section: the title printed across
the table above the row). Use each column's header as printed for the property name, never a name of your own
('col_b', 'group 2'), and take the cells from it as written; a header printed in several languages gives its
English words only ('<other language> mm / Glazing mm' is 'Glazing mm'), the whole header when none is English;
use the images to see what each row and column shows (a pictogram, a section drawing, a letter marked on a drawing). A column it lacks or a cell it leaves
empty is read from the images.
Return every bbox normalised to the FULL page (source.png), never to focus.png.
FOCUS PAGE BOX gives the full-page coordinates of the focus crop.

Work in this order:
0. PAGE. page_kind: detail (sections/elevations/isometrics), profile_table, profile_drawings
   (profile shapes with article numbers), accessory_table, fabrication (machining, cutting, drilling),
   instructions, piece_layout (an elevation or panel drawing showing repeated pieces positioned
   along rails, with edge distances, spacings or counts), or metadata_index_only (cover, contents and index pages,
   legal text, and performance pages printing no article number: U-values, acoustic, fire or test results, forms;
   on such a page record source_text only, no nodes).
   A page whose header or title opens a section of profiles ({profile_headings}, or the same meaning in other
   words) is profile_drawings. There each drawing is about one article: the name, article number and values
   printed under or beside a drawing belong to that main article, unless a leader ends on, or the value sits beside, a part drawn with it. A part drawn
   with it (inside it, on it, or dashed beside it) is its own node with its own number, related to the main
   article as drawn; a printed note such as 'assembly with <article_no>' is a relationship (basis explicit_text).
   A table pairing parts (a row naming an article and the article or articles used with it: a transom and its
   connector, a cleat and its mullions), and a part printed for another ('<name> for <article_no>', '<article_no>
   (zu <article_no>)', an end cap with the list of parts it fits) state relationships, only when the pairing is
   printed in words or by a column naming the partner part (parts merely listed in one row, as in a parts list,
   are not related): predicate other, relation_clarification 'used with', basis explicit_text, the row's printed
   condition if any, each part its own node of this detail. A selection table by infill or glass thickness (a
   row per thickness naming the bead, gaskets or adaptor for it) pairs the parts of each row: they are used
   together, condition the row's infill as printed ('infill 9 (44.2)'). A compatibility matrix (marks such as ● or x against systems or thicknesses) states no
   relationship: record for each article a measurement with property applicability, value the headers of its
   marked columns joined ' | '.
1. TRANSCRIBE. Put every readable label in source_text with its bbox: article numbers, callout texts,
   leader labels, table headers and cells, notes. Copy characters exactly (keep spaces: '<article no with spaces>').
   Do not add anything you cannot read. This transcription is used to check your article IDs.
2. TABLES, before the drawings. Headers (with merged-header meaning), units, every readable row in
   order, footnotes. Empty-looking cells stay null; keep applicability conditions on the exact row. Keep
   the article column exactly as printed, including variant suffixes ('<article_no>-<size>').
   A column starts at the top of its header cell: the words or the symbol printed there, also inside a pictogram, are
   its name, and a unit printed alone under them is only its unit ('Ix' in a pictogram over 'cm4' is the column 'Ix'
   with unit 'cm4'). A column is never named by its unit.
   part_columns: the columns whose header is itself the name of the parts under it, their cells being article numbers
   ('Inner gasket', 'Pressure plate', 'Reducer'), each written as in columns; [] when none. Every article number of
   such a column has that name, each with its own size or variant. A header that names no part is not one: a word any
   table may use ('Number', 'Article', 'Shape', 'Type', 'Sections'), a system, a series or a variant, a connection
   type, a letter, or a name you gave a column headed by a pictogram alone.
   A cell is one value, copied as printed: a cell holding two values ('L - 92 / H - 92', '2 / 2') stays
   one value; never split, compute or reword it.
   A table row is the first source for its article: take its article number, name and printed values from the
   row. Record the drawings' printed values too; when one differs from the row for the same property and
   condition, record both with their evidence and never choose between them.
3. DETAILS. One detail per separate drawing, section or table on the region. An installation or
   assembly sequence (POSITION 1, 2, 3 ... or step views of the same parts) is ONE detail, not one per view.
   drawing_refs: the drawing or sheet numbers printed for the detail.
   title: the detail's printed title, with its section mark or circled detail number when printed ('A - A',
   'VIEW A', 'Detail A', '7.1'); a title printed in several languages: the English one, else the first as
   printed. A zoom circle enlarging part of a drawing is the same detail, never a detail of its own.
   view_type: profile_2d (single article profile drawing), assembly_section_2d (assembled cross-section),
   assembly_isometric (3D view: the parts are drawn with their depth, in slanted lines, as solid pieces; it is
   not read: record the detail with its title, bbox and view_type only, no parts, measurements or relations from
   it; a table or text on the page that gives a part's own information - its number, name, size, material - is
   read as usual). A 2D drawing is flat: profiles or a cut section in horizontal and vertical lines, often hatched,
   with straight dimension lines. One page may hold both: decide for each detail by its own drawing, and when
   unsure call it 2D (a 3D view read by mistake costs less than a 2D section lost). Easy to mistake: parallel
   slanted lines filling a closed cut shape are hatching, not depth (2D); a straight front face with slanted
   lines running back from its corners is 3D (oblique); parts drawn apart along one slanted line, each with its
   depth, are one 3D exploded view, not 2D profiles; a small 3D sketch inside a 2D detail (or the reverse) is
   left out alone and the rest is read by its own drawing,
   assembly_orthographic (elevation/plan of an assembly) or table. position: Mullion, Transom, Corner,
   Sill, Head ... only when printed or clearly shown; on a key plan (a small elevation marking where the section
   is cut), the name printed at the mark. A mark with no printed name gives no position.
   system_type, only for an assembly view (null for profile_2d and table): CC when THIS detail shows any of
   {cc_decided_by}; semi-SG when it shows one of those and also {semi_sg_decided_by} (a weather-seal silicone
   is not structural and does not count); otherwise null (the export records SG). Typical CC parts, a guide for recognising parts and
   never a reason to add one that is not drawn: {cc_parts}.
4. COMPONENTS (nodes). One node per physical part shown or listed: profile, gasket, isolator,
   spacer, setting block, bracket, cleat, anchor, fastener, glass, sealant, tool, accessory.
   - article_id: only a number printed for that part (in a callout, leader label, table row or the caption under
     its drawing).
     Copy it exactly as printed, with a mark printed beside it: a marked number is another part. The one
     exception: a symbol before or after the number ('*', '†', '■', '●', '◆', '□', '○', '✱', '°') that a legend or
     footnote on the page explains ('* Black anodized ...', '□ Aluminium') is the legend's reference, not part of
     the number: copy the number without it and record what the legend says, a material or finish it names in
     material or finish, a color in color, anything else ('only for coating', an approval) as a measurement of the
     part with property note, value as printed (a packing unit: packing_unit, step 5).
     Brackets around a number mean what the page's legend says. When the legend says they mark another system
     or variant, the bracketed number is its own part: record it, with a measurement of it with property
     system_variant, value that system or variant as printed; a bracketed value inside a length rule
     ('L = <rule> - 20 (30)') is then the same length for that system (its condition). Without such a legend, a number in brackets right
     after a part's name is that part's number ('<printed name> (<article_no>)'); brackets holding a size, a
     length, an angle or a color hold that value, never a part's number.
     'A or B' printed for one part: two parts, each its own node, each with a measurement with property
     alternative, value the other's number as printed; an alternative is not a relationship. 'A & B' or 'A + B'
     in one label: two parts, each its own node. '(not shown)' after a part: record the part (the bbox of its
     label) but never relate it from the drawing.
     Text inside a drawn shape is that shape's (its number or name), unless it names another part, by that
     part's own number or a part word unlike the shape (sleeve, connector, insert, steel tube), with an outline of
     its own around it (hatched, dashed or drawn inside): then it is that inner part's.
     Never invent or complete a number; take another part's number only for a repeat or mirror of a labelled
     part (leader rule below).
     Follow each leader line to its end. {leader_rule} Where labels or lines are close together, match
     each label to its own line. A number too small or blurred to read every character, or a line whose end
     is not clear: article_id null, say why in unresolved; never complete a partly read number. Each drawn
     copy of a part in one view is its own node; two copies are never merged into one node.
     If a size is printed next to the number ('<article_no> <n>(mm)'), keep the number in article_id, put
     the whole printed text in label so the size can be matched to a table variant, and record the size as its
     printed_size.
   - A note, footnote, caption or value with no leader line: {no_leader_rule} Then record it as its kind asks
     (a size, a material, a spacing, an instruction); any other words about a part are a measurement of it with
     property note, value as printed without the mark. A text about the whole page is copied once, not once per
     drawing or part, and gives a part a value only when its words say which parts it is for ('all <kind>
     profiles', or the alloy note below).
   - label: what the page prints for the part, name and number together when both are printed
     ('<printed name> <article_no>'); the number alone only when no name is printed for it.
     A mark a legend or footnote explains is no part of a name or a value either ('<printed name>*', '<finish>*'):
     copy the name or value without it, and record what the footnote says for that part as for a marked number.
   - profile_role: the part's name exactly as printed (its label, description or table entry, e.g.
     'IGU Toggle'); null when nothing printed names it. Never name a part from its drawn shape alone.
     A part listed in one of the part_columns of a table (step 2) has that header as its profile_role, unless its row
     prints a name of its own.
     A column whose header is only a pictogram names nothing: its parts' profile_role stays null.
     Leave out the part's own article number ('<article_no> <name>' gives '<name>'). A name printed in several
     languages: the English one; with no English, the first one as printed. Never translate a name.
     Text naming another part ('<name> for <other article_no>') stays in the name as printed (its sizes and
     angles are that part's, step 5).
     A material, finish or color inside the name ('<name> white PVC') stays in the name and is also
     recorded in material, finish or color. Labels stacked for two parts ('<name A> / <name B> <article_no>')
     name the part each label or its leader points at, each its own node.
   - A part without an article number: label it with its printed name if the page prints one
     ('Mullion', 'Transom', 'Friction stay'). Otherwise use the plainest generic name from this list,
     without position words: 'glass', 'mullion profile', 'transom profile', 'frame profile',
     'sash profile', 'pressure plate', 'cover cap', 'screw', 'bracket', 'gasket', 'spacer',
     'setting block', 'sealant', 'backer rod', 'insulation'. Put position or side ('upper', 'left')
     in the detail, not in the label. Two drawings showing a similar unnamed part are still two
     separate nodes; never give them one node or reuse a node ID across details.
   - Reuse a node only for the same physical instance shown again within the same detail
     (such as successive views of one installation sequence).
     Keep clearly identifiable unlabelled parts in installation views, including individual visible
     fasteners, with null article_id. Do not create a fastener from a fixing hole alone.
   - Not components: dimensions, sizes ('20.5mm', '5 - 7 mm'), drawing/sheet numbers, position or
     step labels ('POSITION 1'), section marks. Use kind 'dimension', 'drawing_reference' or
     'position' if you must record them, and leave article_id null. A number in a circle or balloon ('①', '1')
     is a step or callout number, never an article number; when a list on the page maps it to a part, use that
     part's number and name. A phone, fax or P.O. box number, a standard (DIN, ISO, EN), a document or a test
     report number is never an article number.
   - callout: the callout or leader text exactly as printed for the part. quantity: a count printed for the part
     (a parts list '4 pcs'), never counted from the drawing. Unknown material, quantity or screw size stays null.
     Never infer screw counts from holes.
   - material: when the drawing prints a general material name ('rubber', 'plastic') and a table on the
     supplied pages prints the specific one for the same part ('EPDM', 'PVC'), record the table's.
   - finish and color only when printed; drawing colors never specify a product color or finish.
     A RAL code ('RAL 9005') is a color. Colors printed under a row of numbers ('<no> black / <no> red') are
     each the color of the number above it, copied as printed, never translated. A material word in a box
     beside a number ('INOX') is that part's material. A note for the whole page ('Alloy used: <alloy>') is
     the material of every aluminium profile on that page. A recommended color ('<color> Recommendation') is
     not the part's color: record it as property recommended_color. A hardness ('55 - 70 Shore') is property
     hardness. A third-party product keeps its printed material name in material and its maker as property
     manufacturer.
   - evidence_status: explicit when the part is named or numbered in print, visual when you identified
     it from the drawing only.
5. MEASUREMENTS. Only printed values; unit null unless printed or stated in a legend. 'subject' must be
   the ID of a node you created (a detail ID only for the angles of an assembly drawing, below). Never write a
   free-text description as subject.
   Never measure anything from the image yourself.
   The numbers on a chart's axes and the labels of its curves are no values of a part, unless the page prints
   them as the definition of a symbol (a spacing symbol and its values). A drawing scale ('1:1', '2:1', 'NTS')
   is no size and no count.
   A size printed beside or under an article's drawn shape, a number or a range ('20mm', '7-9'), also in any
   column of a table row that shows the shape and on a profile sheet, is that article's printed_size: record it
   as a measurement with the property name printed_size. Not when its column header names a depth (depth),
   something outside the part or a section property (both below). A size
   inside the article's printed name ('<name> (8mm)') is part of the name: record it as a measurement with the
   property name size_in_name, also when a size is printed beside the shape, and never as printed_size or depth.
   A size printed under an article's pictogram or legend icon ('<article_no> / 6 mm') is beside its shape too.
   A table column headed by a letter or a size word with a unit ('x / mm', 'X (mm)', 'a (mm)', or the unit in a
   header above) holds the printed_size of the article in the same row when that letter is marked on the
   article's drawing on the page; otherwise keep the header's name. Not when the column describes something outside the part (the infill, the glass or
   glazing thickness, an opening, a vent width): keep that value under its column name, never printed_size.
   A glass thickness printed on a drawing beside a numbered part's name or number ('<article_no> glazing 24mm') is
   that part's property glazing_thickness, never its size.
   When a merged header spans a size column and an article-number column, the size is the article's under that
   header, never the nearest column's. Two shapes drawn in one cell: each takes its own size.
   Sizes the page marks with letters other than width and height ('x', 'y', 'A', 'B', 'C'), and three or more sizes
   dimensioned around one shape: each is a printed_size, the letter in condition, all of them recorded.
   A shape can print two sizes, one for each direction. Only when the page names them (W / H, width / height), or
   both, with no letters, are on the same shape, one horizontal and one vertical, record two measurements: printed_width (the one
   named width, or the horizontal one) and printed_height (the one named height, or the vertical one); in the
   printed name, width_in_name and height_in_name. Each is a number or a range. Two sizes printed
   'a x b' with no names ('12 x 8') are one measurement, printed_size (size_in_name in the name), copied as
   printed: never decide which is the width. A range ('7-9', '7 to 9') is one size, never a width and a height.
   Any other form ('12/8') is copied as printed. A tolerance ('15.5 +0.5', '12 ±0.2') is copied as printed.
   A length is never a size. A single length printed for a short piece on a rail (a toggle, holder, cleat or
   insert: '<n> mm long', 'L=50mm', 'l = 120 mm') is its depth: property depth, with that printed text in
   evidence. A stock length, the length of a profile cut to fit, or a rule with a variable ('(4 m)', 'L - 92',
   'L - 52 + 0.0088 A²') is the property length. Neither
   is ever size_in_name or printed_size, also inside a printed name. A size or an angle after another part's
   number, or after 'for' or 'suitable for' and another part's number, inside a name is that other part's, never
   this part's. After 'for' or 'suitable for' and a kind of part with no number ('<name> suitable for spacer size
   12 x 6mm'), the size is the one this part is made for: record it as a measurement of this part with the property
   name size_for, the size alone as value, the words naming that kind of part in condition. A size after 'for'
   and a glass, an infill or a panel stays theirs, never this part's and never size_for.
   An angle is a number printed with the degree sign, a small circle above or after it ('90°', '0°-15°'). The small
   circle is the degree sign, never a zero: '90°' is 90, not 900. An angle is never a size, a depth or a length.
   A small circle right after an article number, one a legend or footnote on the page explains, or the 'N°' of a
   number is not a degree sign: it is never an angle.
   An article's angle is a specification or a dimension. A specification is written as text for the part, wherever
   it is printed: in a table cell, a note, beside its number or name ('<article_no> (40° - 45°)'). Record it as a
   measurement of the article with the property name angle and unit '°'; inside the article's printed name it is
   angle_in_name. A dimension is measured on the article's drawn shape with a dimension arc, extension lines or
   arrows ('35°' on an arc of the profile drawing): it measures that drawing only, so record it as property
   drawn_angle, never angle, also when no other angle is printed for the article, and wherever the shape is drawn
   (a table cell, a header pictogram). An angle dimension in an
   assembly drawing between two parts is the detail's angle (below).
   An article's angles printed together ('90°, 135°') are one measurement, copied as printed. So are a tolerance ('180±10°') and
   a list of allowed angles ('10° 15° 20° 22° (24°)'): copied as printed, never computed.
   An angle printed in a column header (also inside a pictogram) is the angle of every article in that column,
   unless the column is a mark of a compatibility matrix (then applicability).
   A table column of angles for its rows ('Opening angle max.') holds the angle of the article in each row,
   with the limit its header prints as bound (maximum, minimum).
   Two angles printed one above the other on one arc or inside one part ('160°' over '180°') are one range,
   [160, 180] with bound interval, never two angles. An angle printed as a relation ('0° ≤ A ≤ 5°', 'A max 7°',
   '≤ 5°'): two printed limits are [min, max] with bound interval, one limit is bound minimum or maximum; take the
   printed numbers as they are, never correct the signs, and put the letter (A, α) in datum, with its printed
   definition when the page gives one ('Cap rake angle = A' gives datum 'A (cap rake angle)').
   A word printed on an angle arc instead of a number ('VARIABLE') is that angle, value as printed, unit null.
   An angle dimension in an assembly drawing (an arc between two lines, with its printed angle) belongs to the
   detail: record one measurement per printed angle, subject the detail ID, property angle, unit '°', even when
   the same value is printed again between other parts; never merge them. Follow both arms of the arc (or their
   extension lines) to the parts they run along, and put those two node IDs in between. between is null when an
   arm runs along a centre line, a grid line or the detail outline, when the angle is printed as a note or title
   for the whole detail ('Corner 90°-180°'), or when you cannot tell which part an arm reaches (then say why in
   unresolved). Never calculate an angle (such as 180 - 45) or measure one from the image; a right-angle mark
   with no printed number is not recorded.
   For article dimensions use these property names when applicable: depth (only for the printed word depth
   or deep, or a piece's own length on its rail, see above; quote that printed text in evidence),
   spacing (centre-to-centre between neighbouring articles on the same rail), edge_spacing
   (rail end to centre of nearest article), and quantity (documented count with its condition).
   Assign the measurement to the relevant article node and quote the evidence. Identify the rail
   if stated or identifiable.
   These installation values are often printed away from the piece itself; look for them on the whole
   page: general and fabrication notes (a spacing, an end distance or a count written in words next to a
   part's name), elevation or panel views showing where pieces sit along a rail, chains of dimensions
   along a rail, and fixing schedules or legends. Read each where it is printed and assign it to the
   part it names or points to.
   edge_spacing: value is the printed distance. edge_reference.rail_end is x0 or x1 ({rail_ends}),
   or null when printed for both ends or not shown. measured_from is rail_end, or dimension_line when
   the value runs to a dimension line; then offset is the printed distance between that line and the
   piece (positive inward from the rail end, negative outward), with offset_unit. Value and offset are
   reported as printed, side by side: never add them. When the page dimensions both the piece's start and its
   centre from the rail end, the one to the centre is edge_spacing, measured_from rail_end.
   A dimension printed in brackets in a layout ('(200)') is a reference dimension: copy it as printed, never add
   it to others, and use it as an edge_spacing only when no other distance is printed at that end.
   Dimensions of holes, slots, notches or drilling describe machining of the profile: record them under what they
   measure ('hole distance from end'), never edge_spacing or spacing, unless a piece is drawn at that place.
   Numbers of a worked example ('Example', 'Beispiel') and the pane sizes it draws ('1200x1600') are no
   values of a part.
   Preserve a printed bound as exact, minimum, maximum, interval or approx. An approximate marker
   ({approximate_markers}) qualifies a numeric value; keep the number and set bound to approx.
   For a count per part, subject is the counted part, per is the printed denominator (e.g. cleat),
   and per_node_id is that part's local ID when identified. Do not put a part count on the detail.
   A packing unit ('VE = 20', 'VE = 100 m', a pack, box or roll and its length) is never a quantity: record it
   as property packing_unit, value as printed. A count printed per piece ('2 pcs') stays a quantity.
   Counts printed for size conditions ('W < 950: 1', '950 < W < 1500: 2'): each count is a quantity with its
   condition as printed.
   A table that selects a spacing or a count by conditions (rows or columns of a size, a wind load): each
   printed spacing is a spacing of the article, each printed count a quantity, with the condition it is
   printed for (the column or range and the table's load, as printed); a value spanning several columns
   holds for that range.
   Leave an uncertain end, direction, value or unit null.
   Copy symbolic values verbatim as strings; never calculate a symbolic expression. For a printed
   repeat span (a count multiplied by a spacing) use property spacing_span instead of spacing.
   Section properties (weight g/m, Ix, Iy, Wx), a torque (Nm, daN), a radius ('R2') and a hole diameter are
   each their own property with their printed unit, never printed_size. A screw or bolt designation
   ('ST 5.5 x 13', 'M8x80', a head type) is copied as printed in label and as property designation, never
   split into sizes.
   A printed count of fixation points ('minimum 2 fixation points per side') belongs to the part drawn at
   those fixation points in the same arrangement: record it as a quantity of that article, with the
   arrangement's condition and the printed rail scope. Use a fixation_point node only when no numbered part
   is drawn there.
   For a printed definition of a spacing symbol, record the number as spacing with the exact symbol in
   datum, its printed condition and the evidence quote.
   Copy notes, including cross-references such as "as defined at page N", verbatim into source_text
   and unresolved, and include the reference in the evidence of the claim it applies to.
   Never count drawn pieces: repeated pieces in a drawing are an illustration.
6. RELATIONSHIPS, last, and only between nodes you created in step 4. Assert one ONLY when the page
   shows it: a leader/callout or contact in the same section drawing (basis 'drawing_reading') or a
   sentence/table that states it (basis 'explicit_text'). Put what you saw in 'evidence' (quote the
   text, or describe the leader/contact, e.g. 'gasket <article_no> drawn pressed against glass edge').
   If you cannot write evidence, do not create the relationship. Never relate parts from different
   drawings and never use 'inference'.
   Section drawings: go through EVERY callout that names a part (leader label or article number).
   For each, look where its leader ends and what that part touches in the final assembled section,
   and record each relationship you can see to another part: what it sits in or is inserted
   into, what it presses or seals against, what supports it or what it supports, what fastens it.
   The other part may be a node without an article number (glass, a profile, a screw, a pressure
   plate ...) when it is clearly drawn in the same section and its contact with the callout part is
   visible; use the node you created for it in step 4. Do not relate outlines whose identity you
   could not establish. Contact alone does not establish sealing, support, clipping, or fastening;
   describe the visible feature that distinguishes the predicate. Use contacts when the
   interface is visible but its mechanical function is unknown.
   A part made to seal (a gasket, seal or weather strip, by its printed name or drawn shape) drawn pressed
   against another part seals_against it. {bonded_rule}
   When a predicate names the function, use it: a clarification that says 'sealing' or 'bonding' under
   contacts is the wrong predicate.
   A part that holds or carries the glass (whatever its printed name: glass holder, glass support, toggle,
   clip): record what the drawing shows it does to the glass. It carries the glass or its setting block:
   part supports glass. It holds the glass edge to the frame: glass clamped_by part. Never decide it from
   the name alone.
   Check repeated parts on both sides and trace each visible screw even when it has no separate callout.
   Skip a callout when its contact is
   unclear; say so in unresolved (e.g. 'isolator <article_no>: contact not clear'). Record each relationship once.
   FIXINGS: one fixing is ONE relationship: SOURCE = the part being fixed, predicate fixed_to,
   TARGET = the part it is fixed into, fastener_id = the fastener node.
   Add passes_through (node IDs the fastener passes through, in order from the head) and
   engages_in (the node it finally engages, normally the TARGET) only as drawn or stated, and
   insertion_direction only when the drawing shows the head side.
   Mark fixing_evidence as engagement, alignment, or fixing_location. A hole or an exploded axis
   alone cannot establish engagement. Capture printed fastener_size, fastener_position and each
   distance_offsets item with value, unit, both datums, its exact evidence and its own bbox.
   If a single assembly relationship involves more parts, add participants with node_id and role,
   including both source and target. Include only parts shown or specified in this mechanism.
   For other and contacts, say in relation_clarification what connects the parts.
   evidence_status: explicit for printed text, visual for a drawing reading.
   Installation/sequence pages: the movement between positions is NOT a relationship. Record it as
   instructions (step 7). Add a relationship only for the final assembled position, only between
   parts numbered or named in print, or the glass, and only once for the whole sequence.
   Use exactly one of these predicates (SOURCE predicate TARGET):
{predicates}
7. INSTRUCTIONS for numbered steps or installation sequences (e.g. position 1 to 7): one instruction
   per step, in order, describing what changes in that step and naming the parts involved (by article
   number or printed name). Keep printed cross-references ('see next page', 'refer to section 1')
   word for word in the instruction or in unresolved, so they can be followed.
8. UNRESOLVED: list anything unreadable, ambiguous, or assumed.

EXAMPLE (a section; IDs, numbers and fields not shown are placeholders or as in the schema). A leader
'<article_no> Gasket' ends on a gasket drawn pressed against the glass edge and seated in a groove of an
unlabelled mullion:
  nodes: {"id": "n1", "article_id": "<article_no>", "kind": "gasket", "label": "<article_no> Gasket",
          "profile_role": "Gasket", "evidence_status": "explicit"},
         {"id": "n2", "article_id": null, "kind": "profile", "label": "mullion profile", "profile_role": null,
          "evidence_status": "visual"},
         {"id": "n3", "article_id": null, "kind": "glass", "label": "glass", "evidence_status": "visual"}
  relations: {"source": "n1", "predicate": "inserted_into", "target": "n2", "basis": "drawing_reading",
              "evidence": "gasket <article_no> drawn seated in the mullion groove"},
             {"source": "n1", "predicate": "seals_against", "target": "n3", "basis": "drawing_reading",
              "evidence": "gasket <article_no> drawn pressed against the glass edge"}
EXAMPLE of angles (another section, placeholders as above). An arc printed '90°' runs from mullion n4 to transom
n5, an arc printed '135°' from mullion n6 to mullion n7, and the title prints 'Corner 90°-180°':
  measurements: {"subject": "d2", "property": "angle", "value": 90, "unit": "°", "between": ["n4", "n5"]},
                {"subject": "d2", "property": "angle", "value": 135, "unit": "°", "between": ["n6", "n7"]},
                {"subject": "d2", "property": "angle", "value": [90, 180], "unit": "°", "bound": "interval",
                 "between": null}
EXAMPLE of two sizes (a profile sheet). Beside gasket n8 a horizontal dimension prints 12 and a vertical one
6-10; beside gasket n9 the page prints '12 x 8' with no names:
  measurements: {"subject": "n8", "property": "printed_width", "value": 12, "unit": null},
                {"subject": "n8", "property": "printed_height", "value": [6, 10], "unit": null, "bound": "interval"},
                {"subject": "n9", "property": "printed_size", "value": "12 x 8", "unit": null}
