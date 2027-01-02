# One image, three roles (api / worker / beat), chosen by the command at deploy time.
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt requirements-nodeps.txt ./
RUN pip install -r requirements.txt && pip install --no-deps -r requirements-nodeps.txt
# Optional AI Intelligence encoders (CPU torch + transformers, ~1 GB). Off unless built with INTELLIGENCE=1.
ARG INTELLIGENCE=0
COPY requirements-intelligence.txt ./
RUN if [ "$INTELLIGENCE" = "1" ]; then pip install -r requirements-intelligence.txt; fi
# Bake the clothing-segmentation model into the image so it is never downloaded at runtime.
# Importing rembg also JIT-compiles pymatting's numba functions (~50 s); keeping that cache makes it ~2 s.
ENV U2NET_HOME=/opt/u2net NUMBA_CACHE_DIR=/opt/numba-cache
RUN python -c "from rembg import new_session; new_session('u2net_cloth_seg')"
RUN python -c "from rembg import new_session; new_session('u2net_human_seg')"
RUN python -c "from rembg import new_session; new_session('isnet-general-use')"

FROM python:3.12-slim
RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/u2net /opt/u2net
COPY --from=build --chown=app:app /opt/numba-cache /opt/numba-cache
RUN chmod -R a+rX /opt/u2net
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Segmentation model baked in at build time (readable by the app user); numba cache pre-compiled and writable
ENV U2NET_HOME=/opt/u2net NUMBA_CACHE_DIR=/opt/numba-cache
USER app
EXPOSE 8000
# No HEALTHCHECK here: it would mark worker/beat containers unhealthy. Health checks are set per role
# in docker-compose.yml (and in your hosting platform for the api role).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
