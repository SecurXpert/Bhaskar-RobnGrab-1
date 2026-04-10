#app/services/razorpay_service.py

from app.services.razorpay_config import get_razorpay_client
from fastapi import HTTPException
from dotenv import load_dotenv
import razorpay
import os

load_dotenv()

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")

def get_razorpay_client():
    """
    Returns initialized Razorpay client
    """
    return razorpay.Client(
        auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))


def create_razorpay_order(amount: float, currency: str = "INR", receipt: str = None, inr_equivalent: float = None):

    # ---------------------------
    # REALISTIC PAYMENT LIMITS
    # ---------------------------
    MIN_PAYMENT_AMOUNT = 1              # ₹1
    MAX_GATEWAY_AMOUNT = 2500000        # ₹25,00,000 (safe practical limit)

    # Use INR equivalent for validation if provided, otherwise assume amount is in INR
    validation_amount = inr_equivalent if inr_equivalent is not None else amount

    # Minimum validation
    if validation_amount < MIN_PAYMENT_AMOUNT:
        currency_symbol = "₹" if currency == "INR" else f"{currency} "
        raise HTTPException(
            status_code=400,
            detail=(
                f"Payment amount {currency_symbol}{amount:,.2f} is below the minimum allowed "
                f"payment amount ₹{MIN_PAYMENT_AMOUNT}."
            )
        )

    # Maximum validation
    if validation_amount > MAX_GATEWAY_AMOUNT:
        currency_symbol = "₹" if currency == "INR" else f"{currency} "
        raise HTTPException(
            status_code=400,
            detail=(
                f"Subscription amount {currency_symbol}{amount:,.2f} exceeds the allowed "
                f"payment limit ₹{MAX_GATEWAY_AMOUNT:,.2f}. "
                "Please reduce the credits or choose EMI payment option."
            )
        )

    client = get_razorpay_client()

    try:
        order = client.order.create({
            "amount": int(amount * 100),   # convert rupees → paise
            "currency": currency,
            "receipt": receipt,
            "payment_capture": 1
        })

        return order

    except razorpay.errors.BadRequestError as e:

        error_message = str(e)

        if "maximum amount allowed" in error_message.lower():

            currency_symbol = "₹" if currency == "INR" else f"{currency} "
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Payment amount {currency_symbol}{amount:,.2f} exceeds Razorpay transaction limit. "
                    "Please reduce the amount or choose EMI payment option."
                )
            )

        raise HTTPException(
            status_code=400,
            detail=f"Razorpay rejected the payment request: {error_message}"
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=f"Unexpected payment gateway error: {str(e)}"
        )


# def create_razorpay_order(amount: float, currency: str = "INR", receipt: str = None):
#     """
#     Create Razorpay order
#     Razorpay expects amount in paise
#     """

#     client = get_razorpay_client()

#     try:
#         order = client.order.create({
#             "amount": int(amount * 100),  # convert to paise
#             "currency": currency,
#             "receipt": receipt,
#             "payment_capture": 1
#         })

#         return order

#     except Exception as e:
#         raise HTTPException(
#             status_code=500,
#             detail=f"Failed to create Razorpay order: {str(e)}"
#         )


def verify_razorpay_payment(order_id: str, payment_id: str, signature: str):
    """
    Verify Razorpay payment signature
    """

    client = get_razorpay_client()

    try:
        client.utility.verify_payment_signature({
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature
        })

        return True

    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Payment verification failed."
        )