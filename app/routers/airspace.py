from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from typing import List, Optional

from ..database import get_db
from .. import models, schemas
from ..services.scheduling_service import (
    auto_schedule_conflicting_flights,
    handle_emergency_airspace_closure
)
from ..notification_manager import manager

router = APIRouter(prefix="/api/airspace", tags=["空域管理与调度"])


@router.post("/zones", response_model=schemas.AirspaceZoneResponse, summary="创建空域区域")
def create_zone(zone: schemas.AirspaceZoneCreate, db: Session = Depends(get_db)):
    db_zone = models.AirspaceZone(**zone.model_dump())
    db.add(db_zone)
    db.commit()
    db.refresh(db_zone)
    return db_zone


@router.get("/zones", response_model=List[schemas.AirspaceZoneResponse], summary="获取空域区域列表")
def list_zones(
    zone_type: Optional[schemas.AirspaceZoneTypeEnum] = None,
    only_active: bool = False,
    db: Session = Depends(get_db)
):
    query = db.query(models.AirspaceZone)
    if zone_type:
        query = query.filter(models.AirspaceZone.zone_type == zone_type)
    if only_active:
        query = query.filter(models.AirspaceZone.is_active == True)
    return query.all()


@router.get("/zones/{zone_id}", response_model=schemas.AirspaceZoneResponse, summary="获取空域区域详情")
def get_zone(zone_id: int, db: Session = Depends(get_db)):
    zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == zone_id).first()
    if not zone:
        raise HTTPException(status_code=404, detail="空域区域不存在")
    return zone


@router.put("/zones/{zone_id}", response_model=schemas.AirspaceZoneResponse, summary="更新空域区域")
def update_zone(zone_id: int, zone_data: schemas.AirspaceZoneCreate, db: Session = Depends(get_db)):
    zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == zone_id).first()
    if not zone:
        raise HTTPException(status_code=404, detail="空域区域不存在")
    for key, value in zone_data.model_dump().items():
        setattr(zone, key, value)
    db.commit()
    db.refresh(zone)
    return zone


@router.post("/zones/close", summary="临时关闭空域（突发事件）")
async def close_airspace(request: schemas.AirspaceClosureRequest, db: Session = Depends(get_db)):
    zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == request.zone_id).first()
    if not zone:
        raise HTTPException(status_code=404, detail="空域区域不存在")

    reroute_suggestions = handle_emergency_airspace_closure(
        db, request.zone_id, request.reason, request.close_until
    )

    await manager.broadcast_to_all({
        "type": "airspace_closure",
        "level": "critical",
        "zone_id": zone.id,
        "zone_name": zone.name,
        "reason": request.reason,
        "close_until": request.close_until.isoformat(),
        "message": f"紧急通知：空域{zone.name}已临时关闭，原因：{request.reason}"
    })

    for suggestion in reroute_suggestions:
        if suggestion["action"] == "return_to_base":
            await manager.notify_pilot(suggestion["pilot_id"], {
                "type": "return_to_base_required",
                "level": "critical",
                **suggestion,
                "message": f"立即返航！空域{zone.name}关闭：{request.reason}"
            })
        else:
            await manager.notify_pilot(suggestion["pilot_id"], {
                "type": "reroute_required",
                "level": "warning",
                **suggestion,
                "message": f"请改航绕行！空域{zone.name}关闭，预计延误{suggestion['estimated_delay_minutes']}分钟"
            })

    await manager.notify_regulator({
        "type": "airspace_closure_executed",
        "zone_id": zone.id,
        "zone_name": zone.name,
        "reason": request.reason,
        "affected_flights_count": len(reroute_suggestions),
        "message": f"空域{zone.name}关闭完成，共影响{len(reroute_suggestions)}个飞行计划"
    })

    return {
        "zone_id": zone.id,
        "zone_name": zone.name,
        "closed": True,
        "close_reason": request.reason,
        "close_until": request.close_until.isoformat(),
        "affected_flights_count": len(reroute_suggestions),
        "reroute_suggestions": reroute_suggestions
    }


@router.post("/zones/{zone_id}/reopen", response_model=schemas.AirspaceZoneResponse, summary="重新开放空域")
async def reopen_airspace(zone_id: int, db: Session = Depends(get_db)):
    zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == zone_id).first()
    if not zone:
        raise HTTPException(status_code=404, detail="空域区域不存在")

    zone.temporarily_closed = False
    zone.close_reason = None
    zone.close_until = None
    db.commit()
    db.refresh(zone)

    await manager.broadcast_to_all({
        "type": "airspace_reopened",
        "level": "info",
        "zone_id": zone.id,
        "zone_name": zone.name,
        "message": f"通知：空域{zone.name}已重新开放"
    })

    return zone


