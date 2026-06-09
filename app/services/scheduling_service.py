from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy.orm import Session
from .. import models, schemas
from ..services.route_service import calculate_distance


def check_time_conflict(db: Session, start_time: datetime, end_time: datetime,
                        exclude_plan_id: Optional[int] = None) -> List[models.FlightPlan]:
    query = db.query(models.FlightPlan).filter(
        models.FlightPlan.status.in_([
            models.FlightPlanStatus.APPROVED,
            models.FlightPlanStatus.IN_PROGRESS
        ]),
        models.FlightPlan.planned_departure_time < end_time,
        models.FlightPlan.planned_arrival_time > start_time
    )
    if exclude_plan_id:
        query = query.filter(models.FlightPlan.id != exclude_plan_id)
    return query.all()


def generate_schedule_slots(db: Session, plans: List[models.FlightPlan]) -> List[models.ScheduleSlot]:
    slots = []

    sorted_plans = sorted(plans, key=lambda p: (-p.priority, p.planned_departure_time))

    used_slots = db.query(models.ScheduleSlot).all()

    takeoff_seq = 1
    landing_seq = 1

    for plan in sorted_plans:
        start_time = plan.planned_departure_time
        end_time = plan.planned_arrival_time
        adjusted = False

        for _ in range(10):
            conflicts = check_time_conflict(db, start_time, end_time, exclude_plan_id=plan.id)
            existing_slots_conflict = any(
                not (end_time < s.slot_start or start_time > s.slot_end)
                for s in used_slots if s.flight_plan_id != plan.id
            )

            if not conflicts and not existing_slots_conflict:
                break

            if plan.priority >= 8:
                break

            start_time += timedelta(minutes=5)
            end_time += timedelta(minutes=5)
            adjusted = True

        instructions_parts = []
        if adjusted:
            instructions_parts.append(
                f"由于流量原因，起飞时间调整至{start_time.strftime('%H:%M')}"
            )
        instructions_parts.append(f"起飞顺序: #{takeoff_seq}")
        instructions_parts.append(f"降落顺序: #{landing_seq}")

        if plan.priority >= 8:
            instructions_parts.append("【高优先级】优先起降权限")

        slot = models.ScheduleSlot(
            flight_plan_id=plan.id,
            slot_start=start_time,
            slot_end=end_time,
            runway_takeoff="RWY-01",
            runway_landing="RWY-01",
            takeoff_sequence=takeoff_seq,
            landing_sequence=landing_seq,
            instructions="; ".join(instructions_parts)
        )
        slots.append(slot)
        used_slots.append(slot)
        takeoff_seq += 1
        landing_seq += 1

    return slots


def auto_schedule_conflicting_flights(db: Session) -> List[dict]:
    now = datetime.utcnow()
    time_window = now + timedelta(hours=24)

    pending_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.status.in_([
            models.FlightPlanStatus.APPROVED,
            models.FlightPlanStatus.PENDING
        ]),
        models.FlightPlan.planned_departure_time >= now,
        models.FlightPlan.planned_departure_time <= time_window
    ).all()

    if not pending_plans:
        return []

    conflict_groups = []
    processed = set()

    for i, plan1 in enumerate(pending_plans):
        if plan1.id in processed:
            continue
        group = [plan1]
        processed.add(plan1.id)

        for plan2 in pending_plans[i + 1:]:
            if plan2.id in processed:
                continue
            time_overlap = not (plan2.planned_departure_time >= plan1.planned_arrival_time or
                               plan2.planned_arrival_time <= plan1.planned_departure_time)
            if time_overlap:
                alt_diff = abs(plan2.planned_altitude - plan1.planned_altitude)
                if alt_diff < 30:
                    group.append(plan2)
                    processed.add(plan2.id)

        if len(group) > 1:
            conflict_groups.append(group)

    all_scheduling_results = []

    for group in conflict_groups:
        group.sort(key=lambda p: (-p.priority, p.planned_departure_time))
        slots = generate_schedule_slots(db, group)

        for slot in slots:
            existing = db.query(models.ScheduleSlot).filter(
                models.ScheduleSlot.flight_plan_id == slot.flight_plan_id
            ).first()
            if existing:
                db.delete(existing)
            db.add(slot)
            db.flush()

            plan = db.query(models.FlightPlan).filter(
                models.FlightPlan.id == slot.flight_plan_id
            ).first()

            all_scheduling_results.append({
                "flight_plan_id": plan.id if plan else None,
                "plan_number": plan.plan_number if plan else None,
                "priority": plan.priority if plan else None,
                "original_departure": plan.planned_departure_time.isoformat() if plan else None,
                "scheduled_departure": slot.slot_start.isoformat(),
                "scheduled_arrival": slot.slot_end.isoformat(),
                "takeoff_sequence": slot.takeoff_sequence,
                "landing_sequence": slot.landing_sequence,
                "instructions": slot.instructions,
                "time_adjusted": plan.planned_departure_time != slot.slot_start if plan else False
            })

    db.commit()
    return all_scheduling_results


