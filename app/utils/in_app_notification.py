#app/utils/in_app_notification.py

from typing import Dict
from fastapi import WebSocket
from uuid import uuid4
###################################################

# from database import db_session
from database import SessionLocal
from app.models.models import InAppNotificationStorage
from ..schemas.in_app_notification import InAppNotificationStructure, InAppNotificationSend
###################################################

class InAppNotificationManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, sub:str, websocket: WebSocket):
        ## connect the sub
        await websocket.accept()

        sub_unique = f"{sub}-{uuid4()}"
        self.active_connections[sub_unique] = websocket
        yield sub_unique

        ## check any notifications stored for this sub and send
        with db_session() as db:
            all_notifications_to_send = db.query(InAppNotificationStorage).filter(InAppNotificationStorage.sub == sub).all()
        for notification in all_notifications_to_send:
            websocket = self.active_connections.get(sub_unique)
            if websocket:
                sending_data = InAppNotificationSend.model_validate(notification, from_attributes=True).model_dump()
                await websocket.send_json(sending_data)

    async def disconnect(self, sub: str):
        if sub in self.active_connections:
            del self.active_connections[sub]

    async def send_notification(self, sub: str, notification_data: InAppNotificationStructure,):

        ##  store the data on notification storage table
        with db_session() as db:
            in_app_row = InAppNotificationStorage(sub=sub, notification_data = notification_data.model_dump(mode="json"))
            db.add(in_app_row)
            db.commit()
            db.refresh(in_app_row)


        ## send notification to sub
        user_sockets = await self.find_user_sockets(sub)
        for socket in user_sockets:
            websocket = self.active_connections.get(socket)
            if websocket:
                sending_data = InAppNotificationSend.model_validate(in_app_row, from_attributes=True).model_dump()
                await websocket.send_json(sending_data)

    async def recive_notification(self, sub:str,):
        """This will kepp the connection alive for sub"""
        websocket = self.active_connections.get(sub)
        if websocket:
            data:dict = await websocket.receive_json()
            if "notification_id" in data:
                ## remove the notification having "notification_id" on stored table
                with db_session() as db:
                    db.query(InAppNotificationStorage).filter(InAppNotificationStorage.notification_id == data["notification_id"]).delete()
                    db.commit()

    async def colse_websocket(self, sub:str, code: int = 1000, reason:str|None = None,):
        websocket = self.active_connections.get(sub)
        websocket.close(code=code, reason=reason)

    def terminate_websocket(command_list: list):
        import subprocess
        try:
            result = subprocess.run(
                command_list,
                capture_output=True,  
                text=True,            
                check=True            
            )
            
            return {
                "success": True,
                "output": result.stdout.strip(),
                "exit_code": result.returncode
            }

        except subprocess.CalledProcessError as e:
            # This triggers if the command returns a non-zero exit code
            return {
                "success": False,
                "error": e.stderr.strip() or str(e),
                "exit_code": e.returncode
            }
        except FileNotFoundError:
            # This triggers if the command (like 'git' or 'docker') isn't installed
            return {
                "success": False,
                "error": f"The executable '{command_list[0]}' was not found.",
                "exit_code": 127
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "exit_code": 1
            }


    async def find_user_sockets(self, sub:str,):
        user_sockets = []
        for i in self.active_connections:
            if i.startswith(sub):
                user_sockets.append(i)
        return user_sockets



in_app_manager = InAppNotificationManager()