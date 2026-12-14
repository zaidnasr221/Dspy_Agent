PIECE LAYOUT (this page prints spacings, edge distances or counts along rails). On a piece_layout page:
   For each rail and each article placed along it record Measurement rows with rail and condition. Use the drawing's
   section heading, such as the glazing type, as the condition.
   Set rail on every edge_spacing, spacing and spacing_span measurement to the side or member the dimension
   runs along (horizontal or vertical edge, or the member name), as printed or drawn: horizontal and vertical
   rails often print different limits. When you cannot tell the rail, leave it null and say why in unresolved.
   For a dimension chain along a rail, record each printed segment verbatim as its own measurement
   in order: edge segment from the end or axis, then the spacings between pieces. Preserve each
   segment's bound, including approximate values. Never add segments together. Record a segment
   to a datum as a measurement with that datum in datum; never leave a printed value only in notes.
   Record edge_spacing for every rail shown, including symbolic bounds: one measurement with
   rail_end null when both ends print the same value, one per end when they print different values.
   Keep end labels out of condition. A printed distance between a datum or dimension line and a piece
   that is not part of an edge_spacing is its own measurement with property offset, with rail, article
   and datum, recorded at every piece it is printed for, not only the first; never only as a note.
   A distance printed between two pieces on the same rail (e.g. staggered fixations) is a spacing.
   datum names a line the page labels, or describes the drawn line ('dash-dot line through the
   opposite fixation'); never give a line a name the page does not print, such as a centre line.
   A numbered block or pad against the glass is a separate part. Do not assign the glass role to a numbered article.
   EXAMPLE. Along the horizontal edge: 'first toggle 50 from each end, then max. 300 c/c':
     {"subject": "n4", "property": "edge_spacing", "value": 50, "rail": "horizontal edge", "bound": "exact",
      "edge_reference": {"rail_end": null, "measured_from": "rail_end"}, "evidence": "first toggle 50 from each end"},
     {"subject": "n4", "property": "spacing", "value": 300, "rail": "horizontal edge", "bound": "maximum",
      "evidence": "max. 300 c/c"}
   Printed words that mark each kind of value:
{spacing_markers}
