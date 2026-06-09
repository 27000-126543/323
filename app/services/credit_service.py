from datetime import datetime
from sqlalchemy.orm import Session
from .. import models, schemas
from ..services.route_service import is_point_in_zone


VIOLATION_DEDUCTIONS = {
    models.ViolationType.GEOFENCE_VIOLATION: 15.0,
    models.ViolationType.HEIGHT_VIOLATION: 10.0,
    models.ViolationType.TIME_VIOLATION: 8.0,
    models.ViolationType.NO_FLIGHT_PLAN: 20.0,
    models.ViolationType.LICENSE_EXPIRED: 25.0,
    models.ViolationType.OTHER: 5.0,
}


CREDIT_THRESHOLD_ACTIONS = {
    80: "正常飞行权限",
    60: "警告：低信用分，需要额外审批",
    40: "限制：仅允许白天短距离飞行",
    20: "暂停：所有飞行权限已被暂时撤销",
}


def check_and_record_geofence_violation(db: Session, drone_id: int,
                                         latitude: float, longitude: float,
                                         altitude: float,
                                         flight_plan_id: int = None) -> list:
    violations = []
    zones = db.query(models.AirspaceZone).filter(
        models.AirspaceZone.is_active == True
    ).all()

    drone = db.query(models.Drone).filter(models.Drone.id == drone_id).first()
    if not drone:
        return violations

    for zone in zones:
        if zone.zone_type in [models.AirspaceZoneType.PROHIBITED, models.AirspaceZoneType.RESTRICTED]:
            if is_point_in_zone(latitude, longitude, altitude, zone):
                violation = record_violation(
                    db,
                    user_id=drone.owner_id,
                    drone_id=drone_id,
                    flight_plan_id=flight_plan_id,
                    violation_type=models.ViolationType.GEOFENCE_VIOLATION,
                    description=f"无人机闯入{zone.zone_type.value}空域: {zone.name}",
                    location_latitude=latitude,
                    location_longitude=longitude,
                    altitude=altitude
                )
                violations.append(violation)

    if altitude > 120:
        violation = record_violation(
            db,
            user_id=drone.owner_id,
            drone_id=drone_id,
            flight_plan_id=flight_plan_id,
            violation_type=models.ViolationType.HEIGHT_VIOLATION,
            description=f"高度超出限制: {altitude:.1f}米 (限高120米)",
            location_latitude=latitude,
            location_longitude=longitude,
            altitude=altitude
        )
        violations.append(violation)

    return violations


def record_violation(db: Session, user_id: int, violation_type: models.ViolationType,
                     description: str, drone_id: int = None, flight_plan_id: int = None,
                     location_latitude: float = None, location_longitude: float = None,
                     altitude: float = None) -> models.ViolationRecord:
    deduction = VIOLATION_DEDUCTIONS.get(violation_type, 5.0)

    violation = models.ViolationRecord(
        user_id=user_id,
        drone_id=drone_id,
        flight_plan_id=flight_plan_id,
        violation_type=violation_type,
        description=description,
        location_latitude=location_latitude,
        location_longitude=location_longitude,
        altitude=altitude,
        credit_deduction=deduction,
        notified=False
    )
    db.add(violation)
    db.flush()

    update_user_credit_score(db, user_id, -deduction)

    return violation


def update_user_credit_score(db: Session, user_id: int, delta: float) -> models.User:
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        return None

    new_score = max(0.0, min(100.0, user.credit_score + delta))
    user.credit_score = new_score
    db.flush()

    if new_score < user.credit_threshold:
        if not user.flight_restricted:
            user.flight_restricted = True
            send_credit_notification(db, user, "FLIGHT_RESTRICTED")
    else:
        if user.flight_restricted and delta > 0:
            if new_score >= user.credit_threshold + 5:
                user.flight_restricted = False
                send_credit_notification(db, user, "FLIGHT_RESTORED")

    if new_score <= 80 and delta < 0:
        send_credit_notification(db, user, "CREDIT_DECREASE")

    db.commit()
    return user


