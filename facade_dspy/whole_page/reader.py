"""Full-page DSPy pilot with explicit article dependencies and structured observations."""

import argparse
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

import dspy
import pymupdf
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from facade_dspy.backends.budget import Budget
from facade_dspy.backends.backend_factory import side_tool_backend
from facade_dspy.backends.model import add_side_backend_arguments
from facade_dspy.output.publication import published_directory
from facade_dspy.knowledge.rules import article_key
from facade_dspy.core.storage import dump, filehash, read, intermediate, objecthash
from facade_dspy.core.tool_protocol import IncompleteRead
from facade_dspy.contracts.schema import ProfileRole, ArticleType, EdgeReference, ViewType, SystemType


class Part(BaseModel):
    id: str
    label: str
    article_id: str | None
    location: str
    detail_id: str | None = None
    profile_role: ProfileRole | None = None
    role_clarification: str | None = None
    article_type: ArticleType | None = None
    material: str | None = None
    finish: str | None = None
    color: str | None = None
    printed_evidence: dict[str, str] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)


class Interface(BaseModel):
    source: str
    target: str
    relation: Literal['contact', 'insertion', 'bond', 'support', 'fixing', 'clamping']
    evidence: str
    fastener: str | None = None
    fastener_type: str | None = None
    passes_through: list[str] = Field(default_factory=list)
    engages_in: str | None = None
    insertion_direction: (
        Literal['exterior_to_interior', 'interior_to_exterior', 'top_down', 'bottom_up', 'side', 'other'] | None
    ) = None
    missing_information: list[str] = Field(default_factory=list)


class Lookup(BaseModel):
    article_id: str
    field: Literal['depth', 'width', 'height', 'thickness']
    question: str


class Measurement(BaseModel):
    occurrence: str
    field: str
    value: float | list[float] | str | None
    unit: str | None
    source_page: int
    evidence: str
    bound: Literal['exact', 'minimum', 'maximum', 'interval', 'approx'] | None = None
    edge_reference: EdgeReference | None = None
    basis: str | None = None
    condition: str | None = None
    missing_information: list[str] = Field(default_factory=list)


class DrawingDetail(BaseModel):
    id: str
    title: str | None = None
    view_type: ViewType | None = None
    system_type: SystemType | None = None


class Observations(BaseModel):
    parts: list[Part]
    interfaces: list[Interface]
    measurements: list[Measurement]
    lookups: list[Lookup]
    details: list[DrawingDetail] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class Resolution(BaseModel):
    measurements: list[Measurement]
    unresolved: list[str]


class ReadDrawing(dspy.Signature):
    """Read the whole original page. Record separate part occurrences with positional descriptions.
    First identify drawn interfaces, then classify only mechanisms the drawing shows. Record a plain
    contact if the mechanism is unclear. Sweep both sides of each joint and each repeated assembly
    occurrence. Examine gaskets, grooves, filler beads, pane edges, cleats and fasteners. Keep distinct
    counterpart occurrences separate. Quote or describe visible geometry for each claim. For measurements
    require clear endpoints and owner. Use occurrence "section" for dimensions spanning multiple parts.
    Request an indexed lookup for dimensions that are absent locally
    for a numbered profile. Use the physical PDF page number and no bounding boxes.
    Name each distinct drawing/table in details, classify its view_type, and assign each part a detail_id.
    For each part read profile_role and fabrication article_type (bar/piece/parameter); unknown stays null.
    Read material, finish and color ONLY when printed, quoting the exact text per field in printed_evidence.
    Drawing colors never imply a product finish. Read printed depth, spacing, edge_spacing and quantity.
    For spacing preserve max/min/interval. For edge_spacing give the printed value and edge_reference:
    rail end x0/x1, measured_from rail_end/dimension_line, signed printed offset (inward positive) and unit.
    For quantity give the printed basis (joint/end/rail/panel/assembly); never count fixing holes.
    For fixing interfaces identify the fastener occurrence, type, ordered passes_through occurrences,
    engages_in occurrence and insertion_direction only when shown. Never invent a missing path.
    Every unknown requested fact stays null and is listed in missing_information. Never measure the image.
    """

    page: int = dspy.InputField()
    observations: Observations = dspy.OutputField()


