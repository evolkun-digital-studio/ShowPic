from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    # Activate only after the optional schema is migrated. Standard generation remains independent.
    intelligence_enabled: bool = False
    intelligence_embedding_model_dir: str = ""
    fashion_source_interval_hours: int = Field(24, ge=1, le=168)
    # Per-workspace preference ranking; uses existing QA numbers, never uploaded photographs or identity features.
    learning_min_labels: int = Field(default=50, ge=20)
    learning_min_per_class: int = Field(default=10, ge=4)
    learning_min_garments: int = Field(default=10, ge=5)
    learning_min_auc_gain: float = Field(default=0.03, ge=0.0, le=1.0)
    learning_max_examples: int = Field(default=2000, ge=50, le=10000)
    learning_workspaces_per_tick: int = Field(default=5, ge=1, le=20)
    # A problem reported on this many of the latest rated images of a garment type is corrected in the next shoots
    learning_correction_min_images: int = Field(default=2, ge=1)
    learning_correction_window: int = Field(default=30, ge=5, le=200)
    # Written feedback (app.learning.interpret): turns the comment into a fixed vocabulary of corrections. One short text
    # call per saved comment (about $0.0002). Empty, or no OPENAI_API_KEY = the built-in keyword rules.
    feedback_model: str = "gpt-6-luna"
    feedback_rate_limit_per_minute: int = Field(default=60, ge=1)
    feedback_undo_hours: int = Field(default=24, ge=1)  # a deleted comment can be restored this long, then is erased
    # A regeneration with corrections also sends the previous version, as an extra input image to compare against
    feedback_send_previous: bool = True
    # Vision model that compares both versions with the garment after a corrected regeneration. Empty = off: logo,
    # sleeves, fabric, fit and lighting are then recorded as unknown. Costs one extra call per corrected image.
    feedback_judge_model: str = ""
    # A problem counts as a general weakness only when this many separate workspaces and images report it
    global_min_workspaces: int = Field(default=5, ge=3)
    global_min_images: int = Field(default=20, ge=5)
    global_min_share: float = Field(default=0.15, gt=0.0, le=1.0)  # of the rated images of that garment type
    jwt_secret: str = "dev-secret-change-me"
    access_token_minutes: int = Field(default=15, ge=1, le=60)  # customers renew it with their refresh cookie
    # Fernet keys for authenticator secrets, newest first, comma-separated (app.security.totp). Required outside
    # local/test. Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    two_factor_keys: str = ""
    # False = nobody is asked for a code or a QR setup, and sensitive changes ask for the password instead. Only for
    # local work and testing: production refuses to start like this (app.security.startup).
    two_factor_enabled: bool = True
    # How many proxies of our own stand in front of the API (web server, load balancer). 0 = X-Forwarded-For is ignored
    # and nothing is limited per address, because everyone would share the proxy's.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    cors_origins: str = "http://localhost:3000"
    # The address people open the web app at: Google returns here and password reset emails link here
    web_base_url: str = "http://localhost:3000"
    # Continue with Google (app.modules.auth.google). Empty = the button is not shown.
    google_client_id: str = ""
    google_client_secret: str = ""
    # Outgoing email, used for password resets (app.core.mailer). Empty = resets by email are off. Port 465 = implicit TLS
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # e.g. Drapecam <no-reply@example.com>
    smtp_starttls: bool = True
    # No longer opens the admin panel (roles live in the database); only widens the leak-tracing search
    site_admin_user_ids: str = ""

    database_url: str = "postgresql+asyncpg://studio:studio@localhost:5432/studio"
    sync_database_url: str = "postgresql+psycopg://studio:studio@localhost:5432/studio"
    # Set to 0 behind a transaction-mode pooler (Supabase Supavisor / PgBouncer)
    db_statement_cache_size: int = 100
    # Connection pools, PER PROCESS (`uvicorn --workers 2` is two processes). DB_* is the async engine (API requests),
    # DB_SYNC_* the sync one (Celery, and the few sync reads in the API). Sizing for Supabase: docs/SUPABASE.md
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_sync_pool_size: int = 10
    db_sync_max_overflow: int = 20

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
    # Explicit opt-in: no billable scanning calls until an operator selects a vision-capable model.
    garment_vision_model: str = ""
    garment_vision_timeout_seconds: int = Field(default=20, ge=2, le=60)
    garment_min_recognizable_side: int = Field(default=256, ge=128, le=400)
    image_model_final: str = "gpt-image-2.6-sunburst"
    image_model_preview: str = "gpt-image-2.6-flare"
    image_size: str = "1024x1536"
    # The generated person must not be the library model's likeness: the face is repainted with a different bone
    # structure while the hair, headwear, pose, light and everything below the chin stay as photographed. Off
    # restores the old behaviour, where the output carries the reference person's face exactly.
    # Note: identity_pose_unchanged then reports UNKNOWN by design - nothing measures a face that is meant to
    # differ - so an output needs QA_ALLOW_UNVERIFIED to be kept or downloaded until a mask bundle exists.
    locked_face_variation: bool = True
    # The surroundings are rebuilt as a closely related place (same type, mood, light and viewpoint) instead of
    # showing the library photo's exact location. Ignored for a photo with an approved mask bundle, whose
    # compositor copies the original surroundings back. False = the background is kept as photographed.
    locked_scene_variation: bool = True
    # A slightly more athletic build (5-10 %) than the library photo's, same height, stance and garment fit. Only when
    # the garment covers the upper body, and never with an approved mask bundle, which copies the original body back.
    # False = the body is kept as photographed.
    locked_physique: bool = True

    image_quality: str = "high"  # the "final" route (every preset today)
    image_quality_preview: str = "medium"  # the "preview" route (no preset routes there yet: image_model_preview)
    image_quality_batch: str = "high"  # final route, shoots with priority batch / exports
    provider_timeout_seconds: int = 300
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
    # Images of one shoot generated at the same time, per priority. Each image waits ~35 s on the provider, so this
    # is bounded by the OpenAI images-per-minute limit of the account's tier. QA segmentation no longer limits it: it
    # runs one at a time per worker process (qa_segmentation_concurrency). Measured 2026-12-23: one segmentation
    # peaks at ~1.2 GB extra RAM, and 4 at once were OOM-killed on a 5.7 GB Docker VM.
    shoot_parallel_images: int = 4  # realtime
    shoot_parallel_images_batch: int = 4
    daily_ai_spend_cap_usd: float = 50.0
    shoot_rate_limit_per_minute: int = 10

    # Apparel input checks: below *_hard the upload is rejected, below *_warn it is accepted with a warning
    input_min_side_hard: int = 400  # px on the short side
    input_min_side_warn: int = 768
    input_blur_hard: float = 12.0  # variance of Laplacian
    input_blur_warn: float = 40.0

    # TESTING ONLY, and ignored when ENVIRONMENT is production: let keep and download through for an image that
    # is blocked ONLY by checks nobody could run (UNKNOWN). A measured FAIL, an unreadable report and a report
    # with no mandatory check stay blocked. The stored report is never altered, so turning this off blocks the
    # same images again. Added 2026-12-26 so unverified images can be downloaded while the masks do not exist.
    qa_allow_unverified: bool = False

    # Reference-locked shoots (app.locked): the library model's face is replaced by a new, natural face with the
    # same expression, gaze and head angle, its colour matched to the body's visible skin (app.locked.refine).
    # False = the face is treated like the rest of the photo (kept as it is).
    locked_face_refresh: bool = True
    # Deterministic finishing on the provider image before compositing (app.locked.refine): face-to-body skin
    # colour match and film-grain / noise match to the library photo, so the edit does not read as rendered.
    locked_skin_match: bool = True
    locked_grain_match: bool = True
    # Give the library photo back its own colour grade and camera detail wherever the edit did not change it
    # (app.locked.restore); the new garment and the refreshed face are only sharpened to the photo's detail level.
    # Never with an approved mask bundle (the compositor gives back every protected pixel itself). OFF without one
    # since 2026-12-28: with no mask nothing tells the garment from the scene, and the audit showed the grade fit
    # and restore turning a customer garment close to the library garment's colour back into the library colour
    # (tests/test_colour_face_refresh.py). True = evaluation only; it can change the customer's garment colour.
    locked_restore_reference: bool = False
    # Provider canvas for reference-locked shoots (app.locked.canvas). "standard": 1024x1024 / 1024x1536 / 1536x1024
    # (renders above 1024 px wide are scaled back up from 1024). "native": the library photo's own size padded to a
    # multiple of 16 - no resize either way, but more pixels cost more and take longer, and support by the configured
    # image model is unverified: turn on only after one authorised test call.
    locked_canvas: Literal["standard", "native"] = "standard"

    # Shoot Option 2 (app.identity). Path of the SFace face comparison model (OpenCV zoo, Apache 2.0). Empty or missing
    # file = every identity comparison is UNKNOWN; nothing is assumed to match.
    identity_face_model: str = ""
    # Similarity (cosine, 0-1) from which the generated face counts as the selected model. Leave empty until it was set
    # on human-reviewed photos of authorised models: a high score is then recorded, but stays UNKNOWN.
    identity_match_threshold: float | None = None
    # Below this the face is clearly another person and the image is never delivered (OpenCV's published limit is 0.363).
    identity_reject_threshold: float = 0.30
    # Put the reference photograph's own background back around the person where the two line up (app.identity.protect)
    identity_restore_background: bool = True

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
    ml_consent_policy_version: str = "2026-12-30"
    training_consent_policy_version: str = "2026-12-31"  # the separate text for uploaded photos + written feedback
    # Dataset exports (exports.build_dataset writes, GET /v1/admin/datasets lists); relative to the working dir (/app)
    dataset_dir: str = "datasets"
    # MLflow tracking server (app.ml.tracking); empty = MLflow's own default (MLFLOW_TRACKING_URI or ./mlruns)
    mlflow_tracking_uri: str = ""

    @property
    def cookie_path(self) -> str:
        """Path prefix the browser sees in front of the API ("/api" behind the web app's rewrite)."""
        return "" if self.public_api_base.startswith("http") else self.public_api_base.rstrip("/")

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
