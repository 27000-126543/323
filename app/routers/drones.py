from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from typing import List, Optional

from ..database import get_db
from .. import models, schemas
from ..services.route_service import is_point_in_zone, calculate_distance
from ..services.credit_service import check_and_record_geofence_violation
from ..notification_manager import manager

router = APIRouter(prefix="/api/drones", tags=["无人机管理与实时位置"])


@router.post("", response_model=schemas.DroneResponse, summary="注册无人机")
def create_drone(drone: schemas.DroneCreate, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == drone.owner_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    existing = db.query(models.Drone).filter(models.Drone.serial_number == drone.serial_number).first()
    if existing:
        raise HTTPException(status_code=400, detail="该序列号无人机已存在")

    db_drone = models.Drone(
        serial_number=drone.serial_number,
        model=drone.model,
        owner_id=drone.owner_id,
        max_altitude=drone.max_altitude,
        max_range=drone.max_range,
        battery_capacity=drone.battery_capacity,
        current_battery=drone.battery_capacity
    )
    db.add(db_drone)
    db.commit()
    db.refresh(db_drone)
    return db_drone


@router.get("", response_model=List[schemas.DroneResponse], summary="获取无人机列表")
def list_drones(
    skip: int = 0,
    limit: int = 100,
    owner_id: Optional[int] = None,
    status: Optional[schemas.DroneStatusEnum] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.Drone)
    if owner_id:
        query = query.filter(models.Drone.owner_id == owner_id)
    if status:
        query = query.filter(models.Drone.status == status)
    return query.offset(skip).limit(limit).all()


@router.get("/{drone_id}", response_model=schemas.DroneResponse, summary="获取无人机详情")
def get_drone(drone_id: int, db: Session = Depends(get_db)):
    drone = db.query(models.Drone).filter(models.Drone.id == drone_id).first()
    if not drone:
        raise HTTPException(status_code=404, detail="无人机不存在")
    return drone


@router.post("/{drone_id}/status", response_model=schemas.DroneResponse, summary="更新无人机状态")
async def update_drone_status(drone_id: int, status: schemas.DroneStatusEnum, db: Session = Depends(get_db)):
    drone = db.query(models.Drone).filter(models.Drone.id == drone_id).first()
    if not drone:
        raise HTTPException(status_code=404, detail="无人机不存在")

    drone.status = status
    db.commit()
    db.refresh(drone)

    if status == schemas.DroneStatusEnum.FLYING:
        await manager.notify_atc({
            "type": "drone_takeoff",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "owner_id": drone.owner_id,
            "message": f"无人机{drone.serial_number}已起飞"
        })
    elif status == schemas.DroneStatusEnum.IDLE:
        await manager.notify_atc({
            "type": "drone_landed",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "message": f"无人机{drone.serial_number}已降落"
        })
    elif status == schemas.DroneStatusEnum.EMERGENCY:
        await manager.notify_all_parties({
            "type": "drone_emergency",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "owner_id": drone.owner_id,
            "level": "critical",
            "message": f"无人机{drone.serial_number}进入紧急状态！"
        })

    return drone


@router.post("/{drone_id}/position", response_model=schemas.PositionReportResponse, summary="上报无人机实时位置")
async def report_position(drone_id: int, pos: schemas.PositionReportCreate, db: Session = Depends(get_db)):
    if pos.drone_id is not None and pos.drone_id != drone_id:
        raise HTTPException(
            status_code=400,
            detail=f"无人机编号不一致：路径指定ID={drone_id}，请求体中ID={pos.drone_id}，请确认后重试"
        )

    effective_drone_id = drone_id
    drone = db.query(models.Drone).filter(models.Drone.id == effective_drone_id).first()
    if not drone:
        raise HTTPException(status_code=404, detail=f"无人机ID={effective_drone_id}不存在")

    active_zones = db.query(models.AirspaceZone).filter(models.AirspaceZone.is_active == True).all()
    is_inside = True
    current_zone_id = None
    geofence_breach_zones = []

    for zone in active_zones:
        if is_point_in_zone(pos.latitude, pos.longitude, pos.altitude, zone):
            current_zone_id = zone.id
            if zone.temporarily_closed:
                is_inside = False
                geofence_breach_zones.append(f"{zone.name}(临时关闭)")
            if zone.zone_type in [models.AirspaceZoneType.PROHIBITED, models.AirspaceZoneType.RESTRICTED]:
                is_inside = False
                geofence_breach_zones.append(f"{zone.name}({zone.zone_type.value})")
            break

    db_report = models.PositionReport(
        drone_id=effective_drone_id,
        flight_plan_id=pos.flight_plan_id,
        latitude=pos.latitude,
        longitude=pos.longitude,
        altitude=pos.altitude,
        speed=pos.speed,
        heading=pos.heading,
        battery_level=pos.battery_level,
        is_inside_geofence=is_inside,
        zone_id=current_zone_id
    )
    db.add(db_report)

    if pos.battery_level is not None:
        drone.current_battery = pos.battery_level

    if pos.flight_plan_id:
        plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == pos.flight_plan_id).first()
        if plan and plan.status != models.FlightPlanStatus.IN_PROGRESS:
            if plan.status == models.FlightPlanStatus.APPROVED:
                plan.status = models.FlightPlanStatus.IN_PROGRESS

    db.commit()
    db.refresh(db_report)

    if not is_inside and geofence_breach_zones:
        violations = check_and_record_geofence_violation(
            db, effective_drone_id, pos.latitude, pos.longitude, pos.altitude, pos.flight_plan_id
        )

        breach_msg = "、".join(geofence_breach_zones)
        alert = models.Alert(
            alert_type=models.AlertType.GEOFENCE_BREACH,
            alert_level=models.AlertLevel.CRITICAL,
            title="电子围栏越界告警",
            message=f"无人机{drone.serial_number}越界进入: {breach_msg}。位置: ({pos.latitude:.5f}, {pos.longitude:.5f})，高度: {pos.altitude:.1f}米。请立即改航！",
            flight_plan_id=pos.flight_plan_id,
            drone_id=effective_drone_id,
            user_id=drone.owner_id,
            zone_id=current_zone_id
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)

        await manager.notify_pilot(drone.owner_id, {
            "type": "geofence_breach",
            "level": "critical",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "alert_id": alert.id,
            "position": {"lat": pos.latitude, "lon": pos.longitude, "alt": pos.altitude},
            "breach_zones": geofence_breach_zones,
            "message": f"⚠️ 越界告警：进入{breach_msg}，请立即返回允许空域！",
            "action_required": "立即改航或返航"
        })

        await manager.notify_atc({
            "type": "geofence_breach",
            "level": "critical",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "owner_id": drone.owner_id,
            "alert_id": alert.id,
            "position": {"lat": pos.latitude, "lon": pos.longitude, "alt": pos.altitude},
            "breach_zones": geofence_breach_zones,
            "message": f"无人机越界: {drone.serial_number} 进入{breach_msg}"
        })

        await manager.notify_regulator({
            "type": "geofence_breach",
            "level": "warning",
            "drone_id": drone.id,
            "serial_number": drone.serial_number,
            "owner_id": drone.owner_id,
            "alert_id": alert.id,
            "message": f"违规记录已生成：无人机{drone.serial_number}越界"
        })

    if pos.battery_level is not None and pos.battery_level < 15:
        battery_alert = models.Alert(
            alert_type=models.AlertType.LOW_BATTERY,
            alert_level=models.AlertLevel.WARNING,
            title="低电量告警",
            message=f"无人机{drone.serial_number}电量低: {pos.battery_level:.1f}%，建议尽快降落。",
            flight_plan_id=pos.flight_plan_id,
            drone_id=effective_drone_id,
            user_id=drone.owner_id
        )
        db.add(battery_alert)
        db.commit()

        await manager.notify_pilot(drone.owner_id, {
            "type": "low_battery",
            "level": "warning",
            "drone_id": drone.id,
            "battery_level": pos.battery_level,
            "message": f"电量不足({pos.battery_level:.1f}%)，请立即准备降落！"
        })

    await manager.broadcast_to_role({
        "type": "drone_position_update",
        "drone_id": drone.id,
        "serial_number": drone.serial_number,
        "position": {
            "lat": pos.latitude,
            "lon": pos.longitude,
            "alt": pos.altitude,
            "speed": pos.speed,
            "heading": pos.heading,
            "battery": pos.battery_level
        },
        "timestamp": db_report.timestamp.isoformat()
    }, "atc")

    return db_report


@router.get("/{drone_id}/positions", response_model=List[schemas.PositionReportResponse], summary="获取无人机位置历史")
def get_position_history(
    drone_id: int,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 1000,
    db: Session = Depends(get_db)
):
    query = db.query(models.PositionReport).filter(models.PositionReport.drone_id == drone_id)
    if start_time:
        query = query.filter(models.PositionReport.timestamp >= start_time)
    if end_time:
        query = query.filter(models.PositionReport.timestamp <= end_time)
    return query.order_by(models.PositionReport.timestamp.desc()).limit(limit).all()
