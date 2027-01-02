import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.redis import async_redis
from app.db.session import async_engine
from app.intelligence.customer_router import router as style_preferences_router
from app.intelligence.router import router as intelligence_router
from app.learning.router import router as feedback_router
from app.modules.admin.admins import router as admin_admins_router
from app.modules.admin.appearance import admin as admin_appearance_router
from app.modules.admin.appearance import public as auth_page_router
from app.modules.admin.auth import router as admin_auth_router
from app.modules.admin.blogs import admin as admin_blogs_router
from app.modules.admin.blogs import public as public_blogs_router
from app.modules.admin.router import public_router as homepage_router
from app.modules.admin.router import router as admin_router
from app.modules.admin.router import workspace_router as workspace_admin_router
from app.modules.admin.security import router as admin_security_router
from app.modules.admin.settings import router as admin_settings_router
from app.modules.admin.users import router as admin_users_router
from app.modules.auth.google import router as google_auth_router
from app.modules.auth.password import router as password_router
from app.modules.auth.router import account_router
from app.modules.auth.router import router as auth_router
from app.modules.auth.session_router import account as account_security_router
from app.modules.auth.session_router import router as auth_session_router
from app.modules.brand_models.router import router as brand_models_router
from app.modules.credits.router import router as credits_router
from app.modules.datasets.router import router as datasets_router
from app.modules.files.router import router as files_router
from app.modules.garments.router import router as Apparels_router
from app.modules.model_identities.router import admin_router as model_identities_admin_router
from app.modules.model_identities.router import router as model_identities_router
from app.modules.presets.router import router as presets_router
from app.modules.shoots.router import router as shoots_router
from app.modules.style_library.router import admin_router as style_library_admin_router
from app.modules.style_library.router import router as style_library_router
from app.modules.subscriptions.router import admin as admin_subscription_router
from app.modules.subscriptions.router import router as subscription_router
from app.security.context import set_client
from app.security.startup import check_configuration

logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
log = logging.getLogger("api")

check_configuration()
app = FastAPI(title="AI Fashion Photoshoot API", version="1.0.0")
register_error_handlers(app)

# The web app reaches the API same-origin through its /api rewrite, so it needs no CORS. CORS_ORIGINS only
# matters for calling the API directly from another origin; settings never lets it be "*".
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = set_client(request).request_id
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    log.info(
        "%s %s %s %.0fms rid=%s",
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - start) * 1000,
        rid,
    )
    return response


for r in (
    auth_router,
    auth_session_router,
    account_security_router,
    password_router,
    google_auth_router,
    auth_page_router,
    account_router,
    Apparels_router,
    presets_router,
    brand_models_router,
    shoots_router,
    credits_router,
    files_router,
    admin_router,
    admin_auth_router,
    admin_admins_router,
    admin_security_router,  # before users: /v1/admin/users/{id}/sessions/revoke
    admin_users_router,
    admin_settings_router,
    admin_appearance_router,
    admin_subscription_router,
    subscription_router,
    feedback_router,
    intelligence_router,
    style_preferences_router,
    workspace_admin_router,
    datasets_router,
    homepage_router,
    style_library_router,
    style_library_admin_router,
    model_identities_router,
    model_identities_admin_router,
    admin_blogs_router,
    public_blogs_router,
):
    app.include_router(r)


@app.get("/healthz", tags=["health"])
async def healthz():
    async with async_engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    await async_redis.ping()
    return {"ok": True, "ai": "mock" if settings.use_mock_ai else "openai"}
