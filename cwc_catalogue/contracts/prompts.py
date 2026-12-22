"""The prompts sent to the model: the reading, review, relation and identity rules. Their text is in
prompt_texts/*.md; the parts filled in from knowledge/ ({cc_parts}, {predicates} ...) are filled in here."""

from pathlib import Path

from cwc_catalogue.knowledge import rules

TEXTS = Path(__file__).with_name('prompt_texts')

def _text(name):
    """A prompt text without the blank lines around it, whatever line endings the checkout uses."""
    return (TEXTS / f'{name}.md').read_text(encoding='utf-8').strip('\n')

# Rules the reader and its checks must apply the same way: each is written once and sent in every prompt
# that needs it, so the stages cannot drift apart.
LEADER_RULE, NO_LEADER_RULE, BONDED_RULE, UNTRUSTED_RULE = (
    _text(name) for name in ('leader_rule', 'no_leader_rule', 'bonded_rule', 'untrusted_rule')
)
_READING_RULES_TEMPLATE = _text('reading') + '\n'
# Sent only for a region whose page prints a spacing, edge-distance, bound or count word (or has no text).
_PIECE_LAYOUT_TEMPLATE = '\n' + _text('piece_layout') + '\n'
# Sent only for a region of a scanned page (document/source.py scanned_page).
SCAN_RULES = '\n' + _text('scan') + '\n'

def _shared(text):
    """The shared rules and the CC / semi-SG deciding parts, filled in the same way in every prompt."""
    systems = rules.knowledge('system_profiles')['systems']
    return (
        text.replace('{leader_rule}', LEADER_RULE)
        .replace('{no_leader_rule}', NO_LEADER_RULE)
        .replace('{bonded_rule}', BONDED_RULE)
        .replace('{untrusted_rule}', UNTRUSTED_RULE)
        .replace('{cc_decided_by}', ', '.join(systems['CC']['decided_by']))
        .replace('{semi_sg_decided_by}', ', '.join(systems['semi-SG']['decided_by']))
    )

def render_reading_rules():
    """The rules sent with every region, and the piece-layout rules sent with some."""
    notation = rules.knowledge('spacing_notation')
    systems = rules.knowledge('system_profiles')['systems']
    ends = notation['rail_end_convention']
    markers = {name: values for name, values in notation.items() if name.endswith('_markers')}
    reading = (
        _shared(_READING_RULES_TEMPLATE)
        .replace('{predicates}', rules.predicate_guide())
        .replace('{cc_parts}', ', '.join(systems['CC']['typical_parts']))
        .replace(
            '{rail_ends}',
            '; '.join(f'{rail} ' + ', '.join(f'{k} = {v}' for k, v in e.items()) for rail, e in ends.items()),
        )
        .replace('{approximate_markers}', ', '.join(notation['approximate_markers']))
        .replace(
            '{profile_headings}',
            ', '.join(f"'{h}'" for h in rules.knowledge('catalogue_conventions')['profile_section_headings']),
        )
    )
    words = [
        f"     {name.removesuffix('_markers').replace('_', ' ')}: {', '.join(values)}"
        for name, values in markers.items()
    ]
    words.append('     symbols: ' + ', '.join(notation['symbol_examples']))
    return reading, _PIECE_LAYOUT_TEMPLATE.replace('{spacing_markers}', '\n'.join(words))

READING_RULES, PIECE_LAYOUT_RULES = render_reading_rules()

_REVIEW_TEMPLATE = _text('review') + '\n'
REVIEW_RULES = _shared(_REVIEW_TEMPLATE)
IDENTITY_RULES = _text('identity') + ' '  # the page numbers follow
FIELD_MAPPING_RULES = _text('field_mapping') + '\n'
RELATION_RULES = _shared(_text('relation') + '\n') + rules.predicate_guide() + '\n'
