"""Stable checkpoint names independent of physical package layout."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PACKAGE_ROOT.parent
LOGICAL_REF: dict[str, str] = {'catalogue/articles.py': 'articles.py', 'catalogue/catalogue_databases.py': 'catalogue_databases.py', 'catalogue/assembly.py': 'assembly.py', 'catalogue/deliverables.py': 'deliverables.py', 'output/publication.py': 'publication.py', 'evaluation/benchmark.py': 'benchmark.py', 'evaluation/metric.py': 'metric.py', 'evaluation/compare_batch.py': 'compare_batch.py', 'document/references.py': 'references.py', 'document/dimension_geometry.py': 'dimension_geometry.py', 'core/storage.py': 'storage.py', 'core/locking.py': 'locking.py', 'core/profiling.py': 'profiling.py', 'core/tool_protocol.py': 'tool_protocol.py', 'core/checkpoint_compat.py': 'checkpoint_compat.py', 'whole_page/reader.py': 'index_dspy_pilot.py', 'whole_page/output.py': 'whole_page_output.py', 'whole_page/host_check.py': 'index_host_check.py', 'output/export.py': 'exports.py'}


def code_ref(path) -> str:
    physical = Path(path).resolve().relative_to(PACKAGE_ROOT.resolve()).as_posix()
    return 'code:' + LOGICAL_REF.get(physical, physical)


def code_path(ref) -> Path:
    legacy = ref.removeprefix('code:')
    physical = next((path for path, name in LOGICAL_REF.items() if name == legacy), legacy)
    root = PACKAGE_ROOT.resolve()
    path = (root / physical).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path leaves its document workspace')
    return path


def code_file(legacy_name) -> Path:
    return code_path('code:' + legacy_name)
