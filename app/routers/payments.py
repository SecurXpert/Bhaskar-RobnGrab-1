# app/routers/payments.py

from decimal import ROUND_HALF_UP, Decimal
from typing_extensions import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import date, datetime, timedelta
from app.schemas.in_app_notification import InAppNotificationMeta, InAppNotificationStructure
from app.schemas.schemas import RazorpayVerifyRequest
from app.services.razorpay_service import verify_razorpay_payment, create_razorpay_order
from app.utils.aws_email import aws_send_mail
from app.utils.notification_service import notify_admins, notify_user , get_admin_sub_ids
from database import get_db
from app.routers.credits import log_credit_history
from app.utils.in_app_notification import in_app_manager

from app.models.models import (
    Franchise,
    Payment,
    Subscription,
    EMIData,EMIPolicy,
    Credits,
    Tenant
)

from app.schemas.schemas import (
    PaymentCreate,
    PaymentOut,
    PaymentType,
    PaymentStatus,
    SubscriptionStatus
)


router = APIRouter( prefix="/payments",tags=["Payments"])

#--------------- PAYMENT ID GENERATOR -----------------
def _generate_next_payment_id(db: Session, padding: int = 6):

    prefix = "PAY"
    total_length = len(prefix) + padding

    last = (
        db.query(Payment.payment_id)
        .filter(Payment.payment_id.like(f"{prefix}%"))
        .filter(func.length(Payment.payment_id) == total_length)
        .order_by(Payment.payment_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part)+1:0{padding}d}"

#--------------------EMIdata ID GENERATOR---------------------------
def _generate_next_emi_id(db: Session, padding: int = 6):

    prefix = "EMI"
    total_length = len(prefix) + padding

    last = (
        db.query(EMIData.emi_id)
        .filter(EMIData.emi_id.like(f"{prefix}%"))
        .filter(func.length(EMIData.emi_id) == total_length)
        .order_by(EMIData.emi_id.desc())
        .first()
    )

    if not last:
        return f"{prefix}{1:0{padding}d}"

    last_id = last[0]
    numeric_part = last_id[len(prefix):]

    if not numeric_part.isdigit():
        return f"{prefix}{1:0{padding}d}"

    return f"{prefix}{int(numeric_part)+1:0{padding}d}"


#-------------- VALIDATE SUBSCRIPTION --------------------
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

#------------------ PREPAID VALIDATION --------------------
def _validate_prepaid_payment(subscription, payload):

    if payload.emi_number is not None:
        raise HTTPException(
            status_code=400,
            detail="EMI number should not be provided for PREPAID payment."
        )

    # expected_amount = subscription.calculated_price
    expected_amount = subscription.converted_currency_amount

    if payload.paid_amount != expected_amount:
        raise HTTPException(
            status_code=400,
            detail=f"Incorrect payment amount. Expected {expected_amount}."
        )

#-------------------------------------------------------------------------
def resolve_emi_policy(db: Session, subscription_id: str, plan_id: str):

    # 1️⃣ subscription policy
    policy = db.query(EMIPolicy).filter(
        EMIPolicy.subscription_id == subscription_id,
        EMIPolicy.is_active == True
    ).first()

    if policy:
        return policy

    # 2️⃣ plan policy
    policy = db.query(EMIPolicy).filter(
        EMIPolicy.plan_id == plan_id,
        EMIPolicy.subscription_id == None,
        EMIPolicy.is_active == True
    ).first()

    if policy:
        return policy

    # 3️⃣ global policy
    policy = db.query(EMIPolicy).filter(
        EMIPolicy.subscription_id == None,
        EMIPolicy.plan_id == None,
        EMIPolicy.is_active == True
    ).first()

    if policy:
        return policy

    raise HTTPException(
        status_code=404,
        detail="No EMI policy found. Please contact support team."
    )

# #------------------------------------------------------------------
# def generate_emi_schedule(db: Session, subscription, policy, installments):

#     if percentage <= 0 or percentage > 100:
#         raise HTTPException(
#             status_code=400,
#             detail=f"Invalid percentage for EMI {emi_number}."
#         )

#     today = date.today()

#     for inst in installments:

