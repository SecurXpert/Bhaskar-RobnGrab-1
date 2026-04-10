#app/utils/notification_service.py

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.utils.in_app_notification import in_app_manager
from app.utils.aws_email import aws_send_mail

from app.schemas.in_app_notification import (
    InAppNotificationMeta,
    InAppNotificationStructure
)

from app.models.models import Tenant, Franchise , ApplicationAdminInfo, Role


# -------------------------------------------------------
# Resolve user email
# -------------------------------------------------------

def get_user_email(db: Session, sub_id: str):

    tenant = db.query(Tenant).filter(
        Tenant.tenant_id == sub_id
    ).first()

    if tenant:
        return tenant.tenant_email

    franchise = db.query(Franchise).filter(
        Franchise.franchise_id == sub_id
    ).first()

    if franchise:
        return franchise.franchise_email

    return None


# -------------------------------------------------------
# Send USER notification
# -------------------------------------------------------

async def notify_user(
    db: Session,
    background_tasks: BackgroundTasks,
    sub_id: str,
    scenario: str,
    message: str,
    email_subject: str,
    email_body: str,
    http_url: str
):

    # In-App
    await in_app_manager.send_notification(
        sub=sub_id,
        notification_data=InAppNotificationStructure(
            scenario=scenario,
            message=message,
            metadata=InAppNotificationMeta(
                http_method="GET",
                http_url=http_url
            )
        )
    )

    # Email
    email = get_user_email(db, sub_id)

    if email:
        background_tasks.add_task(
            aws_send_mail,
            reciver_to=[email],
            subject=email_subject,
            body=email_body
        )


# -------------------------------------------------------
# Send ADMIN notification (IN-APP only)
# -------------------------------------------------------

async def notify_admins(
    db: Session,
    admin_sub_ids: list[str],
    scenario: str,
    message: str,
    http_url: str
):

    for admin_sub in admin_sub_ids:

        await in_app_manager.send_notification(
            sub=admin_sub,
            notification_data=InAppNotificationStructure(
                scenario=scenario,
                message=message,
                metadata=InAppNotificationMeta(
                    http_method="GET",
                    http_url=http_url
                )
            )
        )



def get_admin_sub_ids(db: Session):
    """
    Returns list of admin/support sub IDs who should receive system notifications
    """

    admin_roles = [
        "super_admin",
        "creator",
        "accounting_admin",
        "it_admin"
    ]

    admins = (
        db.query(ApplicationAdminInfo.employee_id)
        .join(Role, Role.role_id == ApplicationAdminInfo.role_id)
        .filter(Role.role_name.in_(admin_roles))
        .filter(ApplicationAdminInfo.is_active == True)
        .all()
    )

    return [admin.employee_id for admin in admins]