def handle_emergency_airspace_closure(db: Session, zone_id: int, reason: str,
                                      close_until: datetime) -> List[dict]:
    zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == zone_id).first()
    if not zone:
        return []

    zone.temporarily_closed = True
    zone.close_reason = reason
    zone.close_until = close_until
    db.commit()

    now = datetime.utcnow()
    affected_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.status.in_([
            models.FlightPlanStatus.APPROVED,
            models.FlightPlanStatus.IN_PROGRESS,
            models.FlightPlanStatus.PENDING
        ]),
        models.FlightPlan.planned_departure_time <= close_until,
        models.FlightPlan.planned_arrival_time >= now
    ).all()

    reroute_suggestions = []
    from ..services.route_service import generate_waypoints, is_point_in_zone

    for plan in affected_plans:
        waypoints = generate_waypoints(
            plan.start_latitude, plan.start_longitude,
            plan.end_latitude, plan.end_longitude,
            plan.planned_altitude
        )

        route_affected = any(
            is_point_in_zone(wp.latitude, wp.longitude, wp.altitude or 0, zone)
            for wp in waypoints
        )

        if not route_affected:
            continue

        original_route = f"({plan.start_latitude:.4f},{plan.start_longitude:.4f}) → ({plan.end_latitude:.4f},{plan.end_longitude:.4f})"

        new_start_lat = plan.start_latitude + 0.015
        new_end_lat = plan.end_latitude + 0.015
        new_waypoints = generate_waypoints(
            new_start_lat, plan.start_longitude,
            new_end_lat, plan.end_longitude,
            plan.planned_altitude + 30
        )
        suggested_route = f"({new_start_lat:.4f},{plan.start_longitude:.4f}) → ({new_end_lat:.4f},{plan.end_longitude:.4f})"

        action = "reroute" if plan.status != models.FlightPlanStatus.IN_PROGRESS else "return_to_base"
        delay = 10 if action == "reroute" else 0

        suggestion = {
            "flight_plan_id": plan.id,
            "plan_number": plan.plan_number,
            "pilot_id": plan.pilot_id,
            "drone_id": plan.drone_id,
            "original_route": original_route,
            "suggested_route": suggested_route,
            "waypoints": [wp.model_dump(mode='json') for wp in new_waypoints],
            "reason": f"空域{zone.name}临时关闭: {reason}",
            "estimated_delay_minutes": delay,
            "action": action,
            "flight_status": plan.status.value
        }
        reroute_suggestions.append(suggestion)

        alert = models.Alert(
            alert_type=models.AlertType.AIRSPACE_CLOSED,
            alert_level=models.AlertLevel.CRITICAL,
            title=f"空域{zone.name}临时关闭",
            message=f"原因: {reason}。建议{('改航绕行' if action == 'reroute' else '立即返航')}。",
            flight_plan_id=plan.id,
            drone_id=plan.drone_id,
            user_id=plan.pilot_id,
            zone_id=zone_id
        )
        db.add(alert)

    db.commit()
    return reroute_suggestions
