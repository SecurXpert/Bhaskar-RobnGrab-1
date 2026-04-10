# app/routers/emi_policies.py

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.routers.payments import _get_subscription
from database import get_db
from fastapi import BackgroundTasks
from app.utils.notification_service import notify_admin

from app.models.models import (
    EMIPolicy,
    Subscription,
    Plan
)

from app.schemas.schemas import (
    EMIPolicyCreate,
    EMIPolicyOut,
    EMIPolicyUpdate
)

router = APIRouter(
    prefix="/emi-policies",
    tags=["EMI Policies"]
)

# -------------------- EMI POLICY ID GENERATOR --------------------
def _generate_next_policy_id(db: Session, padding: int = 6):

    prefix = "EMIPOLICY"
    total_length = len(prefix) + padding

    last = (
        db.query(EMIPolicy.emi_policy_id)
        .filter(EMIPolicy.emi_policy_id.like(f"{prefix}%"))
        .filter(func.length(EMIPolicy.emi_policy_id) == total_length)
        .order_by(EMIPolicy.emi_policy_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part)+1:0{padding}d}"

#---------------------------------------------------------------------------------
def validate_policy_structure(subscription, plan, installments):

    if not installments:
        raise HTTPException(
            status_code=400,
            detail="Installments definition cannot be empty."
        )

    total_percentage = 0
    expected_emi = 1

    for inst in installments:

        emi_number = inst.get("emi_number")
        percentage = inst.get("percentage")

        if emi_number is None or percentage is None:
            raise HTTPException(
                status_code=400,
                detail="Each installment must include emi_number and percentage."
            )

        # EMI ORDER VALIDATION
        if emi_number != expected_emi:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid EMI order. Expected installment {expected_emi} but received {emi_number}. Installments must be sequential (1,2,3...)."
            )

        expected_emi += 1

        # PERCENTAGE VALIDATION
        if percentage <= 0 or percentage > 100:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid percentage defined for EMI {emi_number}. Percentage must be between 1 and 100."
            )

        total_percentage += percentage

    # TOTAL PERCENTAGE VALIDATION
    if total_percentage != 100:
        raise HTTPException(
            status_code=400,
            detail=f"Total installment percentage must equal 100. Currently defined total is {total_percentage}."
        )

#########################################################################

#validation based on credits numbers not in percentage 

# #-------------- VALIDATE EMI POLICY STRUCTURE --------------------
# def validate_policy_structure(subscription, plan, installments):

#     if not installments:
#         raise HTTPException(
#             status_code=400,
#             detail="Installments definition cannot be empty."
#         )

#     total_percentage = 0

#     total_resume = 0
#     total_job_posts = 0
#     total_logins = 0

#     expected_emi = 1

#     for inst in installments:

#         emi_number = inst.get("emi_number")
#         percentage = inst.get("percentage")
#         credits = inst.get("credits", {})

#         if emi_number is None or percentage is None:
#             raise HTTPException(
#                 status_code=400,
#                 detail="Each installment must include emi_number and percentage."
#             )

#         # EMI ORDER VALIDATION
#         if emi_number != expected_emi:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Invalid EMI order. Expected installment {expected_emi} but received {emi_number}. Installments must be sequential (1,2,3...)."
#             )

#         expected_emi += 1

#         # PERCENTAGE VALIDATION
#         if percentage <= 0 or percentage > 100:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Invalid percentage defined for EMI {emi_number}. Percentage must be between 1 and 100."
#             )

#         total_percentage += percentage

#         # CREDIT CALCULATION
#         resume = credits.get("resume", 0)
#         job_posts = credits.get("job_posts", 0)
#         logins = credits.get("logins", 0)

#         if resume < 0 or job_posts < 0 or logins < 0:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Credits cannot be negative in EMI installment {emi_number}."
#             )

#         total_resume += resume
#         total_job_posts += job_posts
#         total_logins += logins

#     # TOTAL PERCENTAGE VALIDATION
#     if total_percentage != 100:
#         raise HTTPException(
#             status_code=400,
#             detail=f"Total installment percentage must equal 100. Currently defined total is {total_percentage}."
#         )

#     # CREDIT LIMIT VALIDATION + AUTO ADJUST LAST EMI
#     if subscription:

