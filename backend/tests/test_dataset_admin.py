"""Dataset exports for platform admins (POST/GET /v1/admin/datasets, exports.build_dataset) and MLflow runs tied to an
exact export (app.ml.tracking)."""

import hashlib
import json
import uuid
from datetime import date

import pytest

from app.core.config import settings
from app.core.redis import sync_redis
from app.ml import tracking
from app.scripts import export_dataset as ex
from app.workers import exports
from tests.conftest import signup

TODAY = date.today().isoformat()


@pytest.fixture
def dataset_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "dataset_dir", str(tmp_path))
    return tmp_path


def fake_export(root, version="0.9.0", unit="output", **extra) -> dict:
    """A minimal export directory (manifest + bias report) without querying the database."""
    target = ex.version_dir(root, version, unit)
    target.mkdir(parents=True)
    manifest = {
        "dataset_version": version,
        "unit": unit,
        "schema_version": "v1",
        "created_at": "2026-12-22T00:00:00+00:00",
        "git_sha": "abc123",
        "alembic_revision": "0012",
        "source_view": ex.UNITS[unit].view,
        "notes": ["pilot dataset, pipeline validation only, not for training"],
        "finalized_only": False,
        "row_count": 7,
        "split_sizes": {"train": 5, "val": 1, "test": 1},
        "label_distribution": {"unlabeled": 6, "keep": 1},
        **extra,
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (target / "bias_report.json").write_text(json.dumps({"row_count": 7}), encoding="utf-8")
    return manifest


async def admin(client, monkeypatch) -> dict:
    headers = await signup(client, f"dsadmin-{uuid.uuid4().hex[:8]}@example.com")
    me = (await client.get("/v1/auth/me", headers=headers)).json()
    monkeypatch.setattr(settings, "site_admin_user_ids", me["user_id"])
    return headers


def body(version="0.9.1", **kw) -> dict:
    return {"version": version, "unit": "output", "since": "2020-01-01", "until": TODAY, **kw}


# ---------------------------------------------------------------- API
pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_only_platform_admins_build_or_list(client, dataset_dir):
    owner = await signup(client, f"owner-{uuid.uuid4().hex[:8]}@example.com")  # a workspace owner is not enough
    assert (await client.get("/v1/admin/datasets", headers=owner)).status_code == 403
    assert (await client.post("/v1/admin/datasets", headers=owner, json=body())).status_code == 403
    assert (await client.get("/v1/admin/datasets")).status_code == 401


async def test_post_queues_a_build_once_and_get_lists_it(client, dataset_dir, monkeypatch):
    headers = await admin(client, monkeypatch)
    queued = []
    monkeypatch.setattr(exports.build_dataset, "delay", lambda *a: queued.append(a) or type("T", (), {"id": "t-1"}))
    version = f"0.{uuid.uuid4().int % 1000}.0"
    sync_redis.delete(exports.build_lock_key(version, "attempt"))

    flags = {"dedup": "exact", "finalized_only": True, "notes": ["pilot"]}
    r = await client.post("/v1/admin/datasets", headers=headers, json=body(version, unit="attempt", flags=flags))
    assert r.status_code == 202, r.text
    assert r.json() == {"task_id": "t-1", "version": version, "unit": "attempt",
                        "directory": f"showpic_v{version}-attempts", "status": "queued"}  # fmt: skip
    (args,) = queued
    assert args[:4] == (version, "attempt", "2020-01-01", TODAY) and args[4]["finalized_only"] is True

    again = await client.post("/v1/admin/datasets", headers=headers, json=body(version, unit="attempt"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "dataset_building"

    listed = (await client.get("/v1/admin/datasets", headers=headers)).json()
    assert {"directory": f"showpic_v{version}-attempts", "status": "building"}.items() <= next(
        i for i in listed if i["version"] == version
    ).items()
    sync_redis.delete(exports.build_lock_key(version, "attempt"))


async def test_existing_versions_and_bad_requests_are_refused(client, dataset_dir, monkeypatch):
    headers = await admin(client, monkeypatch)
    manifest = fake_export(dataset_dir, "0.9.0")
    monkeypatch.setattr(exports.build_dataset, "delay", lambda *a: pytest.fail("must not queue"))

    r = await client.post("/v1/admin/datasets", headers=headers, json=body("0.9.0"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "dataset_exists"
    for bad in (
        body("v1"),
        body(since=TODAY, until="2020-01-01"),
        body(unit="attempt", flags={"dedup": "semantic"}),
        body(flags={"dedup": "fuzzy"}),
    ):
        assert (await client.post("/v1/admin/datasets", headers=headers, json=bad)).status_code == 422, bad

    (item,) = [i for i in (await client.get("/v1/admin/datasets", headers=headers)).json() if i["version"] == "0.9.0"]
    raw = (dataset_dir / "showpic_v0.9.0" / "manifest.json").read_bytes()
    assert item["status"] == "ready" and item["row_count"] == manifest["row_count"] == 7
    assert item["split_sizes"] == manifest["split_sizes"] and item["notes"] == manifest["notes"]
    assert item["manifest_sha256"] == hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------- task
async def test_build_task_runs_the_exporter_and_releases_the_lock(dataset_dir):
    version = f"0.{uuid.uuid4().int % 1000}.1"
    key = exports.build_lock_key(version, "output")
    sync_redis.set(key, "1")
    flags = {"format": "jsonl", "dedup": "exact", "notes": ["task test"]}
    result = exports.build_dataset(version, "output", "2020-01-01", TODAY, flags)
    assert result["status"] == "done" and sync_redis.get(key) is None
    manifest = json.loads((dataset_dir / f"showpic_v{version}" / "manifest.json").read_text())
    assert manifest["notes"] == ["task test"] and manifest["args"]["format"] == "jsonl"
    assert (dataset_dir / f"showpic_v{version}" / "bias_report.json").is_file()

    # the same version again: refused by the exporter, nothing overwritten, lock released
    again = exports.build_dataset(version, "output", "2020-01-01", TODAY, flags)
    assert again["status"] == "refused" and "immutable" in again["error"] and sync_redis.get(key) is None


# ---------------------------------------------------------------- MLflow
@pytest.fixture
def experiment(tmp_path, monkeypatch) -> str:
    """A throwaway SQLite tracking store with its artifacts under tmp_path (MLflow 3 refuses the file store)."""
    import mlflow

    uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"
    monkeypatch.setattr(settings, "mlflow_tracking_uri", uri)
    mlflow.set_tracking_uri(uri)
    name = f"test-{uuid.uuid4().hex[:8]}"
    mlflow.create_experiment(name, artifact_location=(tmp_path / "artifacts").as_uri())
    return name


async def test_run_is_tied_to_the_exact_export(dataset_dir, experiment):
    import mlflow

    fake_export(dataset_dir, "0.9.0")
    raw = (dataset_dir / "showpic_v0.9.0" / "manifest.json").read_bytes()
    params = {"model": "ridge"}
    with tracking.start_run("baseline", "0.9.0", prompt_version="p-1", params=params, experiment=experiment) as run:
        mlflow.log_metric("auc", 0.5)
    got = mlflow.get_run(run.info.run_id)
    assert got.data.tags["dataset.version"] == "0.9.0" and got.data.tags["dataset.unit"] == "output"
    assert got.data.tags["dataset.manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    assert got.data.tags["dataset.git_sha"] == "abc123" and got.data.tags["prompt_version"] == "p-1"
    assert "code.git_sha" in got.data.tags
    assert (
        got.data.params["model"] == "ridge"
        and got.data.params["dataset_manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    )
    assert got.data.metrics["dataset_row_count"] == 7 and got.data.metrics["dataset_split_train"] == 5
    artifacts = {a.path for a in mlflow.MlflowClient().list_artifacts(run.info.run_id, "dataset")}
    assert artifacts == {"dataset/manifest.json", "dataset/bias_report.json"}


async def test_run_refuses_a_missing_or_mismatched_export(dataset_dir, experiment):
    with pytest.raises(tracking.DatasetNotFound):
        with tracking.start_run("x", "9.9.9", experiment=experiment):
            pass
    fake_export(dataset_dir, "0.9.0")
    path = dataset_dir / "showpic_v0.9.0" / "manifest.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "dataset_version": "0.8.0"}))
    with pytest.raises(tracking.DatasetNotFound):
        tracking.dataset_info("0.9.0")
    fake_export(dataset_dir, "0.9.1")
    with pytest.raises(ValueError, match="override"):
        with tracking.start_run("x", "0.9.1", params={"dataset_version": "1.0.0"}, experiment=experiment):
            pass


async def test_cli_logs_a_metadata_only_run(dataset_dir, experiment, capsys):
    import mlflow

    fake_export(dataset_dir, "0.9.0", unit="attempt")
    assert tracking.main(["--dataset-version", "0.9.0", "--unit", "attempt", "--experiment", experiment]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    run = mlflow.get_run(out["run_id"])
    assert run.info.run_name == "dataset-0.9.0-attempts" and run.data.tags["dataset.unit"] == "attempt"
    assert tracking.main(["--dataset-version", "7.7.7", "--experiment", experiment]) == 1
