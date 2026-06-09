from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from typing import List, Optional
import json
import uuid

from ..database import get_db
from .. import models, schemas
from ..services.route_service import (
    recommend_optimal_route,
    validate_flight_plan_compliance,
    check_airspace_conflicts,
    generate_waypoints
)
from ..notification_manager import manager

router = APIRouter(prefix="/api/flight-plans", tags=["飞行计划管理"])


def generate_plan_number() -> str:
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    unique = uuid.uuid4().hex[:4].upper()
    return f"FP-{timestamp}-{unique}"


@router.post("", response_model=schemas.FlightPlanResponse, summary="申报飞行计划")
async def create_flight_plan(plan: schemas.FlightPlanCreate, db: Session = Depends(get_db)):
    pilot = db.query(models.User).filter(models.User.id == plan.pilot_id).first()
    if not pilot:
        raise HTTPException(status_code=404, detail="飞手用户不存在")

    if pilot.flight_restricted:
        raise HTTPException(status_code=403, detail=f"用户飞行权限已被限制，信用分: {pilot.credit_score:.1f}")

    drone = db.query(models.Drone).filter(models.Drone.id == plan.drone_id).first()
    if not drone:
        raise HTTPException(status_code=404, detail="无人机不存在")

    route_data = recommend_optimal_route(
        db,
        plan.start_latitude, plan.start_longitude,
        plan.end_latitude, plan.end_longitude,
        plan.planned_altitude,
        plan.planned_departure_time,
        plan.planned_arrival_time
    )

    planned_route_wps = generate_waypoints(
        plan.start_latitude, plan.start_longitude,
        plan.end_latitude, plan.end_longitude,
        plan.planned_altitude
    )

    db_plan = models.FlightPlan(
        plan_number=generate_plan_number(),
        pilot_id=plan.pilot_id,
        drone_id=plan.drone_id,
        task_type=plan.task_type,
        purpose=plan.purpose,
        start_latitude=plan.start_latitude,
        start_longitude=plan.start_longitude,
        end_latitude=plan.end_latitude,
        end_longitude=plan.end_longitude,
        planned_departure_time=plan.planned_departure_time,
        planned_arrival_time=plan.planned_arrival_time,
        planned_altitude=plan.planned_altitude,
        planned_route=json.dumps([wp.model_dump(mode='json') for wp in planned_route_wps], ensure_ascii=False),
        recommended_route=json.dumps(route_data["waypoints"], ensure_ascii=False, default=str),
        priority=plan.priority,
        status=models.FlightPlanStatus.PENDING,
        conflict_detected=route_data["conflict_detected"],
        conflict_details="; ".join(route_data["issues"]) if route_data["issues"] else None,
        compliance_checked=True,
        compliance_result=json.dumps({
            "is_compliant": route_data["is_compliant"],
            "issues": route_data["issues"]
        }, ensure_ascii=False),
        area_size=plan.area_size,
        service_duration_minutes=plan.service_duration_minutes
    )
    db.add(db_plan)
    db.commit()
    db.refresh(db_plan)

    await manager.notify_pilot(plan.pilot_id, {
        "type": "flight_plan_submitted",
        "flight_plan_id": db_plan.id,
        "plan_number": db_plan.plan_number,
        "message": "飞行计划已提交，等待审批",
        "route_recommendation": {
            "is_compliant": route_data["is_compliant"],
            "issues": route_data["issues"],
            "suggestions": route_data["suggestions"]
        }
    })

    await manager.notify_atc({
        "type": "flight_plan_pending_review",
        "flight_plan_id": db_plan.id,
        "plan_number": db_plan.plan_number,
        "pilot_id": plan.pilot_id,
        "message": f"新飞行计划待审批: {db_plan.plan_number}"
    })

    result = schemas.FlightPlanResponse.model_validate(db_plan)
    result.conflict_suggestions = [schemas.ConflictSuggestion(**s) for s in route_data["suggestions"]]
    return result