def send_credit_notification(db: Session, user: models.User, notification_type: str):
    if notification_type == "FLIGHT_RESTRICTED":
        title = "⚠️ 飞行权限已被限制"
        message = f"您的信用分已降至{user.credit_score:.1f}分，低于阈值{user.credit_threshold}分。所有飞行权限已被暂时限制。请联系监管部门。"
        alert_type = models.AlertType.CREDIT_WARNING
        alert_level = models.AlertLevel.CRITICAL
    elif notification_type == "CREDIT_DECREASE":
        title = "📉 信用分下降提醒"
        message = f"您的信用分当前为{user.credit_score:.1f}分。请注意合规飞行，避免进一步扣分。"
        alert_type = models.AlertType.CREDIT_WARNING
        alert_level = models.AlertLevel.WARNING
    elif notification_type == "FLIGHT_RESTORED":
        title = "✅ 飞行权限已恢复"
        message = f"您的信用分已恢复至{user.credit_score:.1f}分，飞行权限已恢复。"
        alert_type = models.AlertType.CREDIT_WARNING
        alert_level = models.AlertLevel.INFO
    else:
        title = "信用分通知"
        message = f"当前信用分: {user.credit_score:.1f}分"
        alert_type = models.AlertType.CREDIT_WARNING
        alert_level = models.AlertLevel.INFO

    alert = models.Alert(
        alert_type=alert_type,
        alert_level=alert_level,
        title=title,
        message=message,
        user_id=user.id
    )
    db.add(alert)

    violation = db.query(models.ViolationRecord).filter(
        models.ViolationRecord.user_id == user.id,
        models.ViolationRecord.notified == False
    ).first()
    if violation:
        violation.notified = True

    db.commit()


def reward_safe_flight(db: Session, user_id: int, flight_plan_id: int) -> float:
    plan = db.query(models.FlightPlan).filter(models.FlightPlan.id == flight_plan_id).first()
    if not plan:
        return 0.0

    violations_count = db.query(models.ViolationRecord).filter(
        models.ViolationRecord.flight_plan_id == flight_plan_id
    ).count()

    if violations_count == 0:
        duration_minutes = (plan.planned_arrival_time - plan.planned_departure_time).total_seconds() / 60
        bonus = min(2.0, duration_minutes * 0.01)
        update_user_credit_score(db, user_id, bonus)
        return bonus
    return 0.0


def get_credit_action_message(score: float) -> str:
    for threshold in sorted(CREDIT_THRESHOLD_ACTIONS.keys(), reverse=True):
        if score >= threshold:
            return CREDIT_THRESHOLD_ACTIONS[threshold]
    return CREDIT_THRESHOLD_ACTIONS[20]


def calculate_user_credit_summary(db: Session, user_id: int) -> dict:
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        return {}

    total_violations = db.query(models.ViolationRecord).filter(
        models.ViolationRecord.user_id == user_id
    ).count()

    recent_violations = db.query(models.ViolationRecord).filter(
        models.ViolationRecord.user_id == user_id,
        models.ViolationRecord.timestamp >= datetime.utcnow().strftime("%Y-%m-01")
    ).count()

    completed_flights = db.query(models.FlightPlan).filter(
        models.FlightPlan.pilot_id == user_id,
        models.FlightPlan.status == models.FlightPlanStatus.COMPLETED
    ).count()

    return {
        "user_id": user.id,
        "username": user.username,
        "current_score": user.credit_score,
        "threshold": user.credit_threshold,
        "is_restricted": user.flight_restricted,
        "action_message": get_credit_action_message(user.credit_score),
        "total_violations": total_violations,
        "recent_violations_this_month": recent_violations,
        "completed_safe_flights": completed_flights,
        "deduction_rules": {k.value: v for k, v in VIOLATION_DEDUCTIONS.items()}
    }
