"""One blank line between top-level definitions (#216); `python tests/helpers/blank_lines.py` fixes a file."""

import ast

from helpers.blank_lines import files, one_blank_line

SOURCE = '''import os


# note
@dec
def f():
    """a


# not a comment: inside the string"""


# --- section

class C:
    pass
'''

def test_one_blank_line_between_top_level_definitions():
    two = [p.name for p in files() if one_blank_line(p.read_text(encoding='utf-8')) != p.read_text(encoding='utf-8')]
    assert two == [], 'run: python tests/helpers/blank_lines.py'

def test_removing_blank_lines_never_changes_the_code():
    fixed = one_blank_line(SOURCE)
    assert fixed.count('\n\n\n') == 1  # only the one inside the string is kept
    assert '"""a\n\n\n# not a comment' in fixed
    assert ast.dump(ast.parse(fixed)) == ast.dump(ast.parse(SOURCE))
