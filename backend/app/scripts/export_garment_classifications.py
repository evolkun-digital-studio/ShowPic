"""Export one workspace's reviewed, consented labels for offline training/evaluation.

Never trains or changes the active vision model. Recheck consent before every export.
python -m app.scripts.export_garment_classifications WORKSPACE_UUID OUTPUT_DIRECTORY
"""
import argparse
import json
import uuid
from pathlib import Path

from sqlalchemy import select

from app.ai.garment_analysis import GENERATION_CATEGORY, digest
from app.core import storage
from app.core.config import settings
from app.db.models import AuditLog, LearningSettings, TrainingConsent, Workspace
from app.db.session import sync_session


def export(workspace_id: uuid.UUID, destination: Path) -> dict:
    with sync_session() as db:
        enabled = db.get(LearningSettings, 1)
        ws = db.get(Workspace, workspace_id)
        consent = db.get(TrainingConsent, workspace_id)
        if not (enabled and enabled.enabled and ws and ws.ml_consent and ws.ml_consent_at and consent
                and consent.granted_at >= ws.ml_consent_at
                and consent.policy_version == settings.training_consent_policy_version):
            raise ValueError("Current self-learning and training consent are required")
        rows = db.scalars(select(AuditLog).where(
            AuditLog.workspace_id == workspace_id, AuditLog.action == "garment_classification_reviewed"
        )).all()
        labels = [(str(row.id), row.after) for row in rows]
    manifest, skipped = [], 0
    for record_id, label in labels:
        if label.get("reviewed") is not True or label.get("approved") is not True:
            skipped += 1
            continue
        try:
            images = [storage.get_bytes(k) for k in label["source_keys"]]
            if [digest(raw) for raw in images] != label["source_hashes"]:
                raise ValueError("Source changed")
        except Exception:
            skipped += 1
            continue
        paths = []
        for i, raw in enumerate(images):
            # Byte-for-byte samples: the suffix is neutral; the decoder determines the format.
            path = Path("images") / f"{record_id}-{i}.image"
            (destination / path).parent.mkdir(parents=True, exist_ok=True)
            (destination / path).write_bytes(raw)
            paths.append(path.as_posix())
        manifest.append({"id": record_id, "images": paths, "category": label["category"],
                         "subcategory": label["subcategory"],
                         "supported": label["subcategory"] in GENERATION_CATEGORY,
                         "reviewed": True, "source_hashes": label["source_hashes"]})
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"exported": len(manifest), "skipped": skipped, "workspace_id": str(workspace_id)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace_id", type=uuid.UUID)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.destination.exists():
        parser.error("Choose a new directory so previous dataset files cannot survive a smaller export")
    print(json.dumps(export(args.workspace_id, args.destination)))


if __name__ == "__main__":
    main()
