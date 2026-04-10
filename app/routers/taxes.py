# app/routers/taxes.py

from typing_extensions import Annotated
from fastapi import BackgroundTasks
from app.utils.notification_service import notify_admin
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from datetime import date
from decimal import Decimal

from database import get_db

from app.models.models import Tax
from app.schemas.schemas import TaxCreate, TaxUpdate, TaxOut

router = APIRouter(prefix="/taxes", tags=["Taxes"])

#---------------------------------------------------------------------------

def _generate_next_tax_id(db: Session, padding: int = 3):

    prefix = "TAX"
    total_length = len(prefix) + padding

    last = (
        db.query(Tax.tax_id)
        .filter(Tax.tax_id.like(f"{prefix}%"))
        .filter(func.length(Tax.tax_id) == total_length)
        .order_by(Tax.tax_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part) + 1:0{padding}d}"


@router.post("/", response_model=TaxOut)
async def create_tax(
    payload: TaxCreate, 
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)):

    tax = Tax(
        tax_id=_generate_next_tax_id(db),

        tax_name=payload.tax_name,
        cgst_percentage=payload.cgst_percentage,
        sgst_percentage=payload.sgst_percentage,

        year=payload.year,

        effective_from=payload.effective_from,
        effective_to=payload.effective_to,

        description=payload.description,
        is_active=payload.is_active
    )

    db.add(tax)
    db.commit()
    db.refresh(tax)

    await notify_admin(
                    db=db,
                    background_tasks=background_tasks,
                    admin_sub_id=current_user,
                    scenario="TAX_CREATED",
                    message=f"Tax '{tax.tax_name}' ({tax.tax_id}) created successfully.",
                    http_url="/taxes"
                )

    return tax




@router.put("/{tax_id}", response_model=TaxOut)
async def update_tax(
    tax_id: str, 
    payload: TaxUpdate, 
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)):

    tax = db.query(Tax).filter(Tax.tax_id == tax_id).first()

    if not tax:
        raise HTTPException(404, "Tax record not found.")

    update_data = payload.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        setattr(tax, field, value)

    db.commit()
    db.refresh(tax)

    await notify_admin(
                db=db,
                background_tasks=background_tasks,
                admin_sub_id=current_user,
                scenario="TAX_CREATED",
                message=f"Tax '{tax.tax_name}' ({tax.tax_id}) created successfully.",
                http_url="/taxes"
            )

    return tax


@router.get("/", response_model=list[TaxOut])
def get_taxes(
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    tax_name: str | None = None,
    year: int | None = None,
    is_active: bool | None = None,
    effective_on: date | None = None,
    db: Session = Depends(get_db)
):

    query = db.query(Tax)

    if tax_name:
        query = query.filter(Tax.tax_name.ilike(f"%{tax_name}%"))

    if year:
        query = query.filter(Tax.year == year)

    if is_active is not None:
        query = query.filter(Tax.is_active == is_active)

    if effective_on:
        query = query.filter(
            Tax.effective_from <= effective_on,
            or_(
                Tax.effective_to == None,
                Tax.effective_to >= effective_on
            )
        )

    taxes = query.order_by(Tax.effective_from.desc()).all()

    return taxes


# ---------------- DELETE TAX ----------------

@router.delete("/{tax_id}", status_code=200)
async def delete_tax(
    tax_id: str,
    background_tasks: BackgroundTasks,
    current_user: Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter","creator","accountent","it admin"]))],
    db: Session = Depends(get_db)
):

    tax = db.query(Tax).filter(Tax.tax_id == tax_id).first()

    if not tax:
        raise HTTPException(
            status_code=404,
            detail="Tax record not found."
        )

    try:
        tax_name = tax.tax_name

        db.delete(tax)
        db.commit()

    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete tax: {str(e)}"
        )

    await notify_admin(
        db=db,
        background_tasks=background_tasks,
        admin_sub_id=current_user,
        scenario="TAX_DELETED",
        message=f"Tax '{tax_name}' ({tax_id}) deleted successfully.",
        http_url="/taxes"
    )

    return {"message": "Tax deleted successfully."}