@router.post("/auto-schedule", summary="自动执行流量控制与调度")
async def run_auto_schedule(db: Session = Depends(get_db)):
    schedule_results = auto_schedule_conflicting_flights(db)

    for result in schedule_results:
        if result.get("time_adjusted"):
            await manager.notify_pilot(
                db.query(models.FlightPlan).filter(
                    models.FlightPlan.id == result["flight_plan_id"]
                ).first().pilot_id if result["flight_plan_id"] else 0,
                {
                    "type": "scheduling_adjustment",
                    "level": "warning",
                    **result,
                    "message": f"调度调整：起飞时间调整至{result['scheduled_departure']}，顺序#{result['takeoff_sequence']}"
                }
            )

        await manager.notify_atc({
            "type": "scheduling_slot_assigned",
            "level": "info",
            **result,
            "message": f"调度指令：{result['plan_number']} 起飞#{result['takeoff_sequence']} 降落#{result['landing_sequence']}"
        })

    return {
        "processed_groups": len(schedule_results),
        "scheduling_results": schedule_results,
        "message": f"已完成调度，处理{len(schedule_results)}个时隙分配"
    }


@router.get("/schedules", response_model=List[schemas.ScheduleSlotResponse], summary="获取调度时隙列表")
def list_schedules(
    flight_plan_id: Optional[int] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.ScheduleSlot)
    if flight_plan_id:
        query = query.filter(models.ScheduleSlot.flight_plan_id == flight_plan_id)
    if start_time:
        query = query.filter(models.ScheduleSlot.slot_start >= start_time)
    if end_time:
        query = query.filter(models.ScheduleSlot.slot_end <= end_time)
    return query.order_by(models.ScheduleSlot.slot_start).all()


@router.get("/conflicts", summary="检测当前空域冲突")
def detect_conflicts(db: Session = Depends(get_db)):
    now = datetime.utcnow()
    time_window = now + timedelta(hours=2)

    active_drones = db.query(models.PositionReport).filter(
        models.PositionReport.timestamp >= now - timedelta(minutes=5)
    ).all()

    drone_positions = {}
    for report in active_drones:
        if report.drone_id not in drone_positions:
            drone_positions[report.drone_id] = report

    position_list = list(drone_positions.values())
    proximity_alerts = []

    from ..services.route_service import calculate_distance

    for i in range(len(position_list)):
        for j in range(i + 1, len(position_list)):
            p1 = position_list[i]
            p2 = position_list[j]
            dist = calculate_distance(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
            alt_diff = abs(p1.altitude - p2.altitude)

            if dist < 100 and alt_diff < 30:
                proximity_alerts.append({
                    "drone1_id": p1.drone_id,
                    "drone2_id": p2.drone_id,
                    "distance_meters": round(dist, 1),
                    "altitude_diff_meters": round(alt_diff, 1),
                    "severity": "CRITICAL" if dist < 50 else "WARNING",
                    "positions": {
                        "drone1": {"lat": p1.latitude, "lon": p1.longitude, "alt": p1.altitude},
                        "drone2": {"lat": p2.latitude, "lon": p2.longitude, "alt": p2.altitude}
                    }
                })

    upcoming_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.status.in_([
            models.FlightPlanStatus.APPROVED,
            models.FlightPlanStatus.IN_PROGRESS
        ]),
        models.FlightPlan.planned_departure_time <= time_window
    ).all()

    plan_conflicts = []
    for i in range(len(upcoming_plans)):
        for j in range(i + 1, len(upcoming_plans)):
            p1 = upcoming_plans[i]
            p2 = upcoming_plans[j]
            time_overlap = not (p1.planned_arrival_time <= p2.planned_departure_time or
                               p2.planned_arrival_time <= p1.planned_departure_time)
            if time_overlap:
                alt_diff = abs(p1.planned_altitude - p2.planned_altitude)
                if alt_diff < 30:
                    plan_conflicts.append({
                        "plan1_id": p1.id,
                        "plan1_number": p1.plan_number,
                        "plan2_id": p2.id,
                        "plan2_number": p2.plan_number,
                        "altitude_diff_meters": round(alt_diff, 1),
                        "time_overlap": True
                    })

    return {
        "detection_time": now.isoformat(),
        "active_drones_count": len(drone_positions),
        "proximity_alerts": proximity_alerts,
        "upcoming_plan_conflicts": plan_conflicts
    }
