"""Actual baked ONNX inference on one retained mock output and one real library photo; no AI calls."""
import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np
import psycopg
from PIL import Image

from app.ai import imaging
from app.core import storage


def main():
    target = Path("/evidence-out")
    target.mkdir(exist_ok=True)
    model = Path(os.environ["U2NET_HOME"]) / "u2net_cloth_seg.onnx"
    print(json.dumps({"model_bytes": model.stat().st_size, "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest()}), flush=True)
    t = time.perf_counter()
    session = imaging._cloth_seg_session()
    print(json.dumps({"session": type(session).__name__, "providers": session.inner_session.get_providers(),
                      "load_seconds": round(time.perf_counter()-t, 2)}), flush=True)
    examples, row = [], None
    if not os.environ.get("SEGMENTATION_FILES"):
        raw = os.environ["DATABASE_URL"].split("://", 1)[1].split("?", 1)[0]
        with psycopg.connect("postgresql://" + raw + "?sslmode=require", autocommit=True,
                              options="-c default_transaction_read_only=on") as conn:
            row = conn.execute("select id,image_key,qa_details from outputs where provider='mock' and image_key is not null order by created_at desc limit 1").fetchone()
        examples.append(("stored-mock", imaging.load(storage.get_bytes(row[1]))))
    for filename in os.environ.get("SEGMENTATION_FILES", "01-garage-back-over-shoulder.jpg").split(","):
        photo = Path("/app/app/ai/style_library/images") / filename
        examples.append((photo.stem, Image.open(photo).convert("RGB")))
    for label, img in examples:
        img.save(target / (label + ".png"))
        t = time.perf_counter()
        masks = session.predict(img.convert("RGB"))
        coverages = []
        for region, index in imaging.CLOTH_MASK_INDEX.items():
            mask = masks[index].resize((256, int(256*img.height/img.width)))
            a = np.asarray(mask) > 127
            coverages.append({"region": region, "coverage": round(float(a.mean()), 6)})
            Image.fromarray((a*255).astype("uint8")).save(target / f"{label}-{region}-mask.png")
        selected, source = imaging.output_Apparel_mask(img, "shirt")
        print(json.dumps({"sample": label, "output_id": str(row[0]) if label == "stored-mock" else None,
                          "image_size": img.size, "raw_model_masks": coverages, "selected_source": source,
                          "selected_coverage": round(float(selected.mean()), 6),
                          "inference_seconds": round(time.perf_counter()-t,2),
                          "ml_success": source == "cloth_seg"}), flush=True)


if __name__ == "__main__":
    main()
