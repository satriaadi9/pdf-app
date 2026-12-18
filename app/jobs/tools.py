from dataclasses import dataclass
from pathlib import PurePath

from pydantic import BaseModel

from app.engine.options import CompressOptions, MergeOptions, OrganizeOptions, SplitOptions
from app.queues import FAST, HEAVY

PDF = frozenset({"application/pdf"})


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    summary: str
    queue: str
    accepts: frozenset[str]
    min_files: int
    max_files: int | None  # None → policy.max_files_per_job
    options: type[BaseModel]
    timeout: int  # seconds, enforced by killing the engine process
    suffix: str  # appended to the download name
    analyzer: str | None = None  # engine analyzer for a pre-start estimate


TOOLS: dict[str, Tool] = {
    t.key: t
    for t in [
        Tool("compress", "Compress PDF", "Make a PDF smaller without visible quality loss.",
             HEAVY, PDF, 1, 1, CompressOptions, 600, "compressed", "analyze:compress"),
        Tool("merge", "Merge PDFs", "Combine several PDFs into one, in the order you choose.",
             FAST, PDF, 2, None, MergeOptions, 120, "merged"),
        Tool("organize", "Organize pages", "Reorder, rotate or remove pages.",
             FAST, PDF, 1, 1, OrganizeOptions, 120, "organized"),
        Tool("split", "Split PDF", "Save page ranges as separate PDFs.",
             FAST, PDF, 1, 1, SplitOptions, 120, "split"),
    ]
}  # fmt: skip

TOOLS_BY_QUEUE: dict[str, frozenset[str]] = {
    q: frozenset(k for k, t in TOOLS.items() if t.queue == q) for q in (FAST, HEAVY)
}


def result_name(tool: Tool, display_name: str | None, outputs: list[PurePath]) -> str:
    stem = PurePath(display_name or "file").stem or "file"
    if len(outputs) > 1:
        return f"{stem}-{tool.suffix}.zip"
    out = outputs[0]
    if tool.key == "split":  # a single range: say which pages
        return f"{stem}-{out.stem}{out.suffix}"
    return f"{stem}-{tool.suffix}{out.suffix}"
