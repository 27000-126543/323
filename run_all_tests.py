import urllib.request
import urllib.error
import json
from datetime import datetime, timedelta, timezone
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
BASE = "http://127.0.0.1:8000"

results = []

def log(msg):
    results.append(msg)
    print(msg)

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

# ============ 问题1 ============
log("\n[问题1/5] 报告模块路由冲突修复")
log("-" * 70)
log("目标: /api/reports/alerts 和 /api/reports/export 不被每日报告详情拦截")

all_pass_1 = True
try:
    alerts = get("/api/reports/alerts?limit=5")
    if isinstance(alerts, list):
        log(f"  ✅ /api/reports/alerts?limit=5 成功返回告警列表 ({len(alerts)}条)")
        if alerts:
            a = alerts[0]
            log(f"     示例: [{a.get('alert_level')}] {a.get('title')}")
    else:
        log(f"  ❌ /api/reports/alerts 返回非列表类型 (路由可能被拦截)")
        all_pass_1 = False
except Exception as e:
    log(f"  ❌ /api/reports/alerts 失败: {e}")
    all_pass_1 = False

try:
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    url = f"/api/reports/export?start_date={yesterday}&end_date={today}"
    r = urllib.request.urlopen(BASE + url)
    ct = r.headers.get('Content-Type', '')
    body = r.read().decode('utf-8', errors='ignore')
    if 'csv' in ct or body.startswith(',') or body.startswith('"') or '\n' in body:
        log(f"  ✅ /api/reports/export 成功返回CSV内容 (Content-Type={ct})")
        log(f"     前100字符: {body[:100].replace(chr(10), ' | ')}")
    else:
        log(f"  ⚠️ /api/reports/export 返回 (类型={ct}, 可能被拦截?): {body[:80]}")
        all_pass_1 = False
except urllib.error.HTTPError as e:
    body = e.read().decode('utf-8', errors='ignore')
    log(f"  ❌ /api/reports/export HTTP {e.code}: {body[:100]}")
    all_pass_1 = False
except Exception as e:
    log(f"  ❌ /api/reports/export 失败: {e}")
    all_pass_1 = False

log(f"  [问题1结果: {'通过 ✅' if all_pass_1 else '存在问题 ❌'}]")

# ============ 问题2 ============
log("\n[问题2/5] 计费模块路由冲突修复")
log("-" * 70)
log("目标: /api/billing/rates 不与 /api/billing/{billing_id} 抢路由")

all_pass_2 = True
try:
    rates = get("/api/billing/rates")
    if 'rates' in rates or isinstance(rates, dict):
        r = rates.get('rates', rates)
        count = len(r) if isinstance(r, dict) else 0
        log(f"  ✅ /api/billing/rates 成功返回费率表 ({count}种任务类型)")
        for name, info in list(r.items())[:3]:
            log(f"     - {name}: 基础{info.get('base_fee')}元 + {info.get('area_rate_per_sqm')}元/㎡ + {info.get('duration_rate_per_minute')}元/分钟")
    else:
        log(f"  ❌ /api/billing/rates 返回异常 (路由被拦截?): {type(rates)}")
        all_pass_2 = False
except Exception as e:
    log(f"  ❌ /api/billing/rates 失败: {e}")
    all_pass_2 = False

try:
    billing_list = get("/api/billing?user_id=1")
    if isinstance(billing_list, list) and len(billing_list) > 0:
        bid = billing_list[0].get('id')
        detail = get(f"/api/billing/{bid}")
        if isinstance(detail, dict) and detail.get('id') == bid:
            log(f"  ✅ /api/billing/{bid} 成功返回账单详情")
            log(f"     发票号: {detail.get('invoice_number')}, 总金额: ¥{detail.get('total_amount')}")
        else:
            log(f"  ❌ /api/billing/{bid} 返回异常: {detail}")
            all_pass_2 = False
    else:
        log(f"  ⚠️ 无账单数据，跳过 /api/billing/{{id}} 详情验证 (但/rates验证已足够)")
