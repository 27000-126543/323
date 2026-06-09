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
    if zone.center_latitude and zone.center_longitude and zone.radius:
        dist = calculate_distance(lat, lon, zone.center_latitude, zone.center_longitude)
        if dist <= zone.radius:
            if zone.min_altitude <= altitude <= zone.max_altitude:
                return True
        return False

    if (zone.min_latitude <= lat <= zone.max_latitude and
            zone.min_longitude <= lon <= zone.max_longitude):
        if zone.min_altitude <= altitude <= zone.max_altitude:
            return True
    return False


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

    for wp in waypoints:
        for zone in zones:
            if zone.temporarily_closed:
                if is_point_in_zone(wp.latitude, wp.longitude, wp.altitude or 0, zone):
                    conflict_found = True
                    close_info = f"(关闭至{zone.close_until})" if zone.close_until else ""
                    issues.append(f"航线经过临时关闭空域: {zone.name} {close_info}")
                    suggestions.append({
                        "type": "reroute",
                        "description": f"建议绕开空域{zone.name}，调整航线纬度±0.01°",
                        "suggested_altitude": None
                    })

            if zone.zone_type in [models.AirspaceZoneType.PROHIBITED, models.AirspaceZoneType.RESTRICTED]:
                if is_point_in_zone(wp.latitude, wp.longitude, wp.altitude or 0, zone):
                    conflict_found = True
                    issues.append(f"航线穿越{zone.zone_type.value}空域: {zone.name}")
                    alt_suggest = zone.max_altitude + 20 if zone.max_altitude < 500 else None
                    suggestions.append({
                        "type": "altitude",
                        "description": f"建议调整飞行高度至{alt_suggest}米以上" if alt_suggest else "建议绕行",
                        "suggested_altitude": alt_suggest
                    })

            if wp.altitude and zone.max_altitude:
                if is_point_in_zone(wp.latitude, wp.longitude, wp.altitude, zone):
                    if wp.altitude > zone.max_altitude:
                        conflict_found = True
                        issues.append(f"高度超过空域{zone.name}限制({zone.max_altitude}米)")
                        suggestions.append({
                            "type": "altitude",
                            "description": f"建议降低高度至{zone.max_altitude - 10}米以下",
                            "suggested_altitude": zone.max_altitude - 10
                        })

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
                    "description": f"建议调整高度至{alt_suggest:.0f}米以避让",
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
