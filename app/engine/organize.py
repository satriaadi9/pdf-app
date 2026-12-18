"""Page-level operations: merge, reorder/rotate/delete, split. All lossless (pikepdf)."""

import re
from contextlib import ExitStack
from pathlib import Path

import pikepdf

from app.engine.errors import EngineError
from app.engine.options import MergeOptions, OrganizeOptions, SplitOptions
from app.engine.pdf import open_pdf, save_lossless

MAX_SPLIT_FILES = 500


def merge(inputs: list[Path], opts: MergeOptions, out_dir: Path) -> list[Path]:
    """All pages in file order, or exactly the pages listed in `opts.pages` (across files)."""
    if len(inputs) < 2:
        raise EngineError("Choose at least two PDFs to merge.")
    with ExitStack() as stack, pikepdf.new() as out:
        sources = [stack.enter_context(open_pdf(path)) for path in inputs]
        if opts.pages is None:
            for src in sources:
                out.pages.extend(src.pages)
        else:
            for spec in opts.pages:
                if spec.file >= len(sources):
                    raise EngineError("The page list refers to a file that wasn't uploaded.")
                src = sources[spec.file]
                if spec.page >= len(src.pages):
                    raise EngineError(
                        f"File {spec.file + 1} has no page {spec.page + 1} "
                        f"(it has {len(src.pages)})."
                    )
                out.pages.append(src.pages[spec.page])
                if spec.rotate:
                    out.pages[-1].rotate(spec.rotate, relative=True)
        return [save_lossless(out, out_dir / "result.pdf")]


def organize(inputs: list[Path], opts: OrganizeOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    with open_pdf(path) as src, pikepdf.new() as out:
        count = len(src.pages)
        for spec in opts.pages:
            if spec.page >= count:
                raise EngineError(f"Page {spec.page + 1} doesn't exist (the file has {count}).")
            out.pages.append(src.pages[spec.page])
            if spec.rotate:
                out.pages[-1].rotate(spec.rotate, relative=True)
        _copy_docinfo(src, out)
        return [save_lossless(out, out_dir / "result.pdf")]


_RANGE = re.compile(r"^(\d+)(?:\s*-\s*(\d+))?$")


def parse_ranges(spec: str, page_count: int) -> list[tuple[int, int]]:
    """'1-3, 5, 8-10' → [(1, 3), (5, 5), (8, 10)], 1-based inclusive."""
    ranges = []
    for part in (p.strip() for p in spec.split(",")):
        if not part:
            continue
        m = _RANGE.match(part)
        if not m:
            raise EngineError(f'"{part}" is not a page or range. Use a format like 1-3, 5.')
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if start < 1 or end < start:
            raise EngineError(f'"{part}" is not a valid range.')
        if end > page_count:
            raise EngineError(f"Page {end} doesn't exist (the file has {page_count}).")
        ranges.append((start, end))
    if not ranges:
        raise EngineError("Enter the page ranges to extract.")
    return ranges


def split(inputs: list[Path], opts: SplitOptions, out_dir: Path) -> list[Path]:
    [path] = inputs
    with open_pdf(path) as src:
        count = len(src.pages)
        if opts.mode == "ranges":
            ranges = parse_ranges(opts.ranges, count)
        else:
            ranges = [(s, min(s + opts.every - 1, count)) for s in range(1, count + 1, opts.every)]
        if len(ranges) > MAX_SPLIT_FILES:
            raise EngineError(
                f"That would create {len(ranges)} files; the limit is {MAX_SPLIT_FILES}."
            )

        width = len(str(count))
        outputs = []
        for start, end in ranges:
            with pikepdf.new() as part:
                part.pages.extend(src.pages[start - 1 : end])
                _copy_docinfo(src, part)
                label = (
                    f"{start:0{width}d}" if start == end else f"{start:0{width}d}-{end:0{width}d}"
                )
                outputs.append(save_lossless(part, out_dir / f"pages-{label}.pdf"))
        return outputs


def _copy_docinfo(src: pikepdf.Pdf, dest: pikepdf.Pdf) -> None:
    if "/Info" in src.trailer:
        dest.docinfo = dest.copy_foreign(src.docinfo)
