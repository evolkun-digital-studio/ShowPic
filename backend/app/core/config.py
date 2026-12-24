from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expiry_minutes: int = 60 * 24
    cors_origins: str = "http://localhost:3000"
    site_admin_user_ids: str = ""  # comma-separated user UUIDs allowed to edit public site content

    database_url: str = "postgresql+asyncpg://studio:studio@localhost:5432/studio"
    sync_database_url: str = "postgresql+psycopg://studio:studio@localhost:5432/studio"
    # Set to 0 behind a transaction-mode pooler (Supabase Supavisor / PgBouncer)
    db_statement_cache_size: int = 100

    redis_url: str = "redis://localhost:6379/0"
    broker_url: str = "redis://localhost:6379/1"

    s3_endpoint_internal: str = "http://localhost:9000"
    s3_endpoint_public: str = "http://localhost:9000"
    s3_bucket: str = "studio"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_region: str = "us-east-1"
    presign_expiry_seconds: int = 15 * 60
    # How the browser reads and uploads files:
    #   proxy     - through the API at {PUBLIC_API_BASE}/v1/files/{token} (same origin as the web app; works through
    #               tunnels / port forwarding / other devices because nothing points at localhost:9000)
    #   presigned - direct pre-signed S3 URLs signed for S3_ENDPOINT_PUBLIC (production with R2 + a public hostname)
    files_mode: str = "proxy"
    # Path or URL prefix the browser uses to reach the API. "/api" = the Next.js same-origin rewrite.
    public_api_base: str = "/api"
    file_put_rate_limit_per_minute: int = 60  # per workspace
    max_upload_bytes: int = 20 * 1024 * 1024

    openai_api_key: str = ""
    image_model_final: str = "gpt-image-2.6-sunburst"
    image_model_preview: str = "gpt-image-2.6-flare"
    image_size: str = "1024x1536"
    image_quality: str = "high"  # the "final" route (every preset today)
    image_quality_preview: str = "medium"  # the "preview" route (no preset routes there yet: image_model_preview)
    image_quality_batch: str = "high"  # final route, shoots with priority batch / exports
    provider_timeout_seconds: int = 300
    # Scenario shoot: folder of model reference photos (relative to backend/) and the model that tags them
    model_library_dir: str = "assets/models"
    vision_model: str = "gpt-4.1-mini"
    # What is sent to the provider (images.edit). The defaults are exactly what was sent before 2026-12-23: PNG at up
    # to 2048 px and up to 3 brand-model photos. Smaller / JPEG references are a candidate, not a default: change them
    # only with measured latency and QA-score numbers side by side (output_attempts.timings records input_bytes).
    # PNG at or below the cap is sent byte-for-byte as before.
    provider_product_max_side: int = Field(2048, ge=512, le=2048)
    provider_input_max_side: int = Field(2048, ge=512, le=2048)  # brand-model photos and the style reference
    provider_reference_format: Literal["png", "jpeg", "webp"] = "png"  # the product photo is always PNG
    max_brand_model_refs: int = Field(3, ge=1, le=3)
    # Partial images streamed while the provider renders (images.edit stream=True, 0-3; 0 = no streaming). Each
    # costs ~100 extra output tokens; the final image is unchanged. Off until one real call has been verified.
    provider_partial_images: int = Field(0, ge=0, le=3)

    # Fixed workspace that owns the curated house models (created by migration 0005). Its uploads live under
    # ws/<this id>/... like any workspace, so storage keys and the brand_models FK stay valid.
    system_workspace_id: str = "00000000-0000-0000-0000-000000000001"

    signup_free_credits: int = 20
    max_free_redos_per_output: int = 2
    enhancer: Literal["local", "ai"] = "local"
    remove_bg_credits: int = Field(1, ge=0, le=1)
    max_images_per_shoot: int = 8
    # Concurrency is the generation worker pool + max_*_inflight_generations (Phase 1), not an in-task pool.
    # reference-match measured 2026-12-23: one cloth segmentation peaks at ~1.2 GB extra RAM and 4 at once were
    # OOM-killed on a 5.7 GB Docker VM, hence qa_segmentation_concurrency (per worker process) below.
    shoot_parallel_images: int = 1  # deprecated compatibility knob; queue worker concurrency is the only outer bound
    # Hard guards. Production should set generation worker concurrency and this rate to provider quota headroom.
    provider_task_rate_limit: str = "30/m"
    # Renewed every lease/3 by a keeper thread while the worker lives; a dead worker is reclaimable after this.
    generation_lease_seconds: int = 90
    max_workspace_inflight_generations: int = 4
    # Global ceiling on live generation leases across every worker/replica. This, not worker -c, is the provider-wide
    # bound: scaling worker replicas cannot exceed it. Set to the provider's concurrent-request headroom.
    max_global_inflight_generations: int = 8
    # Discarded provider candidates are kept this long for QA/ML analysis, then deleted by maintenance.
    candidate_retention_days: int = 30
    # Per-worker-process cache of immutable input objects (garment clean PNG, brand-model references).
    artifact_memory_cache_mb: int = 256
    # Garment analysis: a dispatch with no worker activity for this long is stale (a live analysis holds a row lock
    # and is never touched). After this many dispatches it fails as "analysis_failed" (retryable by the user).
    garment_analysis_stale_minutes: int = 10
    garment_analysis_max_dispatches: int = 3
    max_realtime_queue_depth: int = 500
    max_oldest_job_seconds: int = 300
    db_pool_size: int = 10
    db_max_overflow: int = 10
    daily_ai_spend_cap_usd: float = 50.0
    daily_ai_spend_reservation_usd: float = 5.0
    shoot_rate_limit_per_minute: int = 10

    # Apparel input checks: below *_hard the upload is rejected, below *_warn it is accepted with a warning
    input_min_side_hard: int = 400  # px on the short side
    input_min_side_warn: int = 768
    input_blur_hard: float = 12.0  # variance of Laplacian
    input_blur_warn: float = 40.0

    qa_pass_threshold: float = 0.80
    qa_review_threshold: float = 0.65
    # A second provider call is made only when the first image scores below this (it still needs review below
    # qa_pass_threshold). Equal to the review threshold: a 0.78 against a 0.80 bar is not worth a second call.
    qa_retry_threshold: float = 0.65
    # Cloth segmentations (imaging.output_Apparel_mask) run at the same time per process. Each peaks at ~1.2 GB.
    qa_segmentation_concurrency: int = Field(1, ge=1)
    # Weight of qa.style_match (photography vs the style reference) in the QA score. 0 = only reported in qa_details
    # (style_match) and per attempt (tries); raise it once real values have been reviewed.
    qa_style_weight: float = Field(0.0, ge=0.0, le=1.0)

    heartbeat_timeout_minutes: int = 10

    # Metadata cleaner (services/metadata-cleaner): kept images are downloaded only as its metadata-free copy
    metadata_cleaner_url: str = "http://localhost:5000"
    cleaner_token: str = ""
    ai_label: Literal["iptc", "none"] = "iptc"  # iptc = tag downloads as AI-generated (IPTC DigitalSourceType)

    # Protected previews (app.ai.protection): the browser only ever sees a small, watermarked copy of an unkept image
    preview_max_side: int = 1024  # px on the long side: big enough to judge the image, too small to use
    preview_watermark: bool = True  # visible tiled brand watermark + "SHOWPIC · PREVIEW" badge
    watermark_text: str = "SHOWPIC"  # tiled text (backend/app/assets/showpic-logo.png is tiled instead if present)
    forensic_watermark: bool = True  # invisible id (output + workspace owner) for leak tracing
    display_max_side: int = 1600  # clean on-screen copy of a kept image; full resolution only via download

    # Version of the "use my generated images to improve ShowPic's models" text shown in Settings. Raise it when the
    # wording changes; workspaces.consent_policy_version records which text an owner agreed to.
    ml_consent_policy_version: str = "2026-12-22"
    # Dataset exports (exports.build_dataset writes, GET /v1/admin/datasets lists); relative to the working dir (/app)
    dataset_dir: str = "datasets"
    # MLflow tracking server (app.ml.tracking); empty = MLflow's own default (MLFLOW_TRACKING_URI or ./mlruns)
    mlflow_tracking_uri: str = ""

    # Phase 2 visual intelligence (app.vision, docs/phase2-visual-intelligence.md). Every flag defaults to off and the
    # production path (GPT generation -> colour/palette QA -> preview) runs unchanged with all of them off. Model
    # flags only allow a registered model to load; nothing in the paid path gates on their scores.
    vision_openclip_enabled: bool = False
    vision_siglip_enabled: bool = False
    vision_dinov2_enabled: bool = False
    vision_fashion_enabled: bool = False
    vision_sam_enabled: bool = False
    vision_grounding_dino_enabled: bool = False
    vision_device: str = "cpu"  # cpu | cuda | mps; the registry falls back to cpu when the device is missing
    vision_model_dir: str = ""  # weights cache (HF_HOME-style); empty = library default. Never downloaded in tests.
    # Shadow fidelity: computes and stores per-component scores for each selected candidate; never changes status.
    fidelity_v2_enabled: bool = False
    retrieval_experiment_enabled: bool = False  # offline only; may never influence paid generation in Phase 2
    # EXCLUSIVE V1 finishing (app.ai.aesthetic): writes a derived artifact next to the untouched raw candidate.
    aesthetic_finishing_enabled: bool = False
    aesthetic_max_garment_delta_e: float = 3.0  # CIEDE-style Lab distance the grade may move the garment's mean colour

    @property
    def cors_origin_list(self) -> list[str]:
        # Never a wildcard: the API sends credentials, and the web app is same-origin through /api anyway
        return [o.strip() for o in self.cors_origins.split(",") if o.strip() and o.strip() != "*"]

    @property
    def use_mock_ai(self) -> bool:
        return not self.openai_api_key


class DatasetSettings(BaseSettings):
    """Settings only the dataset exporter needs (app.scripts.export_dataset). Kept out of Settings on purpose: a
    required field there would stop the API and the workers from starting wherever the salt is not configured.
    No default: building this without DATASET_EXPORT_SALT raises a ValidationError naming the variable."""

    # hide_input_in_errors: a validation error must never echo the salt into a log or terminal
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    # Salts the workspace hash and the split bucket. Changing it re-shuffles every split: a major dataset version.
    dataset_export_salt: str = Field(min_length=16)

    @field_validator("dataset_export_salt")
    @classmethod
    def _not_the_placeholder(cls, v: str) -> str:
        if v.startswith("change-me"):  # the .env.example value is public: it would salt nothing
            raise ValueError("DATASET_EXPORT_SALT is still the .env.example placeholder; set a random value")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_dataset_settings() -> DatasetSettings:
    return DatasetSettings()


settings = get_settings()