#         sub_resume = subscription.selected_resume_credits
#         sub_job_posts = subscription.selected_job_post_credits
#         sub_logins = subscription.selected_login_credits

#         # Prevent exceeding subscription credits
#         if total_resume > sub_resume:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total resume credits defined in EMI policy ({total_resume}) exceed subscription resume credits ({sub_resume})."
#             )

#         if total_job_posts > sub_job_posts:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total job post credits defined in EMI policy ({total_job_posts}) exceed subscription job post credits ({sub_job_posts})."
#             )

#         if total_logins > sub_logins:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total login credits defined in EMI policy ({total_logins}) exceed subscription login credits ({sub_logins})."
#             )

#         # ---------------- AUTO ADJUST LAST EMI ----------------

#         last_installment = installments[-1]
#         last_credits = last_installment.setdefault("credits", {})

#         resume_diff = sub_resume - total_resume
#         job_diff = sub_job_posts - total_job_posts
#         login_diff = sub_logins - total_logins

#         if resume_diff != 0:
#             last_credits["resume"] = last_credits.get("resume", 0) + resume_diff

#         if job_diff != 0:
#             last_credits["job_posts"] = last_credits.get("job_posts", 0) + job_diff

#         if login_diff != 0:
#             last_credits["logins"] = last_credits.get("logins", 0) + login_diff 

#     elif plan:

#         max_resume = max(plan.credit_structure["resume"])
#         max_job_posts = max(plan.credit_structure["job_posts"])
#         max_logins = max(plan.credit_structure["logins"])

#         if total_resume > max_resume:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total resume credits defined in EMI policy ({total_resume}) exceed plan maximum ({max_resume})."
#             )

#         if total_job_posts > max_job_posts:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total job post credits defined in EMI policy ({total_job_posts}) exceed plan maximum ({max_job_posts})."
#             )

#         if total_logins > max_logins:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Total login credits defined in EMI policy ({total_logins}) exceed plan maximum ({max_logins})."
#             )

#         remaining_resume = max_resume - total_resume
#         remaining_job_posts = max_job_posts - total_job_posts
#         remaining_logins = max_logins - total_logins

#         last_installment = installments[-1]
#         last_credits = last_installment.setdefault("credits", {})

#         last_credits["resume"] = last_credits.get("resume", 0) + remaining_resume
#         last_credits["job_posts"] = last_credits.get("job_posts", 0) + remaining_job_posts
#         last_credits["logins"] = last_credits.get("logins", 0) + remaining_logins



# --------------------VALIDATE POLICY UNIQUENESS --------------------
def validate_policy_uniqueness(db: Session, subscription_id, plan_id):

    # subscription policy
    if subscription_id:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.subscription_id == subscription_id,
            EMIPolicy.is_active == True
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Active EMI policy already exists for this subscription."
            )

    # plan policy
    elif plan_id:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.plan_id == plan_id,
            EMIPolicy.subscription_id == None,
            EMIPolicy.is_active == True
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Active EMI policy already exists for this plan."
            )

    # global policy
    else:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.plan_id == None,
            EMIPolicy.subscription_id == None,
            EMIPolicy.is_active == True
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Global EMI policy already exists."
            )
        
#---------------------------------------------------------------------
def validate_policy_activation(db: Session, policy: EMIPolicy):

    if policy.subscription_id:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.subscription_id == policy.subscription_id,
            EMIPolicy.is_active == True,
            EMIPolicy.emi_policy_id != policy.emi_policy_id
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Another active EMI policy already exists for this subscription."
            )

    elif policy.plan_id:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.plan_id == policy.plan_id,
            EMIPolicy.subscription_id == None,
            EMIPolicy.is_active == True,
            EMIPolicy.emi_policy_id != policy.emi_policy_id
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Another active EMI policy already exists for this plan."
            )

    else:

        existing = db.query(EMIPolicy).filter(
            EMIPolicy.subscription_id == None,
            EMIPolicy.plan_id == None,
            EMIPolicy.is_active == True,
            EMIPolicy.emi_policy_id != policy.emi_policy_id
        ).first()

        if existing:
            raise HTTPException(
                status_code=400,
                detail="Another global EMI policy is already active."
            )

# -------------------------------------------------------
# VALIDATE POLICY UPDATE ALLOWED

