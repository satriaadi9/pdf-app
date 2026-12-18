"""Compress a PDF. The result is the smallest of: original, lossless repack, Ghostscript+repack.

Quality is a ladder of LEVELS (1 = best). Presets map to a level; "target" mode walks the
ladder until the file fits. `estimate` predicts the size at each level from a page sample.
"""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pikepdf

from app.engine.errors import EngineError
from app.engine.options import CompressOptions
from app.engine.pdf import open_pdf, run, save_lossless

GS_TIMEOUT = 280
THRESHOLD = 1.25  # only images above dpi * THRESHOLD are resampled
SAMPLE_PAGES = 2
ESTIMATE_WORKERS = 3


@dataclass(frozen=True)
class Level:
    dpi: int  # target for colour/gray images
    qfactor: float  # JPEG quantisation: 0.15 ≈ visually lossless … 1.2 ≈ rough
    chroma: str  # "[1 1 1 1]" full colour resolution, "[2 1 1 2]" 4:2:0

    @property
    def mono_dpi(self) -> int:
        return max(150, min(600, self.dpi * 2))


LEVELS: dict[int, Level] = {
    1: Level(300, 0.15, "[1 1 1 1]"),
    2: Level(225, 0.3, "[1 1 1 1]"),
    3: Level(150, 0.5, "[2 1 1 2]"),
    4: Level(120, 0.7, "[2 1 1 2]"),
    5: Level(96, 0.9, "[2 1 1 2]"),
    6: Level(72, 1.2, "[2 1 1 2]"),
}
PRESETS = {"high": 1, "small": 3}


def _gs_command(src: Path, dest: Path, lv: Level) -> list[str]:
    image_args = []
    for kind in ("Color", "Gray"):
        image_args += [
            f"-dDownsample{kind}Images=true",
            f"-d{kind}ImageDownsampleType=/Bicubic",
            f"-d{kind}ImageResolution={lv.dpi}",
            f"-d{kind}ImageDownsampleThreshold={THRESHOLD}",
        ]
    image_args += [
        "-dDownsampleMonoImages=true",
        "-dMonoImageDownsampleType=/Subsample",
        f"-dMonoImageResolution={lv.mono_dpi}",
        f"-dMonoImageDownsampleThreshold={THRESHOLD}",
    ]
    jpeg = f"<< /QFactor {lv.qfactor} /Blend 1 /HSamples {lv.chroma} /VSamples {lv.chroma} >>"
    distiller = f"<< /ColorACSImageDict {jpeg} /GrayACSImageDict {jpeg} >> setdistillerparams"
    return [
        "gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        "-dAutoRotatePages=/None",
        "-sColorConversionStrategy=LeaveColorUnchanged",
        "-dDetectDuplicateImages=true",
        "-dCompressFonts=true", "-dSubsetFonts=true", "-dEmbedAllFonts=true",
        "-dPassThroughJPEGImages=true", "-dPassThroughJPXImages=true",
        *image_args,
        f"-sOutputFile={dest}",
        "-c", distiller,
        "-f", str(src),
    ]  # fmt: skip


def _size(p: Path) -> int:
    return p.stat().st_size


def _lossless(src: Path, dest: Path) -> Path:
    with open_pdf(src) as pdf:
        return save_lossless(pdf, dest)


def _at_level(src: Path, level: int, work: Path) -> Path | None:
    """Ghostscript at `level`, then a lossless repack. None if Ghostscript can't handle the file."""
    gs_out = work / f"gs-{level}.pdf"
    try:
        run(_gs_command(src, gs_out, LEVELS[level]), GS_TIMEOUT)
        return _lossless(gs_out, work / f"level-{level}.pdf")
    except EngineError as exc:
        print(f"ghostscript level {level} skipped: {exc}", file=sys.stderr)
        return None


def _fit_target(src: Path, target: int, start: int, work: Path) -> list[Path]:
    """Walk down from `start` until a result fits; try one level better if the first one fits."""
    results: dict[int, Path] = {}
    level = start
    while level <= max(LEVELS):
        out = _at_level(src, level, work)
        if out is None:
            break
        results[level] = out
        if _size(out) <= target:
            break
        level += 1
    fitting = [lv for lv, p in results.items() if _size(p) <= target]
    if fitting and min(fitting) == start and start > 1:
        better = _at_level(src, start - 1, work)
        if better is not None and _size(better) <= target:
            results[start - 1] = better
    fitting = sorted(lv for lv, p in results.items() if _size(p) <= target)
    if fitting:
        return [results[fitting[0]]]  # best quality that fits
    return list(results.values())  # nothing fits: caller keeps the smallest


def compress(inputs: list[Path], opts: CompressOptions, out_dir: Path) -> list[Path]:
    [src] = inputs
    work = out_dir / ".work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        lossless = _lossless(src, work / "lossless.pdf")
        candidates = [src, lossless]
        if opts.mode in PRESETS:
            out = _at_level(src, PRESETS[opts.mode], work)
            candidates += [out] if out else []
        elif opts.mode == "target":
            target = int(opts.target_mb * 1024 * 1024)
            if min(_size(src), _size(lossless)) > target:
                candidates += _fit_target(src, target, opts.level, work)

        best = min(candidates, key=_size)
        dest = out_dir / "result.pdf"
        shutil.copyfile(best, dest)
        return [dest]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _sample(src: Path, dest: Path) -> tuple[Path, int, int]:
    """Copy up to SAMPLE_PAGES pages spread through the document. Returns (path, used, total)."""
    with open_pdf(src) as pdf:
        total = len(pdf.pages)
        if total <= SAMPLE_PAGES:
            shutil.copyfile(src, dest)
            return dest, total, total
        picks = sorted({0, total // 2, total - 1})[:SAMPLE_PAGES]
        with pikepdf.new() as part:
            for i in picks:
                part.pages.append(pdf.pages[i])
            part.save(dest)  # keep streams as they are so sizes compare like for like
        return dest, len(picks), total


def estimate(inputs: list[Path], opts: CompressOptions, out_dir: Path) -> dict:
    """Predict output size per level by compressing a sample and scaling the ratio."""
    [src] = inputs
    work = out_dir / ".estimate"
    work.mkdir(parents=True, exist_ok=True)
    try:
        original = _size(src)
        sample, used, total = _sample(src, work / "sample.pdf")
        sample_size = _size(sample)

        def ratio(path: Path | None) -> float:
            return min(1.0, _size(path) / sample_size) if path else 1.0

        lossless_ratio = ratio(_lossless(sample, work / "sample-lossless.pdf"))
        with ThreadPoolExecutor(ESTIMATE_WORKERS) as pool:
            outs = dict(
                zip(LEVELS, pool.map(lambda lv: _at_level(sample, lv, work), LEVELS), strict=True)
            )

        levels = [
            {"level": lv, "dpi": LEVELS[lv].dpi,
             "bytes": int(original * min(lossless_ratio, ratio(outs[lv])))}
            for lv in LEVELS
        ]  # fmt: skip
        return {
            "original": original,
            "lossless": int(original * lossless_ratio),
            "levels": levels,
            "presets": PRESETS,
            "sampled_pages": used,
            "pages": total,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
