import sys
import os

sys.path.insert(0, r"d:\新项目\323")
os.chdir(r"d:\新项目\323")

result_lines = []

def log(msg):
    result_lines.append(msg)
    print(msg)

log("=" * 60)
log("代码级验证 (不启动服务)")
log("=" * 60)

# 1. 验证PositionReportBase中drone_id是Optional
log("\n[验证1] PositionReportCreate.drone_id 是否为 Optional")
from pydantic import ValidationError
from app import schemas
try:
    p = schemas.PositionReportCreate(
        latitude=30.40, longitude=104.05, altitude=50.0,
        speed=10.0, heading=0.0, battery_level=80.0
    )
    log(f"  [OK] body不带drone_id可以通过校验，drone_id={p.drone_id}")
except ValidationError as e:
    log(f"  [FAIL] {e}")

try:
    p = schemas.PositionReportCreate(
        drone_id=2, latitude=30.40, longitude=104.05, altitude=50.0
    )
    log(f"  [OK] body带drone_id也可以: {p.drone_id}")
except ValidationError as e:
    log(f"  [FAIL] {e}")

# 2. 验证空域2D判断与超高检测
log("\n[验证2] 2D经纬度判断 + 超高检测")
from app.services.route_service import is_point_in_zone, is_point_in_zone_2d
from app import models

agri_zone = models.AirspaceZone(
    id=100,
    name="测试农业区",
    zone_type=models.AirspaceZoneType.AGRICULTURAL,
    min_latitude=30.45, max_latitude=30.55,
    min_longitude=104.15, max_longitude=104.30,
    min_altitude=0, max_altitude=50,
    temporarily_closed=False, is_active=True,
    priority=1
)

# 测试点：在区域范围内，高度80米（超高）
lat, lon, alt = 30.48, 104.20, 80.0

result_2d = is_point_in_zone_2d(lat, lon, agri_zone)
result_3d = is_point_in_zone(lat, lon, alt, agri_zone)
log(f"  点({lat}, {lon}) 高度{alt}m (农业区限高50m)")
log(f"  2D经纬度判断: {'在区域内 ✅' if result_2d else '不在区域内 ❌'}")
log(f"  3D含高度判断: {'在区域内' if result_3d else '不在区域内 (超高正常排除3D)'}")
log(f"  结论: 2D判断可用于超高检测 -> {'修复成功 ✅' if result_2d else '修复失败 ❌'}")

# 3. 验证check_airspace_conflicts检测超高
log("\n[验证3] check_airspace_conflicts 农业区超高检测结果")
from datetime import datetime, timedelta, timezone
from app.services.route_service import check_airspace_conflicts
from app.database import SessionLocal, Base, engine
from app import models
from sqlalchemy.orm import Session

Base.metadata.create_all(bind=engine)
db = SessionLocal()
try:
    zones = db.query(models.AirspaceZone).filter(
        models.AirspaceZone.zone_type == models.AirspaceZoneType.AGRICULTURAL
    ).all()
    if not zones:
        db.add(agri_zone)
        db.commit()
        db.refresh(agri_zone)
        zones = [agri_zone]

    z = zones[0]
    log(f"  使用空域: {z.name} 类型={z.zone_type} 限高={z.max_altitude}m")
    log(f"  范围: 纬度[{z.min_latitude}, {z.max_latitude}] 经度[{z.min_longitude}, {z.max_longitude}]")

    # 创建测试航点：在区域内，高度80米
    from app import schemas
    waypoints = [
        schemas.Waypoint(
            latitude=(z.min_latitude + z.max_latitude) / 2,
            longitude=(z.min_longitude + z.max_longitude) / 2,
            altitude=80.0,
            estimated_time=datetime.now(timezone.utc)
        )
    ]
    now = datetime.now(timezone.utc)
    conflict, issues, suggestions = check_airspace_conflicts(
        db, waypoints, now, now + timedelta(hours=1)
    )
    log(f"  测试航点高度=80.0m  限高={z.max_altitude}m")
    log(f"  conflict_detected={conflict}")
    log(f"  issues ({len(issues)}):")
    for i in issues:
        tag = " ✅" if ("农业" in i or "超高" in i) else ""
        log(f"    - {i}{tag}")
    log(f"  suggestions ({len(suggestions)}):")
    for s in suggestions:
        alt = s.get('suggested_altitude')
        tag = " ✅" if (alt and alt <= z.max_altitude) or ("高度" in s.get('description', '')) else ""
        log(f"    - {s.get('description')} (建议高度={alt}m){tag}")

    has_issue = any("超高" in i or "农业作业区" in i for i in issues)
    has_sug = any(s.get('type') == 'altitude' for s in suggestions)
    log(f"  总体: {'✅ 精细限高校验修复成功！' if (conflict and has_issue and has_sug) else '❌ 仍有问题'}")

finally:
    db.close()

# 保存结果
with open(r"d:\新项目\323\code_verification.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(result_lines))
