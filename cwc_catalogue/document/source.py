"""Download once, bind evidence to the PDF hash, and prepare local reference units."""

from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
import hashlib
import json
import os
import re
import shutil
import tempfile
import traceback
import pymupdf
from cwc_catalogue.core.storage import dump, read, filehash
from cwc_catalogue.core.page_numbers import infer_printed_pages, margin_page_number, printed_page_resolver
from cwc_catalogue.document.references import PAGE, RELATIVE
from cwc_catalogue.document.tables import page_tables, page_words, region_tables
from cwc_catalogue.knowledge.rules import knowledge

# 2: the ruled tables of each page (ruled_tables). 3: those of long or dashed article numbers too. 4: their
# column names read from the top of the header. Raise it when a change to index_page or document/tables.py changes a
# record: a resumed run and a replay take the records of this version as they are.
INDEX_VERSION = 'native-images-regions-4'

INDEX_PATTERN_KEYS = (
    'index_drawing_reference_patterns',
    'article_reference_patterns',
    'drawing_candidate_prefixes',
    'page_label_patterns',
)

def index_conventions():
    """Reference, drawing and page-label patterns of the local index, read from
    knowledge/catalogue_conventions.json: a manufacturer's convention is data, never code.
    Returns (reference regex, drawing-candidate prefix regex, page-label regex, sha256 of the pattern lists).
    The hash covers the pattern lists only, so editing a note in the file keeps existing indexes valid."""
    from cwc_catalogue.knowledge.rules import KNOWLEDGE_DIR

    conventions = json.loads((KNOWLEDGE_DIR / 'catalogue_conventions.json').read_text(encoding='utf-8'))
    patterns = {key: list(conventions[key]) for key in INDEX_PATTERN_KEYS}
    either = lambda items: '|'.join(f'(?:{p})' for p in items)
    reference = re.compile(
        r'\b(?:'
        + either(patterns['index_drawing_reference_patterns'] + patterns['article_reference_patterns'])
        + r')\b'
    )
    drawing = re.compile(either(patterns['drawing_candidate_prefixes']), re.I)
    labels = re.compile(either(patterns['page_label_patterns']))
    sha = hashlib.sha256(json.dumps(patterns, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return reference, drawing, labels, sha

def matches(pattern, text):
    """Whole matches in order. finditer + group(0), so a pattern with a capturing group still yields
    the whole reference (findall would return the group)."""
    return [m.group(0) for m in pattern.finditer(text)]

def acquire(pdf_url, out, max_bytes=300_000_000):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    parsed = urlsplit(pdf_url)
    if parsed.scheme not in ['http', 'https', 'file'] or parsed.username or parsed.password:
        raise ValueError('Use an HTTP(S) PDF URL, or file:// for local/replay work; no embedded credentials')
    public_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', ''))
    with tempfile.NamedTemporaryFile(dir=out, suffix='.pdf.part', delete=False) as temp:
        partial = Path(temp.name)
        try:
            with urlopen(Request(pdf_url, headers={'User-Agent': 'cwc-catalogue/0.1'}), timeout=45) as stream:
                length = stream.headers.get('Content-Length')
                if length and int(length) > max_bytes:
                    raise ValueError('PDF exceeds the download size limit')
                total = 0
                while chunk := stream.read(1024 * 1024):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError('PDF exceeds the download size limit')
                    temp.write(chunk)
            temp.flush()
            with partial.open('rb') as check:
                if b'%PDF-' not in check.read(1024):
                    raise ValueError('The URL did not return a PDF')
        except BaseException:
            temp.close()
            partial.unlink(missing_ok=True)
            raise
    sha = filehash(partial)
    run = out / sha[:20]
    run.mkdir(exist_ok=True)
    target = run / 'source.pdf'
    if target.exists():
        if filehash(target) != sha:
            partial.unlink()
            raise ValueError('Stored PDF hash mismatch')
        partial.unlink()
    else:
        os.replace(partial, target)
    with pymupdf.open(target) as pdf:
        if pdf.needs_pass:
            raise ValueError('A password-protected PDF requires an unlocked source copy')
        count = len(pdf)
        if count < 1 or count > 2000:
            raise ValueError('PDF page count is outside the supported limit (1–2000)')
        metadata = pdf.metadata
    path = run / 'source.json'
    if not path.exists():
        dump(path, dict(source_sha256=sha, source_url=public_url, page_count=count, pdf_metadata=metadata))
    elif read(path)['source_sha256'] != sha:
        raise ValueError('Existing workspace belongs to a different PDF')
    return run

def index_workers():
    """Processes that index pages at once: CWC_INDEX_WORKERS, else the CPU count less one, at most 8."""
    value = os.environ.get('CWC_INDEX_WORKERS')
    if value:
        return max(1, int(value))
    return max(1, min(8, (os.cpu_count() or 2) - 1))

def reuse_index(run, saved):
    """Take the page index of the saved run instead of reading every page again: only a page read from the same
    PDF by this index version and these patterns, with its image unchanged. Any other page is read by index."""
    for folder in ('index', 'images'):
        (run / folder).mkdir(exist_ok=True)
    current = (read(run / 'source.json')['source_sha256'], INDEX_VERSION, index_conventions()[3])
    for cache in sorted((saved / 'index').glob('p*.json')):
        record, image = read(cache), saved / 'images' / f'{cache.stem}.png'
        made_from = (record.get('source_sha256'), record.get('index_version'), record.get('index_patterns_sha256'))
        target = run / 'index' / cache.name
        if (
            made_from == current
            and not target.exists()
            and image.is_file()
            and filehash(image) == record['image_sha256']
        ):
            shutil.copyfile(image, run / 'images' / image.name)
            shutil.copyfile(cache, target)

def index(run, queue):
    """One record per page (index/pNNNN.json) and its image. Pages not indexed yet are read in parallel processes
    (each page on its own: the same records in any order); checking and the queue stay in this process."""
    source = read(run / 'source.json')
    pages = []
    conventions_sha = index_conventions()[3]
    todo = [n for n in range(1, source['page_count'] + 1) if not (run / 'index' / f'p{n:04}.json').exists()]
    (run / 'images').mkdir(exist_ok=True)
    (run / 'index').mkdir(exist_ok=True)
    workers = min(index_workers(), len(todo))
    if workers > 1 and len(todo) >= 8:  # a few pages are quicker read here than in new processes
        print(f'[local_index] reading {len(todo)} pages in {workers} processes', flush=True)
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        # new processes, never forked: a fork of a process running threads can hang (and Windows only spawns)
        with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context('spawn')) as pool:
            for number in pool.map(index_page, [run] * len(todo), todo, chunksize=4):
                print(f'[local_index] page {number}: native text, image and tables', flush=True)
    else:
        for number in todo:
            index_page(run, number)
            print(f'[local_index] page {number}: native text, image and tables', flush=True)
    for number in range(1, source['page_count'] + 1):
        cache = run / 'index' / f'p{number:04}.json'
        image = run / 'images' / f'p{number:04}.png'
        record = read(cache)
        if record['source_sha256'] != source['source_sha256'] or record['index_version'] != INDEX_VERSION:
            raise ValueError('Index configuration/source changed; create a new workspace')
        if record.get('index_patterns_sha256') != conventions_sha:
            raise ValueError('catalogue_conventions.json changed since this index was built; create a new workspace')
        if not image.exists() or filehash(image) != record['image_sha256']:
            raise ValueError('Source image changed or missing')
        jid = f'p{number:04}:index'
        # The record carries INDEX_VERSION and the conventions hash (checked above), so no source file is an input.
        queue.register(jid, 'local_index', str(number), [cache, image, run / 'source.json'])
        state = queue.status(jid)
        if state == 'pending':
            queue.run(jid, lambda spec, c=cache, i=image: {'outputs': [c, i], 'new_api_cost_usd': 0})
        elif state == 'stale':
            raise ValueError('Index checkpoint is stale; inspect the saved evidence before continuing')
        pages.append(record)
        print(f'[local_index] page {number}: checkpoint completed', flush=True)
    pages = enrich_printed_page_index(run, pages)
    dump(run / 'reference_index.json', pages)
    return pages

def index_page(run, number):
    """Index one page: its native text and lines, its image, its table and reference candidates and its ruled
    tables (read once here for every region of the page). Writes index/pNNNN.json and images/pNNNN.png; prints
    nothing (it may run in another process). Returns the page number."""
    source = read(run / 'source.json')
    reference, drawing, page_labels, conventions_sha = index_conventions()
    cache = run / 'index' / f'p{number:04}.json'
    image = run / 'images' / f'p{number:04}.png'
    with pymupdf.open(run / 'source.pdf') as pdf:
        page = pdf[number - 1]
        w, h = page.rect.width, page.rect.height
        groups = defaultdict(list)
        for word in page.get_text('words'):
            groups[word[5], word[6]].append(word)
        lines = []
        for group in groups.values():
            group.sort(key=lambda a: a[0])
            # words come in unrotated coordinates; the page (and its image) is shown rotated
            boxes = [pymupdf.Rect(a[:4]) * page.rotation_matrix for a in group]
            lines.append(
                dict(
                    text=' '.join(a[4] for a in group),
                    bbox=[
                        max(0, min(r.x0 for r in boxes) / w),
                        max(0, min(r.y0 for r in boxes) / h),
                        min(1, max(r.x1 for r in boxes) / w),
                        min(1, max(r.y1 for r in boxes) / h),
                    ],
                )
            )
        text = page.get_text()
        page.get_pixmap(matrix=pymupdf.Matrix(2000 / max(w, h), 2000 / max(w, h)), alpha=False).save(image)
        footers = [a['text'] for a in lines if a['bbox'][1] > 0.94]
        labels = matches(page_labels, ' '.join(footers))
        tables = []
        try:
            for t in page.find_tables(strategy='text', paths=[]).tables:
                if t.row_count >= 3 and t.col_count >= 2:
                    tables.append(
                        dict(
                            bbox=[t.bbox[0] / w, t.bbox[1] / h, t.bbox[2] / w, t.bbox[3] / h],
                            rows=t.row_count,
                            columns=t.col_count,
                        )
                    )
        except Exception as exc:
            traceback.print_exc()
            tables = [{'triage_error': type(exc).__name__}]
        # the ruled tables read from the page's lines and words (tables.py): sent beside each region of the page
        ruled = [
            dict(box=t['box'], header=t['header'], rows=t['rows'], sections=t['sections'])
            for t in page_tables(page, page_words(page))
        ]
    # The body fallback preserves coverage outside any heuristic table boundaries.
    refs = sorted(set(matches(reference, text)))
    regions = [dict(kind='table_candidate', boundary_status='unverified_text_alignment', **t) for t in tables]
    if any(drawing.match(r) for r in refs):
        regions.append(
            dict(kind='drawing_candidate', bbox=[0.015, 0.05, 0.985, 0.94], boundary_status='coarse_unverified')
        )
    regions.append(dict(kind='full_page_coverage_fallback', bbox=[0, 0, 1, 1], boundary_status='coverage_only'))
    dump(
        cache,
        dict(
            source_sha256=source['source_sha256'],
            index_version=INDEX_VERSION,
            pdf_page=number,
            printed_page=labels[-1] if labels else None,
            native_text=text,
            native_lines=lines,
            index_patterns_sha256=conventions_sha,
            reference_candidates=refs,
            table_candidates=tables,
            ruled_tables=ruled,
            region_candidates=regions,
            image_sha256=filehash(image),
            image=f'images/{image.name}',
            ocr_status='Not performed by local indexing; visual reading is tracked by region jobs',
        ),
    )
    return number

# An article mentioned in a page's text: the catalogue's article patterns (knowledge/catalogue_conventions.json),
# or a compact number, with a printed variant size ('<article_no>-<size>').
ARTICLE_TOKEN = re.compile(
    r'(?<![\w.-])(?:'
    + '|'.join(
        f'(?:{p})' for p in [*knowledge('catalogue_conventions')['article_reference_patterns'], r'\d{5,8}[A-Z]?']
    )
    + r')(?:-\d+(?:\.\d+)?)?(?![\w.-])',
    re.I,
)

def article_mentions(text):
    # OCR sometimes fuses a lower-case label with its following numeric callout.
    text = re.sub(r'(?<=[a-z])(?=\d{5,8}(?!\d))', ' ', text)
    return {re.sub(r'\s+', '', match.group()).upper() for match in ARTICLE_TOKEN.finditer(text)}

def support_pages(pages, target, articles, limit=2):
    """Return bounded candidates with their match reason, retaining original PDF numbering."""
    ranked = []
    for page in pages:
        number = page['pdf_page']
        if number == target or re.search(r'^\s*INDEX\s*$', page['text'], re.I | re.M):
            continue
        mentions = article_mentions(page['text'])
        matches = sorted(articles & mentions)
        if matches:
            ranked.append(dict(pdf_page=number, articles=matches, reason='article_match', listed=len(mentions)))
    chosen, covered = [], set()
    while ranked and len(chosen) < limit:
        # Most new articles first; then the page that lists the most article numbers (a parts table, not a
        # drawing that names one part); then the nearest.
        candidate = min(
            ranked,
            key=lambda p: (
                -len(set(p['articles']) - covered),
                -p['listed'],
                abs(p['pdf_page'] - target),
                p['pdf_page'],
            ),
        )
        ranked.remove(candidate)
        chosen.append({k: v for k, v in candidate.items() if k != 'listed'})
        covered.update(candidate['articles'])
    return chosen

def ocr_engine():
    """The local OCR engine (rapidocr 3 on ONNX Runtime, the optional `ocr` extra), two threads per process."""
    try:
        from rapidocr import RapidOCR
    except ImportError as error:
        raise RuntimeError('This needs the OCR extra: pip install -e ".[ocr]"') from error
    return RapidOCR(
        params={
            'Global.log_level': 'warning',  # no per-model INFO lines in pipeline.log
            'EngineConfig.onnxruntime.intra_op_num_threads': 2,
            'EngineConfig.onnxruntime.inter_op_num_threads': 1,
        }
    )

def ocr_rows(engine, png):
    """OCR one PNG image: a list of (box of 4 points, text, confidence), the shape the evidence code reads."""
    result = engine(png)
    texts = getattr(result, 'txts', None)
    if not texts or getattr(result, 'boxes', None) is None:
        return []  # a line without a box cannot be placed on the page
    return [(box, text, float(score)) for box, text, score in zip(result.boxes.tolist(), texts, result.scores)]

def _ocr_lines(found, width, height):
    """The OCR rows read with confidence, as text lines with a page-relative bbox (like native_lines)."""
    return [
        dict(
            text=text,
            bbox=[
                min(p[0] for p in box) / width,
                min(p[1] for p in box) / height,
                max(p[0] for p in box) / width,
                max(p[1] for p in box) / height,
            ],
        )
        for box, text, confidence in found or []
        if confidence >= OCR_MIN_CONFIDENCE
    ]

def enrich_printed_page_index(run, pages):
    """Read page labels from native margins or cached OCR evidence, then infer missing labels."""

    rows = [dict(page) for page in pages]
    for page in rows:
        native = margin_page_number(page.get('native_lines', []))
        if native is not None:
            page.update(printed_page=native, printed_page_source='native')
            continue
        if page.get('printed_page') is not None and page.get('printed_page_source') != 'inferred':
            continue
        path = run / 'search_ocr_v1' / f"p{page['pdf_page']:04}.json"
        cached = read(path) if path.is_file() else {}
        # the page label from the saved OCR lines, so a new label rule needs no new OCR
        printed = margin_page_number(cached.get('lines') or [])
        if printed is not None:
            page.update(printed_page=printed, printed_page_source='ocr')
    return infer_printed_pages(rows)

OCR_ZOOM_PIXELS = 1700
OCR_MIN_CONFIDENCE = 0.60
_OCR_ENGINE = None

def _ocr_settings():
    """Everything that changes a search-OCR result; part of the shared cache key."""
    try:
        from importlib.metadata import version

        engine = 'rapidocr-' + version('rapidocr')
    except Exception:
        engine = 'rapidocr-unknown'
    return f'{engine}_px{OCR_ZOOM_PIXELS}_c{OCR_MIN_CONFIDENCE}_v2'

def _shared_ocr_dir(run):
    """Search OCR shared by every run of the same PDF bytes (outside run folders, never committed)."""
    from cwc_catalogue.core.code_refs import PROJECT_ROOT

    base = Path(os.environ.get('CWC_OCR_CACHE') or PROJECT_ROOT / '.cache' / 'search_ocr')
    return base / read(run / 'source.json')['source_sha256'] / _ocr_settings()

def _ocr_page(pdf_path, number):
    """OCR one page (runs in a worker process; one engine per process)."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = ocr_engine()
    with pymupdf.open(pdf_path) as pdf:
        page = pdf[number - 1]
        zoom = OCR_ZOOM_PIXELS / max(page.rect.width, page.rect.height)
        image = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        found = ocr_rows(_OCR_ENGINE, image.tobytes('png'))
    lines = _ocr_lines(found, image.width, image.height)
    return {
        'text': '\n'.join(row[1] for row in (found or []) if row[2] >= OCR_MIN_CONFIDENCE),
        'method': 'ocr',
        'lines': lines,
    }

def ocr_workers():
    value = os.environ.get('CWC_OCR_WORKERS')
    if value:
        return max(1, int(value))
    return max(1, min(4, (os.cpu_count() or 2) - 1))

def ocr_pages(run, pages, folder='search_ocr_v1'):
    """Fill run/<folder>: native text, then the shared cache, then local OCR in parallel."""
    cache = run / folder
    shared = None
    missing = []
    for record in pages:
        number = record['pdf_page']
        path = cache / f'p{number:04}.json'
        if path.exists():
            continue
        native = record['native_text']
        # A title or footer alone doesn't make drawing callouts searchable.
        if len(native.strip()) >= 180 and article_mentions(native):
            dump(path, {'text': '', 'method': 'native'})
        else:
            shared = shared or _shared_ocr_dir(run)
            if (shared / path.name).is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(shared / path.name, path)
            else:
                missing.append(number)
    if not missing:
        return
    workers = min(ocr_workers(), len(missing))
    if workers == 1:
        results = ((number, _ocr_page(run / 'source.pdf', number)) for number in missing)
    else:
        from concurrent.futures import ProcessPoolExecutor

        pool = ProcessPoolExecutor(max_workers=workers)
        futures = [(number, pool.submit(_ocr_page, run / 'source.pdf', number)) for number in missing]
        results = ((number, future.result()) for number, future in futures)
    try:
        for number, value in results:  # written in page order, whatever finished first
            path = cache / f'p{number:04}.json'
            dump(path, value)
            try:
                shared.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, shared / path.name)
            except OSError:
                pass  # the shared cache is only a speed-up
    finally:
        if workers > 1:
            pool.shutdown()

def catalogue_support(run, pages, targets):
    """Search the whole catalogue. OCR is a retrieval aid; a crop remains the visual evidence."""

    cache = run / 'search_ocr_v1'
    ocr_pages(run, pages)
    rows = [
        dict(
            pdf_page=record['pdf_page'],
            text=record['native_text'] + '\n' + read(cache / f"p{record['pdf_page']:04}.json")['text'],
        )
        for record in pages
    ]
    by_page = {row['pdf_page']: row['text'] for row in rows}
    pages[:] = enrich_printed_page_index(run, pages)
    dump(run / 'reference_index.json', pages)
    printed = printed_page_resolver(pages)
    plan = {}
    for target in targets:
        text = by_page[target]
        explicit = {}
        for match in RELATIVE.finditer(text):
            step = 1 if match['where'].lower() in ('next', 'following') else -1
            if target + step in by_page:
                explicit[target + step] = dict(pdf_page=target + step, articles=[], reason='printed_reference')
        for match in PAGE.finditer(text):
            physical = printed(match['page'], target)
            if physical in by_page and physical != target:
                explicit[physical] = dict(pdf_page=physical, articles=[], reason='printed_reference')
        for candidate in support_pages(rows, target, article_mentions(text)):
            explicit.setdefault(candidate['pdf_page'], candidate)
        plan[str(target)] = list(explicit.values())
    return plan

def band_split(tables, low=0.3, high=0.7):
    """Midline unless it crosses a detected table; then the nearest table edge inside [low, high]."""
    spans = [(t['bbox'][1], t['bbox'][3]) for t in tables if isinstance(t, dict) and len(t.get('bbox') or []) == 4]
    inside = lambda y: any(a < y < b for a, b in spans)
    if not inside(0.5):
        return 0.5
    edges = sorted(
        {round(y, 4) for a, b in spans for y in (a, b) if low <= y <= high and not inside(y)},
        key=lambda y: abs(y - 0.5),
    )
    return edges[0] if edges else 0.5

BAND_MIN_NATIVE_CHARS = 1500
FOCUS_PIXELS = 2500

def band_page(page):
    """Split only pages with detected tables and a dense native text layer (long tables, price lists)."""
    tables = [t for t in page.get('table_candidates') or [] if isinstance(t, dict) and 'bbox' in t]
    return bool(tables) and len(page.get('native_text') or '') >= BAND_MIN_NATIVE_CHARS

def content_box(page):
    """Normalised bounds of drawn/printed content, ignoring page-sized backgrounds; whole page if unknown."""
    w, h = page.rect.width, page.rect.height
    box = None
    try:
        for kind, rect in page.get_bboxlog():
            r = (pymupdf.Rect(rect) * page.rotation_matrix) & page.rect
            if r.is_empty:
                continue
            if r.width * r.height > 0.9 * w * h:
                if kind == 'fill-image':
                    return [0, 0, 1, 1]
                continue
            box = r if box is None else box | r
    except Exception:
        return [0, 0, 1, 1]
    if box is None:
        return [0, 0, 1, 1]
    pad = 0.01
    return [max(0, box.x0 / w - pad), max(0, box.y0 / h - pad), min(1, box.x1 / w + pad), min(1, box.y1 / h + pad)]

def make_units(run, pages):
    path = run / 'units.json'
    if path.exists():
        existing = read(path)
        prior = {u['pdf_page'] for u in existing if u['imported']}
        if not prior:
            return existing
        if list((run / 'proposals').glob('*.json')):
            raise ValueError('Reuse selection changes an existing extraction plan; choose a new output directory')
    units = []
    for p in pages:
        n = p['pdf_page']
        # Drawing pages are read whole, so callouts, leaders and the parts they point at stay in one scope.
        # Only text-dense table pages are split into two bands (never through a detected table).
        if not band_page(p):
            units.append(
                dict(unit_id=f'p{n:04}:full', pdf_page=n, bbox=[0, 0, 1, 1], depth=0, parent=None, imported=False)
            )
            continue
        cut = band_split(p.get('table_candidates') or [])
        for label, bbox in [('top', [0, 0, 1, cut]), ('bottom', [0, cut, 1, 1])]:
            units.append(dict(unit_id=f'p{n:04}:{label}', pdf_page=n, bbox=bbox, depth=0, parent=None, imported=False))
    dump(path, units)
    return units

SCAN_CHARS = 30  # fewer characters: the page has no text layer
SCAN_LABEL_CHARS = 180  # fewer, under one image covering the page: only a page number or a footer
SCAN_IMAGE_SHARE = 0.8  # of the page

def scanned_page(run, number, text):
    """The page's content is an image (or outlines) with no text layer, so everything on it is read from the images:
    almost no text, or one image over most of the page with only a label as text. A text page set on a background
    image, and a scan that carries its own text layer, are not."""
    printed = len((text or '').strip())
    if printed < SCAN_CHARS:
        return True
    if printed >= SCAN_LABEL_CHARS:
        return False
    with pymupdf.open(run / 'source.pdf') as pdf:
        page = pdf[number - 1]
        area = page.rect.get_area()
        boxes = [pymupdf.Rect(image['bbox']) * page.rotation_matrix & page.rect for image in page.get_image_info()]
        return any(not box.is_empty and box.get_area() >= SCAN_IMAGE_SHARE * area for box in boxes)

def region_text(record, box):
    """The PDF text layer of the region: each line printed in it with its box on the full page
    ('[x0, y0, x1, y1] text'), so the reader takes printed article numbers and sizes from the text and uses
    the image to see which part each belongs to. A page with no text layer (a scan) gives nothing."""
    x0, y0, x1, y1 = box
    lines = [
        line
        for line in record.get('native_lines') or []
        if x0 <= (line['bbox'][0] + line['bbox'][2]) / 2 <= x1 and y0 <= (line['bbox'][1] + line['bbox'][3]) / 2 <= y1
    ]
    lines.sort(key=lambda line: (round(line['bbox'][1], 2), line['bbox'][0]))
    return ''.join(f'[{", ".join(f"{v:.3f}" for v in line["bbox"])}] {line["text"]}\n' for line in lines)

def drawing_unit(unit):
    """A region of a page read whole (a drawing page), or a part cut from one."""
    return unit['unit_id'].split(':')[1] == 'full'

def drawing_cut(run, unit, min_gap=0.01, window=(0.25, 0.75), edge=0.05):
    """Height (page fraction) of an empty horizontal band inside the unit, nearest its middle, or None.
    Text, paths and images that cross a band would be cut in two, so only a band that nothing crosses
    is used: details on either side stay whole. Ignored: anything covering 90% of the region (a page
    background or frame) and a line running the full height along the region's left or right edge (a
    frame side). The band must be at least min_gap of the page high and lie in the middle window.
    A band is only trusted when it is found between real content: a region covered by one image (a
    scanned page, whose details cannot be seen here) or with no content at all is never cut."""
    x0, y0, x1, y1 = unit['bbox']
    width, height = x1 - x0, y1 - y0
    spans = []
    with pymupdf.open(run / 'source.pdf') as pdf:
        page = pdf[unit['pdf_page'] - 1]
        w, h = page.rect.width, page.rect.height
        for kind, rect in page.get_bboxlog():
            r = (pymupdf.Rect(rect) * page.rotation_matrix) & page.rect
            if r.is_empty and not (r.width or r.height):
                continue
            a0, b0, a1, b1 = max(r.x0 / w, x0), max(r.y0 / h, y0), min(r.x1 / w, x1), min(r.y1 / h, y1)
            if a1 < a0 or b1 < b0:
                continue
            if (a1 - a0) * (b1 - b0) >= 0.9 * width * height:
                if 'image' in kind:
                    return None  # a scanned region: its details are in the image, not visible here
                continue
            if b1 - b0 >= 0.95 * height and (a1 <= x0 + edge * width or a0 >= x1 - edge * width):
                continue
            spans.append((b0, b1))
    if not spans:
        return None  # no real content found: no band can be shown to fall between details
    gaps = []
    cursor = y0
    for b0, b1 in sorted(spans):
        if b0 > cursor:
            gaps.append((cursor, b0))
        cursor = max(cursor, b1)
    if cursor < y1:
        gaps.append((cursor, y1))
    lo, hi, mid = y0 + height * window[0], y0 + height * window[1], (y0 + y1) / 2
    best = None
    for g0, g1 in gaps:
        if g1 - g0 < min_gap:
            continue
        cut = min(max(mid, g0 + min_gap / 2), g1 - min_gap / 2)
        if lo <= cut <= hi and (best is None or abs(cut - mid) < abs(best - mid)):
            best = cut
    return best

def split_unit(unit, cut=None):
    """Top and bottom parts of a region whose reply was cut short by its size (depth 2 at most).
    cut: height to split at; the middle when not given."""
    if unit['depth'] >= 2:
        return []
    x0, y0, x1, y1 = unit['bbox']
    mid = (y0 + y1) / 2 if cut is None else cut
    return [
        dict(
            unit_id=unit['unit_id'] + f':{i}',
            pdf_page=unit['pdf_page'],
            bbox=box,
            depth=unit['depth'] + 1,
            parent=unit['unit_id'],
            imported=False,
        )
        for i, box in enumerate([[x0, y0, x1, mid], [x0, mid, x1, y1]], 1)
    ]

def prepare_images(run, unit, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():  # every file in the folder is sent: a support page of an earlier run is not
        if old.is_file():
            try:
                old.unlink()
            except OSError:  # held by another program (Windows): it is written over, or left as it is
                pass
    n = unit['pdf_page']
    shutil.copy2(run / 'images' / f'p{n:04}.png', folder / 'source.png')
    with pymupdf.open(run / 'source.pdf') as pdf:
        page = pdf[n - 1]
        w, h = page.rect.width, page.rect.height
        b = unit['bbox']
        if b == [0, 0, 1, 1]:
            b = content_box(page)  # whole-page unit: zoom into the drawn area, margins dropped
        clip = pymupdf.Rect(b[0] * w, b[1] * h, b[2] * w, b[3] * h)
        # source.png (~2000 px) gives page context; focus.png is the high-resolution reading image
        # (longest side ~2500 px; the models downscale larger images anyway: Claude 4.7+ to a 2576 px long edge
        # and 4784 visual tokens, OpenAI detail 'high' to 2500 patches) so small callouts stay legible. Max 4x page
        # scale.
        scale = max(
            FOCUS_PIXELS / max(w, h),
            min(FOCUS_PIXELS / max(clip.width, clip.height, 1e-6), 4 * FOCUS_PIXELS / max(w, h)),
        )
        page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False).save(folder / 'focus.png')
        # the ruled tables of the region, read once per page by the index (none for a scan): sent beside it
        record = read(run / 'index' / f'p{n:04}.json')
        if found := region_tables(page, b, record['ruled_tables']):
            dump(folder / 'tables.json', found)
    if text := region_text(record, b):  # none for a scan: no empty file is sent
        (folder / 'native.txt').write_text(text, encoding='utf-8')
    dump(folder / 'scope.json', unit)
    return b
