from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from .. import models, schemas
from typing import Optional
import json


def generate_daily_report(db: Session, report_date: Optional[datetime] = None) -> models.DailyReport:
    if report_date is None:
        report_date = datetime.utcnow().date()
    else:
        report_date = report_date.date()

    start_of_day = datetime.combine(report_date, datetime.min.time())
    end_of_day = datetime.combine(report_date, datetime.max.time())

    existing = db.query(models.DailyReport).filter(
        models.DailyReport.report_date == start_of_day
    ).first()
    if existing:
        return existing

    total_flights = db.query(models.FlightPlan).filter(
        models.FlightPlan.planned_departure_time >= start_of_day,
        models.FlightPlan.planned_departure_time <= end_of_day
    ).count()

    approved_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.created_at >= start_of_day,
        models.FlightPlan.created_at <= end_of_day,
        models.FlightPlan.status == models.FlightPlanStatus.APPROVED
    ).count()

    rejected_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.created_at >= start_of_day,
        models.FlightPlan.created_at <= end_of_day,
        models.FlightPlan.status == models.FlightPlanStatus.REJECTED
    ).count()

    completed_flights = db.query(models.FlightPlan).filter(
        models.FlightPlan.status == models.FlightPlanStatus.COMPLETED,
        models.FlightPlan.updated_at >= start_of_day,
        models.FlightPlan.updated_at <= end_of_day
    ).count()

    cancelled_flights = db.query(models.FlightPlan).filter(
        models.FlightPlan.status == models.FlightPlanStatus.CANCELLED,
        models.FlightPlan.updated_at >= start_of_day,
        models.FlightPlan.updated_at <= end_of_day
    ).count()

    conflict_count = db.query(models.FlightPlan).filter(
        models.FlightPlan.conflict_detected == True,
        models.FlightPlan.created_at >= start_of_day,
        models.FlightPlan.created_at <= end_of_day
    ).count()

    violation_count = db.query(models.ViolationRecord).filter(
        models.ViolationRecord.timestamp >= start_of_day,
        models.ViolationRecord.timestamp <= end_of_day
    ).count()

    violation_rate = (violation_count / completed_flights * 100) if completed_flights > 0 else 0.0

    alert_count = db.query(models.Alert).filter(
        models.Alert.created_at >= start_of_day,
        models.Alert.created_at <= end_of_day
    ).count()

    completed_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.status == models.FlightPlanStatus.COMPLETED,
        models.FlightPlan.planned_departure_time >= start_of_day,
        models.FlightPlan.planned_departure_time <= end_of_day
    ).all()

    total_flight_minutes = 0
    for plan in completed_plans:
        duration = (plan.planned_arrival_time - plan.planned_departure_time).total_seconds() / 60
        total_flight_minutes += int(duration)

    active_drones = db.query(models.Drone).filter(
        models.Drone.status == models.DroneStatus.FLYING
    ).count()

    zones = db.query(models.AirspaceZone).all()
    regional_stats = {}

    total_available_minutes = 0
    total_used_minutes = 0

    for zone in zones:
        zone_flights = 0
        zone_used_minutes = 0

        for plan in completed_plans:
            waypoints_mid_lat = (plan.start_latitude + plan.end_latitude) / 2
            waypoints_mid_lon = (plan.start_longitude + plan.end_longitude) / 2

            if (zone.min_latitude <= waypoints_mid_lat <= zone.max_latitude and
                    zone.min_longitude <= waypoints_mid_lon <= zone.max_longitude):
                zone_flights += 1
                zone_used_minutes += int((plan.planned_arrival_time -
                                         plan.planned_departure_time).total_seconds() / 60)

        zone_available = 24 * 60
        zone_util = (zone_used_minutes / zone_available * 100) if zone_available > 0 else 0.0

        regional_stats[zone.name] = {
            "flight_count": zone_flights,
            "used_minutes": zone_used_minutes,
            "utilization_rate": round(zone_util, 2)
        }

        total_available_minutes += zone_available
        total_used_minutes += zone_used_minutes

    airspace_utilization_rate = (total_used_minutes / total_available_minutes * 100) if total_available_minutes > 0 else 0.0

    report = models.DailyReport(
        report_date=start_of_day,
        total_flights=total_flights,
        approved_plans=approved_plans,
        rejected_plans=rejected_plans,
        completed_flights=completed_flights,
        cancelled_flights=cancelled_flights,
        conflict_count=conflict_count,
        violation_count=violation_count,
        violation_rate=round(violation_rate, 2),
        alert_count=alert_count,
        airspace_utilization_rate=round(airspace_utilization_rate, 2),
        total_flight_minutes=total_flight_minutes,
        active_drones=active_drones,
        regional_stats=json.dumps(regional_stats, ensure_ascii=False)
    )

    db.add(report)
    db.commit()
    db.refresh(report)

    return report


