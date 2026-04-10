 ## app/services/credit_service.py

##################################################################################################################
#------ dump codes if neeeded will use --------------------------------------------------------------------

from fastapi import HTTPException
from sqlalchemy.orm import Session
from datetime import date
import asyncio

from app.models.models import Credits, CreditsHistory
from app.routers.credits import log_credit_history
from app.utils.notification_service import notify_user
from fastapi import BackgroundTasks
from fastapi import BackgroundTasks
from app.utils.notification_service import notify_user


async def use_credit(
    db: Session,
    background_tasks: BackgroundTasks,
    subscription,
    credit_type: str,
    action_type: str,
    reference_id: str = None
):

    # ---------- SUBSCRIPTION VALIDITY ----------
    if subscription.plan_end_date < date.today():
        raise HTTPException(
            status_code=400,
            detail="Your subscription has expired. Please renew to continue using credits."
        )

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()

    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )

    # ---------- MAP CREDIT FIELDS ----------
    credit_map = {
        "resume": ("total_resume_credits", "used_resume_credits"),
        "job_posts": ("total_job_post_credits", "used_job_post_credits"),
        "logins": ("total_login_credits", "used_login_credits")
    }

    if credit_type not in credit_map:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid credit type '{credit_type}'."
        )

    total_field, used_field = credit_map[credit_type]

    total = getattr(credits, total_field)
    used = getattr(credits, used_field)

    remaining = total - used
    if remaining <= 5:
        await notify_user(
            db=db,
            background_tasks=background_tasks,
            sub_id=subscription.sub_id,
            scenario="LOW_CREDIT_WARNING",
            message=f"Your {credit_type} credits are running low.",
            email_subject="Credit Balance Running Low",
            email_body=f"""
    Dear Customer,

    Your {credit_type} credits are running low.

    Remaining credits : {remaining}

    Please consider upgrading your plan.

    Regards
    Billing Team
    """,
            http_url="/subscriptions/view/Subscriptions"
        )

    # ---------- CREDIT AVAILABILITY ----------
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail=f"No {credit_type} credits remaining."
        )

    # ---------- RESUME VIEW PROTECTION ----------
    if credit_type == "resume" and action_type == "RESUME_VIEW":

        existing = db.query(CreditsHistory).filter(
            CreditsHistory.subscription_id == subscription.subscription_id,
            CreditsHistory.credit_type == "resume",
            CreditsHistory.action_type == "RESUME_VIEW",
            CreditsHistory.reference_id == reference_id
        ).first()

        if existing:
            return {
                "message": "Resume already viewed earlier. No credit deducted."
            }

    # ---------- DECREMENT CREDIT ----------
    setattr(credits, used_field, used + 1)

    # ---------- LOG HISTORY ----------
    log_credit_history(
        db,
        subscription,
        credit_type=credit_type,
        action_type=action_type,
        credit_change=-1,
        reference_id=reference_id
    )

    db.commit()

    return {
        "message": f"{credit_type} credit used successfully.",
        "remaining": remaining - 1
    }


#--------------------------------------------------------------

def release_credit(
    db: Session,
    background_tasks: BackgroundTasks,
    subscription,
    credit_type: str,
    amount: int,
    action_type: str
):

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()

    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found."
        )

    credit_map = {
        "resume": "total_resume_credits",
        "job_posts": "total_job_post_credits",
        "logins": "total_login_credits"
    }

    if credit_type not in credit_map:
        raise HTTPException(
            status_code=400,
            detail="Invalid credit type."
        )

    total_field = credit_map[credit_type]

    current_total = getattr(credits, total_field)

    setattr(credits, total_field, current_total + amount)

    log_credit_history(
        db,
        subscription,
        credit_type=credit_type,
        action_type=action_type,
        credit_change=amount
    )

    db.commit()
    # ---------------- NOTIFICATION ----------------
    notify_message = f"{amount} {credit_type} credits have been added to your account."
    asyncio.create_task(
                notify_user(
                    db=db,
                    background_tasks=background_tasks,
                    sub_id=subscription.sub_id,
                    scenario="CREDITS_RELEASED",
                    message=notify_message,
                    email_subject="Credits Added to Your Account",
                    email_body=f"""
        Dear Customer,

        {amount} {credit_type} credits have been added to your account.

        You can now use these credits in your subscription.

        Subscription ID : {subscription.subscription_id}

        Regards
        Billing Team
        """,
                    http_url=f"/credits/{subscription.subscription_id}/history"
                )
            )

#---------------------------------------------------------------------


#---------------------------------------------------------
def handle_resume_view(
    db: Session,
    subscription,
    resume_id: str
):
 
    # check if this resume already viewed
    existing = db.query(CreditsHistory).filter(
        CreditsHistory.subscription_id == subscription.subscription_id,
        CreditsHistory.credit_type == "resume",
        CreditsHistory.action_type == "RESUME_VIEW",
        CreditsHistory.reference_id == resume_id
    ).first()
 
    if existing:
        return "Resume already viewed. No credit deducted."
 
    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()
 
 
    remaining = credits.total_resume_credits - credits.used_resume_credits
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="No resume credits remaining."
        )
 
 
    credits.used_resume_credits += 1
 
    log_credit_history(
        db,
        subscription,
        credit_type="resume",
        action_type="RESUME_VIEW",
        credit_change=-1,
        reference_id=resume_id
    )
 
    db.commit()
 
    return "Resume viewed. Credit deducted."
 
#---------------------------------------------------------------------
def handle_resume_download(
    db: Session,
    subscription,
    resume_id: str
):
 
    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()
 
    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )
 
    remaining = credits.total_resume_credits - credits.used_resume_credits
 
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="No resume credits remaining."
        )
 
    credits.used_resume_credits += 1
 
    log_credit_history(
        db,
        subscription,
        credit_type="resume",
        action_type="RESUME_DOWNLOAD",
        credit_change=-1,
        reference_id=resume_id
    )
 
    db.commit()
 
    return "Resume downloaded. Credit deducted."
#--------------------------------------------------------------------
 
def handle_job_post_usage(
    db: Session,
    subscription,
    job_id: str
):
 
    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()
 
    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )
 
    remaining = credits.total_job_post_credits - credits.used_job_post_credits
 
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="No job posting credits remaining."
        )
 
    credits.used_job_post_credits += 1
 
    log_credit_history(
        db,
        subscription,
        credit_type="job_posts",
        action_type="JOB_POST",
        credit_change=-1,
        reference_id=job_id
    )
 
    db.commit()
 
    return "Job posting credit used successfully." 
#------------------------------------------------------------------
 
def handle_login_usage(
    db: Session,
    subscription,
    user_id: str
):
 
    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()
 
    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )
 
    remaining = credits.total_login_credits - credits.used_login_credits
 
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="No login credits remaining."
        )
 
    credits.used_login_credits += 1
 
    log_credit_history(
        db,
        subscription,
        credit_type="logins",
        action_type="LOGIN",
        credit_change=-1,
        reference_id=user_id
    )
 
    db.commit()
 
    return "Login credit used successfully."