class ResolveDrawingDependencies(dspy.Signature):
    """Resolve the requested facts from the numbered source and support page images and article index.
    Check printed dimension and both endpoints on the support drawing before linking it to the same
    article and variant on the target drawing. Match each occurrence separately. Share a printed
    dimension across matching occurrences only when the drawing supports both. Cite the actual physical
    evidence page. Preserve the indexed bound and condition exactly; a maximum is not an exact dimension.
    Leave unsupported values unresolved. Return only new measurements for existing IDs.
    """

    page: int = dspy.InputField()
    observations: Observations = dspy.InputField()
    dependencies: dict = dspy.InputField()
    resolution: Resolution = dspy.OutputField()


class DrawingAdapter(dspy.JSONAdapter):
    """Run typed DSPy predictors on the existing budgeted image transport."""

    def __init__(self, backend, folder, receipts):
        super().__init__()
        self.backend, self.folder, self.receipts = backend, folder, receipts

    def __call__(self, lm, lm_kwargs, signature, demos, inputs):
        name, field = next(iter(signature.output_fields.items()))
        schema = field.annotation
        dump(
            self.folder / 'inputs.json',
            {k: v.model_dump() if isinstance(v, BaseModel) else v for k, v in inputs.items()},
        )
        try:
            receipt = self.backend.execute(
                'review', signature.instructions, schema.model_json_schema(), self.folder, lambda: None
            )
        except IncompleteRead:  # cut short by its size: read again with the larger extraction limit
            receipt = self.backend.execute(
                'extraction', signature.instructions, schema.model_json_schema(), self.folder, lambda: None
            )
        self.receipts.append(receipt['raw_response'])
        return [{name: schema.model_validate(receipt['output'])}]


def find_dependencies(observations, index, page):
    """Retrieve only exact-article, portable facts requested by the reader."""
    article_ids = {article_key(part.article_id) for part in observations.parts if part.article_id}
    dependencies = {}
    for lookup in observations.lookups:
        key = article_key(lookup.article_id)
        if key not in article_ids:
            continue
        entry = index.get(key, {})
        facts = []
        for fact in entry.get('properties', {}).get(lookup.field, []):
            if (
                fact.get('portable')
                and not fact.get('condition')
                and not entry.get('conflicts')
                and fact.get('page')
                and fact['page'] != page
                and fact.get('value') is not None
            ):
                item = {name: fact.get(name) for name in ('page', 'value', 'unit', 'bound', 'condition', 'evidence')}
                if item not in facts:
                    facts.append(item)
        if facts:
            dependencies.setdefault(key, {})[lookup.field] = sorted(
                facts, key=lambda f: (f['page'], str(f['value']), f.get('unit') or '')
            )
    return dependencies


def same_value(a, b):
    """Numeric JSON representation is not a difference in the printed engineering value."""
    if isinstance(a, list) or isinstance(b, list):
        return (
            isinstance(a, list)
            and isinstance(b, list)
            and len(a) == len(b)
            and all(same_value(x, y) for x, y in zip(a, b))
        )
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)


def reading_contract(page, source, index):
    """Only reading inputs invalidate a saved read; exports can be regenerated without calls."""
    from facade_dspy.core.checkpoint_compat import WHOLE_PAGE_READING_VERSION

    support = {
        fact.get('page')
        for row in index.values()
        for facts in row.get('properties', {}).values()
        for fact in facts
        if fact.get('portable') and isinstance(fact.get('page'), int)
    }
    images = {
        str(p): filehash(source / 'images' / f'p{p:04}.png')
        for p in sorted({page} | support)
        if (source / 'images' / f'p{p:04}.png').is_file()
    }
    return dict(
        version=WHOLE_PAGE_READING_VERSION,
        images=images,
        index=objecthash(index),
        signatures=objecthash(
            [
                ReadDrawing.instructions,
                ResolveDrawingDependencies.instructions,
                Observations.model_json_schema(),
                Resolution.model_json_schema(),
            ]
        ),
    )


