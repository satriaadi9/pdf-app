"""Subprocess entry point so a job can be killed on timeout and can't crash the worker.

stdin:  {"tool": str, "inputs": [path, ...], "options": {...}, "out_dir": path}
stdout: {"ok": true, "outputs": [path, ...]} | {"ok": true, "data": {...}} (analyzers)
        | {"ok": false, "error": "user message"}
Unexpected failures exit 1 with a traceback on stderr.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.engine import compress, convert, ocr, organize, security, stamp
from app.engine.errors import EngineError
from app.engine.options import (
    CompressOptions,
    ConvertImagesOptions,
    ImagesToPdfOptions,
    MergeOptions,
    OcrOptions,
    OrganizeOptions,
    PageNumbersOptions,
    PdfToImagesOptions,
    ProtectOptions,
    SplitOptions,
    UnlockOptions,
    WatermarkOptions,
)

Fn = Callable[[list[Path], Any, Path], list[Path]]

TOOLS: dict[str, tuple[Fn, type[BaseModel]]] = {
    "compress": (compress.compress, CompressOptions),
    "merge": (organize.merge, MergeOptions),
    "organize": (organize.organize, OrganizeOptions),
    "split": (organize.split, SplitOptions),
    "images-to-pdf": (convert.images_to_pdf, ImagesToPdfOptions),
    "pdf-to-images": (convert.pdf_to_images, PdfToImagesOptions),
    "convert-images": (convert.convert_images, ConvertImagesOptions),
    "protect": (security.protect, ProtectOptions),
    "unlock": (security.unlock, UnlockOptions),
    "watermark": (stamp.watermark, WatermarkOptions),
    "page-numbers": (stamp.page_numbers, PageNumbersOptions),
    "ocr": (ocr.ocr, OcrOptions),
}


# Read-only analyses that return data instead of files, keyed "analyze:<tool>".
ANALYZERS: dict[str, tuple[Callable[[list[Path], Any, Path], dict], type[BaseModel]]] = {
    "analyze:compress": (compress.estimate, CompressOptions),
}


def execute(tool: str, inputs: list[Path], options: dict[str, Any], out_dir: Path) -> list[Path]:
    fn, model = TOOLS[tool]
    out_dir.mkdir(parents=True, exist_ok=True)
    return fn(inputs, model.model_validate(options), out_dir)


def main() -> None:
    req = json.load(sys.stdin)
    inputs, out_dir = [Path(p) for p in req["inputs"]], Path(req["out_dir"])
    try:
        if req["tool"] in ANALYZERS:
            fn, model = ANALYZERS[req["tool"]]
            out_dir.mkdir(parents=True, exist_ok=True)
            data = fn(inputs, model.model_validate(req["options"]), out_dir)
            json.dump({"ok": True, "data": data}, sys.stdout)
            return
        outputs = execute(req["tool"], inputs, req["options"], out_dir)
    except EngineError as exc:
        json.dump({"ok": False, "error": exc.user_message}, sys.stdout)
        return
    json.dump({"ok": True, "outputs": [str(p) for p in outputs]}, sys.stdout)


if __name__ == "__main__":
    main()
