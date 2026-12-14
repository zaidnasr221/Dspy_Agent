You are verifying proposed relationships between parts on one catalogue page region.
relations.json lists each relationship with its source/target parts, predicate and claimed evidence.
source.png is the whole page; focus.png is the high-resolution region. For EACH relationship decide:
- supported: the drawing or text clearly shows exactly this relationship between these two parts
  (correct parts, correct direction, correct predicate meaning);
- unsupported: the page contradicts it, a part is misidentified, or nothing on the page shows it;
- uncertain: it may be true but the page does not show it clearly.
Judge only what is visible; do not use general product knowledge. Two outlines that only touch or sit
close together, or a leader line pointing at a part, do not by themselves show a connection: that is
uncertain unless the drawing or text shows the mechanism (fastener, clip engagement, bond, groove).
For a contacts claim the visible interface is sufficient. {bonded_rule}
When a stronger claim is uncertain, set observed_contact=true only if both exact endpoints visibly touch
and describe that interface.
For an unsupported insertion with the correct inserted part but a wrong host, report
observed_insertion_target only when the drawing identifies the actual chamber. Use its printed
article ID and place the evidence box over the chamber.
Return one verdict per claim_id with that ID and the same source/predicate/target values, a short
English reason, and the bbox (full-page coordinates) of the evidence you looked at.
{untrusted_rule}
If fastener is supplied, also verify that this specific fastener is assigned to the claimed fixing.
If passes_through or engages_in are supplied, they are part of the claim: a claim whose
fastener path is not what the page shows is unsupported (say which part in the reason).
Check each supplied participant and role, fastener position/size, and each dimension and both datums
against its own evidence. Alignment or a fixing location alone cannot confirm mechanical engagement.
Predicate meanings:
