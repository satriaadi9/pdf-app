import io
import os
import time
import uuid
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pikepdf
import pytest
from httpx2 import AsyncClient
from sqlalchemy import select

from app.admin import service as admin_service
from app.jobs import runner, storage
from app.jobs.purge import purge_expired, sweep_orphans
from app.jobs.runner import recover, run_engine, run_job
from app.models import AuditLog, Job, JobStatus, Setting, User
from app.queues import HEAVY
from tests.conftest import SUPERADMIN, app_redis, login, make_user
from tests.samples import encrypted_pdf, heic_photo, page_texts, photo, scan_pdf, text_pdf

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _h(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf, "Accept": "application/json"}


async def create(client: AsyncClient, csrf: str, tool: str, options: dict | None = None):
    return await client.post(
        "/jobs", json={"tool": tool, "options": options or {}}, headers=_h(csrf)
    )


async def put(client: AsyncClient, csrf: str, job_id: str, index: int, name: str, data: bytes):
    headers = _h(csrf) | {"X-File-Name": quote(name)}  # as encodeURIComponent in upload.js
    return await client.put(f"/jobs/{job_id}/files/{index}", content=data, headers=headers)


async def submit(
    client: AsyncClient,
    csrf: str,
    tool: str,
    files: list[tuple[str, bytes]],
    options: dict | None = None,
) -> str:
    r = await create(client, csrf, tool, options)
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]
    for i, (name, data) in enumerate(files):
        r = await put(client, csrf, job_id, i, name, data)
        assert r.status_code == 204, r.text
    r = await client.post(f"/jobs/{job_id}/start", headers=_h(csrf))
    assert r.status_code == 200, r.text
    assert r.json() == {"url": f"/jobs/{job_id}"}
    return job_id


async def _job(session, job_id: str) -> Job:
    job = await session.get(Job, uuid.UUID(job_id))
    await session.refresh(job)
    return job


# --- full flows -----------------------------------------------------------------------------


async def test_compress_end_to_end(client, mock_google, enqueued, session, tmp_path: Path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "src.pdf", pages=3).read_bytes()
    job_id = await submit(
        client, csrf, "compress", [("Kuliah 1 – Pengantar.pdf", pdf)], {"mode": "lossless"}
    )
    assert enqueued == [job_id]

    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "Kuliah 1 – Pengantar-compressed.pdf"
    assert 0 < job.output_bytes < len(pdf)
    assert sorted(p.name for p in storage.out_dir(job.id).iterdir()) == ["result.pdf"]

    status = await client.get(f"/jobs/{job_id}/status")
    assert "smaller" in status.text and "hx-trigger" not in status.text  # polling stops when done

    r = await client.get(f"/jobs/{job_id}/download")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store"
    disposition = r.headers["content-disposition"]
    assert "filename*=utf-8''Kuliah%201%20%E2%80%93%20Pengantar-compressed.pdf" in disposition

    r = await client.post(f"/jobs/{job_id}/delete", headers=_h(csrf))
    assert r.status_code == 204 and r.headers["hx-redirect"] == "/"
    assert not storage.job_dir(job.id).exists()
    assert (await client.get(f"/jobs/{job_id}/download")).status_code == 404
    assert "have been deleted" in (await client.get(f"/jobs/{job_id}")).text
    job = await _job(session, job_id)
    assert job.display_name is None and job.result_name is None and job.purged_at


