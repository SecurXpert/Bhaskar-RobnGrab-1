#app/schemas/schemas.py

from pydantic import BaseModel, Field, ValidationInfo , field_validator, model_validator
from typing import Optional, Dict, Any , List
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

class AccountStatusEnum(str, Enum):
    REGISTERED = "REGISTERED"
    SUBSCRIPTION_PAID = "SUBSCRIPTION_PAID" #purchased plan
    DOCUMENT_PENDING = "DOCUMENT_PENDING"
    SUBSCRIPTION_ACTIVE = "SUBSCRIPTION_ACTIVE" #subscription verified
    ACCOUNT_ACTIVE = "ACCOUNT_ACTIVE" #after account creation
    REJECTED = "REJECTED"
    SUSPENDED = "SUSPENDED"
    EXPIRED = "EXPIRED"
    DELETION_REQUESTED = "DELETION_REQUESTED"
    DELETED = "DELETED"  # Soft deleted


class AccountStatusActionEnum(str, Enum):
    ACTIVATE = "activate"
    DEACTIVATE = "deactivate"

class EntityTypeEnum(str, Enum):
    TENANT = "TENANT"
    FRANCHISE = "FRANCHISE"

class TenantTypeEnum(str, Enum):
    COMPANY = "COMPANY"
    FREELANCER = "FREELANCER"

class FranchiseTypeEnum(str, Enum):
    COMPANY = "COMPANY"
    FREELANCER = "FREELANCER"

