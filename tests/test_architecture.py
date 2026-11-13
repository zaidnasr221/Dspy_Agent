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
    assert 'facade_dspy.cli' not in graph['facade_dspy.evaluation.compare_batch']



def test_layers():
    layers = {'core': 0, 'knowledge': 1, 'contracts': 2, 'document': 3,
              'backends': 4, 'catalogue': 5, 'output': 6, 'extraction': 7,
              'pipeline': 8, 'whole_page': 8, 'evaluation': 9}
    flat = {'rules': 1, 'schema': 2, 'normalize': 2, 'contract_files': 2,
            'source': 3, 'model': 4, 'backend_factory': 4, 'budget': 4,
            'openai_api': 4, 'opencode_tool': 4, 'claude_tool': 4,
            'openai_retry_guard': 4, 'dspy_steps': 7, 'fixing_trace': 7,
            'refine_extraction': 7, 'evidence_feedback': 7, 'program': 8,
            'importer': 8, 'queue': 0, 'cli': 10, '__main__': 10}
    violations = []
    def layer(name):
        parts = name.split('.')[1:]
        if not parts:
            return None
        return layers.get(parts[0], flat.get(parts[0]))
    for path in PACKAGE_ROOT.rglob('*.py'):
        relative = path.relative_to(PACKAGE_ROOT)
        if len(relative.parts) < 2:
            continue  # Phase C: enforce sources moved so far.
        source = 'facade_dspy.' + '.'.join(relative.with_suffix('').parts)
        current = layer(source)
        package = source.rpartition('.')[0]
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name('.' * node.level + (node.module or ''), package) if node.level else node.module
                if base:
                    targets = [base, *(base + '.' + alias.name for alias in node.names)]
            for target in targets:
                if target.startswith('facade_dspy.'):
                    destination = layer(target)
                    assert destination is not None, target
                    if destination > current:
                        violations.append((source, target, node.lineno))
    assert violations == []


def test_entry_points_help():
    import os
    import subprocess
    import sys
    assert os.environ.get('PYTHON_DOTENV_DISABLED') == '1'
    for module in ('facade_dspy.whole_page.reader', 'facade_dspy.whole_page.host_check',
                   'facade_dspy.evaluation.benchmark', 'facade_dspy.evaluation.compare_batch'):
        result = subprocess.run([sys.executable, '-m', module, '--help'],
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, (module, result.stderr)
        assert 'usage:' in result.stdout.lower(), module