@router.get("", response_model=List[schemas.FlightPlanResponse], summary="获取飞行计划列表")
def list_flight_plans(
    skip: int = 0,
    limit: int = 100,
    status: Optional[schemas.FlightPlanStatusEnum] = None,
    pilot_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.FlightPlan)
    if status:
        query = query.filter(models.FlightPlan.status == status)
    if pilot_id:
        query = query.filter(models.FlightPlan.pilot_id == pilot_id)
    plans = query.order_by(models.FlightPlan.created_at.desc()).offset(skip).limit(limit).all()
    return plans


@router.get("/{plan_id}", response_model=schemas.FlightPlanResponse, summary="获取飞行计划详情")
def get_flight_plan(plan_id: int, db: Session = Depends(get_db)):
    plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="飞行计划不存在")
    return plan


@router.post("/{plan_id}/review", response_model=schemas.FlightPlanResponse, summary="审批飞行计划")
async def review_flight_plan(plan_id: int, review: schemas.FlightPlanReview, db: Session = Depends(get_db)):
    plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="飞行计划不存在")

    plan.status = review.status
    plan.review_notes = review.review_notes
    db.commit()
    db.refresh(plan)

    status_msg = "已批准" if review.status == schemas.FlightPlanStatusEnum.APPROVED else \
                 "已拒绝" if review.status == schemas.FlightPlanStatusEnum.REJECTED else "要求修改"

    await manager.notify_pilot(plan.pilot_id, {
        "type": "flight_plan_reviewed",
        "flight_plan_id": plan.id,
        "plan_number": plan.plan_number,
        "status": review.status.value,
        "message": f"您的飞行计划{status_msg}",
        "review_notes": review.review_notes
    })

    await manager.notify_regulator({
        "type": "flight_plan_review_completed",
        "flight_plan_id": plan.id,
        "plan_number": plan.plan_number,
        "status": review.status.value,
        "message": f"飞行计划{plan.plan_number} {status_msg}"
    })

    return plan


@router.get("/{plan_id}/validate", summary="校验飞行计划合规性")
def validate_plan(plan_id: int, db: Session = Depends(get_db)):
    plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="飞行计划不存在")

    result = validate_flight_plan_compliance(db, plan)
    return {
        "flight_plan_id": plan_id,
        "plan_number": plan.plan_number,
        "validation_result": result,
        "is_fully_compliant": all([
            result["height_check"],
            result["time_check"],
            result["airspace_check"],
            result["weather_check"],
            result["duration_check"]
        ])
    }


@router.post("/{plan_id}/complete", response_model=schemas.FlightPlanResponse, summary="完成飞行计划并归档")
async def complete_flight_plan(plan_id: int, db: Session = Depends(get_db)):
    plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="飞行计划不存在")

    plan.status = models.FlightPlanStatus.COMPLETED
    db.commit()
    db.refresh(plan)

    from ..services.credit_service import reward_safe_flight
    bonus = reward_safe_flight(db, plan.pilot_id, plan.id)

    from ..services.billing_service import calculate_flight_billing
    billing = calculate_flight_billing(db, plan.id)

    await manager.notify_pilot(plan.pilot_id, {
        "type": "flight_completed",
        "flight_plan_id": plan.id,
        "plan_number": plan.plan_number,
        "message": f"飞行任务已完成{'，安全奖励+{:.1f}信用分'.format(bonus) if bonus > 0 else ''}",
        "credit_bonus": bonus,
        "billing": {
            "invoice_number": billing.invoice_number if billing else None,
            "total_amount": billing.total_amount if billing else 0
        }
    })

    await manager.notify_regulator({
        "type": "flight_completed",
        "flight_plan_id": plan.id,
        "plan_number": plan.plan_number,
        "message": f"飞行计划{plan.plan_number}已完成归档"
    })

    return plan


@router.post("/recommend-route", summary="获取推荐航线")
def get_recommended_route(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
    altitude: float,
    departure_time: datetime,
    arrival_time: datetime,
    db: Session = Depends(get_db)
):
    route_data = recommend_optimal_route(
        db, start_lat, start_lon, end_lat, end_lon, altitude, departure_time, arrival_time
    )
    return route_data
