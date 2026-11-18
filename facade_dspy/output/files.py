import html
from facade_dspy.core.storage import dump


STYLE = 'body{font:16px system-ui;line-height:1.5;max-width:1200px;margin:30px auto;padding:18px;color:#24374b}a{color:#006599}table{border-collapse:collapse;width:100%}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}.scroll{overflow:auto}img{max-width:100%;height:auto}input{padding:12px;width:90%}.notice{padding:16px;background:#fff2cc}pre{white-space:pre-wrap;overflow-wrap:anywhere}'


def write_report(path, title, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'
        + html.escape(title)
        + '</title><style>'
        + STYLE
        + '</style><h1>'
        + html.escape(title)
        + '</h1>'
        + body
        + '</html>',
        encoding='utf-8',
    )


def table(rows, columns):
    return (
        '<div class="scroll"><table><thead><tr>'
        + ''.join('<th>' + html.escape(c.replace('_', ' ')) + '</th>' for c in columns)
        + '</tr></thead><tbody>'
        + ''.join(
            '<tr>'
            + ''.join(
                '<td>' + html.escape(str(r.get(c) if r.get(c) is not None else 'Unknown')) + '</td>' for c in columns
            )
            + '</tr>'
            for r in rows
        )
        + '</tbody></table></div>'
    )


DELIVERABLE_FILES = ('article_db.json', 'article_table.json', 'assembly_db.json', 'questions.json', 'review.json')


def dataset(run, name, rows):
    """JSON only. Deliverable files go to data/, intermediate datasets to data/internal/."""
    dump(run / 'data' / (f'{name}.json' if f'{name}.json' in DELIVERABLE_FILES else f'internal/{name}.json'), rows)
