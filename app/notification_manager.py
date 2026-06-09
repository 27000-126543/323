from typing import Dict, List
from fastapi import WebSocket
import json
from datetime import datetime


class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, user_role: str, websocket: WebSocket):
        await websocket.accept()
        if user_role not in self.active_connections:
            self.active_connections[user_role] = []
        self.active_connections[user_role].append(websocket)

    def disconnect(self, user_role: str, websocket: WebSocket):
        if user_role in self.active_connections:
            if websocket in self.active_connections[user_role]:
                self.active_connections[user_role].remove(websocket)

    async def send_personal_message(self, message: dict, websocket: WebSocket):
        message["timestamp"] = datetime.utcnow().isoformat()
        await websocket.send_json(message)

    async def broadcast_to_role(self, message: dict, user_role: str):
        message["timestamp"] = datetime.utcnow().isoformat()
        if user_role in self.active_connections:
            for connection in self.active_connections[user_role]:
                try:
                    await connection.send_json(message)
                except Exception:
                    pass

    async def broadcast_to_all(self, message: dict):
        message["timestamp"] = datetime.utcnow().isoformat()
        for role_connections in self.active_connections.values():
            for connection in role_connections:
                try:
                    await connection.send_json(message)
                except Exception:
                    pass

    async def notify_pilot(self, pilot_id: int, message: dict):
        message["pilot_id"] = pilot_id
        message["target"] = "pilot"
        await self.broadcast_to_role(message, "pilot")

    async def notify_atc(self, message: dict):
        message["target"] = "atc"
        await self.broadcast_to_role(message, "atc")

    async def notify_regulator(self, message: dict):
        message["target"] = "regulator"
        await self.broadcast_to_role(message, "regulator")

    async def notify_all_parties(self, message: dict):
        for role in ["pilot", "atc", "regulator"]:
            msg_copy = message.copy()
            msg_copy["target"] = role
            await self.broadcast_to_role(msg_copy, role)


manager = ConnectionManager()
