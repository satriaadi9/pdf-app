import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app.auth.deps import Session, require_perm
from app.auth.rbac import Perm
from app.jobs import service, storage
from app.jobs.tools import GROUPS, TOOLS
from app.models import JobStatus, User
from app.policy import load_policy
from app.ratelimit import estimate_limit, job_limit
from app.templating import templates

router = APIRouter(include_in_schema=False)
ToolUser = Annotated[User, Depends(require_perm(Perm.USE_TOOLS))]
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".avif": "image/avif",
}


@router.get("/")
async def home(request: Request, user: ToolUser, session: Session) -> HTMLResponse:
    jobs = await service.recent_jobs(session, user)
    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "groups": [(g, [TOOLS[k] for k in keys]) for g, keys in GROUPS],
            "jobs": jobs,
            "TOOLS": TOOLS,
        },
    )


@router.get("/tools/{key}")
async def tool_page(request: Request, key: str, user: ToolUser, session: Session) -> HTMLResponse:
    tool = service.get_tool(key)
    policy = await load_policy(session)
    return templates.TemplateResponse(
        request, f"tools/{tool.key}.html", {"tool": tool, "policy": policy}
    )


class CreateJob(BaseModel):
    tool: str = Field(max_length=32)
    options: dict[str, Any] = {}


@router.post("/jobs", status_code=201, dependencies=[Depends(job_limit)])
async def create_job(body: CreateJob, user: ToolUser, session: Session) -> dict[str, str]:
    job = await service.create_job(session, user, body.tool, body.options)
    return {"id": str(job.id)}


@router.put("/jobs/{job_id}/files/{index}", status_code=204)
async def upload_file(
    request: Request,
    job_id: uuid.UUID,
    index: int,
    user: ToolUser,
    session: Session,
    x_file_name: Annotated[str, Header(max_length=1024)] = "",
) -> Response:
    length = request.headers.get("content-length")
    await service.add_file(
        session, user, job_id, index, request.stream(), x_file_name,
        int(length) if length and length.isdigit() else None,
    )  # fmt: skip
    return Response(status_code=204)


class StartJob(BaseModel):
    options: dict[str, Any] | None = None


@router.post("/jobs/{job_id}/start")
async def start_job(
    request: Request,
    job_id: uuid.UUID,
    user: ToolUser,
    session: Session,
    body: StartJob | None = None,
) -> dict[str, str]:
    options = body.options if body else None
    job = await service.start_job(session, user, job_id, request.app.state.redis, options)
    return {"url": f"/jobs/{job.id}"}


@router.post("/jobs/{job_id}/estimate", dependencies=[Depends(estimate_limit)])
async def estimate(
    request: Request, job_id: uuid.UUID, user: ToolUser, session: Session
) -> dict[str, Any]:
    return await service.estimate(session, user, job_id, request.app.state.redis)


def _job_context(job: Any) -> dict[str, Any]:
    return {"job": job, "tool": TOOLS[job.tool], "JobStatus": JobStatus}


@router.get("/jobs/{job_id}")
async def job_page(
    request: Request, job_id: uuid.UUID, user: ToolUser, session: Session
) -> HTMLResponse:
    job = await service.get_own_job(session, user, job_id, include_purged=True)
    return templates.TemplateResponse(request, "job.html", _job_context(job))


@router.get("/jobs/{job_id}/status")
async def job_status(
    request: Request, job_id: uuid.UUID, user: ToolUser, session: Session
) -> HTMLResponse:
    job = await service.get_own_job(session, user, job_id, include_purged=True)
    return templates.TemplateResponse(request, "_job_status.html", _job_context(job))


@router.get("/jobs/{job_id}/download")
async def download(job_id: uuid.UUID, user: ToolUser, session: Session) -> FileResponse:
    job = await service.get_own_job(session, user, job_id)
    if job.status != JobStatus.DONE or not job.result_name:
        raise service.JobError("The result is not ready.", 409)
    path = storage.result_file(job.id, job.result_name)
    if not path.is_file():
        raise service.JobError(service.NOT_FOUND, 404)
    return FileResponse(
        path,
        filename=job.result_name,
        media_type=MEDIA_TYPES.get(path.suffix, "application/octet-stream"),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/jobs/{job_id}/delete", status_code=204)
async def delete(job_id: uuid.UUID, user: ToolUser, session: Session) -> Response:
    await service.delete_job(session, user, job_id)
    return Response(status_code=204, headers={"HX-Redirect": "/"})
