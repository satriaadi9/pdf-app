"""Job flows for protect/unlock (secrets), watermark, page numbers and OCR (policy options)."""

import io
import logging

import pikepdf
import pytest

from app.jobs import storage
from app.jobs.runner import run_job
from app.models import JobStatus, Setting
from tests.conftest import login
from tests.samples import encrypted_pdf, page_texts, text_pdf, text_scan_pdf
from tests.test_jobs import _h, _job, create, put, submit

PASSWORD = "Sangat-Rahasia-42"


async def upload_and_start(client, csrf, tool: str, data: bytes, options: dict) -> tuple[str, int]:
    job_id = (await create(client, csrf, tool)).json()["id"]
    assert (await put(client, csrf, job_id, 0, "Soal UTS.pdf", data)).status_code == 204
    r = await client.post(f"/jobs/{job_id}/start", json={"options": options}, headers=_h(csrf))
    return job_id, r.status_code


async def test_protect_password_never_reaches_db_or_logs(
    client, mock_google, enqueued, session, tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "s.pdf", 2).read_bytes()
    job_id, status = await upload_and_start(
        client, csrf, "protect", pdf, {"password": PASSWORD, "allow_print": False}
    )
    assert status == 200
    job = await _job(session, job_id)
    assert job.options == {"allow_print": False, "allow_copy": True, "allow_edit": True}
    assert list(enqueued.redis.data) == [f"vault:{job_id}"]

    assert await run_job(enqueued.ctx(), job_id) == "done"
    assert enqueued.redis.data == {}  # read once, then gone
    job = await _job(session, job_id)
    assert job.result_name == "Soal UTS-protected.pdf"
    with pikepdf.open(storage.result_file(job.id, job.result_name), password=PASSWORD) as out:
        assert out.is_encrypted and not out.allow.print_highres
    assert PASSWORD not in caplog.text


async def test_protect_needs_password_at_start(client, mock_google, enqueued, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "s.pdf", 1).read_bytes()
    job_id = (await create(client, csrf, "protect", {"password": PASSWORD})).json()["id"]
    await put(client, csrf, job_id, 0, "a.pdf", pdf)
    r = await client.post(f"/jobs/{job_id}/start", headers=_h(csrf))
    assert r.status_code == 422 and r.json()["detail"] == "Enter the password."
    assert enqueued == [] and enqueued.redis.data == {}


async def test_password_lost_before_run_fails_cleanly(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "s.pdf", 1).read_bytes()
    job_id, _ = await upload_and_start(client, csrf, "protect", pdf, {"password": PASSWORD})
    enqueued.redis.data.clear()  # Redis restarted, or the TTL ran out
    assert await run_job(enqueued.ctx(), job_id) == "failed"
    job = await _job(session, job_id)
    assert "password expired" in job.error


async def test_deleted_job_still_consumes_secret(client, mock_google, enqueued, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "s.pdf", 1).read_bytes()
    job_id, _ = await upload_and_start(client, csrf, "protect", pdf, {"password": PASSWORD})
    await client.post(f"/jobs/{job_id}/delete", headers=_h(csrf))
    assert await run_job(enqueued.ctx(), job_id) == "skipped"
    assert enqueued.redis.data == {}


async def test_unlock_flow_and_wrong_password(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    locked = encrypted_pdf(tmp_path / "e.pdf").read_bytes()  # password "secret"
    job_id, _ = await upload_and_start(client, csrf, "unlock", locked, {"password": "nope"})
    assert await run_job(enqueued.ctx(), job_id) == "failed"
    assert (await _job(session, job_id)).error == "That password is not correct."

    job_id, _ = await upload_and_start(client, csrf, "unlock", locked, {"password": "secret"})
    assert await run_job(enqueued.ctx(), job_id) == "done"
    r = await client.get(f"/jobs/{job_id}/download")
    with pikepdf.open(io.BytesIO(r.content)) as pdf:
        assert not pdf.is_encrypted


async def test_watermark_and_page_numbers(client, mock_google, enqueued, session, tmp_path) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    pdf = text_pdf(tmp_path / "s.pdf", 2).read_bytes()
    job_id = await submit(client, csrf, "watermark", [("Modul.pdf", pdf)], {"text": "DRAFT"})
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "Modul-watermarked.pdf"
    assert all("DRAFT" in t for t in page_texts(storage.result_file(job.id, job.result_name)))

    job_id = await submit(
        client, csrf, "page-numbers", [("Modul.pdf", pdf)], {"format": "n_of_total"}
    )
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    texts = page_texts(storage.result_file(job.id, job.result_name))
    assert texts[0].endswith("1 / 2") and texts[1].endswith("2 / 2")


async def test_ocr_page_limit_comes_from_policy(
    client, mock_google, enqueued, session, tmp_path
) -> None:
    session.add(Setting(key="max_ocr_pages", value=1))
    await session.commit()
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    two = text_pdf(tmp_path / "d.pdf", 2).read_bytes()
    job_id = await submit(client, csrf, "ocr", [("d.pdf", two)], {"max_pages": 9999})
    assert await run_job({}, job_id) == "failed"  # the client's max_pages is overridden
    assert (
        await _job(session, job_id)
    ).error == "This PDF has 2 pages; OCR handles at most 1 per file."

    scan = text_scan_pdf(tmp_path / "scan.pdf", ("Ujian Akhir Semester",)).read_bytes()
    job_id = await submit(client, csrf, "ocr", [("scan.pdf", scan)])
    assert await run_job({}, job_id) == "done"
    job = await _job(session, job_id)
    assert job.result_name == "scan-ocr.pdf" and job.status == JobStatus.DONE
    assert "Semester" in page_texts(storage.result_file(job.id, job.result_name))[0]


async def test_extra_tool_pages_render(client, mock_google) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    for key in ("protect", "unlock", "watermark", "page-numbers", "ocr"):
        r = await client.get(f"/tools/{key}")
        assert r.status_code == 200, key
    r = await client.get("/tools/protect")
    assert 'data-secret="true"' in r.text and 'type="password"' in r.text
