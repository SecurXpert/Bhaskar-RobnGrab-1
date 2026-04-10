# app/routers/subscriptions.py

import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.schemas.in_app_notification import InAppNotificationMeta, InAppNotificationStructure
from app.utils.aws_email import aws_send_mail
from database import get_db

from app.models.models import (
    Franchise,
    Subscription,
    Plan,
    CreditPricing,
    Tax,
    Tenant
)

from app.schemas.schemas import ( AdminSubscriptionCreate, CustomSubscriptionCreate, CustomSubscriptionPreview, PlanTypeEnum, SubscriptionCreate, SubscriptionOut,SubscriptionStatus)

from app.services.razorpay_service import create_razorpay_order
from app.services.razorpay_config import RAZORPAY_KEY_ID

from app.services.currency_service import convert_currency, SUPPORTED_CURRENCIES


router = APIRouter(prefix="/subscriptions",tags=["Subscriptions"])


# ------------------ HELPERS ----------------------------

def decimal_to_float(data):

    if isinstance(data, Decimal):
        return float(data)

    if isinstance(data, dict):
        return {k: decimal_to_float(v) for k, v in data.items()}

    if isinstance(data, list):
        return [decimal_to_float(v) for v in data]

    return data


# CREDIT VALIDATION
def validate_credit_selection(plan, resume, job_posts, logins):

    options = plan.credit_structure

    resume_allowed = options["resume"]
    job_allowed = options["job_posts"]
    login_allowed = options["logins"]

    errors = []

    if resume not in resume_allowed:
        errors.append(f"Resume credits must be one of {resume_allowed}")

    if job_posts not in job_allowed:
        errors.append(f"Job post credits must be one of {job_allowed}")

    if logins not in login_allowed:
        errors.append(f"Login credits must be one of {login_allowed}")

    if errors:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Invalid credit selection.",
                "allowed_values": {
                    "resume": resume_allowed,
                    "job_posts": job_allowed,
                    "logins": login_allowed
                },
                "errors": errors
            }
        )


# PRICING RESOLUTION
def resolve_pricing(db: Session, plan_id, credit_type):

    today = date.today()

    pricing = db.query(CreditPricing).filter(
        CreditPricing.plan_id == plan_id,
        CreditPricing.credit_type == credit_type,
        CreditPricing.is_active == True,
        CreditPricing.effective_from <= today,
        or_(
            CreditPricing.effective_to == None,
            CreditPricing.effective_to >= today
        )
    ).first()

    if not pricing:

        pricing = db.query(CreditPricing).filter(
            CreditPricing.plan_id == None,
            CreditPricing.credit_type == credit_type,
            CreditPricing.is_active == True,
            CreditPricing.effective_from <= today,
            or_(
                CreditPricing.effective_to == None,
                CreditPricing.effective_to >= today
            )
        ).first()

    if not pricing:
        raise HTTPException(
            status_code=400,
            detail=f"No active pricing found for {credit_type}."
        )

    return pricing.rate_per_credit


def validate_subscriber_exists(db: Session, sub_id: str):
    """
    Validate whether the given sub_id belongs to a Tenant or Franchise.
    """
    # if we dont want to add query check for Tenant.is_active/Franchise.is_active = True, then remove  related query check for is_active 

    from app.models.models import Tenant, Franchise

    tenant = db.query(Tenant).filter(
        Tenant.tenant_id == sub_id,
        Tenant.is_active == True
    ).first()

    franchise = db.query(Franchise).filter(
        Franchise.franchise_id == sub_id,
        Franchise.is_active == True
    ).first()

    if not tenant and not franchise:
        raise HTTPException(
            status_code=404,
            detail=f"No active Tenant or Franchise found with ID '{sub_id}'. Please verify the ID." 
        )

    return tenant or franchise

# -------------------------ID GENERATOR ----------------------

def _generate_next_subscription_id(db: Session, padding: int = 6):

    prefix = "SUB"
    total_length = len(prefix) + padding

    last = (
        db.query(Subscription.subscription_id)
        .filter(Subscription.subscription_id.like(f"{prefix}%"))
        .filter(func.length(Subscription.subscription_id) == total_length)
        .order_by(Subscription.subscription_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part) + 1:0{padding}d}"

# #----------------------------------------------------------------------------------------------
# HELPER FUNCTION → CREATE RAZORPAY ORDER
# #----------------------------------------------------------------------------------------------

# def build_payment_order(amount, receipt):

#     order = create_razorpay_order(
#         amount=float(amount),
#         receipt=receipt
#     )
                                                                           
#     return {
#         "razorpay_order_id": order["id"],
#         "razorpay_amount": order["amount"],
#         "razorpay_currency": order["currency"],
#         "razorpay_key": RAZORPAY_KEY_ID
#     }


