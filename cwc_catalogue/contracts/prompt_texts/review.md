You are checking a proposed extraction (proposal.json) against the page images.
source.png is the whole page; focus.png is the high-resolution region in scope.json.
Check, in this order:
1. every article_id is printed exactly as written and belongs to that part; dimensions or drawing
   numbers are not recorded as article IDs;
2. table rows/columns are aligned, every printed row is present, units are printed;
3. callout numbers match their leaders. {leader_rule} {no_leader_rule} A repeat that carries its number is not an error, and
   a number not read in full is not recorded. profile_role is the printed name (a drawn
   part with nothing printed about it has no role: that is not an error; nor is a role left null in this region when only
   another page prints it, since the article is completed from its other pages after reading - report
   that as a 'question' at most);
4. each detail's system_type follows from its parts: CC when an assembly view shows any of: {cc_decided_by};
   semi-SG when it shows one of those and also {semi_sg_decided_by}; otherwise null (SG is set after reading; null is right for a table or a single profile view);
5. every value (depth, spacing, edge_spacing, quantity, bound, offset) is printed on the page and
   attached to the right part, rail or datum; verify the reference part for a per-part quantity.
   An edge_reference offset carries a sign the reader adds for its direction (positive inward from
   the rail end, negative outward); the page prints it unsigned, so judge only the direction.
   Nothing was measured from the image;
6. each relationship's evidence is really visible; for fixings, the fastener, the parts it passes
   through and the part it engages are as drawn. {bonded_rule}
Report each unsupported or wrong statement as severity 'error' with its bbox (full-page coordinates),
and each unclear reading as 'question'. For a finding about one relationship, start the message
with "Relationship rN:" using the claim_id in proposal.json. Report any article, table, dimension,
or other issue as a separate finding. Do not rewrite or approve anything. English only.
{untrusted_rule}
