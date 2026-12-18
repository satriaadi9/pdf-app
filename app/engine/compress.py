"""Compress a PDF. The result is the smallest of: original, lossless repack, Ghostscript+repack."""

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from app.engine.errors import EngineError
from app.engine.options import CompressOptions
from app.engine.pdf import open_pdf, run, save_lossless

GS_TIMEOUT = 280


@dataclass(frozen=True)
class GsProfile:
    dpi: int  # target for colour/gray images; only images above dpi*threshold are resampled
    mono_dpi: int
    qfactor: float  # JPEG quantisation: 0.15 ≈ visually lossless, 0.5 ≈ good screen quality
    chroma: str  # "[1 1 1 1]" keeps full colour resolution, "[2 1 1 2]" is 4:2:0


PROFILES = {
    "high": GsProfile(dpi=300, mono_dpi=600, qfactor=0.15, chroma="[1 1 1 1]"),
    "small": GsProfile(dpi=150, mono_dpi=300, qfactor=0.5, chroma="[2 1 1 2]"),
}
THRESHOLD = 1.25


def _gs_command(src: Path, dest: Path, p: GsProfile) -> list[str]:
    image_args = []
    for kind in ("Color", "Gray"):
        image_args += [
            f"-dDownsample{kind}Images=true",
            f"-d{kind}ImageDownsampleType=/Bicubic",
            f"-d{kind}ImageResolution={p.dpi}",
            f"-d{kind}ImageDownsampleThreshold={THRESHOLD}",
        ]
    image_args += [
        "-dDownsampleMonoImages=true",
        "-dMonoImageDownsampleType=/Subsample",
        f"-dMonoImageResolution={p.mono_dpi}",
        f"-dMonoImageDownsampleThreshold={THRESHOLD}",
    ]
    jpeg = f"<< /QFactor {p.qfactor} /Blend 1 /HSamples {p.chroma} /VSamples {p.chroma} >>"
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


def compress(inputs: list[Path], opts: CompressOptions, out_dir: Path) -> list[Path]:
    [src] = inputs
    work = out_dir / ".work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        candidates = [src]
        with open_pdf(src) as pdf:
            candidates.append(save_lossless(pdf, work / "lossless.pdf"))

        if opts.mode in PROFILES:
            gs_out = work / "gs.pdf"
            try:
                run(_gs_command(src, gs_out, PROFILES[opts.mode]), GS_TIMEOUT)
                with open_pdf(gs_out) as pdf:
                    candidates.append(save_lossless(pdf, work / "gs-lossless.pdf"))
            except EngineError as exc:
                print(f"ghostscript pass skipped: {exc}", file=sys.stderr)

        best = min(candidates, key=lambda p: p.stat().st_size)
        dest = out_dir / "result.pdf"
        shutil.copyfile(best, dest)
        return [dest]
    finally:
        shutil.rmtree(work, ignore_errors=True)