def build_payment_order(amount, currency, receipt, inr_equivalent):

    order = create_razorpay_order(
        amount=float(amount),
        currency=currency,
        receipt=receipt,
        inr_equivalent=float(inr_equivalent)
    )

    return {
        "razorpay_order_id": order["id"],
        "razorpay_amount": order["amount"],
        "razorpay_currency": order["currency"],
        "razorpay_key": RAZORPAY_KEY_ID
    }

#-------------------------TAX RESOLUTION & CALCULATION ----------------------

def resolve_tax(db: Session):

    today = date.today()

    tax = db.query(Tax).filter(
        Tax.is_active == True,
        Tax.effective_from <= today,
        or_(
            Tax.effective_to == None,
            Tax.effective_to >= today
        )
    ).first()

    if not tax:
        raise HTTPException(
            status_code=400,
            detail="No active tax configuration found."
        )

    return tax


def calculate_tax_snapshot(subtotal: Decimal, tax: Tax):

    cgst_percent = tax.cgst_percentage
    sgst_percent = tax.sgst_percentage

    # cgst_amount = (subtotal * cgst_percent / Decimal("100")).quantize(Decimal("0.01"))
    # sgst_amount = (subtotal * sgst_percent / Decimal("100")).quantize(Decimal("0.01"))

    cgst_amount = (subtotal * cgst_percent / Decimal("100") ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sgst_amount = (subtotal * sgst_percent / Decimal("100") ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total_tax = cgst_amount + sgst_amount
    grand_total = subtotal + total_tax

    return {
        "subtotal": subtotal,
        "cgst_percentage": cgst_percent,
        "cgst_amount": cgst_amount,
        "sgst_percentage": sgst_percent,
        "sgst_amount": sgst_amount,
        "total_tax": total_tax,
        "grand_total": grand_total
    }


#------ get availble Currencies------------------

# @router.get("/currencies")
# def get_supported_currencies():
#     return SUPPORTED_CURRENCIES

@router.get("/currencies")
def get_supported_currencies():
    return [
        {
            "code": code,
            "name": data["name"],
            "country": data["country"]
        }
        for code, data in SUPPORTED_CURRENCIES.items()
    ]


@router.post("/custom/preview-price")
def preview_custom_subscription_price(
    payload: CustomSubscriptionPreview,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    validate_subscriber_exists(db, payload.sub_id)

    if (
        payload.resume_credits == 0 and
        payload.job_post_credits == 0 and
        payload.login_credits == 0
    ):
        raise HTTPException(
            status_code=400,
            detail="At least one credit must be selected."
        )

    # -------- GLOBAL PRICING --------

    resume_rate = resolve_pricing(db, None, "resume")
    job_rate = resolve_pricing(db, None, "job_posts")
    login_rate = resolve_pricing(db, None, "logins")

    resume_amount = payload.resume_credits * resume_rate
    job_amount = payload.job_post_credits * job_rate
    login_amount = payload.login_credits * login_rate

    subtotal = resume_amount + job_amount + login_amount

    # -------- TAX --------

    tax = resolve_tax(db)
    tax_snapshot = calculate_tax_snapshot(subtotal, tax)

    grand_total_inr = tax_snapshot["grand_total"]

    # -------- CURRENCY --------

    user_currency = payload.currency or "INR"

    if user_currency not in SUPPORTED_CURRENCIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported currency '{user_currency}'."
        )

    if user_currency != "INR":
        converted_amount = convert_currency(grand_total_inr, user_currency)
    else:
        converted_amount = grand_total_inr

    return {
        "resume": {
            "credits": payload.resume_credits,
            "rate": resume_rate,
            "amount": resume_amount
        },
        "job_posts": {
            "credits": payload.job_post_credits,
            "rate": job_rate,
            "amount": job_amount
        },
        "logins": {
            "credits": payload.login_credits,
            "rate": login_rate,
            "amount": login_amount
        },
        "subtotal": subtotal,
        "tax": decimal_to_float(tax_snapshot),

        # IMPORTANT
        "grand_total_inr": float(grand_total_inr),
        "grand_total": float(converted_amount),
        "currency": user_currency
    }


@router.post("/preview-price")
def preview_subscription_price(
    payload: SubscriptionCreate,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    validate_subscriber_exists(db, payload.sub_id)

    plan = db.query(Plan).filter(
        Plan.plan_id == payload.plan_id,
        Plan.is_active == True
    ).first()

    if not plan:
        raise HTTPException(404, "Plan not found.")

    if not plan.is_self_purchase:
        raise HTTPException(
            status_code=400,
            detail="For this plan please contact support/admin. Users cannot purchase directly."
        )

    user_currency = payload.currency or "INR"

    if user_currency not in SUPPORTED_CURRENCIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported currency '{user_currency}'."
        )

    # ---------- FIXED PLAN ----------
    if plan.plan_type == PlanTypeEnum.FIXED:

        cs = plan.credit_structure

        resume_credits = cs["resume"][0]
        job_credits = cs["job_posts"][0]
        login_credits = cs["logins"][0]

        subtotal = plan.fixed_price_inr

        tax = resolve_tax(db)
        tax_snapshot = calculate_tax_snapshot(subtotal, tax)

        grand_total_inr = tax_snapshot["grand_total"]

        if user_currency != "INR":
            converted_amount = convert_currency(grand_total_inr, user_currency)
        else:
            converted_amount = grand_total_inr

        return {
            "resume": {
                "credits": resume_credits,
                "rate": None,
                "amount": None
            },
            "job_posts": {
                "credits": job_credits,
                "rate": None,
                "amount": None
            },
            "logins": {
                "credits": login_credits,
                "rate": None,
                "amount": None
            },
            "subtotal": subtotal,
            "tax": decimal_to_float(tax_snapshot),
            "grand_total_inr": float(grand_total_inr),
            "grand_total": float(converted_amount),
            "currency": user_currency
        }

    # ---------- STRUCTURED PLAN ----------
    if plan.plan_type == PlanTypeEnum.STRUCTURED:

        validate_credit_selection(
            plan,
            payload.selected_resume_credits,
            payload.selected_job_post_credits,
            payload.selected_login_credits
        )

    resume_rate = resolve_pricing(db, plan.plan_id, "resume")
    job_rate = resolve_pricing(db, plan.plan_id, "job_posts")
    login_rate = resolve_pricing(db, plan.plan_id, "logins")

    resume_amount = payload.selected_resume_credits * resume_rate
    job_amount = payload.selected_job_post_credits * job_rate
    login_amount = payload.selected_login_credits * login_rate

    subtotal = resume_amount + job_amount + login_amount

    tax = resolve_tax(db)
    tax_snapshot = calculate_tax_snapshot(subtotal, tax)

    grand_total_inr = tax_snapshot["grand_total"]

    if user_currency != "INR":
        converted_amount = convert_currency(grand_total_inr, user_currency)
    else:
        converted_amount = grand_total_inr

    return {
        "resume": {
            "credits": payload.selected_resume_credits,
            "rate": resume_rate,
            "amount": resume_amount
        },
        "job_posts": {
            "credits": payload.selected_job_post_credits,
            "rate": job_rate,
            "amount": job_amount
        },
        "logins": {
            "credits": payload.selected_login_credits,
            "rate": login_rate,
            "amount": login_amount
        },
        "subtotal": subtotal,
        "tax": decimal_to_float(tax_snapshot),
        "grand_total_inr": float(grand_total_inr),
        "grand_total": float(converted_amount),
        "currency": user_currency
    }

# # ----------------------PRICE PREVIEW ------------------------
# @router.post("/preview-price")
# def preview_subscription_price(
#     payload: SubscriptionCreate,
#     db: Session = Depends(get_db)
# ):

#     plan = db.query(Plan).filter(
#         Plan.plan_id == payload.plan_id,
#         Plan.is_active == True
#     ).first()

#     if not plan:
#         raise HTTPException(404, "Plan not found.")

#     if not plan.is_self_purchase:
#         raise HTTPException(
#             status_code=400,
#             detail="For this plan please contact support/admin. Users cannot purchase directly."
#         )

#     # validate_credit_selection(
#     #     plan,
#     #     payload.selected_resume_credits,
#     #     payload.selected_job_post_credits,
#     #     payload.selected_login_credits
#     # )

#     # ---------- FIXED PLAN ----------
#     # if plan.plan_type == "FIXED":
#     if plan.plan_type == PlanTypeEnum.FIXED:    

#         cs = plan.credit_structure

#         resume_credits = cs["resume"][0]
#         job_credits = cs["job_posts"][0]
#         login_credits = cs["logins"][0]

#         total_price = plan.fixed_price_inr

#         tax = resolve_tax(db)
#         tax_snapshot = calculate_tax_snapshot(total_price, tax)
#         grand_total = tax_snapshot["grand_total"]

#         return {
#             "resume": {
#                 "credits": resume_credits,
#                 "rate": None,
#                 "amount": None
#             },
#             "job_posts": {
#                 "credits": job_credits,
#                 "rate": None,
#                 "amount": None
#             },
#             "logins": {
#                 "credits": login_credits,
#                 "rate": None,
#                 "amount": None
#             },
#             "subtotal": total_price,
#             "tax": decimal_to_float(tax_snapshot),
#             # "grand_total": grand_total
#             "grand_total": float(grand_total)
#         }
        
#     # ---------- STRUCTURED PLAN ----------
#     # if plan.plan_type == "STRUCTURED":
#     if plan.plan_type == PlanTypeEnum.STRUCTURED:    

#         validate_credit_selection(
#             plan,
#             payload.selected_resume_credits,
#             payload.selected_job_post_credits,
#             payload.selected_login_credits
#         )

#     # CUSTOM plan → no validation

#     resume_rate = resolve_pricing(db, plan.plan_id, "resume")
#     job_rate = resolve_pricing(db, plan.plan_id, "job_posts")
#     login_rate = resolve_pricing(db, plan.plan_id, "logins")

#     resume_amount = payload.selected_resume_credits * resume_rate
#     job_amount = payload.selected_job_post_credits * job_rate
#     login_amount = payload.selected_login_credits * login_rate

#     total_price = resume_amount + job_amount + login_amount
    
#     tax = resolve_tax(db)
#     tax_snapshot = calculate_tax_snapshot(total_price, tax)
#     grand_total = tax_snapshot["grand_total"]

#     return {
#         "resume": {
#             "credits": payload.selected_resume_credits,
#             "rate": resume_rate,
#             "amount": resume_amount
#         },
#         "job_posts": {
#             "credits": payload.selected_job_post_credits,
#             "rate": job_rate,
#             "amount": job_amount
#         },
#         "logins": {
#             "credits": payload.selected_login_credits,
#             "rate": login_rate,
#             "amount": login_amount
#         },
#         "subtotal": total_price,
#         "tax": decimal_to_float(tax_snapshot),
#         # "grand_total": grand_total
#         "grand_total": float(grand_total)
#     }



@router.post("/custom")
async def create_custom_subscription(
    payload: CustomSubscriptionCreate,
    background_tasks: BackgroundTasks,
    current_user: Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter","creator","accountent","it admin"]))],
    db: Session = Depends(get_db)
):

    validate_subscriber_exists(db, payload.sub_id)

    # ---------- BASIC VALIDATION ----------

    if (
        payload.resume_credits < 0 or
        payload.job_post_credits < 0 or
        payload.login_credits < 0
    ):
        raise HTTPException(
            status_code=400,
            detail="Credits cannot be negative."
        )

    if (
        payload.resume_credits == 0 and
        payload.job_post_credits == 0 and
        payload.login_credits == 0
    ):
        raise HTTPException(
            status_code=400,
            detail="At least one credit must be selected."
        )

    # ---------- GLOBAL PRICING ----------

    resume_rate = resolve_pricing(db, None, "resume")
    job_rate = resolve_pricing(db, None, "job_posts")
    login_rate = resolve_pricing(db, None, "logins")

    resume_amount = payload.resume_credits * resume_rate
    job_amount = payload.job_post_credits * job_rate
    login_amount = payload.login_credits * login_rate

    subtotal = resume_amount + job_amount + login_amount

    # ---------- TAX ----------

    tax = resolve_tax(db)
    tax_snapshot = calculate_tax_snapshot(subtotal, tax)
    grand_total = tax_snapshot["grand_total"]

    # ---------- PRICE SNAPSHOT ----------

    price_snapshot = decimal_to_float({

        "resume": {
            "credits": payload.resume_credits,
            "rate": resume_rate,
            "amount": resume_amount
        },

        "job_posts": {
            "credits": payload.job_post_credits,
            "rate": job_rate,
            "amount": job_amount
        },

        "logins": {
            "credits": payload.login_credits,
            "rate": login_rate,
            "amount": login_amount
        },

        "total": subtotal
    })

    today = date.today()

    if payload.payment_type != "PREPAID":
        raise HTTPException(
            status_code=400,
            detail="Custom subscriptions support PREPAID payments only."
        )

    # ---------- CREATE SUBSCRIPTION ----------

    subscription = Subscription(

        subscription_id=_generate_next_subscription_id(db),

        sub_id=payload.sub_id,
         plan_id=None,
        payment_type=payload.payment_type,

        selected_resume_credits=payload.resume_credits,
        selected_job_post_credits=payload.job_post_credits,
        selected_login_credits=payload.login_credits,

        calculated_price_inr=subtotal,

        converted_currency_amount=grand_total,
        currency=payload.currency or "INR",

        price_breakdown_json=price_snapshot,
        tax_snapshot_json=decimal_to_float(tax_snapshot),

        plan_start_date=today,
        plan_end_date=today + timedelta(days=365),

        subscription_status=SubscriptionStatus.PENDING
    )

    db.add(subscription)
    db.commit()
    db.refresh(subscription)

    # ---------- CREATE PAYMENT ORDER ----------

    payment_order = build_payment_order(
        amount=grand_total,
        currency=payload.currency or "INR",
        receipt=subscription.subscription_id,
        inr_equivalent=grand_total
    )

    subscription.razorpay_order_id = payment_order["razorpay_order_id"]

    db.commit()
    db.refresh(subscription)

    await in_app_manager.send_notification(
        sub=payload.sub_id,
        notification_data=InAppNotificationStructure(
            scenario="CUSTOM_SUBSCRIPTION_CREATED",
            message=f"Custom subscription {subscription.subscription_id} created successfully.",
            metadata=InAppNotificationMeta(
                http_method="GET",
                http_url="/subscriptions/view/Subscriptions"
            )
        )
    )

    email = None
    tenant = db.query(Tenant).filter(Tenant.tenant_id == payload.sub_id).first()
    franchise = db.query(Franchise).filter(Franchise.franchise_id == payload.sub_id).first()

    if tenant:
        email = tenant.email

    elif franchise:
        email = franchise.email


    if email:
        BackgroundTasks.add_task(
            aws_send_mail,
            from_email="careers@securxperts.com",
            reciver_to=[email],
            subject="Custom Subscription Created Successfully",
            body=f"""
                        Dear Customer,

                        Your custom subscription has been created successfully.

                        Subscription Details
                        -------------------------
                        Subscription ID : {subscription.subscription_id}

                        Credits Purchased
                        Resume Credits : {payload.resume_credits}
                        Job Post Credits : {payload.job_post_credits}
                        Login Credits : {payload.login_credits}

                        Amount Payable : {subscription.converted_currency_amount} {subscription.currency}

                        Status : {subscription.subscription_status}

                        Created On : {datetime.utcnow().strftime('%d-%b-%Y %H:%M')}

                        Please proceed with payment to activate your subscription.

                        Regards,
                        Subscription Billing Team
                        """
                    )


    return {
        "subscription": subscription,
        **payment_order
    }

# ------------CREATE SUBSCRIPTION (USER PURCHASE) ---------------------------------


@router.post("/")
async def create_subscription(
    payload: SubscriptionCreate,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    plan = db.query(Plan).filter(
        Plan.plan_id == payload.plan_id,
        Plan.is_active == True
    ).first()

    if not plan:
        raise HTTPException(404, "Plan not found.")
    
    payment_type = payload.payment_type

    if not plan.is_self_purchase:
        raise HTTPException( 
            status_code=400,
            detail="For this plan please contact support/admin. Users cannot purchase directly."
        )
    
    # PAYMENT TYPE VALIDATION
    if not plan.is_emi_allowed:

        if payment_type == "EMI":
            raise HTTPException(
                status_code=400,
                detail="EMI is not allowed for this plan. Please select PREPAID."
            )

        payment_type = "PREPAID"

    else:

        if payment_type not in ["PREPAID", "EMI"]:
            raise HTTPException(
                status_code=400,
                detail="Please select payment type: PREPAID or EMI."
            )


    validate_subscriber_exists(db, payload.sub_id)   

    # ---------- FIXED PLAN ----------
    # if plan.plan_type == "FIXED":
    if plan.plan_type == PlanTypeEnum.FIXED :

        cs = plan.credit_structure

        payload.selected_resume_credits = cs["resume"][0]
        payload.selected_job_post_credits = cs["job_posts"][0]
        payload.selected_login_credits = cs["logins"][0]

        total_price = plan.fixed_price_inr

        # values for price_snapshot compatibility
        resume_rate = None
        job_rate = None
        login_rate = None

        resume_amount = None
        job_amount = None
        login_amount = None

    # ---------- STRUCTURED PLAN ----------
    # elif plan.plan_type == "STRUCTURED":
    elif plan.plan_type == PlanTypeEnum.STRUCTURED:

        validate_credit_selection(
            plan,
            payload.selected_resume_credits,
            payload.selected_job_post_credits,
            payload.selected_login_credits
        )

        resume_rate = resolve_pricing(db, plan.plan_id, "resume")
        job_rate = resolve_pricing(db, plan.plan_id, "job_posts")
        login_rate = resolve_pricing(db, plan.plan_id, "logins")

        resume_amount = payload.selected_resume_credits * resume_rate
        job_amount = payload.selected_job_post_credits * job_rate
        login_amount = payload.selected_login_credits * login_rate

        total_price = resume_amount + job_amount + login_amount

    # ---------- CUSTOM PLAN ----------
    else:

        if (
            payload.selected_resume_credits < 0 or
            payload.selected_job_post_credits < 0 or
            payload.selected_login_credits < 0
        ):
            raise HTTPException(
                status_code=400,
                detail="Credits cannot be negative."
            )

        resume_rate = resolve_pricing(db, plan.plan_id, "resume")
        job_rate = resolve_pricing(db, plan.plan_id, "job_posts")
        login_rate = resolve_pricing(db, plan.plan_id, "logins")

        resume_amount = payload.selected_resume_credits * resume_rate
        job_amount = payload.selected_job_post_credits * job_rate
        login_amount = payload.selected_login_credits * login_rate

        total_price = resume_amount + job_amount + login_amount

    # ---------------- TAX CALCULATION ----------------
    tax = resolve_tax(db)
    tax_snapshot = calculate_tax_snapshot(total_price, tax)
    grand_total = tax_snapshot["grand_total"]

    user_currency = payload.currency or "INR"

    if user_currency not in SUPPORTED_CURRENCIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported currency '{user_currency}'."
        )

    if user_currency != "INR":
        # converted_amount = convert_currency(total_price, user_currency)
        converted_amount = convert_currency(grand_total, user_currency)
    else:
        converted_amount = grand_total

    MIN_PAYMENT_AMOUNT = 1
    MAX_PREPAID_AMOUNT =25000000  # ₹25,00,000

    # if total_price < MIN_PAYMENT_AMOUNT:
    #     raise HTTPException(
    #         status_code=400,
    #         detail=f"Subscription amount ₹{total_price:,.2f} is below the minimum allowed payment amount ₹{MIN_PAYMENT_AMOUNT}."
    #     )

    if grand_total < MIN_PAYMENT_AMOUNT:
        raise HTTPException(
            status_code=400,
            detail=f"Subscription amount ₹{grand_total:,.2f} is below the minimum allowed payment amount ₹{MIN_PAYMENT_AMOUNT}."
        )

    # if payment_type == "PREPAID" and total_price > MAX_PREPAID_AMOUNT:
    if payment_type == "PREPAID" and grand_total > MAX_PREPAID_AMOUNT:    
        raise HTTPException(
            status_code=400,
            detail=(
                f"Subscription amount ₹{grand_total:,.2f} exceeds prepaid payment limit "
                f"₹{MAX_PREPAID_AMOUNT:,.2f}. Please choose EMI payment option."
            )
        )
    
    price_snapshot = decimal_to_float({
                    "resume": {
                        "credits": payload.selected_resume_credits,
                        "rate": resume_rate,
                        "amount": resume_amount
                    },
                    "job_posts": {
                        "credits": payload.selected_job_post_credits,
                        "rate": job_rate,
                        "amount": job_amount
                    },
                    "logins": {
                        "credits": payload.selected_login_credits,
                        "rate": login_rate,
                        "amount": login_amount
                    },
                    "subtotal": total_price
                })
    price_snapshot = decimal_to_float(price_snapshot)

    # price_snapshot = decimal_to_float({
 
    #     "resume": {
    #         "credits": payload.selected_resume_credits,
    #         "rate": resume_rate,
    #         "amount": resume_amount
    #     },

    #     "job_posts": {
    #         "credits": payload.selected_job_post_credits,
    #         "rate": job_rate,
    #         "amount": job_amount
    #     },

    #     "logins": {
    #         "credits": payload.selected_login_credits,
    #         "rate": login_rate,
    #         "amount": login_amount
    #     },

    #     # "total": total_price
    #     "subtotal": total_price
    # })

    today = date.today()

    subscription = Subscription(

        subscription_id=_generate_next_subscription_id(db),

        sub_id=payload.sub_id,
        plan_id=payload.plan_id,
        payment_type=payment_type,

        selected_resume_credits=payload.selected_resume_credits,
        selected_job_post_credits=payload.selected_job_post_credits,
        selected_login_credits=payload.selected_login_credits,

        # calculated_price=total_price,
        calculated_price_inr=total_price,
        converted_currency_amount=converted_amount,
        currency=user_currency,

        price_breakdown_json=price_snapshot,
        tax_snapshot_json = decimal_to_float(tax_snapshot),
        plan_start_date=today,
        plan_end_date=today + timedelta(days=plan.validity_days),

        subscription_status=SubscriptionStatus.PENDING
    )

    db.add(subscription)
    db.commit()
    db.refresh(subscription)

    if payment_type == "EMI":
        return {
            "subscription": subscription,
            "message": "Subscription created. Proceed with EMI payment."
        }
    

    if payment_type == "PREPAID":
        payment_order = build_payment_order(
            amount=converted_amount,
            currency=user_currency,
            receipt=subscription.subscription_id,
            inr_equivalent=grand_total
        )

        subscription.razorpay_order_id = payment_order["razorpay_order_id"]
        db.commit()
        db.refresh(subscription)

        await in_app_manager.send_notification(
            sub=payload.sub_id,
            notification_data=InAppNotificationStructure(
                scenario="SUBSCRIPTION_CREATED",
                message=f"Subscription {subscription.subscription_id} created successfully.",
                metadata=InAppNotificationMeta(
                    http_method="GET",
                    http_url="/subscriptions/view/Subscriptions"
                )
            )
        )

        email = None

        tenant = db.query(Tenant).filter(Tenant.tenant_id == payload.sub_id).first()
        franchise = db.query(Franchise).filter(Franchise.franchise_id == payload.sub_id).first()

        if tenant:
            email = tenant.email

        elif franchise:
            email = franchise.email

        if email:
            background_tasks.add_task(
                aws_send_mail,
                from_email="careers@securxperts.com",
                reciver_to=[email],
                subject="Subscription Created Successfully",
                body=f"""
                        Dear Customer,

                        Your subscription has been created successfully.

                        Subscription Details
                        -------------------------
                        Subscription ID : {subscription.subscription_id}
                        Plan ID : {subscription.plan_id}

                        Credits Allocated
                        Resume Credits : {subscription.selected_resume_credits}
                        Job Post Credits : {subscription.selected_job_post_credits}
                        Login Credits : {subscription.selected_login_credits}

                        Total Amount : {subscription.converted_currency_amount} {subscription.currency}

                        Payment Type : {subscription.payment_type}
                        Status : {subscription.subscription_status}

                        Created On : {datetime.utcnow().strftime('%d-%b-%Y %H:%M')}

                        Please proceed with payment to activate your subscription.

                        Regards,
                        Subscription Billing Team
                        """
            )


        return {
            "subscription": subscription,
            **payment_order
        }


#-------------------admin create Subscription -------------------
@router.post("/admin")
async def create_admin_subscription(
    payload: AdminSubscriptionCreate,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    plan = db.query(Plan).filter(
        Plan.plan_id == payload.plan_id,
        Plan.is_active == True
    ).first()

    if not plan:
        raise HTTPException(404, "Plan not found.")

    if plan.is_self_purchase:
        raise HTTPException(
            status_code=400,
            detail="This plan must be purchased through the standard subscription Method."
        )
    
    payment_type = payload.payment_type

    if not plan.is_emi_allowed:

        if payment_type == "EMI":
            raise HTTPException(
                status_code=400,
                detail="EMI is not allowed for this plan. Please select PREPAID."
            )

        payment_type = "PREPAID"

    else:

        if payment_type not in ["PREPAID", "EMI"]:
            raise HTTPException(
                status_code=400,
                detail="Please select payment type: PREPAID or EMI."
            )

    validate_subscriber_exists(db, payload.sub_id)

    today = date.today()

    price_snapshot = decimal_to_float({
        "type": "admin_defined",
        "credits": {
            "resume": payload.selected_resume_credits,
            "job_posts": payload.selected_job_post_credits,
            "logins": payload.selected_login_credits
        },
        #  "total": payload.total_price_inr
        "subtotal": payload.total_price_inr
    })

    # Currency detection
    user_currency = payload.currency or "INR"

    if user_currency not in SUPPORTED_CURRENCIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported currency '{user_currency}'."
        )

    # ---------------- TAX CALCULATION ----------------
    tax = resolve_tax(db)
    tax_snapshot = calculate_tax_snapshot(payload.total_price_inr, tax)
    grand_total = tax_snapshot["grand_total"]

    MIN_PAYMENT_AMOUNT = 1
    MAX_PREPAID_AMOUNT = 1000000

    if grand_total < MIN_PAYMENT_AMOUNT:
        raise HTTPException(
            status_code=400,
            detail=f"Subscription amount ₹{grand_total:,.2f} is below minimum allowed payment amount."
        )

    if payment_type == "PREPAID" and grand_total > MAX_PREPAID_AMOUNT:
        raise HTTPException(
            status_code=400,
            detail="Subscription exceeds prepaid payment limit. Please use EMI."
        )

    # Currency conversion
    if user_currency != "INR":
        # converted_amount = convert_currency(payload.total_price_inr, user_currency)
        converted_amount = convert_currency(grand_total, user_currency)
    else:
        converted_amount = grand_total


    subscription = Subscription(

        subscription_id=_generate_next_subscription_id(db),

        sub_id=payload.sub_id,
        plan_id=payload.plan_id,

        payment_type=payment_type,

        selected_resume_credits=payload.selected_resume_credits,
        selected_job_post_credits=payload.selected_job_post_credits,
        selected_login_credits=payload.selected_login_credits,

        # calculated_price=payload.total_price,
        calculated_price_inr=payload.total_price_inr,
        converted_currency_amount=converted_amount,
        currency = user_currency,

        price_breakdown_json=price_snapshot,
        tax_snapshot_json = decimal_to_float(tax_snapshot),
        

        plan_start_date=today,
        plan_end_date=today + timedelta(days=plan.validity_days),

        subscription_status=SubscriptionStatus.PENDING
    )

    db.add(subscription)
    db.commit()
    db.refresh(subscription)

    # # ---------------- Currency Conversion ----------------
    # user_currency = payload.currency or "INR"

    # if user_currency not in SUPPORTED_CURRENCIES:
    #     raise HTTPException(
    #         status_code=400,
    #         detail=f"Unsupported currency '{user_currency}'."
    # )

    # if user_currency != "INR":
    #     converted_amount = convert_currency(payload.total_price, user_currency)
    # else:
    #     converted_amount = payload.total_price

   
    # Payment flow ----------------------------

    if payment_type == "EMI":
        return {
            "subscription": subscription,
            "message": "Subscription created. Proceed with EMI payment."
        }

    if payment_type == "PREPAID":

        payment_order = build_payment_order(
            amount=converted_amount,
            currency=user_currency,
            receipt=subscription.subscription_id,
            inr_equivalent=grand_total
        )

        subscription.razorpay_order_id = payment_order["razorpay_order_id"]
        db.commit()
        db.refresh(subscription)

       #----------IN-APP NOTIFICATION---------------------------------------------------
       #user in-app notificationS
        await in_app_manager.send_notification(
            sub=payload.sub_id,
            notification_data=InAppNotificationStructure(
                scenario="ADMIN_SUBSCRIPTION_CREATED",
                message=f"A subscription {subscription.subscription_id} has been created for your account.",
                metadata=InAppNotificationMeta(
                    http_method="GET",
                    http_url="/subscriptions/view/Subscriptions"
                )
            )
        )

        # for ADMIN IN-APP NOTIFICATIONS ---------------
        admin_roles = ["SUPER_ADMIN", "admin", "support"]
        admin_users = get_emails_by_roles(role_names=admin_roles, db=db)
        for admin_email in admin_users:
            await in_app_manager.send_notification(
                sub=admin_email,
                notification_data=InAppNotificationStructure(
                    scenario="ADMIN_CREATED_SUBSCRIPTION",
                    message=f"Admin created subscription {subscription.subscription_id} for {payload.sub_id}.",
                    metadata=InAppNotificationMeta(
                        http_method="GET",
                        http_url="/subscriptions/view/Subscriptions"
                    )
                )
            )


        # ---------------- USER EMAIL ----------------
        email = None
        tenant = db.query(Tenant).filter(Tenant.tenant_id == payload.sub_id).first()
        franchise = db.query(Franchise).filter(Franchise.franchise_id == payload.sub_id).first()

        if tenant:
            email = tenant.email

        elif franchise:
            email = franchise.email

        if email:
            background_tasks.add_task(
                aws_send_mail,
                from_email="careers@securxperts.com",
                reciver_to=[email],
                subject="Subscription Created for Your Account",
                body=f"""
                        Dear Customer,

                        A subscription has been created for your account by our support/admin team.

                        Subscription Details
                        -------------------------
                        Subscription ID : {subscription.subscription_id}
                        Plan ID : {subscription.plan_id}

                        Credits Allocated
                        Resume Credits : {subscription.selected_resume_credits}
                        Job Post Credits : {subscription.selected_job_post_credits}
                        Login Credits : {subscription.selected_login_credits}

                        Total Amount : {subscription.converted_currency_amount} {subscription.currency}

                        Payment Type : {subscription.payment_type}
                        Status : {subscription.subscription_status}

                        Created On : {datetime.utcnow().strftime('%d-%b-%Y %H:%M')}

                        Please proceed with payment to activate your subscription.

                        Regards,
                        Subscription Billing Team
                        """
            )


        return {
            "subscription": subscription,
            **payment_order
        }
    


@router.get("/view/Subscriptions", response_model=list[SubscriptionOut])
def get_subscriptions(
    current_user: Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter","creator","accountent","it admin"]))],
    sub_id: str | None = None,
    plan_id: str | None = None,
    status: SubscriptionStatus | None = None,
    payment_type: str | None = None,
    db: Session = Depends(get_db)
):

    query = db.query(Subscription)

    if sub_id:
        query = query.filter(Subscription.sub_id == sub_id)

    if plan_id:
        query = query.filter(Subscription.plan_id == plan_id)

    if status:
        query = query.filter(Subscription.subscription_status == status)

    if payment_type:
        query = query.filter(Subscription.payment_type == payment_type)

    subscriptions = query.order_by(Subscription.created_at.desc()).all()

    return subscriptions