"""Fetch the reviewed image encoders into a local directory, once, by an operator.

    python -m app.scripts.fetch_embedding_models --out /models [--only dinov2,fashionclip] [--verify]

Writes <out>/<family>/ with config.json, preprocessor_config.json, model.safetensors and a manifest.json
listing every file's sha256, the exact Hugging Face commit and the vector dimension. The app never downloads:
app.intelligence.embeddings loads only these verified files (INTELLIGENCE_EMBEDDING_MODEL_DIR=<out>).

Families (app.intelligence.embeddings.MODELS): dinov2 (DINOv2), openclip (OpenCLIP), siglip2 (SigLIP 2),
fashionclip (FashionCLIP). Only safetensors weights are accepted; a repository without them is refused.
"""
import argparse
import hashlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

from app.intelligence.embeddings import MODELS, LocalVisualEncoder

FILES = ("config.json", "preprocessor_config.json", "model.safetensors")


def dimension(family: str, config: dict) -> int:
    """Size of the vector LocalVisualEncoder.extract returns for this family."""
    if family == "dinov2":
        return int(config["hidden_size"])               # CLS token of the last hidden state
    if family == "siglip2":
        return int(config["vision_config"]["hidden_size"])  # pooled vision output (SigLIP has no projection)
    return int(config["projection_dim"])                 # CLIP image projection (OpenCLIP, FashionCLIP)


def fetch(family: str, out: Path) -> Path:
    from huggingface_hub import HfApi, hf_hub_download
    spec = MODELS[family]
    info = HfApi().model_info(spec.model_id)
    present = {s.rfilename for s in info.siblings or []}
    missing = [name for name in FILES if name not in present]
    if missing:
        raise SystemExit(f"{spec.model_id}@{info.sha} lacks {', '.join(missing)}; refusing (safetensors only).")
    target = out / family
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / family
        staged.mkdir()
        for name in FILES:
            # Download to a cache outside the target so no lock or metadata files land next to the weights
            path = hf_hub_download(spec.model_id, name, revision=info.sha, cache_dir=str(Path(tmp) / "cache"))
            shutil.copyfile(path, staged / name)
        # Through transformers so defaults the file leaves out (e.g. SigLIP's vision hidden_size) are filled in
        from transformers import AutoConfig
        config = AutoConfig.from_pretrained(str(staged), local_files_only=True, trust_remote_code=False).to_dict()
        if config.get("model_type") != spec.model_type:
            raise SystemExit(f"{spec.model_id}: model_type {config.get('model_type')!r}, expected {spec.model_type!r}.")
        files = {}
        for name in FILES:
            with (staged / name).open("rb") as handle:
                files[name] = hashlib.file_digest(handle, "sha256").hexdigest()
        manifest = {"family": family, "model_id": spec.model_id, "revision": info.sha,
                    "dimension": dimension(family, config), "license": spec.license, "files": files}
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(staged, target)
    return target


def verify(directory: Path) -> dict:
    """Loads the encoder exactly as the worker does and embeds one synthetic image."""
    from PIL import Image
    encoder = LocalVisualEncoder(directory)
    status = encoder.status()
    if status["status"] != "loaded":
        raise SystemExit(f"{directory}: {status}")
    buffer = io.BytesIO()
    Image.new("RGB", (256, 320), (120, 90, 60)).save(buffer, format="PNG")
    vector = encoder.extract([buffer.getvalue()])[0]
    return {"space": vector.space, "dimension": len(vector.values)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=Path, help="Root directory; one sub-directory per family")
    parser.add_argument("--only", default=",".join(MODELS), help="Comma-separated families (default: all four)")
    parser.add_argument("--verify", action="store_true", help="Load each model and embed a test image")
    args = parser.parse_args(argv)
    families = [f.strip() for f in args.only.split(",") if f.strip()]
    unknown = [f for f in families if f not in MODELS]
    if unknown:
        parser.error(f"unknown families: {', '.join(unknown)} (choose from {', '.join(MODELS)})")
    args.out.mkdir(parents=True, exist_ok=True)
    for family in families:
        print(f"{MODELS[family].label}: fetching {MODELS[family].model_id}…", flush=True)
        target = fetch(family, args.out)
        print(f"  saved to {target}", flush=True)
        if args.verify:
            print(f"  verified: {verify(target)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