#         percentage = inst["percentage"]
#         emi_number = inst["emi_number"]
#         credits = inst["credits"]

#         emi_amount = (Decimal(percentage) / Decimal(100)) * subscription.calculated_price

#         due_date = today + timedelta(days=policy.emi_gap_days * (emi_number - 1))

#         emi = EMIData(
#             emi_id=_generate_next_emi_id(db),

#             subscription_id=subscription.subscription_id,
#             sub_id=subscription.sub_id,

#             emi_number=emi_number,
#             emi_amount=emi_amount,

#             due_date=due_date,

#             release_resume_credits=credits.get("resume", 0),
#             release_job_post_credits=credits.get("job_posts", 0),
#             release_login_credits=credits.get("logins", 0)
#         )

#         db.add(emi)


####################################################################################################

# Amount in percentage and credits defines in Numbers not in percentage
# #------------------------------------------------------------------
# def generate_emi_schedule(db: Session, subscription, policy, installments):

#     today = date.today()
#     next_id = _generate_next_emi_id(db)
#     prefix = "EMI"
#     counter = int(next_id.replace(prefix, ""))

#     total_generated_amount = Decimal("0.00")

#     for index, inst in enumerate(installments):

#         percentage = inst["percentage"]
#         emi_number = inst["emi_number"]
#         credits = inst.get("credits", {})

#         # Percentage validation
#         if percentage <= 0 or percentage > 100:
#             raise HTTPException(
#                 status_code=400,
#                 detail=f"Invalid percentage defined for EMI {emi_number}. Percentage must be between 1 and 100."
#             )

#         # LAST EMI AMOUNT AUTO ADJUSTMENT
#         if index == len(installments) - 1:

#             # emi_amount = subscription.calculated_price - total_generated_amount
#             emi_amount = subscription.calculated_price_inr - total_generated_amount

#         else:

#             # emi_amount = (
#             #     Decimal(percentage) / Decimal(100)
#             # ) * subscription.calculated_price

#             # emi_amount = emi_amount.quantize(Decimal("0.01"))

#             emi_amount = (
#                     subscription.calculated_price_inr * Decimal(percentage) / Decimal("100")
#                 ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            

#             total_generated_amount += emi_amount

#         due_date = today + timedelta(days=policy.emi_gap_days * (emi_number - 1))

#         emi = EMIData(
#             # emi_id=_generate_next_emi_id(db),
#             emi_id=f"{prefix}{counter:06d}",

#             subscription_id=subscription.subscription_id,
#             sub_id=subscription.sub_id,

#             emi_number=emi_number,
#             emi_amount=emi_amount,

#             due_date=due_date,

#             release_resume_credits=credits.get("resume", 0),
#             release_job_post_credits=credits.get("job_posts", 0),
#             release_login_credits=credits.get("logins", 0)
#         )

#         db.add(emi)
#         counter += 1



