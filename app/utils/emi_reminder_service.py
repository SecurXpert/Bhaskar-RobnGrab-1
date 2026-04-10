# app/utils/emi_reminder_service.py

from datetime import date
from sqlalchemy.orm import Session
from fastapi import BackgroundTasks

from app.models.models import EMIData
from app.utils.notification_service import notify_user


async def process_emi_reminders(db: Session, background_tasks: BackgroundTasks):

    today = date.today()

    emis = db.query(EMIData).filter(
        EMIData.emi_status == "PENDING"
    ).all()

    for emi in emis:

        subscription = emi.subscription
        sub_id = subscription.sub_id

        due_date = emi.due_date
        days_diff = (due_date - today).days

        scenario = None

        # ---------------- BEFORE DUE DATE ----------------
        if days_diff in [3,2,1]:
            scenario = "EMI_REMINDER_BEFORE_DUE"

        # ---------------- DUE DATE ----------------
        elif days_diff == 0:
            scenario = "EMI_DUE_TODAY"

        # ---------------- AFTER DUE DATE (3 DAYS) ----------------
        elif -3 <= days_diff < 0:
            scenario = "EMI_OVERDUE_REMINDER"

        # ---------------- MONTHLY REMINDER AFTER 30 DAYS ----------------
        elif days_diff < -30:

            overdue_days = abs(days_diff)

            if overdue_days % 30 == 0:
                scenario = "EMI_MONTHLY_REMINDER"

        if not scenario:
            continue

        await notify_user(
            db=db,
            background_tasks=background_tasks,
            sub_id=sub_id,
            scenario=scenario,
            message=f"EMI {emi.emi_number} payment reminder. Due on {emi.due_date}.",
            email_subject="EMI Payment Reminder",
            email_body=f"""
Dear Customer,

Your EMI installment is pending.

Subscription ID : {subscription.subscription_id}
EMI Number : {emi.emi_number}

Amount : {emi.emi_amount}
Due Date : {emi.due_date}

Please complete your payment to avoid service interruption.

Regards
Billing Team
""",
            http_url="/subscriptions/view/Subscriptions"
        )