from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime
from typing import List, Optional

from ..database import get_db
from .. import models, schemas
from ..services.credit_service import (
    record_violation,
    update_user_credit_score,
    calculate_user_credit_summary,
    reward_safe_flight,
    get_credit_action_message,
    VIOLATION_DEDUCTIONS
)
from ..notification_manager import manager

router = APIRouter(prefix="/api/credits", tags=["信用分系统"])


@router.get("/users/{user_id}", summary="获取用户信用分概况")
def get_user_credit(user_id: int, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    summary = calculate_user_credit_summary(db, user_id)
    return summary


@router.post("/violations", response_model=schemas.ViolationRecordResponse, summary="记录违规行为")
async def create_violation(violation: schemas.ViolationRecordBase, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == violation.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    record = record_violation(
        db,
        user_id=violation.user_id,
        violation_type=violation.violation_type,
        description=violation.description,
        drone_id=violation.drone_id,
        flight_plan_id=violation.flight_plan_id,
        location_latitude=violation.location_latitude,
        location_longitude=violation.location_longitude,
        altitude=violation.altitude
    )
    db.refresh(record)

    deduction = VIOLATION_DEDUCTIONS.get(violation.violation_type, 5.0)

    await manager.notify_pilot(violation.user_id, {
        "type": "violation_recorded",
        "level": "warning",
        "violation_id": record.id,
        "violation_type": violation.violation_type.value,
        "credit_deduction": deduction,
        "new_score": user.credit_score,
        "message": f"违规记录：{violation.description or violation.violation_type.value}，扣{deduction}分，当前{user.credit_score:.1f}分"
    })

    await manager.notify_regulator({
        "type": "violation_recorded",
        "violation_id": record.id,
        "user_id": violation.user_id,
        "violation_type": violation.violation_type.value,
        "credit_deduction": deduction,
        "message": f"新违规记录：用户{user.username} - {violation.violation_type.value}"
    })

    if user.flight_restricted:
        await manager.notify_regulator({
            "type": "user_restricted",
            "level": "critical",
            "user_id": user.id,
            "username": user.username,
            "credit_score": user.credit_score,
            "message": f"用户{user.username}飞行权限已被限制，信用分{user.credit_score:.1f}分"
        })

    return record


@router.get("/violations", response_model=List[schemas.ViolationRecordResponse], summary="获取违规记录列表")
def list_violations(
    skip: int = 0,
    limit: int = 100,
    user_id: Optional[int] = None,
    violation_type: Optional[schemas.ViolationTypeEnum] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.ViolationRecord)
    if user_id:
        query = query.filter(models.ViolationRecord.user_id == user_id)
    if violation_type:
        query = query.filter(models.ViolationRecord.violation_type == violation_type)
    return query.order_by(models.ViolationRecord.timestamp.desc()).offset(skip).limit(limit).all()


@router.post("/users/{user_id}/reward", summary="奖励用户信用分")
async def reward_user(
    user_id: int,
    bonus: float,
    reason: str,
    flight_plan_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    user = update_user_credit_score(db, user_id, bonus)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    await manager.notify_pilot(user_id, {
        "type": "credit_reward",
        "level": "info",
        "bonus": bonus,
        "reason": reason,
        "new_score": user.credit_score,
        "message": f"信用分奖励+{bonus}分：{reason}，当前{user.credit_score:.1f}分"
    })

    return {
        "user_id": user_id,
        "username": user.username,
        "bonus": bonus,
        "reason": reason,
        "new_score": user.credit_score,
        "is_restricted": user.flight_restricted,
        "action_message": get_credit_action_message(user.credit_score)
    }


@router.get("/deduction-rules", summary="获取违规扣分规则")
def get_deduction_rules():
    return {
        "rules": {k.value: v for k, v in VIOLATION_DEDUCTIONS.items()},
        "thresholds": {
            "100-80": "正常飞行权限",
            "79-60": "警告：需要额外审批",
            "59-40": "限制：仅允许白天短距离飞行",
            "39-0": "暂停：所有飞行权限已被撤销"
        }
    }


@router.post("/users/{user_id}/restore", summary="人工恢复用户飞行权限")
async def restore_user_privileges(
    user_id: int,
    restore_reason: str,
    restore_score_to: Optional[float] = None,
    db: Session = Depends(get_db)
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    if restore_score_to is not None:
        user.credit_score = max(0.0, min(100.0, restore_score_to))

    if user.credit_score >= user.credit_threshold:
        user.flight_restricted = False

    db.commit()
    db.refresh(user)

    await manager.notify_pilot(user_id, {
        "type": "privileges_restored",
        "level": "info",
        "reason": restore_reason,
        "new_score": user.credit_score,
        "is_restricted": user.flight_restricted,
        "message": f"飞行权限已恢复：{restore_reason}，当前信用分{user.credit_score:.1f}分"
    })

    return {
        "user_id": user_id,
        "username": user.username,
        "credit_score": user.credit_score,
        "flight_restricted": user.flight_restricted,
        "restore_reason": restore_reason,
        "action_message": get_credit_action_message(user.credit_score)
    }
