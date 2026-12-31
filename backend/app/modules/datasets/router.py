"""Dataset exports for platform admins (SHOWPIC_DATASET_V1.md): build one in the background, list what exists.

POST /v1/admin/datasets  queue exports.build_dataset for {version, unit, since, until, flags}
GET  /v1/admin/datasets  every export on disk with its counts, plus builds still queued or running

Platform admin = a user with the database site admin role (or a legacy SITE_ADMIN_USER_IDS entry), never a workspace
owner: a dataset spans every opted-in workspace.
"""

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import async_redis
from app.core.security import CurrentUser
from app.db.models import AuditLog
from app.db.session import get_db
from app.modules.admin.router import site_admin
from app.scripts.export_dataset import UNITS, version_dir
from app.workers.exports import build_dataset, build_lock_key

router = APIRouter(prefix="/v1/admin/datasets", tags=["admin"])

_SEMVER = r"^\d+\.\d+\.\d+$"
_DIR_RE = re.compile(r"^showpic_v(\d+\.\d+\.\d+)(-attempts|-corrections)?$")


class DatasetFlags(BaseModel):
    format: Literal["parquet", "jsonl"] = "parquet"
    dedup: Literal["off", "exact", "phash", "semantic"] = "phash"
    include_generated_tool_inputs: bool = False
    finalized_only: bool = False
    notes: list[str] = Field(default_factory=list, max_length=10)


class DatasetBuildIn(BaseModel):
    version: str = Field(pattern=_SEMVER, description="MAJOR.MINOR.PATCH; 0.x = pilot (SHOWPIC_DATASET_V1.md)")
    unit: Literal["output", "attempt", "correction"] = "output"
    since: date
    until: date
    flags: DatasetFlags = Field(default_factory=DatasetFlags)

    @model_validator(mode="after")
    def _check(self):
        if self.since > self.until:
            raise ValueError("since is after until")
        if self.flags.dedup not in UNITS[self.unit].dedup_modes:
            raise ValueError(f"dedup {self.flags.dedup} is not available for unit {self.unit}")
        if any(len(n) > 500 for n in self.flags.notes):
            raise ValueError("notes are limited to 500 characters each")
        return self


class DatasetBuildOut(BaseModel):
    task_id: str
    version: str
    unit: str
    directory: str
    status: str


class DatasetOut(BaseModel):
    directory: str
    version: str
    unit: str
    status: Literal["ready", "building"]
    created_at: str | None = None
    row_count: int | None = None
    split_sizes: dict | None = None
    label_distribution: dict | None = None
    finalized_only: bool | None = None
    notes: list[str] = []
    git_sha: str | None = None
    alembic_revision: str | None = None
    manifest_sha256: str | None = None


def _root() -> Path:
    return Path(settings.dataset_dir)


@router.post("", response_model=DatasetBuildOut, status_code=202)
async def build(body: DatasetBuildIn, user: CurrentUser = Depends(site_admin), db=Depends(get_db)):
    target = version_dir(_root(), body.version, body.unit)
    if target.exists():
        raise AppError("dataset_exists", f"{target.name} already exists; dataset versions are immutable", 409)
    # one build per version and unit at a time (the exporter would refuse the second anyway, but only later)
    if not await async_redis.set(build_lock_key(body.version, body.unit), "1", nx=True, ex=3600):
        raise AppError("dataset_building", f"{target.name} is already being built", 409)
    try:
        task = build_dataset.delay(
            body.version, body.unit, body.since.isoformat(), body.until.isoformat(), body.flags.model_dump()
        )
    except Exception:
        await async_redis.delete(build_lock_key(body.version, body.unit))
        raise
    db.add(
        AuditLog(
            actor_id=user.user_id,
            action="dataset_build",
            entity="dataset",
            entity_id=target.name,
            after=body.model_dump(mode="json"),
        )
    )
    await db.commit()
    return DatasetBuildOut(task_id=task.id, version=body.version, unit=body.unit, directory=target.name,
                           status="queued")  # fmt: skip


def _read_exports(root: Path) -> list[dict]:
    items = []
    if not root.is_dir():
        return items
    for d in root.iterdir():
        match = _DIR_RE.match(d.name)
        path = d / "manifest.json"
        if not (d.is_dir() and match and path.is_file()):
            continue  # temp directories of a running build, stray files
        raw = path.read_bytes()
        m = json.loads(raw)
        items.append(
            {
                "directory": d.name,
                "version": m.get("dataset_version", match.group(1)),
                "unit": m.get("unit", {"-attempts": "attempt", "-corrections": "correction"}.get(match.group(2), "output")),
                "status": "ready",
                "created_at": m.get("created_at"),
                "row_count": m.get("row_count"),
                "split_sizes": m.get("split_sizes"),
                "label_distribution": m.get("label_distribution"),
                "finalized_only": m.get("finalized_only"),
                "notes": m.get("notes") or [],
                "git_sha": m.get("git_sha"),
                "alembic_revision": m.get("alembic_revision"),
                "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return items


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


@router.get("", response_model=list[DatasetOut])
async def list_datasets(user: CurrentUser = Depends(site_admin)):
    items = await run_in_threadpool(_read_exports, _root())
    ready = {(i["version"], i["unit"]) for i in items}
    async for key in async_redis.scan_iter(match="dataset-build:*"):
        _, version, unit = key.split(":", 2)
        if (version, unit) not in ready and re.match(_SEMVER, version) and unit in UNITS:
            directory = version_dir(_root(), version, unit).name
            items.append({"directory": directory, "version": version, "unit": unit, "status": "building"})
    return sorted(items, key=lambda i: (_version_key(i["version"]), i["unit"]), reverse=True)
