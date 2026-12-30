"""Bind the acceptance report to source/input hashes without including local secrets."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    repo = Path(__file__).resolve().parents[2]
    paths = set((repo / "backend/app").rglob("*.py"))
    paths.update((repo / "backend/tests").glob("*.py"))
    paths.update((repo / "deploy/supabase").glob("*.py"))
    paths.update((repo / "deploy/supabase").glob("*.sql"))
    paths.update((repo / "services/metadata-cleaner").rglob("*.py"))
    paths.update(p for p in (repo / "backend/app/ai/style_library/images").iterdir() if p.is_file())
    paths.update(repo / name for name in (
        "backend/app/ai/style_library/library.json", "backend/requirements.txt", "backend/pytest.ini",
        "docker-compose.yml", "docker-compose.override.yml", "apps/web/src/config/shoot-flow.ts",
        "docs/SUPABASE.md", "docs/SUPABASE_INTEGRATION_REPORT.md",
    ))
    evidence = repo / "docs/evidence/supabase-2026-12-29"
    target = evidence / "source-manifest.json"
    manifest = {
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "secrets_included": False,
        "files_sha256": {p.relative_to(repo).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(paths)},
        "evidence_sha256": {p.relative_to(evidence).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(evidence.rglob("*")) if p.is_file() and p != target},
        "baked_model": {"name": "u2net_cloth_seg.onnx", "bytes": 176194565,
                        "sha256": "6d2cbc27bfbdc989e1fd325656d65902ecc6a3ccbe94b2d3655ec114efcb128e"},
    }
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Source manifest written:", len(paths), "files")


if __name__ == "__main__":
    main()