def run_page(page, source, out, backend, index):
    folder = out / 'data' / 'internal' / f'page-{page}'
    legacy = out / f'page-{page}'
    if legacy.exists():
        raise ValueError(
            'legacy whole-page checkpoint is stale for the extended reading contract; use a fresh approved run'
        )
    contract = reading_contract(page, source, index)
    manifest = folder / 'reading_contract.json'
    checkpoint = folder / 'observations.json'
    if checkpoint.exists():
        if not manifest.is_file() or read(manifest) != contract:
            raise ValueError(
                'Source, dependencies or reading contract changed; checkpoint is stale. Use a fresh approved run.'
            )
        if (folder / 'result.json').is_file():
            return read(folder / 'result.json')
    read_folder = folder / 'read'
    read_folder.mkdir(parents=True, exist_ok=True)
    image = source / 'images' / f'p{page:04}.png'
    shutil.copyfile(image, read_folder / image.name)
    receipts = []
    lm = dspy.LM('openai/catalogue-backend', cache=False)  # a name only: the adapter calls the backend
    checkpoint = folder / 'observations.json'
    if checkpoint.exists():
        observations = Observations.model_validate(read(checkpoint))
        receipts = read(read_folder / 'receipts.json')
    else:
        with dspy.context(lm=lm, adapter=DrawingAdapter(backend, read_folder, receipts)):
            observations = dspy.Predict(ReadDrawing)(page=page).observations
        dump(read_folder / 'receipts.json', receipts)
        dump(checkpoint, observations.model_dump())
        dump(manifest, contract)
    parts = {p.id: p for p in observations.parts}
    if len(parts) != len(observations.parts) or any(
        edge.source == edge.target or edge.source not in parts or edge.target not in parts or not edge.evidence.strip()
        for edge in observations.interfaces
    ):
        raise ValueError(f'Invalid relationship occurrence on page {page}')
    dependencies = find_dependencies(observations, index, page)
    dump(folder / 'dependencies.json', dependencies)
    section_measurements = []
    local = []
    unresolved = []
    for measurement in observations.measurements:
        if measurement.source_page != page or not measurement.evidence.strip():
            unresolved.append(f'{measurement.field}: missing local evidence')
        elif measurement.occurrence in parts:
            local.append(measurement)
        elif measurement.occurrence == 'section' or any(
            word in measurement.occurrence.casefold() for word in ('assembly', 'joint')
        ):
            section_measurements.append(measurement.model_dump())
        else:
            unresolved.append(f'{measurement.field}: unknown occurrence {measurement.occurrence}')
    observations.measurements = local
    resolution = Resolution(measurements=[], unresolved=[])
    if dependencies:
        support = {fact['page'] for fields in dependencies.values() for facts in fields.values() for fact in facts}
        support = sorted(support, key=lambda n: (abs(n - page), n))[:3]
        resolve_folder = folder / 'resolve'
        resolve_folder.mkdir(exist_ok=True)
        for number in [page, *support]:
            name = f'p{number:04}.png'
            shutil.copyfile(source / 'images' / name, resolve_folder / name)
        with dspy.context(lm=lm, adapter=DrawingAdapter(backend, resolve_folder, receipts)):
            resolution = dspy.Predict(ResolveDrawingDependencies)(
                page=page, observations=observations, dependencies=dependencies
            ).resolution
        checked = []
        for m in resolution.measurements:
            node = parts.get(m.occurrence)
            facts = (
                dependencies.get(article_key(node.article_id), {}).get(m.field, []) if node and node.article_id else []
            )
            if (
                m.source_page in support
                and m.evidence.strip()
                and any(
                    f['page'] == m.source_page
                    and same_value(m.value, f['value'])
                    and m.unit == f['unit']
                    and (m.bound or 'exact') == (f.get('bound') or 'exact')
                    and m.condition == f.get('condition')
                    for f in facts
                )
            ):
                checked.append(m)
            else:
                resolution.unresolved.append(f'{m.occurrence}: {m.field} was not supported by an indexed source')
        resolution.measurements = checked
    result = dict(
        page=page,
        observations=observations.model_dump(),
        dependencies=dependencies,
        section_measurements=section_measurements,
        resolution=resolution.model_dump(),
        unresolved_local=unresolved,
        receipts=receipts,
    )
    dump(folder / 'result.json', result)
    return result