async def test_merge_keeps_upload_order(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    a = text_pdf(tmp_path / "a.pdf", 1, "A").read_bytes()
    b = text_pdf(tmp_path / "b.pdf", 2, "B").read_bytes()
    job_id = await submit(client, csrf, "merge", [("second.pdf", b), ("first.pdf", a)])
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "second-merged.pdf" and job.input_count == 2
    assert page_texts(storage.result_file(job.id, job.result_name)) == ["B1", "B2", "A1"]


async def test_split_returns_zip(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "doc.pdf", 3).read_bytes()
    job_id = await submit(
        client, csrf, "split", [("Modul.pdf", pdf)], {"mode": "every", "every": 1}
    )
    assert await run_job({}, job_id) == "done"
    r = await client.get(f"/jobs/{job_id}/download")
    assert r.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == ["Modul-pages-1.pdf", "Modul-pages-2.pdf", "Modul-pages-3.pdf"]


async def test_images_to_pdf_flow(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    jpg = photo(tmp_path / "a.jpg").read_bytes()
    heic = heic_photo(tmp_path / "b.heic").read_bytes()
    job_id = await submit(
        client, csrf, "images-to-pdf", [("Papan tulis.jpg", jpg), ("IMG_1.HEIC", heic)]
    )
    names = sorted(p.name for p in storage.in_dir(uuid.UUID(job_id)).iterdir())
    assert names == ["000.jpg", "001.heic"]  # real type decides the extension; no user text
    assert storage.load_names(uuid.UUID(job_id)) == ["Papan tulis.jpg", "IMG_1.HEIC"]
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "Papan tulis-images.pdf"
    r = await client.get(f"/jobs/{job_id}/download")
    assert r.headers["content-type"] == "application/pdf"
    with pikepdf.open(io.BytesIO(r.content)) as pdf:
        assert len(pdf.pages) == 2


async def test_image_tool_rejects_pdf_and_pdf_tool_rejects_image(
    client, mock_google, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    job_id = (await create(client, csrf, "convert-images")).json()["id"]
    r = await put(client, csrf, job_id, 0, "photo.jpg", text_pdf(tmp_path / "x.pdf").read_bytes())
    assert r.status_code == 415 and "is not a supported image" in r.json()["detail"]
    job_id = (await create(client, csrf, "pdf-to-images")).json()["id"]
    r = await put(client, csrf, job_id, 0, "doc.pdf", photo(tmp_path / "p.jpg").read_bytes())
    assert r.status_code == 415 and r.json()["detail"] == "doc.pdf is not a PDF."


async def test_convert_images_zip_keeps_names(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    heic = heic_photo(tmp_path / "a.heic").read_bytes()
    png = photo(tmp_path / "b.png", fmt="png").read_bytes()
    files = [("IMG_0001.HEIC", heic), ("Slide.png", png), ("Slide.png", png)]
    job_id = await submit(
        client, csrf, "convert-images", files, {"format": "jpeg", "max_size": 400}
    )
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "IMG_0001-converted.zip"
    zf = zipfile.ZipFile(io.BytesIO((await client.get(f"/jobs/{job_id}/download")).content))
    assert zf.namelist() == ["IMG_0001.jpg", "Slide.jpg", "Slide-3.jpg"]


async def test_convert_single_image_and_pdf_page(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    heic = heic_photo(tmp_path / "a.heic").read_bytes()
    opts = {"format": "webp", "quality": 70}
    job_id = await submit(client, csrf, "convert-images", [("foto.heic", heic)], opts)
    assert await run_job({}, job_id) == "done"
    r = await client.get(f"/jobs/{job_id}/download")
    assert r.headers["content-type"] == "image/webp"
    assert "foto.webp" in r.headers["content-disposition"]

    pdf = text_pdf(tmp_path / "d.pdf", 4).read_bytes()
    job_id = await submit(
        client, csrf, "pdf-to-images", [("Modul.pdf", pdf)], {"dpi": 72, "pages": "3"}
    )
    assert enqueued[-1] == job_id
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "Modul-page-3.png"
    r = await client.get(f"/jobs/{job_id}/download")
    assert r.headers["content-type"] == "image/png" and r.content.startswith(b"\x89PNG")


async def test_conversion_tool_pages_render(client, mock_google) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    for key in ("images-to-pdf", "pdf-to-images", "convert-images"):
        r = await client.get(f"/tools/{key}")
        assert r.status_code == 200
    assert 'accept="image/*,.jpg' in r.text and "Choose images" in r.text


async def test_split_single_range_is_pdf(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "doc.pdf", 5).read_bytes()
    opts = {"mode": "ranges", "ranges": "2-3"}
    job_id = await submit(client, csrf, "split", [("Modul.pdf", pdf)], opts)
    assert await run_job({}, job_id) == "done"
    assert (await _job(session, job_id)).result_name == "Modul-pages-2-3.pdf"


async def test_organize_applies_page_spec(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "doc.pdf", 3).read_bytes()
    opts = {"pages": [{"page": 2, "rotate": 90}, {"page": 0, "rotate": 0}]}
    job_id = await submit(client, csrf, "organize", [("x.pdf", pdf)], opts)
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert page_texts(storage.result_file(job.id, job.result_name)) == ["P3", "P1"]


async def test_engine_error_marks_job_failed(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    locked = encrypted_pdf(tmp_path / "locked.pdf").read_bytes()
    job_id = await submit(client, csrf, "compress", [("locked.pdf", locked)])
    assert await run_job({}, job_id) == "failed"
    job = await _job(session, job_id)
    assert "password-protected" in job.error
    assert "password-protected" in (await client.get(f"/jobs/{job_id}/status")).text


async def test_run_engine_kills_on_timeout(tmp_path: Path) -> None:
    scan = scan_pdf(tmp_path / "scan.pdf", pages=3)
    out = tmp_path / "out"
    t0 = time.monotonic()
    result = await run_engine("compress", [scan], {"mode": "high"}, out, limit_s=0.3)
    assert result.error == "This file took too long to process."
    assert time.monotonic() - t0 < 5


async def test_run_job_skips_non_queued(session) -> None:
    user = await make_user(session, "dosen@ciputra.ac.id")
    job = Job(user_id=user.id, tool="merge", status=JobStatus.UPLOADING,
              expires_at=datetime.now(UTC) + timedelta(hours=1))  # fmt: skip
    session.add(job)
    await session.commit()
    assert await run_job({}, str(job.id)) == "skipped"
    assert await run_job({}, str(uuid.uuid4())) == "skipped"


# --- ownership (rule 5) ---------------------------------------------------------------------


async def test_other_user_gets_404_everywhere(
    client, other_client, mock_google, enqueued, tmp_path
) -> None:
    csrf_a = await login(client, mock_google, "a@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "doc.pdf").read_bytes()
    job_id = await submit(client, csrf_a, "compress", [("a.pdf", pdf)])
    await run_job({}, job_id)

    csrf_b = await login(other_client, mock_google, SUPERADMIN)  # not even the superadmin
    h = _h(csrf_b)
    responses = [
        await other_client.get(f"/jobs/{job_id}", headers={"Accept": "text/html"}),
        await other_client.get(f"/jobs/{job_id}/status"),
        await other_client.get(f"/jobs/{job_id}/download"),
        await put(other_client, csrf_b, job_id, 1, "x.pdf", pdf),
        await other_client.post(f"/jobs/{job_id}/start", headers=h),
        await other_client.post(f"/jobs/{job_id}/delete", headers=h),
    ]
    assert [r.status_code for r in responses] == [404] * 6
    assert (await client.get(f"/jobs/{job_id}/download")).status_code == 200


async def test_home_lists_only_own_jobs(
    client, other_client, mock_google, enqueued, tmp_path
) -> None:
    csrf_a = await login(client, mock_google, "a@ciputra.ac.id")
    await submit(
        client,
        csrf_a,
        "compress",
        [("rahasia-ujian.pdf", text_pdf(tmp_path / "d.pdf").read_bytes())],
    )
    assert "rahasia-ujian.pdf" in (await client.get("/")).text
    await login(other_client, mock_google, "b@ciputra.ac.id")
    assert "rahasia-ujian.pdf" not in (await other_client.get("/")).text


# --- validation and limits ------------------------------------------------------------------


async def test_upload_rejects_non_pdf_by_content(client, mock_google, enqueued, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    job_id = (await create(client, csrf, "compress")).json()["id"]
    r = await put(client, csrf, job_id, 0, "looks-like.pdf", PNG)
    assert r.status_code == 415 and r.json()["detail"] == "looks-like.pdf is not a PDF."
    assert list(storage.in_dir(uuid.UUID(job_id)).iterdir()) == []


async def test_upload_limits(client, mock_google, enqueued, session, tmp_path) -> None:
    session.add(Setting(key="max_file_mb", value=1))
    await session.commit()
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    job_id = (await create(client, csrf, "compress")).json()["id"]
    big = b"%PDF-1.7\n" + b"0" * (1024 * 1024 + 10)
    r = await put(client, csrf, job_id, 0, "big.pdf", big)
    assert r.status_code == 413 and "at most 1 MB" in r.json()["detail"]

    pdf = text_pdf(tmp_path / "d.pdf").read_bytes()
    assert (await put(client, csrf, job_id, 1, "x.pdf", pdf)).status_code == 409  # out of order
    assert (await put(client, csrf, job_id, 0, "x.pdf", pdf)).status_code == 204
    r = await put(client, csrf, job_id, 1, "y.pdf", pdf)
    assert r.status_code == 422 and "at most 1 file" in r.json()["detail"]
    assert (await put(client, csrf, job_id, 0, "e.pdf", b"")).status_code == 409


async def test_start_requires_enough_files(client, mock_google, enqueued, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    job_id = (await create(client, csrf, "merge")).json()["id"]
    await put(client, csrf, job_id, 0, "a.pdf", text_pdf(tmp_path / "a.pdf").read_bytes())
    r = await client.post(f"/jobs/{job_id}/start", headers=_h(csrf))
    assert r.status_code == 422 and "at least 2 files" in r.json()["detail"]
    assert enqueued == []


async def test_options_and_tool_validated(client, mock_google, enqueued) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    assert (await create(client, csrf, "compress", {"mode": "ultra"})).status_code == 422
    assert (
        await create(client, csrf, "split", {"mode": "ranges", "ranges": " "})
    ).status_code == 422
    assert (await create(client, csrf, "nope")).status_code == 404
    r = await client.post("/jobs", json={"tool": "compress"})
    assert r.status_code == 403  # no CSRF header


async def test_active_job_quota(client, mock_google, enqueued, session) -> None:
    session.add(Setting(key="max_active_jobs_per_user", value=1))
    await session.commit()
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    assert (await create(client, csrf, "compress")).status_code == 201
    r = await create(client, csrf, "compress")
    assert r.status_code == 429 and "Wait for one to finish" in r.json()["detail"]


async def test_tool_pages_render(client, mock_google) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    for key in ("compress", "merge", "organize", "split"):
        r = await client.get(f"/tools/{key}")
        assert r.status_code == 200 and f'data-tool="{key}"' in r.text
    assert 'data-max-files="50"' in (await client.get("/tools/merge")).text
    assert (await client.get("/tools/nope", headers={"Accept": "text/html"})).status_code == 404


# --- purge, recovery, blocking --------------------------------------------------------------


async def _job_with_files(session, email: str, tool: str = "compress", **fields: Any) -> Job:
    user = await make_user(session, email)
    job = Job(user_id=user.id, tool=tool, display_name="secret.pdf",
              expires_at=datetime.now(UTC) + timedelta(hours=1), **fields)  # fmt: skip
    session.add(job)
    await session.commit()
    storage.in_dir(job.id).mkdir(parents=True)
    (storage.in_dir(job.id) / "000.pdf").write_bytes(b"%PDF-1.7")
    return job


async def test_purge_expired(session) -> None:
    old = await _job_with_files(session, "a@ciputra.ac.id", status=JobStatus.DONE)
    fresh = await _job_with_files(session, "b@ciputra.ac.id")
    old.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.commit()

    assert await purge_expired(session) == 1
    await session.refresh(old)
    await session.refresh(fresh)
    assert old.purged_at and old.display_name is None and old.status == JobStatus.DONE
    assert not storage.job_dir(old.id).exists()
    assert fresh.purged_at is None and storage.job_dir(fresh.id).exists()
    assert await purge_expired(session) == 0


async def test_purge_fails_unfinished_jobs(session) -> None:
    job = await _job_with_files(session, "a@ciputra.ac.id", status=JobStatus.RUNNING)
    job.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.commit()
    await purge_expired(session)
    await session.refresh(job)
    assert job.status == JobStatus.FAILED and "retention" in job.error


async def test_sweep_orphans(session) -> None:
    live = await _job_with_files(session, "a@ciputra.ac.id")
    root = storage.job_dir(live.id).parent
    orphan_old = root / str(uuid.uuid4())
    orphan_new = root / str(uuid.uuid4())
    junk_old = root / "not-a-uuid"
    for d in (orphan_old, orphan_new, junk_old):
        d.mkdir()
    old = time.time() - 3600
    for d in (orphan_old, junk_old, storage.job_dir(live.id)):
        os.utime(d, (old, old))

    assert await sweep_orphans(session) == 2
    assert not orphan_old.exists() and not junk_old.exists()
    assert orphan_new.exists() and storage.job_dir(live.id).exists()


async def test_recover_requeues_and_fails_interrupted(session, monkeypatch) -> None:
    queued = await _job_with_files(session, "a@ciputra.ac.id", status=JobStatus.QUEUED)
    running = await _job_with_files(session, "b@ciputra.ac.id", status=JobStatus.RUNNING)
    other_queue = await _job_with_files(
        session, "c@ciputra.ac.id", "merge", status=JobStatus.RUNNING
    )
    sent: list[str] = []

    async def fake_enqueue(redis: Any, job: Job) -> None:
        sent.append(str(job.id))

    monkeypatch.setattr(runner, "enqueue", fake_enqueue)
    await recover(None, HEAVY)
    for j in (queued, running, other_queue):
        await session.refresh(j)
    assert sent == [str(queued.id)]
    assert running.status == JobStatus.FAILED and "interrupted" in running.error
    assert other_queue.status == JobStatus.RUNNING  # belongs to the fast worker


async def test_block_purges_users_files(session) -> None:
    job = await _job_with_files(session, "user@ciputra.ac.id", status=JobStatus.QUEUED)
    boss = await make_user(session, SUPERADMIN, "superadmin")
    await admin_service.block_user(session, boss, job.user_id, "misuse")
    await session.refresh(job)
    assert job.purged_at and job.status == JobStatus.FAILED and job.display_name is None
    assert not storage.job_dir(job.id).exists()
    audit = await session.scalar(select(AuditLog).where(AuditLog.action == "user.block"))
    assert audit.detail == {"reason": "misuse", "jobs_deleted": 1}


def test_safe_name() -> None:
    assert storage.safe_name("..%2F..%2Fetc%2Fpasswd") == "passwd"
    assert storage.safe_name("C:\\Users\\x\\Tugas Akhir.pdf") == "Tugas Akhir.pdf"
    assert storage.safe_name("a\x00b\nc.pdf") == "a b c.pdf"
    assert storage.safe_name("") == "file"
    long = storage.safe_name("x" * 300 + ".pdf")
    assert len(long) == 120 and long.endswith(".pdf")


async def test_tiny_saving_explained(client, mock_google, session) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    user_id = await session.scalar(select(User.id).where(User.email == "dosen@ciputra.ac.id"))
    job = Job(user_id=user_id, tool="compress", status=JobStatus.DONE, options={"mode": "lossless"},
              display_name="a.pdf", result_name="a-compressed.pdf", input_bytes=1000,
              output_bytes=995, expires_at=datetime.now(UTC) + timedelta(hours=1))  # fmt: skip
    session.add(job)
    await session.commit()
    text = (await client.get(f"/jobs/{job.id}/status")).text
    assert "Saved less than 1%" in text and "try High quality" in text and "0% smaller" not in text


# --- size estimate, start-time options, target size, page-level merge -------------------------


class FakeRedis:
    """Runs analyze_job in-process instead of via a worker; counts enqueues."""

    def __init__(self) -> None:
        self.enqueued = 0

    async def enqueue_job(self, name: str, job_id: str, **_: Any):
        self.enqueued += 1
        assert name == "analyze_job"

        class Pending:
            async def result(self, **_: Any):
                return await runner.analyze_job({}, job_id)

        return Pending()


@pytest.fixture
def fake_redis() -> Iterator[FakeRedis]:
    redis = FakeRedis()
    with app_redis(redis):
        yield redis


async def _upload_only(client, csrf, tool: str, files: list[tuple[str, bytes]]) -> str:
    job_id = (await create(client, csrf, tool)).json()["id"]
    for i, (name, data) in enumerate(files):
        assert (await put(client, csrf, job_id, i, name, data)).status_code == 204
    return job_id


async def test_estimate_then_target_compress(
    client, mock_google, enqueued, fake_redis, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    scan = scan_pdf(tmp_path / "scan.pdf").read_bytes()
    job_id = await _upload_only(client, csrf, "compress", [("scan.pdf", scan)])

    r = await client.post(f"/jobs/{job_id}/estimate", headers=_h(csrf))
    assert r.status_code == 200, r.text
    est = r.json()
    assert est["original"] == len(scan) and len(est["levels"]) == 6
    again = await client.post(f"/jobs/{job_id}/estimate", headers=_h(csrf))
    assert again.json() == est and fake_redis.enqueued == 1  # cached on the job

    target_bytes = est["levels"][2]["bytes"] * 1.1  # roughly level 3 size
    fit = next(lv for lv in est["levels"] if lv["bytes"] <= target_bytes)
    options = {"mode": "target", "target_mb": target_bytes / 1048576, "level": fit["level"]}
    r = await client.post(f"/jobs/{job_id}/start", json={"options": options}, headers=_h(csrf))
    assert r.status_code == 200, r.text
    job = await _job(session, job_id)
    assert job.options["mode"] == "target" and job.options["level"] == fit["level"]

    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.output_bytes <= target_bytes
    assert "Your target was" not in (await client.get(f"/jobs/{job_id}/status")).text


async def test_unreachable_target_is_explained(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    scan = scan_pdf(tmp_path / "scan.pdf").read_bytes()
    job_id = await _upload_only(client, csrf, "compress", [("scan.pdf", scan)])
    options = {"mode": "target", "target_mb": 0.02, "level": 6}
    await client.post(f"/jobs/{job_id}/start", json={"options": options}, headers=_h(csrf))
    assert await run_job({}, job_id) == "done"
    assert "can't get that small" in (await client.get(f"/jobs/{job_id}/status")).text


async def test_estimate_errors(client, other_client, mock_google, fake_redis, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    empty = (await create(client, csrf, "compress")).json()["id"]
    r = await client.post(f"/jobs/{empty}/estimate", headers=_h(csrf))
    assert r.status_code == 409
    merge_id = (await create(client, csrf, "merge")).json()["id"]
    assert (await client.post(f"/jobs/{merge_id}/estimate", headers=_h(csrf))).status_code == 404

    pdf = text_pdf(tmp_path / "d.pdf").read_bytes()
    job_id = await _upload_only(client, csrf, "compress", [("d.pdf", pdf)])
    csrf_b = await login(other_client, mock_google, "b@ciputra.ac.id")
    r = await other_client.post(f"/jobs/{job_id}/estimate", headers=_h(csrf_b))
    assert r.status_code == 404 and fake_redis.enqueued == 0


async def test_start_rejects_bad_options(client, mock_google, enqueued, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    job_id = await _upload_only(
        client, csrf, "compress", [("d.pdf", text_pdf(tmp_path / "d.pdf").read_bytes())]
    )
    r = await client.post(
        f"/jobs/{job_id}/start", json={"options": {"mode": "target"}}, headers=_h(csrf)
    )
    assert r.status_code == 422 and r.json()["detail"] == "Choose a target size."
    assert enqueued == []


async def test_merge_page_level_over_http(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    a = text_pdf(tmp_path / "a.pdf", 2, "A").read_bytes()
    b = text_pdf(tmp_path / "b.pdf", 2, "B").read_bytes()
    pages = [{"file": 1, "page": 0, "rotate": 0}, {"file": 0, "page": 1, "rotate": 90},
             {"file": 1, "page": 1, "rotate": 0}]  # fmt: skip
    job_id = await submit(client, csrf, "merge", [("a.pdf", a), ("b.pdf", b)], {"pages": pages})
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert page_texts(storage.result_file(job.id, job.result_name)) == ["B1", "A2", "B2"]
