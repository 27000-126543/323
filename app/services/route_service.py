import math
from datetime import datetime, timedelta
from typing import List, Optional, Tuple
from sqlalchemy.orm import Session
from .. import models, schemas
import json


def calculate_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def is_point_in_zone(lat: float, lon: float, altitude: float,
                     zone: models.AirspaceZone) -> bool:
    if not is_point_in_zone_2d(lat, lon, zone):
        return False
    if zone.min_altitude is not None and altitude < zone.min_altitude:
        return False
    if zone.max_altitude is not None and altitude > zone.max_altitude:
        return False
    return True


def is_point_in_zone_2d(lat: float, lon: float, zone: models.AirspaceZone) -> bool:
    if zone.center_latitude and zone.center_longitude and zone.radius:
        dist = calculate_distance(lat, lon, zone.center_latitude, zone.center_longitude)
        return dist <= zone.radius
    return (zone.min_latitude is not None and zone.max_latitude is not None
            and zone.min_longitude is not None and zone.max_longitude is not None
            and zone.min_latitude <= lat <= zone.max_latitude
            and zone.min_longitude <= lon <= zone.max_longitude)


def generate_waypoints(start_lat: float, start_lon: float,
                       end_lat: float, end_lon: float,
                       altitude: float, num_points: int = 5) -> List[schemas.Waypoint]:
    waypoints = []
    total_distance = calculate_distance(start_lat, start_lon, end_lat, end_lon)
    start_time = datetime.utcnow()

    for i in range(num_points + 1):
        ratio = i / num_points
        lat = start_lat + (end_lat - start_lat) * ratio
        lon = start_lon + (end_lon - start_lon) * ratio
        est_time = start_time + timedelta(seconds=int((total_distance * ratio) / 15))

        waypoints.append(schemas.Waypoint(
            latitude=lat,
            longitude=lon,
            altitude=altitude,
            estimated_time=est_time
        ))
    return waypoints


def check_weather_conditions(db: Session, lat: float, lon: float,
                             start_time: datetime, end_time: datetime) -> Tuple[bool, List[str]]:
    issues = []
    safe = True

    weathers = db.query(models.WeatherCondition).filter(
        models.WeatherCondition.latitude.isnot(None),
        models.WeatherCondition.timestamp >= start_time - timedelta(hours=1),
        models.WeatherCondition.timestamp <= end_time + timedelta(hours=1)
    ).all()

    for weather in weathers:
        if weather.latitude and weather.longitude:
            dist = calculate_distance(lat, lon, weather.latitude, weather.longitude)
            if dist < 50000:
                if weather.thunderstorm:
                    safe = False
                    issues.append(f"雷暴天气预警 (距当前位置{dist:.0f}米)")
                if weather.fog and weather.visibility and weather.visibility < 1000:
                    safe = False
                    issues.append(f"低能见度雾天 (能见度{weather.visibility}米)")
                if weather.wind_speed and weather.wind_speed > 12:
                    safe = False
                    issues.append(f"风速过大 ({weather.wind_speed}m/s)")
                if weather.precipitation and weather.precipitation > 5:
                    issues.append(f"降水天气 (降水量{weather.precipitation}mm/h)")
    return safe, issues