class DocumentStatusEnum(str, Enum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REFER_BACK = "REFER_BACK"
    REJECTED = "REJECTED"

class DocumentReviewAction(str, Enum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    REFER_BACK = "REFER_BACK"    

#---------------------------------------------------------
class CreditType(str, Enum):
    resume = "resume"
    job_posts = "job_posts"
    logins = "logins"

class SubscriptionStatus(str, Enum):
    PENDING = "PENDING"
    SUBSCRIPTION_PAID = "SUBSCRIPTION_PAID" # AFTER PAYMENT SUCCESS
    ACCOUNT_ACTIVE = "ACCOUNT_ACTIVE"   #after account creation 
    # ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    SUSPENDED = "SUSPENDED"

class PaymentType(str, Enum):
    PREPAID = "PREPAID"
    EMI = "EMI"

class PaymentStatus(str, Enum):
    # INITIATED = "INITIATED"
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

class EMIStatus(str, Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    OVERDUE = "OVERDUE"

class RecruiterStatusEnum(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DELETED = "DELETED"

class PlanTypeEnum(str, Enum):
    FIXED = "FIXED"
    STRUCTURED = "STRUCTURED"
    CUSTOM = "CUSTOM"


# ---------- PLAN SCHEMAS ---------------------

class CreditStructure(BaseModel):
    resume: List[int]
    job_posts: List[int]
    logins: List[int]

    @model_validator(mode="before")
    @classmethod
    def validate_required_keys(cls, values):
        if not isinstance(values, dict):
            raise ValueError("Invalid credit_structure format.")

        required_keys = {"resume", "job_posts", "logins"}

        if set(values.keys()) != required_keys:
            raise ValueError(
                "credit_structure must contain resume, job_posts, and logins."
            )

        return values

    @field_validator("resume", "job_posts", "logins")
    @classmethod
    def validate_credit_values(cls, values, info: ValidationInfo):
        field_name = info.field_name

        if not values:
            raise ValueError(f"{field_name} must not be empty.")

        if any(v < 0 for v in values):
            raise ValueError(f"{field_name} cannot contain negative numbers.")

        if len(values) != len(set(values)):
            raise ValueError(f"{field_name} contains duplicate values.")

        return sorted(values)


# class PlanBase(BaseModel):
#     plan_name: str
#     validity_days: int
#     credit_structure: CreditStructure

#     is_emi_allowed: bool = True
#     is_self_purchase: bool = True
#     is_active: bool = True

class PlanBase(BaseModel):

    plan_name: str
    validity_days: int
    plan_type: PlanTypeEnum = PlanTypeEnum.STRUCTURED
    credit_structure: Optional[CreditStructure] = None
    fixed_price_inr: Optional[Decimal] = None
    is_emi_allowed: bool = True
    is_self_purchase: bool = True
    is_active: bool = True

    @model_validator(mode="after")
    def validate_plan_fields(self):

        # FIXED PLAN
        if self.plan_type == PlanTypeEnum.FIXED:

            if self.fixed_price_inr is None:
                raise ValueError("fixed_price_inr is required for FIXED plans.")

            if self.credit_structure is None:
                raise ValueError("credit_structure is required for FIXED plans.")

        # STRUCTURED PLAN
        elif self.plan_type == PlanTypeEnum.STRUCTURED:

            if self.credit_structure is None:
                raise ValueError("credit_structure is required for STRUCTURED plans.")

            if self.fixed_price_inr is not None:
                raise ValueError("fixed_price_inr is not allowed for STRUCTURED plans.")

        # CUSTOM PLAN
        elif self.plan_type == PlanTypeEnum.CUSTOM:

            if self.fixed_price_inr is not None:
                raise ValueError("fixed_price_inr is not allowed for CUSTOM plans.")

        return self

class PlanCreate(PlanBase):
    pass

class PlanUpdate(BaseModel):

    plan_name: Optional[str] = None
    validity_days: Optional[int] = None
    # plan_type: Optional[PlanTypeEnum] = None
    credit_structure: Optional[CreditStructure] = None
    fixed_price_inr: Optional[Decimal] = None
    is_emi_allowed: Optional[bool] = None
    is_self_purchase: Optional[bool] = None
    is_active: Optional[bool] = None


class PlanOut(PlanBase):
    plan_id: str
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

# class PlanUpdate(BaseModel):
#     plan_name: Optional[str] = None
#     validity_days: Optional[int] = None
#     credit_structure: Optional[CreditStructure] = None
#     is_emi_allowed: Optional[bool] = None
#     is_self_purchase: Optional[bool] = None
#     is_active: Optional[bool] = None


#------------CREDIT PRICING -----------------------

class CreditPricingBase(BaseModel):
    plan_id: Optional[str] = None
    credit_type: CreditType
    # credit_type: str = Field( ...,
    #     example="resume or logins or job_posts",
    #     description="Must be one of: resume, job_posts, logins"
    # )

    rate_per_credit: Decimal
    effective_from: date
    effective_to: Optional[date] = None
    is_active: bool = True
    description: Optional[str]

    @model_validator(mode="after")
    def validate_dates(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be greater than or equal to effective_from.")
        return self

    @field_validator("rate_per_credit")
    @classmethod
    def validate_rate(cls, v):
        if v <= 0:
            raise ValueError("rate_per_credit must be greater than 0.")
        return v


class CreditPricingCreate(CreditPricingBase):
    pass

class CreditPricingUpdate(BaseModel):
    rate_per_credit: Optional[Decimal] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None
    is_active: Optional[bool] = None
    description: Optional[str] = None

    @field_validator("rate_per_credit")
    @classmethod
    def validate_rate(cls, v):
        # For partial update → only validate if provided
        if v is not None and v <= 0:
            raise ValueError("rate_per_credit must be greater than 0.")
        return v

    @model_validator(mode="after")
    def validate_dates(self):
        # Only validate if both are provided
        if self.effective_from and self.effective_to:
            if self.effective_to < self.effective_from:
                raise ValueError("effective_to must be greater than or equal to effective_from.")
        return self

class CreditPricingOut(CreditPricingBase):
    pricing_id: str
    # created_by: str
    # updated_by: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


#---------------SUBSCRIPTION ------------

class CustomSubscriptionPreview(BaseModel):

    sub_id: str
    resume_credits: int = 0
    job_post_credits: int = 0
    login_credits: int = 0
    currency: Optional[str] = "INR"

class SubscriptionBase(BaseModel):
    sub_id: Optional[str] # remove field while authentication integrated
    plan_id: str
    
    selected_resume_credits: Optional[int] = None
    selected_job_post_credits: Optional[int] = None
    selected_login_credits: Optional[int] = None

    # selected_resume_credits: int
    # selected_job_post_credits: int
    # selected_login_credits: int
    # currency: Optional[str] = "INR"

    

class SubscriptionCreate(SubscriptionBase):
    payment_type: Optional[PaymentType] = None
    currency: Optional[str] = "INR"


class AdminSubscriptionCreate(SubscriptionBase):
    # sub_id: str # uncomment while authentication integrated
    # total_price: Decimal
    total_price_inr: Decimal
    payment_type: Optional[PaymentType] = None
    currency: Optional[str] = "INR"

class CustomSubscriptionCreate(BaseModel):
    sub_id: str
    resume_credits: int
    job_post_credits: int
    login_credits: int
    payment_type: PaymentType
    currency: Optional[str] = "INR"    

class SubscriptionOut(BaseModel):
    subscription_id: str
    sub_id: str
    plan_id: str
    selected_resume_credits: int
    selected_job_post_credits: int
    selected_login_credits: int
    # calculated_price: Decimal
    calculated_price_inr: Decimal
    converted_currency_amount: Decimal
    payment_type: Optional[PaymentType] = None
    currency: str

    price_breakdown_json: Dict[str, Any] = Field(
        ...,
        example={
            "resume": {"credits": 33, "rate": 1, "amount": 33},
            "job_posts": {"credits": 110, "rate": 1, "amount": 110},
            "logins": {"credits": 5, "rate": 1, "amount": 5},
            "total": 148
        },
        description="Snapshot of calculated pricing at time of purchase"
    ) 

    tax_snapshot_json: Optional[Dict[str, Any]] = None

    plan_start_date: date
    plan_end_date: date
    subscription_status: SubscriptionStatus
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


#--------------PAYMENT-------------------

class PaymentBase(BaseModel):
    subscription_id: str
    # sub_id: str

    paid_amount: Decimal
    currency: str = Field(..., example="INR or USD or KWD ..etc")
    # payment_type: PaymentType = Field(..., example="PREPAID")
    # payment_type: str = Field(..., example="PREPAID")
    payment_mode: Optional[str] = Field(None, example="UPI")
    emi_number: Optional[int] = None

class PaymentCreate(PaymentBase):
    pass

class PaymentOut(PaymentBase):

    payment_id: str
    payment_status: PaymentStatus
    gateway_name: Optional[str]
    razorpay_order_id: Optional[str]
    razorpay_payment_id: Optional[str]
    razorpay_signature: Optional[str]
    transaction_id: Optional[str]
    gateway_response: Optional[Dict[str, Any]]
    payment_date: Optional[datetime]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class TaxBase(BaseModel):

    tax_name: str
    cgst_percentage: Decimal
    sgst_percentage: Decimal

    year: Optional[int] = None

    effective_from: date
    effective_to: Optional[date] = None

    description: Optional[str] = None
    is_active: bool = True


class TaxCreate(TaxBase):
    pass


class TaxUpdate(BaseModel):

    tax_name: Optional[str] = None
    cgst_percentage: Optional[Decimal] = None
    sgst_percentage: Optional[Decimal] = None

    year: Optional[int] = None

    effective_from: Optional[date] = None
    effective_to: Optional[date] = None

    description: Optional[str] = None
    is_active: Optional[bool] = None


class TaxOut(TaxBase):

    tax_id: str
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True



#---------------EMI POLICY ------------------
class EMIPolicyBase(BaseModel):
    subscription_id: Optional[str] = None
    plan_id: Optional[str] = None
    installments_json: Dict[str, Any] = Field(
        ...,
        example={
            "installments": [
                {
                    "emi_number": 1,
                    "percentage": 50
                },
                {
                    "emi_number": 2,
                    "percentage": 25
                },
                {
                    "emi_number": 3,
                    "percentage": 25
                }
            ]
        },
        description="EMI installment structure defining payment percentage for each installment"
    )

    emi_gap_days: int = 30
    is_active: bool = True


class EMIPolicyCreate(EMIPolicyBase):
    pass

class EMIPolicyUpdate(BaseModel):
    installments_json: Optional[Dict[str, Any]] = None
    emi_gap_days: Optional[int] = None
    is_active: Optional[bool] = None

class EMIPolicyOut(EMIPolicyBase):
    emi_policy_id: str
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


# ----------EMI DATA-------------------

class EMIDataOut(BaseModel):
    emi_id: str
    subscription_id: str
    sub_id: str
    emi_number: int
    emi_amount: Decimal 
    currency: Optional[str] = None
    grand_total_inr: Optional[Decimal] = None
    grand_total_currency: Optional[Decimal] = None
    due_date: date
    razorpay_order_id: Optional[str]
    payment_attempts: Optional[int]
    payment_id: Optional[str]
    paid_amount: Optional[Decimal]
    paid_date: Optional[datetime]
    emi_status: EMIStatus
    next_emi_date: Optional[date]
    next_emi_amount: Optional[Decimal]

    poc_details: Optional[Dict[str, Any]] = Field(
        None,
        example={
            "name": "person name",
            "contact_number": "+91XXXXXXXXXX"
        }
    )

    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True

#----------- CREDITS ----------------

class CreditsOut(BaseModel):
    credits_id: str
    subscription_id: str
    sub_id: str
    plan_id: str

    total_resume_credits: int
    used_resume_credits: int

    total_job_post_credits: int
    used_job_post_credits: int

    total_login_credits: int
    used_login_credits: int

    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


#------------------------------------------------------------------

class RazorpayVerifyRequest(BaseModel):
    subscription_id: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


# -------------------- CREDITS HISTORY --------------------
class CreditsHistoryFilter(BaseModel):
    credit_type: Optional[str] = None
    action_type: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

class CreditsHistoryOut(BaseModel):
    history_id: str
    subscription_id: str
    sub_id: str
    plan_id: str
    credit_type: str
    action_type: str
    credit_change: int
    reference_id: Optional[str] = None
    date_time: datetime

    class Config:
        from_attributes = True   
