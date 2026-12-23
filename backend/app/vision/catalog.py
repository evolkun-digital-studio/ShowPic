"""The Phase 2 model candidates. One entry per model; adding a model = one ModelSpec here + an adapter.

Selection (docs/phase2-visual-intelligence.md, section "Models"): the cheapest credible member of each family is the
first candidate; larger variants are added only if the benchmark says the small one is the bottleneck.
`revision="main"` is resolved to the exact commit/tag at load time and recorded in every artifact; pin a commit here
once a model is chosen for anything beyond experiments. Licences were checked against the model cards as known at the
time of writing and must be re-verified before shipping (licence="unverified" blocks shipping, not experiments).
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
        revision="laion2b_s34b_b79k",
        preprocessing_version="openclip-default-224-v1",
        dims=512,
        flag="vision_openclip_enabled",
        capabilities=EMBED,
        licence="code MIT; LAION-2B weights MIT (verify)",
        loader="openclip",
    ),
    ModelSpec(
        key="siglip2-b16",
        family="siglip2",
        model_id="google/siglip2-base-patch16-224",
        revision="main",
        preprocessing_version="hf-siglip2-224-v1",
        dims=768,
        flag="vision_siglip_enabled",
        capabilities=EMBED,
        licence="Apache-2.0 (verify)",
        loader="hf_siglip",
    ),
    # Structural features: global CLS + patch tokens. Registers variant gives cleaner patch maps (fewer artefact
    # tokens), which matters for the local-correspondence experiment, so both are candidates.
    ModelSpec(
        key="dinov2-small",
        family="dinov2",
        model_id="facebook/dinov2-small",
        revision="main",
        preprocessing_version="hf-dinov2-224-v1",
        dims=384,
        flag="vision_dinov2_enabled",
        capabilities=FEATURES | {"embed_image"},
        licence="Apache-2.0 (verify)",
        loader="hf_dinov2",
    ),
    ModelSpec(
        key="dinov2-reg-small",
        family="dinov2",
        model_id="facebook/dinov2-with-registers-small",
        revision="main",
        preprocessing_version="hf-dinov2-224-v1",
        dims=384,
        flag="vision_dinov2_enabled",
        capabilities=FEATURES | {"embed_image"},
        licence="Apache-2.0 (verify)",
        loader="hf_dinov2",
    ),
    # The ONE fashion-domain candidate: a SigLIP fine-tuned on fashion product data, loadable through open_clip, so
    # it reuses the OpenCLIP adapter and adds no new dependency. Chosen over FashionCLIP (older ViT-B/32 CLIP
    # fine-tune) because it isolates the effect of fashion pretraining on the same SigLIP family we already test.
    ModelSpec(
        key="fashion-siglip",
        family="fashion",
        model_id="hf-hub:Marqo/marqo-fashionSigLIP",
        revision="main",
        preprocessing_version="openclip-default-224-v1",
        dims=768,
        flag="vision_fashion_enabled",
        capabilities=EMBED,
        licence="Apache-2.0 (verify)",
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