#------------------------------------------------------------------
def generate_emi_schedule(db: Session, subscription, policy, installments):

    today = date.today()
    next_id = _generate_next_emi_id(db)
    prefix = "EMI"
    counter = int(next_id.replace(prefix, ""))

    # --- GRAND TOTAL VALUES ---
    grand_total_inr = Decimal(str(subscription.tax_snapshot_json["grand_total"]))
    grand_total_currency = Decimal(str(subscription.converted_currency_amount))
    currency = subscription.currency or "INR"

    total_generated_amount = Decimal("0.00")

    # remaining credits for last EMI adjustment
    remaining_resume = subscription.selected_resume_credits
    remaining_job_posts = subscription.selected_job_post_credits
    remaining_logins = subscription.selected_login_credits

    for index, inst in enumerate(installments):

        percentage = inst["percentage"]
        emi_number = inst["emi_number"]

        # ---------------- PERCENTAGE VALIDATION ----------------
        if percentage <= 0 or percentage > 100:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid percentage defined for EMI {emi_number}. Percentage must be between 1 and 100."
            )

        # ---------------- EMI AMOUNT CALCULATION ----------------
        if index == len(installments) - 1:

            # emi_amount = subscription.calculated_price_inr - total_generated_amount
            emi_amount = grand_total_currency - total_generated_amount

        else:

            emi_amount = (
                    grand_total_currency
                    * Decimal(percentage)
                    / Decimal("100")
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            # emi_amount = (
            #     subscription.calculated_price_inr
            #     * Decimal(percentage)
            #     / Decimal("100")
            # ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            total_generated_amount += emi_amount

        # ---------------- CREDIT CALCULATION ----------------
        if index == len(installments) - 1:

            # last EMI gets remaining credits
            release_resume = remaining_resume
            release_job_posts = remaining_job_posts
            release_logins = remaining_logins

        else:

            release_resume = int(
                subscription.selected_resume_credits * percentage / 100
            )

            release_job_posts = int(
                subscription.selected_job_post_credits * percentage / 100
            )

            release_logins = int(
                subscription.selected_login_credits * percentage / 100
            )

            remaining_resume -= release_resume
            remaining_job_posts -= release_job_posts
            remaining_logins -= release_logins

        # ---------------- DUE DATE ----------------
        due_date = today + timedelta(days=policy.emi_gap_days * (emi_number - 1))

        # ---------------- EMI RECORD ----------------
        emi = EMIData(

            emi_id=f"{prefix}{counter:06d}",

            subscription_id=subscription.subscription_id,
            sub_id=subscription.sub_id,

            emi_number=emi_number,
            emi_amount=emi_amount,
            currency=currency,
            grand_total_inr=grand_total_inr,
            grand_total_currency=grand_total_currency,

            due_date=due_date,

            release_resume_credits=release_resume,
            release_job_post_credits=release_job_posts,
            release_login_credits=release_logins
        )

        db.add(emi)
        counter += 1
                
#----------------------------------------------------------------
def ensure_emi_schedule(db: Session, subscription):

    # existing = db.query(EMIData).filter(
    #     EMIData.subscription_id == subscription.subscription_id
    # ).first()

    # if existing:
    #     return
    
    count = db.query(EMIData).filter(
        EMIData.subscription_id == subscription.subscription_id
    ).count()

    if count > 0:
        return

    policy = resolve_emi_policy(
        db,
        subscription.subscription_id,
        subscription.plan_id
    )

    installments = policy.installments_json.get("installments")

    if not installments:
        raise HTTPException(
            status_code=400,
            detail="Invalid EMI policy structure."
        )
    generate_emi_schedule(db, subscription, policy, installments)
    # generate_emi_schedule(db, subscription, installments)        
    db.commit()

#-------------------- EMI VALIDATION --------------------

def _validate_emi_payment(db: Session, subscription_id: str, payload):

    if payload.emi_number is None:
        raise HTTPException(
            status_code=400,
            detail="emi_number is required for EMI payment."
        )

    emi = db.query(EMIData).filter(
        EMIData.subscription_id == subscription_id,
        EMIData.emi_number == payload.emi_number
    ).first()

    if not emi:
        raise HTTPException(
            status_code=404,
            detail=f"EMI installment {payload.emi_number} not found."
        )

    # NEW SAFETY CHECK
    if emi.payment_id:
        raise HTTPException(
            status_code=400,
            detail=f"Payment already exists for EMI installment {payload.emi_number}."
        )

    if emi.emi_status == "PAID":
        raise HTTPException(
            status_code=400,
            detail=f"EMI installment {payload.emi_number} already paid."
        )

    if payload.paid_amount != emi.emi_amount:
        raise HTTPException(
            status_code=400,
            detail=f"Incorrect EMI amount. Expected {emi.emi_amount}."
        )

    return emi

#--------------- CREDIT RELEASE -------------------------------
def _release_emi_credits(db: Session, subscription, emi):

    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()

    if not credits:

        credits = Credits(
            credits_id=f"CR{subscription.subscription_id}",
            subscription_id=subscription.subscription_id,
            sub_id=subscription.sub_id,
            plan_id=subscription.plan_id,

            total_resume_credits=0,
            used_resume_credits=0,

            total_job_post_credits=0,
            used_job_post_credits=0,

            total_login_credits=0,
            used_login_credits=0
        )
        db.add(credits)

    credits.total_resume_credits = credits.total_resume_credits or 0
    credits.total_job_post_credits = credits.total_job_post_credits or 0
    credits.total_login_credits = credits.total_login_credits or 0    

    credits.total_resume_credits += emi.release_resume_credits
    credits.total_job_post_credits += emi.release_job_post_credits
    credits.total_login_credits += emi.release_login_credits
    
    log_credit_history(
    db,
    subscription,
    credit_type="resume",
    action_type="EMI_CREDITS_RELEASE",
    credit_change=emi.release_resume_credits
   )

    log_credit_history(
        db,
        subscription,
        credit_type="job_posts",
        action_type="EMI_CREDITS_RELEASE",
        credit_change=emi.release_job_post_credits
    )

    log_credit_history(
        db,
        subscription,
        credit_type="logins",
        action_type="EMI_CREDITS_RELEASE",
        credit_change=emi.release_login_credits
    )

#-------------VERIFY RAZORPAY PAYMENT ------------------
@router.post("/verify")
async def verify_payment(
    payload: RazorpayVerifyRequest,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    # 1Get subscription
    subscription = db.query(Subscription).filter(
        Subscription.subscription_id == payload.subscription_id
    ).first()

    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found." )

    tax_snapshot = subscription.tax_snapshot_json
    subtotal = Decimal(str(tax_snapshot["subtotal"]))
    cgst_percentage = Decimal(str(tax_snapshot["cgst_percentage"]))
    cgst_amount = Decimal(str(tax_snapshot["cgst_amount"]))
    sgst_percentage = Decimal(str(tax_snapshot["sgst_percentage"]))
    sgst_amount = Decimal(str(tax_snapshot["sgst_amount"]))
    total_tax = Decimal(str(tax_snapshot["total_tax"]))
    grand_total = Decimal(str(tax_snapshot["grand_total"]))


    if subscription.payment_type != "PREPAID":
        raise HTTPException(
            status_code=400,
            detail="This subscription is configured for EMI payments."
        )
    
    # Prevent duplicate payment processing
    existing_payment = db.query(Payment).filter(
        Payment.razorpay_payment_id == payload.razorpay_payment_id
    ).first()

    if existing_payment:
        raise HTTPException(
            status_code=400,
            detail="Payment already processed."
        )    
    
    if payload.razorpay_order_id is None:
        raise HTTPException(
            status_code=400,
            detail="Missing Razorpay order ID."
        )
    
    # Validate correct order
    if subscription.razorpay_order_id != payload.razorpay_order_id:
        raise HTTPException(
            status_code=400,
            detail="Invalid Razorpay order for this subscription."
        )

    # # Verify Razorpay signature
    # verify_razorpay_payment(
    #     payload.razorpay_order_id,
    #     payload.razorpay_payment_id,
    #     payload.razorpay_signature
    # )

    # Verify Razorpay signature
    try:

        verify_razorpay_payment(
            payload.razorpay_order_id,
            payload.razorpay_payment_id,
            payload.razorpay_signature
        )

    except Exception:

        await notify_user(
                db=db,
                background_tasks=background_tasks,
                sub_id=subscription.sub_id,
                scenario="SUBSCRIPTION_PAYMENT_FAILED",
                message=f"Payment failed for subscription {subscription.subscription_id}. Please retry.",
                email_subject="Subscription Payment Failed",
                email_body=f"""
        Dear Customer,

        Your payment attempt for subscription {subscription.subscription_id} has failed.

        Please retry the payment.

        Regards,
        Subscription Billing Team
        """,
                http_url="/subscriptions/view/Subscriptions"
            )

        raise HTTPException(
            status_code=400,
            detail="Payment verification failed."
        )

    # Create payment record
    payment = Payment(

        payment_id=_generate_next_payment_id(db),
        subscription_id=payload.subscription_id,

        # paid_amount=subscription.calculated_price,
        # currency="INR",
        ###########################################################
        # paid_amount=subscription.calculated_price,
        # currency=subscription.currency,

        # paid_amount = subscription.converted_currency_amount ,
        paid_amount = grand_total,
        # currency = subscription.currency ,
        currency = subscription.currency or "INR",
        payment_type=subscription.payment_type,

        gateway_name="RAZORPAY",

        razorpay_order_id=payload.razorpay_order_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,

        transaction_id=payload.razorpay_payment_id,

            # -------- GST SNAPSHOT --------
        subscription_subtotal_inr=subtotal,

        cgst_percentage=cgst_percentage,
        cgst_amount_inr=cgst_amount,

        sgst_percentage=sgst_percentage,
        sgst_amount_inr=sgst_amount,

        total_tax_inr=total_tax,


        payment_status=PaymentStatus.SUCCESS,
        payment_date=datetime.utcnow()
    )

    db.add(payment)

    # Activate subscription
    subscription.subscription_status = SubscriptionStatus.SUBSCRIPTION_PAID

    #Allocate full credits for prepaid
    credits = db.query(Credits).filter(
        Credits.subscription_id == subscription.subscription_id
    ).first()

    if not credits:

        credits = Credits(
            credits_id=f"CR{subscription.subscription_id}",

            subscription_id=subscription.subscription_id,
            sub_id=subscription.sub_id,
            plan_id=subscription.plan_id,

            total_resume_credits=subscription.selected_resume_credits,
            used_resume_credits=0,

            total_job_post_credits=subscription.selected_job_post_credits,
            used_job_post_credits=0,

            total_login_credits=subscription.selected_login_credits,
            used_login_credits=0
        )

        db.add(credits)

        # ---------------- HISTORY LOGGING ----------------
        log_credit_history(
            db,
            subscription,
            credit_type="resume",
            action_type="PREPAID_CREDITS_RELEASED",
            credit_change=subscription.selected_resume_credits
        )

        log_credit_history(
            db,
            subscription,
            credit_type="job_posts",
            action_type="PREPAID_CREDITS_RELEASED",
            credit_change=subscription.selected_job_post_credits
        )

        log_credit_history(
            db,
            subscription,
            credit_type="logins",
            action_type="PREPAID_CREDITS_RELEASED",
            credit_change=subscription.selected_login_credits
        )

    db.commit()
    db.refresh(payment)

    await notify_user(

                db=db,
                background_tasks=background_tasks,
                sub_id=subscription.sub_id,
                scenario="SUBSCRIPTION_PAYMENT_SUCCESS",
                message=f"Payment successful for subscription {subscription.subscription_id}. Your credits are now active.",
                email_subject="Subscription Payment Successful",
                email_body=f"""

            Dear Customer,

            Your payment has been successfully processed.

            Subscription ID : {subscription.subscription_id}
            Payment ID : {payment.payment_id}

            Amount Paid : {payment.paid_amount} {payment.currency}
            Payment Date : {payment.payment_date.strftime('%d-%b-%Y %H:%M')}

            Your subscription is now Subscription_paid and credits have been allocated.

            Credits Allocated
            Resume Credits : {subscription.selected_resume_credits}
            Job Post Credits : {subscription.selected_job_post_credits}
            Login Credits : {subscription.selected_login_credits}

            Thank you for choosing our services.

            Regards,
            Subscription Billing Team
            """,
                http_url="/subscriptions/view/Subscriptions"
            )
    
    admin_users = get_admin_sub_ids(db)
    await notify_admins(
                db=db,
                background_tasks=background_tasks,
                admin_sub_ids=admin_users,
                scenario="PAYMENT_RECEIVED",
                message=f"Payment received for subscription {subscription.subscription_id}. Amount: {payment.paid_amount} {payment.currency}.",
                http_url="/subscriptions/view/Subscriptions"
            )

    return {
        "message": "Payment verified successfully.",
        "subscription_status": subscription.subscription_status
    }




@router.post("/emi/create-order")
async def create_emi_order(
    subscription_id: str, 
    emi_number: int, 
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)):
    

    subscription = _get_subscription(db, subscription_id)

    if not subscription.plan.is_emi_allowed:
        raise HTTPException(
            status_code=400,
            detail="EMI is not allowed for this plan."
        )
    
    if subscription.payment_type != "EMI":
        raise HTTPException(
            status_code=400,
            detail="This subscription is not configured for EMI payments."
        )


    ensure_emi_schedule(db, subscription)

    emi = db.query(EMIData).filter(
        EMIData.subscription_id == subscription_id,
        EMIData.emi_number == emi_number
    ).first()

    # ---------------- EMI ORDER SEQUENCE VALIDATION ----------------
    if emi_number > 1:

        previous_emi = db.query(EMIData).filter(
            EMIData.subscription_id == subscription_id,
            EMIData.emi_number == emi_number - 1
        ).first()

        if not previous_emi:
            raise HTTPException(
                status_code=400,
                detail=f"Previous EMI installment {emi_number-1} not found."
            )

        # Prevent skipping order creation sequence
        if not previous_emi.razorpay_order_id:
            raise HTTPException(
                status_code=400,
                detail=f"Create order for EMI {emi_number-1} and Please complete payment for EMI {emi_number-1} , before creating EMI {emi_number}."
            )

    if not emi:
        raise HTTPException(404, "EMI installment not found.")

    if emi.razorpay_order_id:
        # return {
        #     "razorpay_order_id": emi.razorpay_order_id,
        #     "amount": int(emi.emi_amount * 100),
        #     "currency": "INR"
        # }
        #####################################################
        return {
            "razorpay_order_id": emi.razorpay_order_id,
            "amount": int(Decimal(emi.emi_amount) * 100),
            "currency": subscription.currency
        }

    if emi.emi_status == "PAID":
        raise HTTPException(400, "EMI already paid.")

    # order = create_razorpay_order(
    #     amount=float(emi.emi_amount),
    #     receipt=f"{subscription_id}_EMI_{emi_number}"
    # )
    #########################################################
    order = create_razorpay_order(
        amount=float(emi.emi_amount),
        currency=subscription.currency,
        receipt=f"{subscription_id}_EMI_{emi_number}"
    )

    emi.razorpay_order_id = order["id"]
    emi.payment_attempts += 1

    db.commit()

    await notify_user(
            db=db,
            background_tasks=background_tasks,
            sub_id=subscription.sub_id,
            scenario="EMI_ORDER_CREATED",
            message=f"EMI installments and {emi.emi_number} order created for subscription {subscription.subscription_id}. Please proceed with payment.",
            email_subject="EMI installments Scheduled and EMI Payment Order Created",
            email_body=f"""

        Dear Customer,

        Your EMI installments Scheduled  And EMI payment order has been created.

        Subscription ID : {subscription.subscription_id}
        EMI Number : {emi.emi_number}

        Amount Payable : {emi.emi_amount} {subscription.currency}
        Due Date : {emi.due_date.strftime('%d-%b-%Y')}

        Please proceed with payment.

        Regards,
        Subscription Billing Team
        """,
            http_url="/subscriptions/view/Subscriptions"
        ) 
       
    admin_users = get_admin_sub_ids(db)
    await notify_admins(
            db=db,
            background_tasks=background_tasks,
            admin_sub_ids=admin_users,
            scenario="EMI_ORDER_GENERATED",
            message=f"EMI order created for subscription {subscription.subscription_id} (EMI {emi.emi_number}).",
            http_url="/subscriptions/view/Subscriptions"
        )

    return {
        "razorpay_order_id": order["id"],
        "amount": order["amount"],
        "currency": order["currency"]
    }


@router.post("/emi/verify")
async def verify_emi_payment(
    payload: RazorpayVerifyRequest, 
    emi_number: int,
    background_tasks: BackgroundTasks,
    current_user:Annotated[str, Depends(validate_current_role(["SUPER_ADMIN","recruiter",  "creator", "accountent", "it admin"]))],
    db: Session = Depends(get_db)
):

    subscription = _get_subscription(db, payload.subscription_id)

    tax_snapshot = subscription.tax_snapshot_json

    subtotal = Decimal(str(tax_snapshot["subtotal"]))
    cgst_percentage = Decimal(str(tax_snapshot["cgst_percentage"]))
    cgst_amount = Decimal(str(tax_snapshot["cgst_amount"]))
    sgst_percentage = Decimal(str(tax_snapshot["sgst_percentage"]))
    sgst_amount = Decimal(str(tax_snapshot["sgst_amount"]))
    total_tax = Decimal(str(tax_snapshot["total_tax"]))


    emi = db.query(EMIData).filter(
        EMIData.subscription_id == payload.subscription_id,
        EMIData.emi_number == emi_number
    ).first()

    # ---------------- EMI PAYMENT SEQUENCE VALIDATION ----------------
    if emi_number > 1:

        previous_emi = db.query(EMIData).filter(
            EMIData.subscription_id == payload.subscription_id,
            EMIData.emi_number == emi_number - 1
        ).first()

        if previous_emi and previous_emi.emi_status != "PAID":
            raise HTTPException(
                status_code=400,
                detail=f"Please complete payment for EMI {emi_number-1} before paying EMI {emi_number}."
            )

    if not emi:
        raise HTTPException(404, "EMI installment not found.")

    #Check correct Razorpay order
    if emi.razorpay_order_id != payload.razorpay_order_id:
        raise HTTPException(
            status_code=400,
            detail="Invalid Razorpay order ID for this EMI."
        )

    #Prevent duplicate EMI payment
    if emi.emi_status == "PAID":
        raise HTTPException(
            status_code=400,
            detail="This EMI installment is already paid."
        )

    # Prevent duplicate Razorpay payment processing
    existing_payment = db.query(Payment).filter(
        Payment.razorpay_payment_id == payload.razorpay_payment_id
    ).first()

    if existing_payment:
        raise HTTPException(
            status_code=400,
            detail="Payment already processed."
        )

    # # Verify Razorpay signature
    # verify_razorpay_payment(
    #     payload.razorpay_order_id,
    #     payload.razorpay_payment_id,
    #     payload.razorpay_signature
    # )

    try:

        verify_razorpay_payment(
            payload.razorpay_order_id,
            payload.razorpay_payment_id,
            payload.razorpay_signature
        )

    except Exception:

        await notify_user(
            db=db,
            background_tasks=background_tasks,
            sub_id=subscription.sub_id,
            scenario="EMI_PAYMENT_FAILED",
            message=f"EMI payment failed for subscription {subscription.subscription_id} (Installment {emi.emi_number}). Please retry.",
            email_subject="EMI Payment Failed",
            email_body=f"""
    Dear Customer,

    Your EMI payment attempt has failed.

    Subscription ID : {subscription.subscription_id}
    EMI Number : {emi.emi_number}

    Please retry the payment.

    Regards,
    Subscription Billing Team
    """,
            http_url="/subscriptions/view/Subscriptions"
        )

        admin_users = get_admin_sub_ids(db)

        await notify_admins(
            db=db,
            background_tasks=background_tasks,
            admin_sub_ids=admin_users,
            scenario="EMI_PAYMENT_FAILED",
            message=f"EMI payment failed for subscription {subscription.subscription_id} (EMI {emi.emi_number}).",
            http_url="/subscriptions/view/Subscriptions"
        )

        raise HTTPException(
            status_code=400,
            detail="EMI payment verification failed."
        )

    # Create payment record
    payment = Payment(
        payment_id=_generate_next_payment_id(db),

        subscription_id=subscription.subscription_id,

        paid_amount=emi.emi_amount,
        # currency="INR",
        ############################################################
        # currency=subscription.currency,
        currency = subscription.currency or "INR",

        payment_type=PaymentType.EMI,
        emi_number=emi.emi_number,

        gateway_name="RAZORPAY",

        razorpay_order_id=payload.razorpay_order_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,

        transaction_id=payload.razorpay_payment_id,

        # -------- GST SNAPSHOT --------
        subscription_subtotal_inr=subtotal,

        cgst_percentage=cgst_percentage,
        cgst_amount_inr=cgst_amount,

        sgst_percentage=sgst_percentage,
        sgst_amount_inr=sgst_amount,

        total_tax_inr=total_tax,

        payment_status=PaymentStatus.SUCCESS,
        payment_date=datetime.utcnow()
    )

    db.add(payment)

    # Update EMI record
    emi.payment_id = payment.payment_id
    emi.paid_amount = emi.emi_amount
    emi.paid_date = datetime.utcnow()
    emi.emi_status = "PAID"

    #  Activate subscription if first EMI
    if subscription.subscription_status == SubscriptionStatus.PENDING:
        subscription.subscription_status = SubscriptionStatus.SUBSCRIPTION_PAID

    # Release credits
    _release_emi_credits(db, subscription, emi)

    db.commit()

    await notify_user(
                db=db,
                background_tasks=background_tasks,
                sub_id=subscription.sub_id,
                scenario="EMI_PAYMENT_SUCCESS",
                message=f"EMI installment {emi.emi_number} payment successful for subscription {subscription.subscription_id}. Credits have been added to your account.",
                email_subject="EMI Payment Successful",
                email_body=f"""
            Dear Customer,

            Your EMI payment has been successfully processed.

            Subscription ID : {subscription.subscription_id}
            EMI Number : {emi.emi_number}

            Amount Paid : {emi.emi_amount} {subscription.currency}
            Payment Date : {emi.paid_date.strftime('%d-%b-%Y %H:%M')}

            Credits Released
            Resume Credits : {emi.release_resume_credits}
            Job Post Credits : {emi.release_job_post_credits}
            Login Credits : {emi.release_login_credits}

            Regards,
            Subscription Billing Team
            """,
                http_url="/subscriptions/view/Subscriptions"
            )
    admin_users = get_admin_sub_ids(db)    
    await notify_admins(
            db=db,
            admin_sub_ids=admin_users,
            scenario="EMI_PAYMENT_RECEIVED",
            message=f"EMI payment received for subscription {subscription.subscription_id} (EMI {emi.emi_number}).",
            http_url="/subscriptions/view/Subscriptions"
        )
    
    return {
        "message": "EMI payment verified successfully"
    }   



@router.get("/my-history/{subscription_id}")
def get_my_payment_history(
    subscription_id: str,
    current_user: Annotated[
        str,
        Depends(validate_current_role([
            "candidate",
            "tenant",
            "recruiter",
            "franchise"
        ]))
    ],
    db: Session = Depends(get_db)
):

    subscription = db.query(Subscription).filter(
        Subscription.subscription_id == subscription_id
    ).first()

    if not subscription:
        raise HTTPException(
            status_code=404,
            detail="Subscription not found."
        )

    # Ensure user owns this subscription
    if subscription.sub_id != current_user:
        raise HTTPException(
            status_code=403,
            detail="You are not allowed to view this subscription payments."
        )

    payments = db.query(Payment).filter(
        Payment.subscription_id == subscription_id
    ).order_by(Payment.payment_date.desc()).all()

    return payments


@router.get("/admin/history")
def admin_payment_history(
    current_user: Annotated[str, Depends(validate_current_role([
            "SUPER_ADMIN", "accounting_admin",  "it_admin", "creator" ])) ],
    subscription_id: str | None = None,
    payment_type: PaymentType | None = None,
    payment_status: PaymentStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db)
):

    query = db.query(Payment)

    if subscription_id:
        query = query.filter(Payment.subscription_id == subscription_id)

    if payment_type:
        query = query.filter(Payment.payment_type == payment_type)

    if payment_status:
        query = query.filter(Payment.payment_status == payment_status)

    if date_from:
        query = query.filter(Payment.payment_date >= date_from)

    if date_to:
        query = query.filter(Payment.payment_date <= date_to)

    payments = query.order_by(
        Payment.payment_date.desc()
    ).all()

    return payments


@router.get("/emi/schedule/{subscription_id}")
def get_emi_schedule(
    subscription_id: str,

    current_user: Annotated[
        str,
        Depends(validate_current_role([
            "candidate",
            "tenant",
            "recruiter",
            "franchise",
            "SUPER_ADMIN",
            "accounting_admin",
            "it_admin",
            "creator"
        ]))
    ],

    db: Session = Depends(get_db)
):

    subscription = db.query(Subscription).filter(
        Subscription.subscription_id == subscription_id
    ).first()

    if not subscription:
        raise HTTPException(
            status_code=404,
            detail="Subscription not found."
        )

    # User restriction
    admin_roles = ["SUPER_ADMIN", "accounting_admin", "it_admin", "creator"]

    if current_user not in admin_roles:

        if subscription.sub_id != current_user:
            raise HTTPException(
                status_code=403,
                detail="You are not allowed to view this EMI schedule."
            )

    emis = db.query(EMIData).filter(
        EMIData.subscription_id == subscription_id
    ).order_by(EMIData.emi_number).all()

    return emis

