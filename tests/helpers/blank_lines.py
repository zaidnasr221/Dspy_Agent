"""One blank line between top-level definitions, not the two ruff format writes (team decision, #216).

After `ruff format`, run:
    python tests/helpers/blank_lines.py
tests/test_layout.py fails while any file still has two. Only blank lines are removed: the syntax tree is
unchanged, and a blank line inside a string is never touched (lines are found through the syntax tree)."""

import ast
import io
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ('facade_dspy', 'tests')

def one_blank_line(source):
    """The source with each pair of blank lines before a top-level statement or comment made one."""
    lines = source.split('\n')
    starts = {
        (n.decorator_list[0] if getattr(n, 'decorator_list', None) else n).lineno - 1 for n in ast.parse(source).body
    }
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    starts |= {t.start[0] - 1 for t in tokens if t.type == tokenize.COMMENT and t.start[1] == 0}
    drop = {i - 1 for i in starts if i >= 2 and not lines[i - 1].strip() and not lines[i - 2].strip()}
    return '\n'.join(line for i, line in enumerate(lines) if i not in drop)

def files():
    return [p for folder in FOLDERS for p in sorted((ROOT / folder).rglob('*.py'))]

def main():
    changed = 0
    for path in files():
        source = path.read_text(encoding='utf-8')
        fixed = one_blank_line(source)
        if fixed != source:
            path.write_bytes(fixed.encode('utf-8'))
            changed += 1
    print(f'{changed} files changed')

if __name__ == '__main__':
    sys.exit(main())
