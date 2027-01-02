from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

app = Celery("studio", broker=settings.broker_url, backend=None,
             include=["app.workers.tasks", "app.workers.exports", "app.workers.learning", "app.workers.intelligence"])
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # longer than the slowest task, so a crashed worker's job is redelivered rather than lost
    broker_transport_options={"visibility_timeout": 3600},
    task_default_queue="realtime",
    task_routes={
        "shoots.*": {"queue": "realtime"},
        "Apparels.*": {"queue": "realtime"},
        "exports.*": {"queue": "exports"},
        "learning.*": {"queue": "realtime"},
        "intelligence.*": {"queue": "intelligence"},
        "maintenance.*": {"queue": "maintenance"},
    },
    beat_schedule={
        "intelligence-schedule": {"task": "maintenance.intelligence", "schedule": 60.0},
        "learn-from-feedback": {"task": "maintenance.learning", "schedule": 60.0},
        "sweep-stuck-shoots": {"task": "maintenance.sweep", "schedule": 60.0},  # leases are 120 s
        # backstop for jobs whose post-commit nudge failed (broker down, process died after the commit)
        "dispatch-outbox": {"task": "maintenance.dispatch_outbox", "schedule": 5.0},
        "auto-finalize-shoots": {"task": "maintenance.auto_finalize", "schedule": crontab(minute=15)},
        "cleanup-raw-uploads": {"task": "maintenance.cleanup_uploads", "schedule": crontab(hour=3, minute=7)},
        "security-maintenance": {"task": "maintenance.security", "schedule": 60.0},
        "publish-due-blog-posts": {"task": "maintenance.publish_due_blogs", "schedule": 60.0},
    },
    timezone="UTC",
)
