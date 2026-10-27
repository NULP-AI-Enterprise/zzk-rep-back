"""
Celery задача: раз на добу перевіряє ATTACHED пацієнтів,
у яких остання самооцінка була 90+ днів тому (або жодної немає),
генерує токен і надсилає email-нагадування.
"""
import secrets
from datetime import datetime, timedelta, timezone

import asyncio
import logging

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.mailer import build_link, send_action_mail
from app.db.session import AsyncSessionLocal
from app.models.models import PatientProfile, PatientSelfAssessment, PatientStatus, SelfAssessmentToken

logger = logging.getLogger(__name__)


async def run_in_threadpool_compat(func, *args):
    """Run the blocking SMTP call off the event loop."""
    return await asyncio.get_running_loop().run_in_executor(None, func, *args)


celery_app = Celery("zzk", broker=settings.REDIS_URL, backend=settings.REDIS_URL)

celery_app.conf.beat_schedule = {
    "send-self-assessment-reminders": {
        "task": "app.tasks.celery_tasks.send_self_assessment_reminders",
        # fixed time of day: an interval would restart from zero on every redeploy of the beat pod
        "schedule": crontab(hour=6, minute=0),
    }
}


def _send_email(to: str, token: str) -> None:
    ok = send_action_mail(
        to,
        "ЗЗК Реєстр — самооцінка стану",
        "Будь ласка, заповніть самооцінку стану здоров'я.",
        "Заповнити самооцінку",
        build_link("/self-assessment", token),
        "7 днів",
    )
    if not ok:
        raise RuntimeError("SMTP send failed")


@celery_app.task(name="app.tasks.celery_tasks.send_self_assessment_reminders")
def send_self_assessment_reminders() -> dict:
    """
    Синхронна обгортка: запускає асинхронну логіку через event loop.
    """
    import asyncio
    return asyncio.get_event_loop().run_until_complete(_async_send_reminders())


async def _async_send_reminders() -> dict:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=90)
    sent = 0
    errors = []

    async with AsyncSessionLocal() as db:
        patients_result = await db.execute(
            select(PatientProfile).where(PatientProfile.status == PatientStatus.ATTACHED)
        )
        patients = patients_result.scalars().all()

        for patient in patients:
            last_result = await db.execute(
                select(PatientSelfAssessment.created_at)
                .where(PatientSelfAssessment.patient_id == patient.id)
                .order_by(PatientSelfAssessment.created_at.desc())
                .limit(1)
            )
            last_assessment = last_result.scalar_one_or_none()

            if last_assessment:
                last_dt = last_assessment if last_assessment.tzinfo else last_assessment.replace(tzinfo=timezone.utc)
                if last_dt > cutoff:
                    continue

            existing_result = await db.execute(
                select(SelfAssessmentToken).where(
                    SelfAssessmentToken.patient_id == patient.id,
                )
            )
            existing_tokens = existing_result.scalars().all()
            active = any(
                (t.expires_at if t.expires_at.tzinfo else t.expires_at.replace(tzinfo=timezone.utc)) > now
                for t in existing_tokens
            )
            if active:
                continue

            token_value = secrets.token_urlsafe(64)
            token_obj = SelfAssessmentToken(
                patient_id=patient.id,
                token=token_value,
                expires_at=now + timedelta(days=7),
            )
            db.add(token_obj)
            # commit BEFORE mailing: the link must be valid in the DB the moment it reaches the patient
            # (a crash/redeploy mid-run used to leave already mailed links dead)
            await db.commit()

            try:
                await run_in_threadpool_compat(_send_email, patient.email, token_value)
                sent += 1
            except Exception as e:
                # drop the token, otherwise the patient would count as "reminded" for 7 days
                await db.delete(token_obj)
                await db.commit()
                errors.append({"patient_id": patient.id, "error": str(e)})
                logger.error("Нагадування не надіслано пацієнту %s: %s", patient.id, e)

    if errors and not sent:
        logger.error("Усі %s нагадувань не надіслано", len(errors))
    return {"sent": sent, "errors": errors}