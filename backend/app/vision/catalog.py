"""The Phase 2 model candidates. One entry per model; adding a model = one ModelSpec here + an adapter.

Selection (docs/phase2-visual-intelligence.md, section "Models"): the cheapest credible member of each family is the
first candidate; larger variants are added only if the benchmark says the small one is the bottleneck.
Embedding candidates are pinned to the HF commit verified on 2026-12-23 (Phase 2B); the loaded revision is still
recorded in every artifact. SAM2 / Grounding DINO stay on "main" until they get an adapter. Licences were read from
the HF model cards on that date; re-verify before shipping ("(verify)" blocks shipping, not experiments).
"""

from app.vision.base import ModelSpec

EMBED = frozenset({"embed_image", "embed_text"})
FEATURES = frozenset({"extract_features"})

SPECS: tuple[ModelSpec, ...] = (
    # Cheap semantic baseline. Weights tag is itself an immutable identifier in open_clip's pretrained table.
    ModelSpec(
        key="openclip-b32",
        family="openclip",
        model_id="ViT-B-32/laion2b_s34b_b79k",
        # HF laion/CLIP-ViT-B-32-laion2B-s34B-b79K @ 1a25a446712ba5ee05982a381eed697ef9b435cf
        revision="laion2b_s34b_b79k",
        preprocessing_version="openclip-default-224-v1",
        dims=512,
        flag="vision_openclip_enabled",
        capabilities=EMBED,
        licence="MIT (code + weights; HF card checked 2026-12-23)",
        loader="openclip",
    ),
    ModelSpec(
        key="siglip2-b16",
        family="siglip2",
        model_id="google/siglip2-base-patch16-224",
        revision="75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2",
        preprocessing_version="hf-siglip2-224-v1",
        dims=768,
        flag="vision_siglip_enabled",
        capabilities=EMBED,
        licence="Apache-2.0 (HF card checked 2026-12-23)",
        loader="hf_siglip",
    ),
    # Structural features: global CLS + patch tokens. Registers variant gives cleaner patch maps (fewer artefact
    # tokens), which matters for the local-correspondence experiment, so both are candidates.
    ModelSpec(
        key="dinov2-small",
        family="dinov2",
        model_id="facebook/dinov2-small",
        revision="ed25f3a31f01632728cabb09d1542f84ab7b0056",
        preprocessing_version="hf-dinov2-224-v1",
        dims=384,
        flag="vision_dinov2_enabled",
        capabilities=FEATURES | {"embed_image"},
        licence="Apache-2.0 (HF card checked 2026-12-23)",
        loader="hf_dinov2",
    ),
    ModelSpec(
        key="dinov2-reg-small",
        family="dinov2",
        model_id="facebook/dinov2-with-registers-small",
        revision="0d9846e56b43a21fa46d7f3f5070f0506a5795a9",
        preprocessing_version="hf-dinov2-224-v1",
        dims=384,
        flag="vision_dinov2_enabled",
        capabilities=FEATURES | {"embed_image"},
        licence="Apache-2.0 (HF card checked 2026-12-23)",
        loader="hf_dinov2",
    ),
    # The ONE fashion-domain candidate: a SigLIP fine-tuned on fashion product data, loadable through open_clip, so
    # it reuses the OpenCLIP adapter and adds no new dependency. Chosen over FashionCLIP (older ViT-B/32 CLIP
    # fine-tune) because it isolates the effect of fashion pretraining on the same SigLIP family we already test.
    ModelSpec(
        key="fashion-siglip",
        family="fashion",
        model_id="hf-hub:Marqo/marqo-fashionSigLIP",
        revision="c56244cc94f92419e8369fa71efdaf403b124ce8",
        preprocessing_version="openclip-default-224-v1",
        dims=768,
        flag="vision_fashion_enabled",
        capabilities=EMBED,
        licence="Apache-2.0, no usage restrictions on card (checked 2026-12-23)",
        loader="openclip",
    ),
    # Phase 2C. Registered so flags, status and artifact identity exist; adapters arrive with the segmentation
    # benchmark (get() raises CapabilityMissing until then).
    ModelSpec(
        key="sam2-tiny",
        family="sam2",
        model_id="facebook/sam2.1-hiera-tiny",
        revision="main",
        preprocessing_version="hf-sam2-1024-v1",
        dims=None,
        flag="vision_sam_enabled",
        capabilities=frozenset({"segment"}),
        licence="Apache-2.0 (verify)",
        loader="",
        notes="prompt with current cloth mask bbox first; Grounding DINO boxes only if that fails",
    ),
    ModelSpec(
        key="gdino-tiny",
        family="grounding_dino",
        model_id="IDEA-Research/grounding-dino-tiny",
        revision="main",
        preprocessing_version="hf-gdino-800-v1",
        dims=None,
        flag="vision_grounding_dino_enabled",
        capabilities=frozenset({"detect"}),
        licence="Apache-2.0 (verify)",
        loader="",
    ),
)