def validate_policy_update_allowed(db: Session, policy: EMIPolicy):

    from app.models.models import EMIData, Subscription

    #  Subscription-specific policy
    if policy.subscription_id:

        active_emi = db.query(EMIData).filter(
            EMIData.subscription_id == policy.subscription_id,
            EMIData.emi_status.in_(["PENDING", "OVERDUE"])
        ).first()

        if active_emi:
            raise HTTPException(
                status_code=400,
                detail="EMI policy cannot be updated because an EMI schedule is already active for this subscription."
            )

    # Plan-based policy
    elif policy.plan_id:

        active_emi = db.query(EMIData).join(
            Subscription,
            EMIData.subscription_id == Subscription.subscription_id
        ).filter(
            Subscription.plan_id == policy.plan_id,
            EMIData.emi_status.in_(["PENDING", "OVERDUE"])
        ).first()

        if active_emi:
            raise HTTPException(
                status_code=400,
                detail="EMI policy cannot be updated because it is currently used by active EMI schedules."
            )

    # Global policy
    else:

        active_emi = db.query(EMIData).filter(
            EMIData.emi_status.in_(["PENDING", "OVERDUE"])
        ).first()

        if active_emi:
            raise HTTPException(
                status_code=400,
                detail="Global EMI policy cannot be updated because active EMI schedules exist."
            )
        
# --------------------CREATE EMI POLICY----------------------------------------

@router.post("/", response_model=EMIPolicyOut)
async def create_emi_policy(
    payload: EMIPolicyCreate,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):
    # Prevent invalid scope
    if payload.subscription_id and payload.plan_id:
        raise HTTPException(
            status_code=400,
            detail="Policy cannot be created for both subscription and plan. Choose only one scope."
        )

    validate_policy_uniqueness(
        db,
        payload.subscription_id,
        payload.plan_id
    )

    installments = payload.installments_json.get("installments")

    if not installments:
        raise HTTPException(
            status_code=400,
            detail="installments definition missing."
        )

    subscription = None
    plan = None

    # Validate subscription
    if payload.subscription_id:

        # subscription = db.query(Subscription).filter(
        #     Subscription.subscription_id == payload.subscription_id
        # ).first()
        subscription = _get_subscription(db, payload.subscription_id)

        if not subscription:
            raise HTTPException(
                status_code=404,
                detail="Subscription not found."
            )

    # Validate plan
    if payload.plan_id:

        plan = db.query(Plan).filter(
            Plan.plan_id == payload.plan_id
        ).first()

        if not plan:
            raise HTTPException(
                status_code=404,
                detail="Plan not found."
            )

        # EMI allowed check
        if not plan.is_emi_allowed:
            raise HTTPException(
                status_code=400,
                detail=f"EMI is not allowed for plan {plan.plan_id}."
            )

    # validate_policy_structure(subscription, installments)
    validate_policy_structure(subscription, plan, installments)

    policy = EMIPolicy(

        emi_policy_id=_generate_next_policy_id(db),

        subscription_id=payload.subscription_id,
        plan_id=payload.plan_id,
        installments_json=payload.installments_json,
        emi_gap_days=payload.emi_gap_days, 
        is_active=payload.is_active
    )

    db.add(policy)
    db.commit()
    db.refresh(policy)

    await notify_admin(
                    db=db,
                    background_tasks=background_tasks,
                    admin_sub_id=current_user,
                    scenario="EMI_POLICY_CREATED",
                    message=f"EMI policy '{policy.emi_policy_id}' created successfully.",
                    http_url="/emi-policies"
                )

    return policy


# --------------------LIST EMI POLICIES --------------------
@router.get("/", response_model=list[EMIPolicyOut])
def list_emi_policies(
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    subscription_id: str | None = None,
    plan_id: str | None = None,
    db: Session = Depends(get_db)
):

    query = db.query(EMIPolicy)

    if subscription_id:
        query = query.filter(EMIPolicy.subscription_id == subscription_id)

    if plan_id:
        query = query.filter(EMIPolicy.plan_id == plan_id)

    return query.order_by(EMIPolicy.created_at.desc()).all()


