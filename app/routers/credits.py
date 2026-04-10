
# app/routers/credits.py

import datetime
from typing_extensions import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import Dict, Any
from sqlalchemy import func

from database import get_db

from app.models.models import Credits, Subscription , CreditsHistory
from app.schemas.schemas import CreditsOut , CreditsHistoryOut ,CreditsHistoryFilter


router = APIRouter(
    prefix="/credits",
    tags=["Credits"]
)

# ---------------------------------------------------------
# HELPER: GET SUBSCRIPTION

def _get_subscription(db: Session, subscription_id: str):

    subscription = db.query(Subscription).filter(
        Subscription.subscription_id == subscription_id
    ).first()

    if not subscription:
        raise HTTPException(
            status_code=404,
            detail="Subscription not found."
        )

    return subscription


# ---------------------------------------------------------
# HELPER: GET CREDITS RECORD
# ---------------------------------------------------------

def _get_credits_record(db: Session, subscription_id: str):

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription_id
    ).first()

    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )

    return credits


# ---------------------------------------------------------
# HELPER: COMPUTE CREDIT BALANCE
# ---------------------------------------------------------

def _calculate_balance(credits: Credits) -> Dict[str, int]:

    return {
        "resume": credits.total_resume_credits - credits.used_resume_credits,
        "job_posts": credits.total_job_post_credits - credits.used_job_post_credits,
        "logins": credits.total_login_credits - credits.used_login_credits
    }


# ---------------------------------------------------------
# HELPER: VALIDATE CREDIT USAGE
# ---------------------------------------------------------

def _validate_usage(balance: Dict[str, int], requested: Dict[str, int]):

    for credit_type, amount in requested.items():

        if amount <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"{credit_type} usage must be greater than 0."
            )

        if credit_type not in balance:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid credit type '{credit_type}'."
            )

        if amount > balance[credit_type]:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient {credit_type} credits. Available: {balance[credit_type]}"
            )


# ---------------- CREDIT HISTORY ID GENERATOR ----------------
def _generate_next_credit_history_id(db: Session, padding: int = 6):

    prefix = "Cred_History"
    total_length = len(prefix) + padding

    last = (
        db.query(CreditsHistory.history_id)
        .filter(CreditsHistory.history_id.like(f"{prefix}%"))
        .filter(func.length(CreditsHistory.history_id) == total_length)
        .order_by(CreditsHistory.history_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part) + 1:0{padding}d}"


# ---------------- LOG CREDIT HISTORY ----------------
def log_credit_history(
    db: Session,
    subscription,
    credit_type: str,
    action_type: str,
    credit_change: int ,
    reference_id: str | None = None,
):

    history = CreditsHistory(

        history_id=_generate_next_credit_history_id(db),
        subscription_id=subscription.subscription_id,
        sub_id=subscription.sub_id,
        plan_id=subscription.plan_id,

        credit_type=credit_type,
        action_type=action_type,

        credit_change=credit_change,
        reference_id=reference_id,
        # date_time=datetime.datetime.utcnow()
    )

    db.add(history)
    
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
#---------------------------------------------------------
def handle_resume_download(
    db: Session, 
    subscription,
    resume_id: str
):

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()


    remaining = credits.total_resume_credits - credits.used_resume_credits
    if remaining <= 0:
        raise HTTPException(
            status_code=400,
            detail="No resume credits remaining.")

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

# ---------------------------------------------------------
@router.get("/{subscription_id}/history", response_model=list[CreditsHistoryOut])
def get_credit_history(
    subscription_id: str,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    _get_subscription(db, subscription_id)

    history = (
        db.query(CreditsHistory)
        .filter(CreditsHistory.subscription_id == subscription_id)
        .order_by(CreditsHistory.date_time.desc())
        .all()
    )

    return history

# ---------------GET CREDITS SUMMARY ---------------
@router.get("/{subscription_id}/summary")
def get_credit_summary(
    subscription_id: str,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)):

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription_id
    ).first()

    if not credits:
        raise HTTPException(
            status_code=404,
            detail="Credits record not found for this subscription."
        )

    return {
        "credits_id": credits.credits_id,
        "subscription_id": credits.subscription_id,
        "sub_id": credits.sub_id,
        "plan_id": credits.plan_id,
        "created_at": credits.created_at,
        "updated_at": credits.updated_at,

        "resume": {
            "total": credits.total_resume_credits,
            "used": credits.used_resume_credits,
            "remaining": credits.total_resume_credits - credits.used_resume_credits
        },

        "job_posts": {
            "total": credits.total_job_post_credits,
            "used": credits.used_job_post_credits,
            "remaining": credits.total_job_post_credits - credits.used_job_post_credits
        },

        "logins": {
            "total": credits.total_login_credits,
            "used": credits.used_login_credits,
            "remaining": credits.total_login_credits - credits.used_login_credits
        }
    }