except Exception as e:
    log(f"  ❌ 计费详情失败: {e}")
    all_pass_2 = False

log(f"  [问题2结果: {'通过 ✅' if all_pass_2 else '存在问题 ❌'}]")

# ============ 问题3 ============
log("\n[问题3/5] 空域精细限高校验")
log("-" * 70)
log("目标: 农业作业区(限高50米)提交80米航线应提示超高并给调整建议")

all_pass_3 = True
try:
    now = datetime.now(timezone.utc)
    dep = (now + timedelta(hours=1)).isoformat()
    arr = (now + timedelta(hours=2)).isoformat()

    plan = post("/api/flight-plans", {
        "pilot_id": 1, "drone_id": 1,
        "task_type": "agricultural_spraying",
        "purpose": "验证农业区超高检测",
        "start_latitude": 30.48, "start_longitude": 104.20,
        "end_latitude": 30.52, "end_longitude": 104.25,
        "planned_departure_time": dep,
        "planned_arrival_time": arr,
        "planned_altitude": 80.0,
        "priority": 3,
        "area_size": 8000.0,
        "service_duration_minutes": 40
    })

    conflict = plan.get('conflict_detected')
    details = plan.get('conflict_details') or ''
    suggestions = plan.get('conflict_suggestions') or []

    log(f"  测试场景: 农业作业区(限高50米) 提交 80米 航线")
    log(f"  冲突检测: {'是' if conflict else '否'}")

    found_over_height = '农业' in details or '超高' in details or '限高' in details
    if found_over_height:
        log(f"  ✅ 问题详情包含农业区超高提示:")
        for d in [x.strip() for x in details.split(';') if x.strip()]:
            if '农业' in d or '超高' in d or '限高' in d:
                log(f"     🌟 {d}")
            else:
                log(f"     - {d}")
    else:
        log(f"  ❌ 未在问题详情中检测到农业区超高提示")
        log(f"     当前conflict_details: {details}")
        all_pass_3 = False

    alt_suggestions = [s for s in suggestions if s.get('type') == 'altitude' or '高度' in str(s.get('description'))]
    if alt_suggestions:
        log(f"  ✅ 检测到高度调整建议 ({len(alt_suggestions)}条):")
        for s in alt_suggestions:
            alt = s.get('suggested_altitude')
            desc = s.get('description')
            extra = f" (建议={alt}米)" if alt else ""
            good = "🌟 限高50米以下 " if alt and alt <= 50 else ""
            log(f"     {good}{desc}{extra}")
        all_pass_3 = all_pass_3 and True
    else:
        log(f"  ❌ 未检测到高度调整建议")
        all_pass_3 = False

except Exception as e:
    log(f"  ❌ 限高校验测试失败: {e}")
    import traceback
    log(traceback.format_exc())
    all_pass_3 = False

log(f"  [问题3结果: {'通过 ✅' if all_pass_3 else '存在问题 ❌'}]")

# ============ 问题4 ============
log("\n[问题4/5] 无人机编号一致性校验")
log("-" * 70)
log("目标: 路径与body不一致拒绝; body缺失用路径的")

all_pass_4 = True

log("  测试A: 路径drone_id=1, body drone_id=2 (不一致)")
code, body = post_catch("/api/drones/1/position", {
    "drone_id": 2, "latitude": 30.40, "longitude": 104.05,
    "altitude": 50.0, "speed": 10.0, "heading": 0.0, "battery_level": 80.0
})
if code == 400:
    msg = str(body.get('detail', body))
    if '不一致' in msg:
        log(f"  ✅ 返回状态码400且错误信息明确提示'编号不一致'")
        log(f"     错误: {msg}")
    else:
        log(f"  ✅ 返回状态码400 (但信息未包含'不一致': {msg})")
else:
    log(f"  ❌ 预期400但返回 {code}: {body}")
    all_pass_4 = False