def get_report_statistics(db: Session, start_date: datetime, end_date: datetime,
                          zone_id: Optional[int] = None) -> dict:
    reports = db.query(models.DailyReport).filter(
        models.DailyReport.report_date >= start_date,
        models.DailyReport.report_date <= end_date
    ).all()

    if not reports:
        return {}

    summary = {
        "period": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "days_covered": len(reports)
        },
        "summary": {
            "total_flights": sum(r.total_flights for r in reports),
            "approved_plans": sum(r.approved_plans for r in reports),
            "rejected_plans": sum(r.rejected_plans for r in reports),
            "completed_flights": sum(r.completed_flights for r in reports),
            "cancelled_flights": sum(r.cancelled_flights for r in reports),
            "conflict_count": sum(r.conflict_count for r in reports),
            "violation_count": sum(r.violation_count for r in reports),
            "alert_count": sum(r.alert_count for r in reports),
            "total_flight_minutes": sum(r.total_flight_minutes for r in reports),
            "avg_violation_rate": round(
                sum(r.violation_rate for r in reports) / len(reports), 2
            ) if reports else 0.0,
            "avg_utilization_rate": round(
                sum(r.airspace_utilization_rate for r in reports) / len(reports), 2
            ) if reports else 0.0,
            "approval_rate": round(
                sum(r.approved_plans for r in reports) /
                max(1, sum(r.approved_plans + r.rejected_plans for r in reports)) * 100, 2
            )
        },
        "daily_data": [
            {
                "date": r.report_date.isoformat(),
                "total_flights": r.total_flights,
                "completed_flights": r.completed_flights,
                "conflict_count": r.conflict_count,
                "violation_count": r.violation_count,
                "violation_rate": r.violation_rate,
                "utilization_rate": r.airspace_utilization_rate,
                "alert_count": r.alert_count
            }
            for r in reports
        ]
    }

    if zone_id:
        zone = db.query(models.AirspaceZone).filter(models.AirspaceZone.id == zone_id).first()
        if zone:
            zone_regional_stats = []
            for r in reports:
                if r.regional_stats:
                    try:
                        stats = json.loads(r.regional_stats)
                        if zone.name in stats:
                            zone_regional_stats.append({
                                "date": r.report_date.isoformat(),
                                "zone_data": stats[zone.name]
                            })
                    except json.JSONDecodeError:
                        pass
            summary["zone_specific"] = {
                "zone_id": zone_id,
                "zone_name": zone.name,
                "zone_type": zone.zone_type.value,
                "daily_stats": zone_regional_stats
            }

    return summary


def export_report_csv(report_data: dict) -> str:
    lines = []
    lines.append("智慧低空空域管理系统 - 空域运行报告")
    lines.append("")

    if "period" in report_data:
        lines.append(f"统计周期: {report_data['period']['start_date']} 至 {report_data['period']['end_date']}")
        lines.append(f"覆盖天数: {report_data['period']['days_covered']} 天")
        lines.append("")

    if "summary" in report_data:
        s = report_data["summary"]
        lines.append("=== 总体统计 ===")
        lines.append(f"总飞行架次,{s['total_flights']}")
        lines.append(f"已批准计划,{s['approved_plans']}")
        lines.append(f"已拒绝计划,{s['rejected_plans']}")
        lines.append(f"已完成飞行,{s['completed_flights']}")
        lines.append(f"已取消飞行,{s['cancelled_flights']}")
        lines.append(f"冲突次数,{s['conflict_count']}")
        lines.append(f"违规次数,{s['violation_count']}")
        lines.append(f"告警次数,{s['alert_count']}")
        lines.append(f"总飞行时长(分钟),{s['total_flight_minutes']}")
        lines.append(f"平均违规率(%),{s['avg_violation_rate']}")
        lines.append(f"平均空域利用率(%),{s['avg_utilization_rate']}")
        lines.append(f"计划审批通过率(%),{s['approval_rate']}")
        lines.append("")

    if "daily_data" in report_data:
        lines.append("=== 每日数据 ===")
        lines.append("日期,总架次,完成架次,冲突数,违规数,违规率%,利用率%,告警数")
        for d in report_data["daily_data"]:
            lines.append(
                f"{d['date']},{d['total_flights']},{d['completed_flights']},"
                f"{d['conflict_count']},{d['violation_count']},{d['violation_rate']},"
                f"{d['utilization_rate']},{d['alert_count']}"
            )

    return "\n".join(lines)