def prepare_pdf(pdf, source, pages, index):
    """Render full target pages and indexed support candidates from the original PDF."""
    identity = source / 'document.json'
    sha256 = filehash(pdf)
    if identity.exists() and read(identity)['sha256'] != sha256:
        raise ValueError('Source PDF changed. Use a new output directory.')
    support = {
        fact.get('page')
        for row in index.values()
        for facts in row.get('properties', {}).values()
        for fact in facts
        if fact.get('portable') and isinstance(fact.get('page'), int)
    }
    with pymupdf.open(pdf) as document:
        if any(not 1 <= page <= len(document) for page in pages):
            raise ValueError(f'Physical page numbers must be between 1 and {len(document)}')
        images = source / 'images'
        images.mkdir(parents=True, exist_ok=True)
        for number in sorted(set(pages) | {n for n in support if 1 <= n <= len(document)}):
            path = images / f'p{number:04}.png'
            if not path.exists():
                page = document[number - 1]
                scale = 2000 / max(page.rect.width, page.rect.height)
                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(path)
        dump(identity, dict(sha256=sha256, page_count=len(document)))
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalogue', type=Path, help='Local PDF or saved catalogue output directory')
    parser.add_argument('--pages', type=int, nargs='+', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--budget-usd', type=float, required=True)
    parser.add_argument('--reasoning-effort', choices=('low', 'medium'), default='low')
    parser.add_argument('--index', type=Path, help='Article index JSON for the same catalogue')
    parser.add_argument('--workers', type=int, choices=range(1, 17), default=1)
    parser.add_argument('--resume', action='store_true')
    add_side_backend_arguments(parser)
    args = parser.parse_args()
    load_dotenv()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=args.resume)
    internal = out / 'data' / 'internal'
    internal.mkdir(parents=True, exist_ok=True)
    if args.catalogue.is_file():
        index = read(args.index) if args.index else {}
        source = prepare_pdf(args.catalogue, out / 'source_input', args.pages, index)
    else:
        source = published_directory(args.catalogue)
        index_path = args.index or intermediate(source, 'article_index')
        index = read(index_path) if args.index or index_path.is_file() else {}
    budget = Budget(out, args.budget_usd, 0.06)
    backend = side_tool_backend(
        args, None if args.catalogue.is_file() else args.catalogue, out, budget, reasoning_effort=args.reasoning_effort
    )

    def extract(page):
        return run_page(page, source, out, backend, index)

    pages, errors = {}, {}
    if args.resume:
        # Include compatible completed pages outside this invocation's requested subset.
        for saved in sorted(internal.glob('page-*/result.json')):
            record = read(saved)
            number = record['page']
            if number in args.pages:
                continue
            manifest = saved.parent / 'reading_contract.json'
            if not manifest.is_file() or read(manifest) != reading_contract(number, source, index):
                errors[number] = 'Unrequested cached page is stale; use a fresh approved run.'
            else:
                pages[number] = record
        if errors:
            dump(internal / 'resume_errors.json', errors)
            raise SystemExit(1)
    finished = 0
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        jobs = {executor.submit(extract, page): page for page in dict.fromkeys(args.pages)}
        for future in as_completed(jobs):
            page = jobs[future]
            finished += 1
            try:
                pages[page] = future.result()
            except Exception as exc:
                errors[page] = f'{type(exc).__name__}: {exc}'
            dump(
                internal / 'pilot.json',
                dict(
                    pages=[pages[p] for p in sorted(pages)],
                    errors=errors,
                    cost=budget.summary(),
                    requested_pages=args.pages,
                ),
            )
            print(
                f"{finished}/{len(jobs)} requested page attempts finished "
                f"({len(pages)} complete, {len(errors)} need attention)",
                flush=True,
            )
    if errors:
        raise SystemExit(1)  # Keep previously published DBs intact on a failed resume.
    from facade_dspy.whole_page.output import export_pages

    export_pages(args.catalogue.stem, [pages[p] for p in sorted(pages)], out, errors)
    print(out / 'data' / 'review.json')
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
