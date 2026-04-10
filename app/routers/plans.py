#app/routers/plans.py

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from typing import Optional, Annotated
from sqlalchemy import desc

from app.models.models import Plan
from database import get_db
from app.schemas.schemas import PlanCreate, PlanUpdate, PlanOut
from app.utils.notification_service import notify_admins


# from utils.auth import validate_current_role   
from sqlalchemy import func

router = APIRouter( prefix="/plans",tags=["Plans"])


#--------------ID GENERATION ------------------
def _generate_next_plan_id(db: Session, padding: int = 6) -> str:
    prefix = "PLN"
    total_length = len(prefix) + padding

    last = (
        db.query(Plan.plan_id)
        .filter(Plan.plan_id.like(f"{prefix}%"))
        
        .filter(func.length(Plan.plan_id) == total_length)
        .order_by(Plan.plan_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    next_number = int(numeric_part) + 1

    return f"{prefix}{next_number:0{padding}d}"


# ---------------- VALIDATION HELPERS ----------------

def _validate_plan_name(db: Session, plan_name: str, exclude_id: str = None):
    if not plan_name or not plan_name.strip():
        raise HTTPException(
            status_code=400,
            detail="Plan name is required."
        )

    query = db.query(Plan).filter(
        Plan.plan_name.ilike(plan_name.strip())
    )

    if exclude_id:
        query = query.filter(Plan.plan_id != exclude_id)

    if query.first():
        raise HTTPException(
            status_code=400,
            detail="Plan name already exists."
        )


def _validate_validity_days(validity_days: int):
    if validity_days is None:
        raise HTTPException(
            status_code=400,
            detail="validity_days is required."
        )

    if validity_days <= 0:
        raise HTTPException(
            status_code=400,
            detail="validity_days must be greater than 0."
        )



def _validate_plan_update(db: Session, plan_id: str, payload: PlanUpdate):
    plan = db.query(Plan).filter(Plan.plan_id == plan_id).first()

    if not plan:
        raise HTTPException(404, "Plan not found.")

    update_data = payload.model_dump(exclude_unset=True)

    if not update_data:
        raise HTTPException(400, "At least one field must be provided for update.")
    
    if "credit_structure" in update_data and update_data["credit_structure"] is None:
        raise HTTPException(400, "credit_structure cannot be null.")

    if "plan_name" in update_data:
        _validate_plan_name(db, update_data["plan_name"], exclude_id=plan_id)

    if "validity_days" in update_data:
        _validate_validity_days(update_data["validity_days"])

    return plan, update_data

#-------------------- Create plans ------------------------
@router.post("/", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def create_plan(
    payload: PlanCreate,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db),
):
    # Validate
    _validate_plan_name(db, payload.plan_name)
    _validate_validity_days(payload.validity_days)

    plan_id = _generate_next_plan_id(db)

    new_plan = Plan(
            plan_id=plan_id,
            plan_name=payload.plan_name.strip(),
            validity_days=payload.validity_days,
            plan_type=payload.plan_type,             
            credit_structure=payload.credit_structure.model_dump(),
            fixed_price_inr=payload.fixed_price_inr,  
            is_emi_allowed=payload.is_emi_allowed,
            is_self_purchase=payload.is_self_purchase,
            is_active=payload.is_active
        )

    try:
        db.add(new_plan)
        db.commit()
        db.refresh(new_plan)


    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create plan: {str(e)}"
        )

    await notify_admin(
            db=db,
            background_tasks=background_tasks,
            admin_sub_id=current_user,
            scenario="PLAN_CREATED",
            message=f"Plan {new_plan.plan_name} ({new_plan.plan_id}) created successfully.",
            http_url="/plans"
        )

    return new_plan

#---------------Update ----------------------
@router.put("/{plan_id}", response_model=PlanOut)
async def update_plan(
    plan_id: str,
    background_tasks: BackgroundTasks,
    payload: PlanUpdate,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db),
):
    plan, update_data = _validate_plan_update(db, plan_id, payload)

    if "plan_name" in update_data:
        update_data["plan_name"] = update_data["plan_name"].strip()

    if "credit_structure" in update_data and update_data["credit_structure"] is not None:

        credit_structure = update_data["credit_structure"]

        # If it's a Pydantic model, convert to dict
        if hasattr(credit_structure, "model_dump"):
            credit_structure = credit_structure.model_dump()

        update_data["credit_structure"] = credit_structure


    for field, value in update_data.items():
        setattr(plan, field, value)

    try:
        db.commit()
        db.refresh(plan)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to update plan: {str(e)}"
        )
    await notify_admin(
            db=db,
            background_tasks=background_tasks,
            admin_sub_id=current_user,
            scenario="PLAN_UPDATED",
            message=f"Plan {plan.plan_name} ({plan.plan_id}) updated successfully.",
            http_url="/plans"
        )
                                
    return plan


# ---------------- LIST PLANS (ADMIN) ----------------
@router.get("/", response_model=list[PlanOut])
def list_plans(
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    plan_id: Optional[str] = Query(None),
    plan_name: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    is_emi_allowed: Optional[bool] = Query(None),
    is_self_purchase: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    # current_user: Annotated[str, Depends(validate_current_role(["admin"]))]
):
    query = db.query(Plan)

    if plan_id:
        query = query.filter(Plan.plan_id == plan_id)

    if plan_name:
        query = query.filter(Plan.plan_name.ilike(f"%{plan_name}%"))

    if is_active is not None:
        query = query.filter(Plan.is_active == is_active)

    if is_emi_allowed is not None:
        query = query.filter(Plan.is_emi_allowed == is_emi_allowed)

    if is_self_purchase is not None:
        query = query.filter(Plan.is_self_purchase == is_self_purchase)

    return query.order_by(desc(Plan.created_at)).all()


# ---------------- DELETE ----------------

@router.delete("/{plan_id}", status_code=200)
async def delete_plan(
    plan_id: str,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db),
):
    plan = db.query(Plan).filter(Plan.plan_id == plan_id).first()

    if not plan:
        raise HTTPException(
            status_code=404,
            detail="Plan not found."
        )

    try:
        db.delete(plan)
        db.commit()
        # plan.is_active = False
        # db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete plan: {str(e)}"
        )
    
    await notify_admin(
                db=db,
                background_tasks=background_tasks,
                admin_sub_id=current_user,
                scenario="PLAN_DELETED",
                message=f"Plan {plan.plan_name} ({plan.plan_id}) deleted.",
                http_url="/plans"
            )


    return {"message": "Plan deleted successfully."}



