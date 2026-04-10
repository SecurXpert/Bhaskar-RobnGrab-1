# app/schemas/in_app_notification.py


from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


class InAppNotificationMeta(BaseModel):
    http_method:Optional[str] = None
    http_url:Optional[str] = None

class InAppNotificationStructure(BaseModel):
    scenario:Optional[str] = None
    metadata:Optional[InAppNotificationMeta] = None
    message:Optional[str] = None
    timestamp:datetime = Field(default_factory=datetime.now)

class InAppNotificationSend(BaseModel):
    notification_id:int
    sub:str
    notification_data:dict

class LinkedDeviceStructure(BaseModel):
    linked_device_token:str|None = None
    jwt_access:str|None = None
    jwt_temp:str|None = None
    jwt_type:str = "bearer"
    login_status:bool = False
    role:str|None = None