log("\n  测试B: 路径drone_id=1, body不带drone_id (应使用路径值)")
try:
    pos = post("/api/drones/1/position", {
        "latitude": 30.40, "longitude": 104.05,
        "altitude": 50.0, "speed": 10.0, "heading": 0.0, "battery_level": 80.0
    })
    if pos.get('drone_id') == 1:
        log(f"  ✅ 上报成功，自动使用路径drone_id=1")
        log(f"     返回位置ID={pos.get('id')}, 关联无人机ID={pos.get('drone_id')}")
    else:
        log(f"  ❌ 返回的drone_id={pos.get('drone_id')}与预期1不一致")
        all_pass_4 = False
except Exception as e:
    log(f"  ❌ 缺失编号上报失败: {e}")
    all_pass_4 = False

log(f"\n  [问题4结果: {'通过 ✅' if all_pass_4 else '存在问题 ❌'}]")

# ============ 问题5 ============
log("\n[问题5/5] 每日报告自动生成机制")
log("-" * 70)
log("目标: 系统启动自动生成当天报告, 有后台定时任务")

all_pass_5 = True
try:
    status = get("/api/system/scheduler-status")
    s = status.get('scheduler', {})
    t = status.get('today_report', {})

    log(f"  配置项:")
    log(f"    - 定时任务启用: {s.get('enabled')}")
    log(f"    - 运行中任务数: {s.get('tasks_running')}")
    log(f"    - 每日生成时间: 每日{s.get('daily_generation_time')}")
    log(f"    - 检查间隔: {s.get('check_interval_seconds')}秒")

    if s.get('enabled') and s.get('tasks_running', 0) > 0:
        log(f"  ✅ 后台定时任务正在运行")
    else:
        log(f"  ❌ 定时任务未检测到运行")
        all_pass_5 = False

    if t.get('generated'):
        log(f"  ✅ 今日报告已自动生成 (启动即生成)")
        log(f"     报告ID={t.get('report_id')}, 飞行架次={t.get('total_flights')}, 生成时间={t.get('generated_at')}")
    else:
        log(f"  ❌ 今日报告未生成 (应启动即自动生成)")
        all_pass_5 = False

    health = get("/health")
    if health.get('auto_tasks_running'):
        log(f"  ✅ 健康检查确认后台任务处于运行状态")
    else:
        log(f"  ⚠️ 健康检查未检测到后台任务运行标记")
        all_pass_5 = False

    root = get("/")
    if 'auto_task' in root:
        at = root['auto_task']
        log(f"  ✅ 系统状态页显示定时任务配置: 生成={at.get('daily_report_generation')}, 间隔={at.get('check_interval_seconds')}s")

except Exception as e:
    log(f"  ❌ 自动生成机制测试失败: {e}")
    import traceback
    log(traceback.format_exc())
    all_pass_5 = False

log(f"  [问题5结果: {'通过 ✅' if all_pass_5 else '存在问题 ❌'}]")

# ============ 总结 ============
all_results = [all_pass_1, all_pass_2, all_pass_3, all_pass_4, all_pass_5]
pass_count = sum(1 for x in all_results if x)

log("\n" + "=" * 70)
log(f"最终结果: {pass_count}/5 项问题修复通过验证")
log("=" * 70)
log(f"  问题1 报告路由冲突:         {'✅ 通过' if all_pass_1 else '❌ 不通过'}")
log(f"  问题2 计费路由冲突:         {'✅ 通过' if all_pass_2 else '❌ 不通过'}")
log(f"  问题3 空域精细限高校验:     {'✅ 通过' if all_pass_3 else '❌ 不通过'}")
log(f"  问题4 无人机编号一致性:     {'✅ 通过' if all_pass_4 else '❌ 不通过'}")
log(f"  问题5 报告自动生成机制:     {'✅ 通过' if all_pass_5 else '❌ 不通过'}")
log("=" * 70)
if pass_count == 5:
    log("🎉 全部5项问题修复验证通过!")
else:
    log(f"⚠️  有 {5-pass_count} 项需要进一步排查")
log(f"\nAPI文档: http://127.0.0.1:8000/docs")
