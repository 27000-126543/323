from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from typing import List, Optional

from ..database import get_db
from .. import models, schemas
from ..notification_manager import manager

router = APIRouter(tags=["用户与实时通知"])

user_router = APIRouter(prefix="/api/users", tags=["用户管理"])
ws_router = APIRouter(tags=["WebSocket实时推送"])


@user_router.post("", response_model=schemas.UserResponse, summary="创建用户")
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(
        (models.User.username == user.username) | (models.User.email == user.email)
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="用户名或邮箱已存在")

    db_user = models.User(**user.model_dump())
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@user_router.get("", response_model=List[schemas.UserResponse], summary="获取用户列表")
def list_users(
    skip: int = 0,
    limit: int = 100,
    role: Optional[schemas.UserRoleEnum] = None,
    restricted_only: bool = False,
    db: Session = Depends(get_db)
):
    query = db.query(models.User)
    if role:
        query = query.filter(models.User.role == role)
    if restricted_only:
        query = query.filter(models.User.flight_restricted == True)
    return query.offset(skip).limit(limit).all()


@user_router.get("/{user_id}", response_model=schemas.UserResponse, summary="获取用户详情")
def get_user(user_id: int, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    return user


@user_router.put("/{user_id}", response_model=schemas.UserResponse, summary="更新用户信息")
def update_user(user_id: int, user_data: schemas.UserCreate, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    for key, value in user_data.model_dump().items():
        setattr(user, key, value)
    user.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(user)
    return user


@ws_router.websocket("/ws/{user_role}")
async def websocket_endpoint(websocket: WebSocket, user_role: str):
    if user_role not in ["pilot", "atc", "regulator", "admin"]:
        await websocket.close(code=1008, reason="Invalid role")
        return

    await manager.connect(user_role, websocket)
    try:
        await manager.send_personal_message({
            "type": "connection_established",
            "role": user_role,
            "message": f"已连接到实时通知服务，角色: {user_role}"
        }, websocket)

        while True:
            data = await websocket.receive_json()
            message_type = data.get("type", "")

            if message_type == "ping":
                await manager.send_personal_message({
                    "type": "pong",
                    "timestamp": datetime.utcnow().isoformat()
                }, websocket)

            elif message_type == "broadcast":
                target_role = data.get("target_role", "all")
                message = data.get("message", {})
                if target_role == "all":
                    await manager.broadcast_to_all(message)
                else:
                    await manager.broadcast_to_role(message, target_role)

    except WebSocketDisconnect:
        manager.disconnect(user_role, websocket)
    except Exception as e:
        manager.disconnect(user_role, websocket)


@ws_router.get("/ws/status")
def get_websocket_status():
    return {
        "connected_clients": {
            role: len(conns) for role, conns in manager.active_connections.items()
        },
        "total_connections": sum(len(conns) for conns in manager.active_connections.values())
    }


@user_router.get("/{user_id}/notifications", summary="获取用户通知列表")
def list_notifications(
    user_id: int,
    unread_only: bool = False,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    query = db.query(models.Notification).filter(models.Notification.user_id == user_id)
    if unread_only:
        query = query.filter(models.Notification.is_read == False)
    return query.order_by(models.Notification.created_at.desc()).limit(limit).all()


@user_router.post("/{user_id}/notifications/{notification_id}/read", summary="标记通知已读")
def mark_notification_read(user_id: int, notification_id: int, db: Session = Depends(get_db)):
    notification = db.query(models.Notification).filter(
        models.Notification.id == notification_id,
        models.Notification.user_id == user_id
    ).first()
    if not notification:
        raise HTTPException(status_code=404, detail="通知不存在")

    notification.is_read = True
    notification.read_at = datetime.utcnow()
    db.commit()
    db.refresh(notification)
    return notification


@user_router.post("/weather", response_model=schemas.WeatherConditionResponse, summary="上报气象条件")
async def report_weather(weather: schemas.WeatherConditionBase, db: Session = Depends(get_db)):
    is_safe = True
    remarks_parts = []

    if weather.thunderstorm:
        is_safe = False
        remarks_parts.append("雷暴")
    if weather.fog and weather.visibility and weather.visibility < 1000:
        is_safe = False
        remarks_parts.append(f"低能见度({weather.visibility}米)")
    if weather.wind_speed and weather.wind_speed > 12:
        is_safe = False
        remarks_parts.append(f"强风({weather.wind_speed}m/s)")
    if weather.precipitation and weather.precipitation > 5:
        is_safe = False
        remarks_parts.append(f"强降水({weather.precipitation}mm/h)")

    if not is_safe:
        await manager.broadcast_to_all({
            "type": "weather_hazard",
            "level": "warning",
            "data": weather.model_dump(),
            "message": f"气象预警：{'、'.join(remarks_parts)}"
        })

    db_weather = models.WeatherCondition(
        **weather.model_dump(),
        is_safe_for_flight=is_safe
    )
    db.add(db_weather)
    db.commit()
    db.refresh(db_weather)
    return db_weather


@user_router.get("/weather/current", summary="获取当前气象条件")
def get_current_weather(
    zone_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.WeatherCondition)
    if zone_id:
        query = query.filter(models.WeatherCondition.zone_id == zone_id)
    latest = query.order_by(models.WeatherCondition.timestamp.desc()).first()
    if not latest:
        return {"message": "暂无气象数据"}
    return latest
