"""One Celery consumer records booking messages once (it does not send email)."""

from uuid import UUID

import structlog
from celery import Celery
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.models import ProcessedBookingMessage

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)
celery_app = Celery("flashreserve", broker=settings.rabbitmq_url)
celery_app.conf.update(
    broker_connection_timeout=2,
    task_publish_retry=True,
    task_publish_retry_policy={"max_retries": 3, "interval_start": 0, "interval_step": 0.5, "interval_max": 2},
    task_default_queue="bookings",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)


@celery_app.task(autoretry_for=(OperationalError,), retry_backoff=True, retry_jitter=True, max_retries=3)
def record_booking(booking_id: str) -> str:
    """Persist one processed-message marker; duplicate RabbitMQ deliveries are harmless."""
    identifier = UUID(booking_id)
    try:
        with SessionLocal.begin() as db:
            exists = db.scalar(
                select(ProcessedBookingMessage.booking_id).where(
                    ProcessedBookingMessage.booking_id == identifier
                )
            )
            if exists is None:
                db.add(ProcessedBookingMessage(booking_id=identifier))
    except IntegrityError:
        return "duplicate"
    logger.info("booking_message_processed", booking_id=booking_id)
    return "processed"
