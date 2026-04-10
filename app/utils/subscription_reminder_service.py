#app/utils/subscription_reminder_service.py

from datetime import date
from sqlalchemy.orm import Session
from fastapi import BackgroundTasks

from app.models.models import Subscription
from app.utils.notification_service import notify_user


async def process_subscription_reminders(db: Session, background_tasks: BackgroundTasks):

    today = date.today()

    subscriptions = db.query(Subscription).all()

    for sub in subscriptions:

        if not sub.plan_end_date:
            continue

        days_left = (sub.plan_end_date - today).days

        scenario = None

        # ---------------- 7 DAY REMINDER ----------------
        if days_left == 7:
            scenario = "SUBSCRIPTION_EXPIRY_REMINDER"

        # ---------------- EXPIRY DAY ----------------
        elif days_left == 0:
            scenario = "SUBSCRIPTION_EXPIRED"

        if not scenario:
            continue

        await notify_user(
            db=db,
            background_tasks=background_tasks,
            sub_id=sub.sub_id,
            scenario=scenario,
            message=f"Your subscription will expire on {sub.plan_end_date}.",
            email_subject="Subscription Expiry Notification",
            email_body=f"""
Dear Customer,

Your subscription is approaching expiry.

Subscription ID : {sub.subscription_id}
Expiry Date : {sub.plan_end_date}

Please renew your subscription to avoid service interruption.

Regards
Billing Team
""",
            http_url="/subscriptions/view/Subscriptions"
        )