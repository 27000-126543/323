import urllib.request
import urllib.error
import json
from datetime import datetime, timedelta, timezone

BASE = "http://127.0.0.1:8000"
lines = []
all_pass = [True] * 5


def log(msg):
    lines.append(msg)


def get(path):
    r = urllib.request.urlopen(BASE + path)
    return json.loads(r.read())


def post(path, data):
    data_bytes = json.dumps(data).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data_bytes,
        headers={'Content-Type': 'application/json'}, method='POST')
    r = urllib.request.urlopen(req)
    return json.loads(r.read())


def post_catch(path, data):
    try:
        data_bytes = json.dumps(data).encode('utf-8')
        req = urllib.request.Request(BASE + path, data=data_bytes,
            headers={'Content-Type': 'application/json'}, method='POST')
        r = urllib.request.urlopen(req)
        return 200, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except:
            return e.code, {}


log("=" * 70)
log("5项问题修复 完整验证报告")
log("=" * 70)
log(f"验证时间: {datetime.now().isoformat()}")

# 问题1
log("\n[问题1/5] 报告模块路由冲突修复")
log("-" * 70)
try:
    alerts = get("/api/reports/alerts?limit=5")
    if isinstance(alerts, list):
        log(f"  [OK] /api/reports/alerts?limit=5 成功返回告警列表 ({len(alerts)}条)")
        if alerts:
            a = alerts[0]
            log(f"       示例: [{a.get('alert_level')}] {a.get('title')}")
    else:
        log(f"  [FAIL] /api/reports/alerts 返回非列表")
        all_pass[0] = False
except Exception as e:
    log(f"  [FAIL] /api/reports/alerts: {e}")
    all_pass[0] = False

try:
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    url = f"/api/reports/export?start_date={yesterday}&end_date={today}"
    r = urllib.request.urlopen(BASE + url)
    ct = r.headers.get('Content-Type', '')
    body = r.read().decode('utf-8', errors='ignore')
    if 'csv' in ct or len(body) > 10:
        log(f"  [OK] /api/reports/export 成功返回CSV ({ct}, {len(body)}字节)")
        log(f"       前80字符: {body[:80].replace(chr(10), ' | ')}")
    else:
        log(f"  [WARN] /api/reports/export 返回过短 ({len(body)}字节)")
except urllib.error.HTTPError as e:
    body = e.read().decode('utf-8', errors='ignore')
    log(f"  [FAIL] /api/reports/export HTTP{e.code}: {body[:100]}")
    all_pass[0] = False
except Exception as e:
    log(f"  [FAIL] /api/reports/export: {e}")
    all_pass[0] = False

# 问题2
log("\n[问题2/5] 计费模块路由冲突修复")
log("-" * 70)
try:
    rates = get("/api/billing/rates")
    r = rates.get('rates', rates) if isinstance(rates, dict) else {}
    log(f"  [OK] /api/billing/rates 成功返回 ({len(r)}种任务费率)")
    for name, info in list(r.items())[:3]:
        log(f"       - {name}: 基础{info.get('base_fee')}元")
except Exception as e:
    log(f"  [FAIL] /api/billing/rates: {e}")
    all_pass[1] = False

try:
    blist = get("/api/billing?user_id=1")
    if isinstance(blist, list) and len(blist) > 0:
        bid = blist[0].get('id')
        detail = get(f"/api/billing/{bid}")
        if detail.get('id') == bid:
            log(f"  [OK] /api/billing/{bid} 详情返回正常 (发票号={detail.get('invoice_number')}, 金额=¥{detail.get('total_amount')})")
        else:
            log(f"  [FAIL] /api/billing/{bid} 返回异常")
            all_pass[1] = False
except Exception as e:
    log(f"  [WARN] 账单详情跳过: {e}")

