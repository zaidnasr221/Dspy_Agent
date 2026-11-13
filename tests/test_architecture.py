"""Static internal imports include function-local imports, not just import-time edges."""
import ast
from importlib.util import resolve_name
from facade_dspy.core.code_refs import PACKAGE_ROOT


def test_no_import_cycles():
    modules = {}
    for path in PACKAGE_ROOT.rglob('*.py'):
        parts = list(path.relative_to(PACKAGE_ROOT).with_suffix('').parts)
        if parts[-1] == '__init__':
            parts.pop()
        modules['.'.join(['facade_dspy', *parts])] = path
    graph = {name: set() for name in modules}
    for name, path in modules.items():
        package = name if path.name == '__init__.py' else name.rpartition('.')[0]
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name('.' * node.level + (node.module or ''), package) if node.level else node.module
                targets = [base, *(base + '.' + alias.name for alias in node.names)]
            graph[name].update(target for target in targets if target in modules and target != name)
    cycles = []
    for origin in graph:
        pending = list(graph[origin])
        seen = set()
        while pending:
            node = pending.pop()
            if node == origin:
                cycles.append(origin)
                break
            if node not in seen:
                seen.add(node)
                pending.extend(graph[node])
    assert cycles == [], cycles
    assert 'facade_dspy.cli' not in graph['facade_dspy.compare_batch']
