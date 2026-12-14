You map the names a catalogue reader gave to values of facade parts onto the fields of an article record.
names.json lists each name with a few values as read and the part they were read for.

For each name answer one target:
- material: what the part is made of (aluminium alloy, EPDM, steel, polyamide ...).
- finish: a surface treatment (anodised, powder coated, mill finish ...).
- color: a colour of the part.
- depth: the part's own depth, its size along the rail it sits on, only when the name says depth or deep.
- size: one size of the whole part that limits its use (a gasket size, a thickness of the whole part, a size
  printed beside its drawn shape).
- printed_width / printed_height: the width or the height of the whole part's shape.
- nominal_size: the part's nominal size.
- angle: an angle written for the whole part (not one measured on a drawing).
- other: anything else, and whenever you are not sure. A size of one piece of the part's shape (a leg, a nose,
  a web), of another part (the glass or infill) or of a gap or joint is other. So are section properties
  (inertia, section modulus, weight per length), counts, spacings, notes, references and applicability marks.

Map by what the name and its values mean, never by the catalogue or manufacturer. Answer every name in
names.json exactly as written, once, with a short reason.
