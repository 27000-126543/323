import urllib.request
import json
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

BASE = "http://127.0.0.1:8000"

def get(path):
    r = urllib.request.urlopen(BASE + path)
    return json.loads(r.read())

def post(path, data):
    data_bytes = json.dumps(data).encode('utf-8')
    req = urllib.request.Request(
        BASE + path,
        data=data_bytes,
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    r = urllib.request.urlopen(req)
    return json.loads(r.read())

print("=" * 60)
print("测试1: 获取用户列表")
print("=" * 60)
users = get("/api/users")
for u in users:
    print(f"  ID:{u['id']} {u['username']} - {u['role']} - 信用分:{u['credit_score']}")

print()
print("=" * 60)
print("测试2: 获取空域区域")
print("=" * 60)
zones = get("/api/airspace/zones")
for z in zones:
    status = "关闭" if z['temporarily_closed'] else "开放"
    print(f"  ID:{z['id']} {z['name']} - {z['zone_type']} - {status}")

print()
print("=" * 60)
print("测试3: 获取无人机列表")
print("=" * 60)
drones = get("/api/drones")
for d in drones:
    print(f"  ID:{d['id']} {d['serial_number']} - {d['model']} - {d['status']}")

print()
print("=" * 60)
print("测试4: 申报飞行计划")
print("=" * 60)
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc)
dep = (now + timedelta(hours=1)).isoformat()
arr = (now + timedelta(hours=2)).isoformat()

plan_data = {
    "pilot_id": 1,
    "drone_id": 1,
    "task_type": "aerial_photography",
    "purpose": "城市测绘",
    "start_latitude": 30.40,
    "start_longitude": 104.05,
    "end_latitude": 30.42,
    "end_longitude": 104.10,
    "planned_departure_time": dep,
    "planned_arrival_time": arr,
    "planned_altitude": 80.0,
    "priority": 5,
    "area_size": 10000.0,
    "service_duration_minutes": 60
}
plan = post("/api/flight-plans", plan_data)
print(f"  计划编号: {plan['plan_number']}")
print(f"  状态: {plan['status']}")
print(f"  冲突检测: {plan['conflict_detected']}")
print(f"  合规校验: {plan['compliance_checked']}")
if plan.get('conflict_suggestions'):
    print(f"  调整建议: {len(plan['conflict_suggestions'])}条")
    for s in plan['conflict_suggestions']:
        print(f"    - {s['description']}")
if plan.get('conflict_details'):
    print(f"  问题详情: {plan['conflict_details']}")

print()
print("=" * 60)
print("测试5: 无人机上报位置 (模拟越界)")
print("=" * 60)
pos_data = {
    "drone_id": 1,
    "flight_plan_id": plan['id'],
    "latitude": 30.60,
    "longitude": 103.97,
    "altitude": 150.0,
    "speed": 12.5,
    "heading": 90.0,
    "battery_level": 85.0
}
pos = post("/api/drones/1/position", pos_data)
print(f"  位置ID: {pos['id']}")
print(f"  是否在围栏内: {pos['is_inside_geofence']}")
print(f"  高度: {pos['altitude']}m")

print()
print("=" * 60)
print("测试6: 获取告警列表")
print("=" * 60)
alerts = get("/api/reports/alerts?limit=5")
print(f"  共找到 {len(alerts)} 条告警")
for a in alerts:
    print(f"  [{a['alert_level']}] {a['title']}")

print()
print("=" * 60)
print("测试7: 获取信用分概况")
print("=" * 60)
credit = get("/api/credits/users/1")
print(f"  用户: {credit['username']}")
print(f"  当前信用分: {credit['current_score']}")
print(f"  权限状态: {credit['action_message']}")
print(f"  是否受限: {credit['is_restricted']}")

print()
print("=" * 60)
print("测试8: 完成飞行计划（触发计费和信用奖励）")
print("=" * 60)
completed = post(f"/api/flight-plans/{plan['id']}/complete", {})
print(f"  计划状态: {completed['status']}")
billing = get(f"/api/billing?user_id=1")
if billing:
    b = billing[-1]
    print(f"  账单号: {b['invoice_number']}")
    print(f"  总金额: ¥{b['total_amount']}")
    print(f"  明细: 基础¥{b['base_fee']} + 面积¥{b['area_fee']} + 时长¥{b['duration_fee']} - 优惠¥{b['discount']}")

print()
print("=" * 60)
print("测试9: 生成每日报告")
print("=" * 60)
report = post("/api/reports/daily", {})
print(f"  报告日期: {report['report_date'][:10]}")
print(f"  总飞行架次: {report['total_flights']}")
print(f"  完成架次: {report['completed_flights']}")
print(f"  冲突次数: {report['conflict_count']}")
print(f"  违规率: {report['violation_rate']}%")
print(f"  空域利用率: {report['airspace_utilization_rate']}%")
print(f"  活跃无人机: {report['active_drones']}")

print()
print("=" * 60)
print("测试10: 获取WebSocket状态")
print("=" * 60)
ws_status = get("/ws/status")
print(f"  当前连接数: {ws_status['total_connections']}")
for role, count in ws_status['connected_clients'].items():
    print(f"    {role}: {count}个连接")

print()
print("=" * 60)
print(" [OK] 全部核心API测试通过!")
print("=" * 60)
print()
print("Swagger文档: http://127.0.0.1:8000/docs")
print("ReDoc文档: http://127.0.0.1:8000/redoc")
print("WebSocket接入点:")
print("  飞手: ws://127.0.0.1:8000/ws/pilot")
print("  空管: ws://127.0.0.1:8000/ws/atc")
print("  监管: ws://127.0.0.1:8000/ws/regulator")
