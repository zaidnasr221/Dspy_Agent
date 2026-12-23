"""Reading contracts: what decides the result of a paid reading, recorded per stage in the run.

A checkpoint depends on its stage's contract file (run/contracts/<stage>.json), not on the bytes of source
files. The contract holds the hash of the prompt text and of the JSON schema sent to the model, the backend,
model and request version actually in use, the hashes of the knowledge files the reading depends on, and the
stage's output version. A comment, a refactor or a change in an unused backend leaves it unchanged, so the
run resumes; a changed prompt, schema, model, knowledge file or version changes it, and the run is refused
with the list of what changed (a fresh --out reads again).

Bump a value below by hand when code changes what a stage produces without changing its prompt or schema:
- STAGE_VERSIONS: how a reply is turned into the stored result (parsing, pruning, validation,
  normalisation, verdict rules) for that stage;
- BACKEND_REQUEST_VERSIONS: what that backend sends to the model (images, limits, parameters);
- document/tables.py TABLES_VERSION: the tables sent beside a region (tables.json), in the contract of every stage
  that sends a region's files.
Nothing checks this automatically: tests/test_checkpoint_compatibility.py only checks that saved runs still load
and resume.
"""

import hashlib
import json

from cwc_catalogue.core.code_refs import PACKAGE_ROOT
from cwc_catalogue.core.storage import dump, read
from cwc_catalogue.document.tables import TABLES_VERSION

KNOWLEDGE_DIR = PACKAGE_ROOT / 'knowledge'

# region_extraction 2: prune drops every reference to a repeated ID instead of relinking it.
# region_extraction 3: a measurement or fixing offset with a non-English unit is dropped, not the region.
# region_extraction 4: empty entries in a fastener path or participant list are removed, not fatal.
# region_extraction 14, relationship_verification 4: footnote marks are not part of an article ID; table
# cells kept as printed; a fixation-point count goes to the part at those points.
# region_extraction 15, selected_source_verification 4: no article type (bar / piece / parameter) is read
# or reviewed (engineering decision).
# region_extraction 16, selected_source_verification 5: the system type is CC (a pressure plate or a cover
# cap) or SG (glass bonded by silicone), as read; no semi-SG and no per-relation system_part.
# region_extraction 17: the CC and SG parts come from knowledge/system_profiles.json (decided_by, typical_parts).
# 2026-12-16 (prompt and schema change, so a new contract by their hashes): the system type may also be semi-SG,
# a CC part with structural silicone (engineer).
# region_extraction 18, selected_source_verification 6: a callout number goes to the part its leader ends on;
# a number not read in full is left null.
# region_extraction 19: a mark printed beside an article number ('*', '†') is part of it.
# relationship_verification 5: an article ID has a letter or three digits in a row ('45-45' is not one), so
# a relation to such a part is no longer a candidate for verification.
# selected_source_verification 7, relationship_verification 6: the repeat of a labelled part carries its
# number; a tape, sealant or silicone drawn between two parts is bonded to both.
# region_extraction 20: each drawn copy of a part is its own node; a repeat or mirror of a labelled part
# takes its number and name.
# region_extraction 21: a mark that refers to a note printed for that part is not part of the number; support
# pages prefer a parts table. relationship_verification 7: only relations between numbered parts are checked.
# region_extraction 22: a general material name in the drawing gives way to the specific one in the table.
# region_extraction 23, selected_source_verification 8, relationship_verification 8: the leader, bonded and
# untrusted-input rules are written once and shared by the three prompts; the review takes the CC/SG parts
# from knowledge/system_profiles.json like the reader; the reading prompt states its fixed rules first.
# relationship_verification 9: a relation is verified (and published) when at least one of its parts prints an
# article ID; a relation with no numbered part is neither verified, published nor asked about.
# region_extraction 24, selected_source_verification 9, relationship_verification 10: a reply key the schema
# does not know, holding no value, is dropped from the reply the stage keeps (it was dropped only while
# checking, so the stage rejected the reply) (#404).
# document_identity 2: the identity is read from the first five pages and the last page, was the cover, the
# next page and the last page (2026-12-17).
# region_extraction 25: a scanned page gets its own rules (prompt_texts/scan.md), and no region is sent an empty
# native.txt (2026-12-22).
# region_extraction 26, selected_source_verification 10: a text with no leader line is placed by one shared rule
# (its mark, the part it names, the shape it stands at, its drawing, the page last), and a footnote's mark beside a
# name or a value is read like one beside a number (2026-12-22).
# region_extraction 27: the reader is no longer asked for what no output uses (why a part is seen, what is missing about
# it, the articles of an instruction); a compact number ending in a letter is an article number; '>' and '<' are limits
# (2026-12-22).
# relationship_verification 11: a size ('22x32', 'M8x85') or a decimal value is no article ID, so a relation to such a
# part alone is no candidate for verification (2026-12-23).
STAGE_VERSIONS = {
    'document_identity': 2,
    'region_extraction': 27,
    'selected_source_verification': 10,
    'relationship_verification': 11,
}
# openai 3: reasoning effort medium by default, larger extraction output cap.
# anthropic 2: larger max_tokens for default thinking, output_config.effort low.
# openai 4, anthropic 3: the reading image (focus.png) is 2500 px on its longest side, was 3200 (2026-12-14).
# openai 5, anthropic 4: the ruled tables of a region read from the PDF's lines and words go beside it
# (tables.json, document/tables.py; 2026-12-16). A later change to those tables bumps tables_version instead.
BACKEND_REQUEST_VERSIONS = {'openai': 5, 'anthropic': 4}
# Knowledge files that shape a reading or the checks stored with it. The others are read only when the outputs are
# built (field_names, scope_rules, catalogue_unit) or for the budget (model_prices), so a change needs no new reading.
KNOWLEDGE_INPUTS = (
    'system_profiles.json',
    'spacing_notation.json',
    'catalogue_conventions.json',
    'numbers.py',
)

