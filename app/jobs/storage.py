"""On-disk layout: DATA_DIR/{job_id}/in/000.pdf … and DATA_DIR/{job_id}/out/result.{pdf,zip}.

User file names never touch the disk; they live only in jobs.display_name.
"""

import asyncio
import json
import re
import shutil
import unicodedata
import uuid
from collections.abc import AsyncIterator, Iterable
from pathlib import Path
from urllib.parse import unquote

import magic

from app.config import get_settings

EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/avif": ".avif",
    "image/tiff": ".tiff",
    "image/gif": ".gif",
}
INPUT_STEM = re.compile(r"\d{3}")
WRITE_BATCH = 1024 * 1024


class TooLarge(Exception):
    pass


def job_dir(job_id: uuid.UUID) -> Path:
    return get_settings().data_dir / str(job_id)


def in_dir(job_id: uuid.UUID) -> Path:
    return job_dir(job_id) / "in"


def out_dir(job_id: uuid.UUID) -> Path:
    return job_dir(job_id) / "out"


def analysis_dir(job_id: uuid.UUID) -> Path:
    return job_dir(job_id) / "analysis"


def input_files(job_id: uuid.UUID) -> list[Path]:
    return sorted(p for p in in_dir(job_id).iterdir() if p.is_file())


def result_file(job_id: uuid.UUID, result_name: str) -> Path:
    return out_dir(job_id) / f"result{Path(result_name).suffix}"


async def write_stream(chunks: AsyncIterator[bytes], dest: Path, limit: int) -> int:
    """Stream a request body to disk; writes go through a thread in ~1 MB batches."""
    await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
    f = await asyncio.to_thread(dest.open, "wb")
    written = 0
    buffer = bytearray()
    try:
        async for chunk in chunks:
            written += len(chunk)
            if written > limit:
                raise TooLarge
            buffer += chunk
            if len(buffer) >= WRITE_BATCH:
                await asyncio.to_thread(f.write, bytes(buffer))
                buffer.clear()
        if buffer:
            await asyncio.to_thread(f.write, bytes(buffer))
    except BaseException:
        f.close()
        dest.unlink(missing_ok=True)  # noqa: ASYNC240 - sync on purpose: survives cancellation
        raise
    await asyncio.to_thread(f.close)
    return written


def input_name(index: int, mime: str) -> str:
    """No user text in paths: engines and tracebacks print paths, and logs must not hold names."""
    return f"{index:03d}{EXTENSIONS[mime]}"


def _names_file(job_id: uuid.UUID) -> Path:
    return job_dir(job_id) / "names.json"


def save_name(job_id: uuid.UUID, index: int, filename: str) -> None:
    """Original names, in upload order, so results can be named after them. Deleted with the job."""
    names = load_names(job_id)[:index]
    names.append(safe_name(filename))
    _names_file(job_id).write_text(json.dumps(names))


def load_names(job_id: uuid.UUID) -> list[str]:
    try:
        return json.loads(_names_file(job_id).read_text())
    except FileNotFoundError:
        return []


def archive_name(path: Path, prefix: str, names: list[str]) -> str:
    """Name inside a result ZIP: an output named after its input (000.jpg) gets the original."""
    if INPUT_STEM.fullmatch(path.stem) and int(path.stem) < len(names):
        return f"{Path(names[int(path.stem)]).stem or 'file'}{path.suffix}"
    return f"{prefix}-{path.name}"


def sniff(path: Path) -> str:
    return magic.from_file(str(path), mime=True)


def remove_dirs(job_ids: Iterable[uuid.UUID]) -> None:
    for job_id in job_ids:
        shutil.rmtree(job_dir(job_id), ignore_errors=True)


_UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\]+")


def safe_name(raw: str, limit: int = 120) -> str:
    """Client-supplied file name → something safe to show and to put in Content-Disposition."""
    name = unicodedata.normalize("NFC", unquote(raw or ""))
    name = re.split(r"[/\\]", name)[-1]
    name = " ".join(_UNSAFE.sub(" ", name).split()).strip(". ")
    if len(name) > limit:
        stem, dot, ext = name.rpartition(".")
        name = (
            (stem[: limit - len(ext) - 1] + dot + ext) if dot and len(ext) <= 10 else name[:limit]
        )
    return name or "file"
