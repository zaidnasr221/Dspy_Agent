"""Side tool: the field each name left in other may belong to, proposed by the model for review.

Not part of the pipeline: nothing it writes changes an output. It reads a finished run's detail outputs,
takes the names in other that no field takes (the knowledge maps the names it knows by their words:
articles.field_name, deliverables.other_name), and asks the model, in one text call per 80 names, which
field each belongs to, or other. The answers are written for the reviewer and the engineer:

    python -m cwc_catalogue.tools.field_map <results folder> --budget-usd 1
    -> <results folder>/field_mapping/field_map_proposals.json  {name: {target, reason, examples}}
    -> <results folder>/field_mapping/field_map_review.csv      one row per name, an empty 'approved' column

A name already answered is not asked again (a rerun only pays for new names).
"""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

from cwc_catalogue.postprocess.angles import ANGLE_PROPERTIES
from cwc_catalogue.postprocess.deliverables import IN_NAME, SIZES, infill_name, other_name
from cwc_catalogue.core.storage import dump, read
from cwc_catalogue.knowledge.fields import ARTICLE_FIELDS

# names the outputs already handle by name: the fields, sizes and angles, and the other values they publish as
# they are (a rule, what a count is per, a packing unit); infill names are handled by their value (infill_name)
KNOWN = {
    *ARTICLE_FIELDS,
    *SIZES,
    *IN_NAME,
    *ANGLE_PROPERTIES,
    'length_rule',
    'quantity_rule',
    'quantity_basis',
    'packing_unit',
    'alternative',
    'system_variant',
    'applicability',
    'designation',
    'note',
}
EXAMPLES = 3
BATCH = 80  # names per call: their answers with reasons fit the output cap

def unknown_names(outputs, answered=()):
    """The names in the articles' other that no field takes and that are not answered yet, each with a few
    values and the part it was read for: [{name, examples: [{value, unit, part}]}], by name."""
    found = defaultdict(list)
    for output in outputs:
        for row in output['article_database']:
            for key, value in (row.get('other') or {}).items():
                name = other_name(key, row.get('profile_role'))
                if name in KNOWN or name in answered or infill_name(name, value if isinstance(value, dict) else None):
                    continue
                if len(found[name]) < EXAMPLES:
                    fact = value if isinstance(value, dict) else dict(value=value)
                    part = row.get('profile_role') or row.get('label') or row.get('profile_id')
                    found[name].append(dict(value=str(fact.get('value'))[:80], unit=fact.get('unit'), part=part))
    return [dict(name=name, examples=examples) for name, examples in sorted(found.items())]

def propose(outputs, backend, folder, saved):
    """saved ({name: {target, reason, examples}}) with the model's answer for each name not in it yet."""
    from cwc_catalogue.backends.typed_reply import execute_typed
    from cwc_catalogue.contracts.prompts import FIELD_MAPPING_RULES
    from cwc_catalogue.contracts.schema import FieldMapping

    names = unknown_names(outputs, saved)
    folder.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(names), BATCH):
        batch = {item['name']: item for item in names[start : start + BATCH]}
        dump(folder / 'names.json', list(batch.values()))
        reply = execute_typed(backend, 'field_mapping', FIELD_MAPPING_RULES, FieldMapping, folder)
        for choice in FieldMapping.model_validate(reply['output']).mappings:
            if choice.name in batch:  # a name it was not asked about is left out
                saved[choice.name] = dict(
                    target=choice.target, reason=choice.reason, examples=batch[choice.name]['examples']
                )
    return saved

def write_review(path, saved):
    """One row per name for the engineer: the proposed field, why, its values, and an empty 'approved'."""
    with path.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.writer(handle)
        writer.writerow(['name', 'proposed_field', 'reason', 'examples', 'approved'])
        for name, entry in sorted(saved.items()):
            examples = ' | '.join(
                f"{e['value']}{' ' + e['unit'] if e.get('unit') else ''} ({e['part']})" for e in entry['examples']
            )
            writer.writerow([name, entry['target'], entry['reason'], examples, ''])

def main():
    from dotenv import load_dotenv

    from cwc_catalogue.backends.budget import Budget
    from cwc_catalogue.backends.model import add_model_arguments, side_tool_backend
    from cwc_catalogue.core.locking import exclusive_lock
    from cwc_catalogue.output.publication import published_directory

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path, help='A finished results folder')
    parser.add_argument('--budget-usd', type=float, required=True)
    add_model_arguments(parser, side_tool=True)
    args = parser.parse_args()
    load_dotenv()
    outputs = read(published_directory(args.run) / 'data' / 'internal' / 'detail_outputs.json')
    out = (args.run / 'field_mapping').resolve()
    out.mkdir(parents=True, exist_ok=True)
    budget = Budget(out, args.budget_usd, 0.1)
    with exclusive_lock(out / '.field_map.lock'):
        budget.recover_in_flight()
        path = out / 'field_map_proposals.json'
        saved = read(path) if path.exists() else {}
        try:
            saved = propose(outputs, side_tool_backend(args, args.run, out, budget), out / 'request', saved)
        finally:
            dump(path, saved)
            write_review(out / 'field_map_review.csv', saved)
    moved = sum(entry['target'] != 'other' for entry in saved.values())
    print(dict(names=len(saved), proposed_to_a_field=moved, review=str(out / 'field_map_review.csv')))

if __name__ == '__main__':
    main()