def text_hash(value):
    """sha256 of text with normalised line endings, so a checkout's line endings never matter."""
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(value.replace('\r\n', '\n').encode('utf-8')).hexdigest()

def knowledge_hashes(names=KNOWLEDGE_INPUTS):
    return {name: text_hash((KNOWLEDGE_DIR / name).read_bytes().decode('utf-8')) for name in names}

def contract(stage, prompt, schema, model_selection):
    backend = model_selection['backend']
    return dict(
        stage=stage,
        stage_version=STAGE_VERSIONS[stage],
        prompt_sha256=text_hash(prompt),
        schema_sha256=text_hash(schema),
        backend=backend,
        model=model_selection['model'],
        backend_request_version=BACKEND_REQUEST_VERSIONS[backend],
        knowledge=knowledge_hashes(),
        # the identity reads whole page images only; every other stage sends a region's files, tables.json with them
        **({} if stage == 'document_identity' else {'tables_version': TABLES_VERSION}),
    )

def write_contract(run, value):
    """Store a stage contract once per run. A different contract for an existing run is refused with the
    fields that changed, because its saved readings were made under the old one."""
    path = run / 'contracts' / f"{value['stage']}.json"
    if path.exists():
        saved = read(path)
        if saved != value:
            changed = sorted(key for key in saved.keys() | value.keys() if saved.get(key) != value.get(key))
            if 'knowledge' in changed:
                changed.remove('knowledge')
                changed += [
                    f'knowledge/{name}'
                    for name in sorted(saved.get('knowledge', {}).keys() | value['knowledge'].keys())
                    if saved.get('knowledge', {}).get(name) != value['knowledge'].get(name)
                ]
            raise ValueError(
                f"Reading contract changed for {value['stage']} ({', '.join(changed)}); its saved readings were "
                'made under the old contract. Preserve this run and use a new --out to read again.'
            )
        return path
    dump(path, value)
    return path
