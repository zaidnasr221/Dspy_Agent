"""The reviewer's open questions (questions.json): how one is made, listed once, and closed by an answer.

A question about an article's fields carries what it asks about (`about`: its profile_id and fields). An answer
(answers.json: profile_id, field, value) closes the questions about its field by that record, never by reading
the message; the record is internal and is left out of questions.json.
"""

import json

from cwc_catalogue.postprocess.scope import boilerplate

ABOUT = '_about'

def question(category, message, provenance, about=None, **fields):
    """One open question: its category and message, any fields naming what it is about, then where it is printed
    (the key order of questions.json). about: (profile_id, fields) of an article, for answers to close it."""
    item = dict(category=category, message=message, **fields, provenance=provenance)
    if about is not None:
        profile_id, names = about
        item[ABOUT] = dict(profile_id=profile_id, fields=list(names))
    return item

def not_printed(profile_id, fields, provenance):
    """The fields an article does not print: one question, which answers shorten field by field."""
    return question('missing_information', _not_printed(profile_id, fields), provenance, about=(profile_id, fields))

def _not_printed(profile_id, fields):
    return f"{profile_id}: not printed: {', '.join(fields)}"

def close(questions, answer):
    """The questions left open once an answer fills a field: those about exactly that field of that article are
    closed ('depth' is not 'depth_rule'), and the field leaves the article's list of fields not printed."""
    pid, field = answer['profile_id'], answer['field']
    kept = []
    for item in questions:
        about = item.get(ABOUT)
        if not about or about['profile_id'] != pid or field not in about['fields']:
            kept.append(item)
        elif item['category'] == 'missing_information' and len(about['fields']) > 1:
            fields = [f for f in about['fields'] if f != field]
            kept.append(dict(item, message=_not_printed(pid, fields), **{ABOUT: dict(about, fields=fields)}))
    return kept

def asked_fields(questions, profile_id):
    """The fields the open questions about one article ask for."""
    return {
        f
        for item in questions
        if (item.get(ABOUT) or {}).get('profile_id') == profile_id
        for f in item[ABOUT]['fields']
    }

def public(questions):
    """The questions as questions.json lists them: without what they are about internally."""
    return [{k: v for k, v in item.items() if k != ABOUT} for item in questions]

def tidy(questions):
    """Open questions only: boilerplate model notes go to data/internal/model_notes.json,
    identical questions (all fields equal) on the same page are listed once, ordered by page then category."""
    notes, kept, seen = [], [], set()
    for item in questions:
        if item.get('category') == 'source_or_model_question' and boilerplate(item.get('message')):
            notes.append(item)
            continue
        page = _page(item)
        # Every field but the provenance tells questions apart: many share one message and name their
        # article, rail or field in other keys, and must not be merged into one.
        fields = json.dumps({k: v for k, v in item.items() if k != 'provenance'}, sort_keys=True, default=str)
        if (fields, page) in seen:
            continue
        seen.add((fields, page))
        kept.append(item)
    return sorted(kept, key=lambda q: (_page(q) if isinstance(_page(q), int) else 10**9, str(q.get('category')))), notes

def _page(item):
    return (item.get('provenance') or {}).get('pdf_page') if isinstance(item.get('provenance'), dict) else None
