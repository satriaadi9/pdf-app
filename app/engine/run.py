"""Subprocess entry point so a job can be killed on timeout and can't crash the worker.

stdin:  {"tool": str, "inputs": [path, ...], "options": {...}, "out_dir": path}
stdout: {"ok": true, "outputs": [path, ...]} | {"ok": false, "error": "user message"}
Unexpected failures exit 1 with a traceback on stderr.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.engine import compress, organize
from app.engine.errors import EngineError
from app.engine.options import CompressOptions, MergeOptions, OrganizeOptions, SplitOptions

Fn = Callable[[list[Path], Any, Path], list[Path]]

TOOLS: dict[str, tuple[Fn, type[BaseModel]]] = {
    "compress": (compress.compress, CompressOptions),
    "merge": (organize.merge, MergeOptions),
    "organize": (organize.organize, OrganizeOptions),
    "split": (organize.split, SplitOptions),
}


def execute(tool: str, inputs: list[Path], options: dict[str, Any], out_dir: Path) -> list[Path]:
    fn, model = TOOLS[tool]
    out_dir.mkdir(parents=True, exist_ok=True)
    return fn(inputs, model.model_validate(options), out_dir)


def main() -> None:
    req = json.load(sys.stdin)
    try:
        outputs = execute(
            req["tool"], [Path(p) for p in req["inputs"]], req["options"], Path(req["out_dir"])
        )
    except EngineError as exc:
        json.dump({"ok": False, "error": exc.user_message}, sys.stdout)
        return
    json.dump({"ok": True, "outputs": [str(p) for p in outputs]}, sys.stdout)


if __name__ == "__main__":
    main()