def check_airspace_conflicts(db: Session, waypoints: List[schemas.Waypoint],
                             start_time: datetime, end_time: datetime,
                             exclude_plan_id: Optional[int] = None) -> Tuple[bool, List[str], List[dict]]:
    issues = []
    suggestions = []
    conflict_found = False

    zones = db.query(models.AirspaceZone).filter(
        models.AirspaceZone.is_active == True
    ).all()

    violated_zones = set()

    for wp in waypoints:
        wp_alt = wp.altitude or 0
        for zone in zones:
            zone_key = zone.id

            if not is_point_in_zone_2d(wp.latitude, wp.longitude, zone):
                continue

            if zone.temporarily_closed and zone_key not in violated_zones:
                conflict_found = True
                violated_zones.add(zone_key)
                close_info = f"(关闭至{zone.close_until.strftime('%Y-%m-%d %H:%M')})" if zone.close_until else ""
                issues.append(f"航线经过临时关闭空域: {zone.name} {close_info}")
                suggestions.append({
                    "type": "reroute",
                    "description": f"空域{zone.name}临时关闭，建议绕开或调整时段",
                    "suggested_altitude": None
                })
                continue

            if zone.zone_type in [models.AirspaceZoneType.PROHIBITED] and zone_key not in violated_zones:
                conflict_found = True
                violated_zones.add(zone_key)
                issues.append(f"航线穿越禁飞空域: {zone.name}，严禁任何无人机进入")
                suggestions.append({
                    "type": "reroute",
                    "description": f"{zone.name}为禁飞区，必须绕行！建议调整航线纬度±0.02°避开该区域",
                    "suggested_altitude": None
                })
                continue

            if zone.zone_type in [models.AirspaceZoneType.RESTRICTED] and zone_key not in violated_zones:
                conflict_found = True
                violated_zones.add(zone_key)
                issues.append(f"航线穿越限制空域: {zone.name}，需获得特殊许可")
                alt_suggest = zone.max_altitude + 30 if zone.max_altitude and zone.max_altitude < 500 else None
                suggestions.append({
                    "type": "altitude",
                    "description": f"建议申请许可或提升高度至{alt_suggest}米以上绕行" if alt_suggest else "建议绕行并申请许可",
                    "suggested_altitude": alt_suggest
                })
                continue

            if zone.max_altitude is not None and wp_alt > zone.max_altitude and zone_key not in violated_zones:
                conflict_found = True
                violated_zones.add(zone_key)
                over_alt = wp_alt - zone.max_altitude
                zone_type_desc = {
                    models.AirspaceZoneType.CONTROLLED: "管制区",
                    models.AirspaceZoneType.RESTRICTED: "限制区",
                    models.AirspaceZoneType.DANGER: "危险区",
                    models.AirspaceZoneType.PROHIBITED: "禁飞区",
                    models.AirspaceZoneType.AGRICULTURAL: "农业作业区",
                    models.AirspaceZoneType.FREELY_USABLE: "自由飞行区",
                }.get(zone.zone_type, "空域")

                issues.append(
                    f"【{zone_type_desc}超高】{zone.name}: "
                    f"计划高度{wp_alt:.0f}米，限高{zone.max_altitude:.0f}米，超高{over_alt:.0f}米"
                )

                safe_alt = max(0, zone.max_altitude - 5)
                special_note = ""
                if zone.zone_type == models.AirspaceZoneType.AGRICULTURAL:
                    special_note = "（农业作业区为植保作业专用，需低飞避免漂移）"
                elif zone.zone_type == models.AirspaceZoneType.FREELY_USABLE:
                    special_note = "（休闲飞行区，低空更安全）"
                elif zone.zone_type == models.AirspaceZoneType.CONTROLLED:
                    special_note = "（管制区需严格遵守高度限制）"

                suggestions.append({
                    "type": "altitude",
                    "description": f"建议将高度降至{safe_alt:.0f}米以下{special_note}",
                    "suggested_altitude": round(safe_alt, 0)
                })
                continue

    existing_plans = db.query(models.FlightPlan).filter(
        models.FlightPlan.status.in_([
            models.FlightPlanStatus.APPROVED,
            models.FlightPlanStatus.IN_PROGRESS,
            models.FlightPlanStatus.MODIFIED
        ])
    )
    if exclude_plan_id:
        existing_plans = existing_plans.filter(models.FlightPlan.id != exclude_plan_id)
    existing_plans = existing_plans.all()

    for plan in existing_plans:
        time_overlap = not (end_time < plan.planned_departure_time or
                           start_time > plan.planned_arrival_time)
        if time_overlap:
            alt_diff = abs((waypoints[0].altitude or 0) - plan.planned_altitude)
            if alt_diff < 30:
                conflict_found = True
                issues.append(f"与飞行计划{plan.plan_number}存在空域冲突 (高度差{alt_diff:.0f}米)")
                time_suggest = start_time + timedelta(minutes=15)
                alt_suggest = plan.planned_altitude + 50
                suggestions.append({
                    "type": "time",
                    "description": f"建议推迟15分钟起飞至{time_suggest.strftime('%H:%M')}",
                    "suggested_time": time_suggest
                })
                suggestions.append({
                    "type": "altitude",
                    "description": f"建议调整高度至{alt_suggest:.0f}米以避让（与现有计划保持50米高差）",
                    "suggested_altitude": alt_suggest
                })

    return conflict_found, issues, suggestions


def recommend_optimal_route(db: Session, start_lat: float, start_lon: float,
                            end_lat: float, end_lon: float, altitude: float,
                            start_time: datetime, end_time: datetime) -> dict:
    base_waypoints = generate_waypoints(start_lat, start_lon, end_lat, end_lon, altitude)

    conflict, issues, suggestions = check_airspace_conflicts(
        db, base_waypoints, start_time, end_time
    )
    weather_safe, weather_issues = check_weather_conditions(
        db, (start_lat + end_lat) / 2, (start_lon + end_lon) / 2, start_time, end_time
    )

    all_issues = issues + weather_issues
    safe = not conflict and weather_safe

    route_data = {
        "waypoints": [wp.model_dump(mode='json') for wp in base_waypoints],
        "total_distance": calculate_distance(start_lat, start_lon, end_lat, end_lon),
        "estimated_duration_minutes": int((end_time - start_time).total_seconds() / 60),
        "is_compliant": safe,
        "issues": all_issues,
        "conflict_detected": conflict,
        "weather_safe": weather_safe,
        "suggestions": suggestions
    }

    return route_data


def validate_flight_plan_compliance(db: Session, plan: models.FlightPlan) -> dict:
    waypoints_data = json.loads(plan.recommended_route) if plan.recommended_route else []
    waypoints = [schemas.Waypoint(**wp) for wp in waypoints_data] if waypoints_data else []

    if not waypoints:
        waypoints = generate_waypoints(
            plan.start_latitude, plan.start_longitude,
            plan.end_latitude, plan.end_longitude,
            plan.planned_altitude
        )

    conflict, issues, suggestions = check_airspace_conflicts(
        db, waypoints, plan.planned_departure_time, plan.planned_arrival_time,
        exclude_plan_id=plan.id
    )
    weather_safe, weather_issues = check_weather_conditions(
        db, (plan.start_latitude + plan.end_latitude) / 2,
        (plan.start_longitude + plan.end_longitude) / 2,
        plan.planned_departure_time, plan.planned_arrival_time
    )

    all_issues = issues + weather_issues
    compliance_result = {
        "height_check": plan.planned_altitude <= 120,
        "time_check": plan.planned_departure_time < plan.planned_arrival_time,
        "airspace_check": not conflict,
        "weather_check": weather_safe,
        "duration_check": (plan.planned_arrival_time - plan.planned_departure_time).total_seconds() <= 7200,
        "issues": all_issues,
        "suggestions": suggestions
    }

    return compliance_result
