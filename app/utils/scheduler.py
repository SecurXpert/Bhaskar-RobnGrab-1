# app/utils/scheduler.py

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from database import SessionLocal
from fastapi import BackgroundTasks

from app.utils.emi_reminder_service import process_emi_reminders
from app.utils.subscription_reminder_service import process_subscription_reminders

scheduler = AsyncIOScheduler()


async def emi_reminder_job():

    db = SessionLocal()

    try:
        background_tasks = BackgroundTasks()
        await process_emi_reminders(db, background_tasks)

    finally:
        db.close()


def start_scheduler():

    scheduler.add_job(
        emi_reminder_job,
        "interval",
        hours=6   # runs every 6 hours
    )

    scheduler.start()


async def subscription_reminder_job():
    db = SessionLocal()
    try:
        background_tasks = BackgroundTasks()
        await process_subscription_reminders(db, background_tasks)
    finally:
        db.close()
    
scheduler.add_job(
    subscription_reminder_job,
    "interval",
    hours=12
)