#-------------------------update_emi_policy----------------------------------
@router.put("/{policy_id}", response_model=EMIPolicyOut)
async def update_emi_policy(
    policy_id: str,
    background_tasks: BackgroundTasks,
    payload: EMIPolicyUpdate,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    policy = db.query(EMIPolicy).filter(
        EMIPolicy.emi_policy_id == policy_id
    ).first()

    if not policy:
        raise HTTPException(
            status_code=404,
            detail="EMI policy not found."
        )

    validate_policy_update_allowed(db, policy)

    update_data = payload.model_dump(exclude_unset=True)

    if not update_data:
        raise HTTPException(
            status_code=400,
            detail="At least one field must be provided for update."
        )

    # Validate installments if updated
    if "installments_json" in update_data:

        installments = update_data["installments_json"].get("installments")

        if not installments:
            raise HTTPException(
                status_code=400,
                detail="installments definition missing."
            )

        # OLD LOGIC (credit-based validation)
        # subscription = None

        # if policy.subscription_id:
        #     subscription = db.query(Subscription).filter(
        #         Subscription.subscription_id == policy.subscription_id
        #     ).first()

        # subscription = _get_subscription(db, policy.subscription_id)

        # validate_policy_structure(subscription, installments)

        # NEW LOGIC (percentage-only EMI policy validation)
        validate_policy_structure(None, None, installments)

    # Apply updates
    for field, value in update_data.items():
        setattr(policy, field, value)

    # Validate activation rule
    if "is_active" in update_data and update_data["is_active"]:

        validate_policy_activation(db, policy)

    db.commit()
    db.refresh(policy)

    await notify_admin(
            db=db,
            background_tasks=background_tasks,
            admin_sub_id=current_user,
            scenario="EMI_POLICY_UPDATED",
            message=f"EMI policy '{policy.emi_policy_id}' updated successfully.",
            http_url="/emi-policies"
        )

    return policy



# -------------------- DELETE EMI POLICY --------------------
@router.delete("/{policy_id}", status_code=200)
async def delete_emi_policy(
    policy_id: str,
    background_tasks: BackgroundTasks,
    current_user: Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter","creator","accountent","it admin"]))],
    db: Session = Depends(get_db)
):

    policy = db.query(EMIPolicy).filter(
        EMIPolicy.emi_policy_id == policy_id
    ).first()

    if not policy:
        raise HTTPException(
            status_code=404,
            detail="EMI policy not found."
        )

    try:
        policy_id_value = policy.emi_policy_id

        db.delete(policy)
        db.commit()

    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete EMI policy: {str(e)}"
        )

    await notify_admin(
                db=db,
                background_tasks=background_tasks,
                admin_sub_id=current_user,
                scenario="EMI_POLICY_DELETED",
                message=f"EMI policy '{policy_id_value}' deleted successfully.",
                http_url="/emi-policies"
            )

    return {"message": "EMI policy deleted successfully."}


# #-------------------------update_emi_policy----------------------------------
# @router.put("/{policy_id}", response_model=EMIPolicyOut)
# def update_emi_policy(
#     policy_id: str,
#     payload: EMIPolicyUpdate,
#     db: Session = Depends(get_db)
# ):

#     policy = db.query(EMIPolicy).filter(
#         EMIPolicy.emi_policy_id == policy_id
#     ).first()

#     if not policy:
#         raise HTTPException(
#             status_code=404,
#             detail="EMI policy not found."
#         )

#     validate_policy_update_allowed(db, policy)

#     update_data = payload.model_dump(exclude_unset=True)

#     if not update_data:
#         raise HTTPException(
#             status_code=400,
#             detail="At least one field must be provided for update."
#         )

#     # Validate installments if updated
#     if "installments_json" in update_data:

#         installments = update_data["installments_json"].get("installments")

#         if not installments:
#             raise HTTPException(
#                 status_code=400,
#                 detail="installments definition missing."
#             )

#         subscription = None

#         # if policy.subscription_id:
#         #     subscription = db.query(Subscription).filter(
#         #         Subscription.subscription_id == policy.subscription_id
#         #     ).first()
#         subscription = _get_subscription(db, policy.subscription_id)

#         validate_policy_structure(subscription, installments)

#     # Apply updates
#     for field, value in update_data.items():
#         setattr(policy, field, value)

#     # Validate activation rule
#     if "is_active" in update_data and update_data["is_active"]:

#         validate_policy_activation(db, policy)

#     db.commit()
#     db.refresh(policy)

#     return policy
