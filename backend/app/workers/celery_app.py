from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

app = Celery("studio", broker=settings.broker_url, backend=None, include=["app.workers.tasks", "app.workers.exports"])
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # longer than the slowest task, so a crashed worker's job is redelivered rather than lost
    # Socket timeouts make a dead broker fail fast; the outbox row is the retry mechanism, not a blocked publisher.
    broker_transport_options={"visibility_timeout": 3600, "socket_connect_timeout": 2, "socket_timeout": 5},
    task_default_queue="maintenance",
    task_routes={
        "shoots.*": {"queue": "realtime-generation"},
        "garments.*": {"queue": "analysis-vision-qa"},
        "Apparels.*": {"queue": "analysis-vision-qa"},  # legacy task name
        "analysis.*": {"queue": "analysis-vision-qa"},
        "exports.*": {"queue": "postprocess-exports"},
        "maintenance.*": {"queue": "maintenance"},
    },
    beat_schedule={
        "dispatch-job-outbox": {"task": "maintenance.dispatch_outbox", "schedule": 1.0},
        "sweep-stuck-shoots": {"task": "maintenance.sweep", "schedule": 300.0},
        "auto-finalize-shoots": {"task": "maintenance.auto_finalize", "schedule": crontab(minute=15)},
        "cleanup-raw-uploads": {"task": "maintenance.cleanup_uploads", "schedule": crontab(hour=3, minute=7)},
        "cleanup-discarded-candidates": {
            "task": "maintenance.cleanup_candidates",
            "schedule": crontab(hour=3, minute=37),
        },
    },
    task_annotations={
        "shoots.*": {"rate_limit": settings.provider_task_rate_limit},
    },
    timezone="UTC",
)