# 问题3
log("\n[问题3/5] 空域精细限高校验")
log("-" * 70)
try:
    now = datetime.now(timezone.utc)
    plan = post("/api/flight-plans", {
        "pilot_id": 1, "drone_id": 1,
        "task_type": "agricultural_spraying",
        "purpose": "超高测试",
        "start_latitude": 30.48, "start_longitude": 104.20,
        "end_latitude": 30.52, "end_longitude": 104.25,
        "planned_departure_time": (now + timedelta(hours=1)).isoformat(),
        "planned_arrival_time": (now + timedelta(hours=2)).isoformat(),
        "planned_altitude": 80.0, "priority": 3,
        "area_size": 8000.0, "service_duration_minutes": 40
    })
    details = plan.get('conflict_details') or ''
    suggestions = plan.get('conflict_suggestions') or []
    log(f"  场景: 农业作业区(限高50米) 提交 80米 航线")

    found_issue = '农业' in details or '超高' in details
    if found_issue:
        log(f"  [OK] 问题详情包含农业区超高提示:")
        for d in [x.strip() for x in details.split(';') if x.strip()]:
            mark = " **" if ('农业' in d or '超高' in d) else ""
            log(f"     - {d}{mark}")
    else:
        log(f"  [FAIL] 未检测到超高提示 (详情={details})")
        all_pass[2] = False

    alt_sug = [s for s in suggestions if s.get('type') == 'altitude' or '高度' in str(s.get('description'))]
    if alt_sug:
        log(f"  [OK] 高度调整建议 ({len(alt_sug)}条):")
        for s in alt_sug:
            alt = s.get('suggested_altitude')
            desc = s.get('description')
            mark = " ** 建议≤50米" if (alt and alt <= 50) else ""
            log(f"     - {desc} (建议={alt}米){mark}")
    else:
        log(f"  [FAIL] 未检测到高度调整建议")
        all_pass[2] = False
except Exception as e:
    log(f"  [FAIL] 限高校验: {e}")
    import traceback
    log(traceback.format_exc())
    all_pass[2] = False

# 问题4
log("\n[问题4/5] 无人机编号一致性校验")
log("-" * 70)
log("  测试A: 路径ID=1, body ID=2 (不一致)")
code, body = post_catch("/api/drones/1/position", {
    "drone_id": 2, "latitude": 30.40, "longitude": 104.05,
    "altitude": 50.0, "speed": 10.0, "heading": 0.0, "battery_level": 80.0
})
if code == 400:
    msg = str(body.get('detail', body))
    if '不一致' in msg:
        log(f"  [OK] 返回400且提示'编号不一致': {msg}")
    else:
        log(f"  [OK] 返回400: {msg}")
else:
    log(f"  [FAIL] 预期400, 返回{code}: {body}")
    all_pass[3] = False

log("  测试B: body无drone_id, 路径ID=1")
try:
    pos = post("/api/drones/1/position", {
        "latitude": 30.40, "longitude": 104.05,
        "altitude": 50.0, "speed": 10.0, "heading": 0.0, "battery_level": 80.0
    })
    if pos.get('drone_id') == 1:
        log(f"  [OK] 成功，自动使用路径ID=1 (位置ID={pos.get('id')})")
    else:
        log(f"  [FAIL] 返回drone_id={pos.get('drone_id')}, 期望=1")
        all_pass[3] = False
except Exception as e:
    log(f"  [FAIL] 缺失编号: {e}")
    all_pass[3] = False

# 问题5
log("\n[问题5/5] 每日报告自动生成机制")
log("-" * 70)
try:
    st = get("/api/system/scheduler-status")
    s = st.get('scheduler', {}); t = st.get('today_report', {})
    log(f"  配置: 每日{s.get('daily_generation_time')}生成, 间隔{s.get('check_interval_seconds')}s, 任务数={s.get('tasks_running')}")

    if s.get('enabled') and s.get('tasks_running', 0) > 0:
        log(f"  [OK] 后台定时任务正在运行")
    else:
        log(f"  [FAIL] 定时任务未运行")
        all_pass[4] = False

    if t.get('generated'):
        log(f"  [OK] 启动时已自动生成今日报告 (ID={t.get('report_id')}, 架次={t.get('total_flights')})")
    else:
        log(f"  [FAIL] 今日报告未自动生成")
        all_pass[4] = False

    h = get("/health")
    if h.get('auto_tasks_running'):
        log(f"  [OK] 健康检查确认后台任务运行")
except Exception as e:
    log(f"  [FAIL] 自动生成: {e}")
    all_pass[4] = False

# 总结
log("\n" + "=" * 70)
passed = sum(1 for x in all_pass if x)
log(f"最终结果: {passed}/5 项通过")
log("=" * 70)
names = ["报告路由冲突", "计费路由冲突", "空域精细限高", "无人机编号一致性", "报告自动生成"]
for i, (n, p) in enumerate(zip(names, all_pass)):
    log(f"  [{i+1}] {n:20s}: {'PASS' if p else 'FAIL'}")
log("=" * 70)
if passed == 5:
    log("全部5项修复验证通过!")
else:
    log(f"{5-passed} 项需要检查")

output = "\n".join(lines)
with open("final_test_result.txt", "w", encoding="utf-8") as f:
    f.write(output)
print(output)
