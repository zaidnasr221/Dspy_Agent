"""Stable checkpoint names independent of physical package layout."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PACKAGE_ROOT.parent
LOGICAL_REF: dict[str, str] = {}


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
