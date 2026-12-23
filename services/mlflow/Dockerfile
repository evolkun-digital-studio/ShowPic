# MLflow tracking server for dataset-tied experiments (SHOWPIC_DATASET_V1.md, "Experiment tracking").
# Every version is pinned: a tracking server upgrade can migrate its database schema, so it is a deliberate change.
FROM python:3.12-slim

RUN pip install --no-cache-dir mlflow==3.19.0 psycopg2-binary==2.9.13 boto3==1.45.6 \
    && useradd --create-home --uid 10001 mlflow

COPY entrypoint.py /entrypoint.py
USER mlflow
EXPOSE 5000
ENTRYPOINT ["python", "/entrypoint.py"]
