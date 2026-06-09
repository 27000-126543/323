from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
import contextlib

from .database import engine, Base, SessionLocal
from . import models
from .routers.flight_plans import router as flight_plans_router
from .routers.drones import router as drones_router
from .routers.airspace import router as airspace_router
from .routers.credits import router as credits_router
from .routers.billing_reports import billing_router, report_router
from .routers.users_ws import user_router, ws_router


def init_db_sample_data():
    db = SessionLocal()
    try:
        existing_user = db.query(models.User).first()
        if existing_user:
            return

        sample_users = [
            models.User(
                username="pilot_zhang",
                email="zhang@example.com",
                phone="13800138001",
                role=models.UserRole.PILOT,
                license_number="P20240001",
                license_expiry=datetime(2027, 12, 31),
                credit_score=95.0
            ),
            models.User(
                username="pilot_li",
                email="li@example.com",
                phone="13800138002",
                role=models.UserRole.PILOT,
                license_number="P20240002",
                license_expiry=datetime(2026, 6, 30),
                credit_score=72.0
            ),
            models.User(
                username="atc_wang",
                email="wang@atc.gov",
                phone="13900139001",
                role=models.UserRole.ATC,
                credit_score=100.0
            ),
            models.User(
                username="regulator_admin",
                email="admin@caac.gov",
                phone="13900139002",
                role=models.UserRole.REGULATOR,
                credit_score=100.0
            ),
        ]
        for u in sample_users:
            db.add(u)
        db.flush()

        sample_drones = [
            models.Drone(
                serial_number="DRONE-A001",
                model="DJI-Matrice-300",
                owner_id=1,
                max_altitude=120.0,
                max_range=8000.0
            ),
            models.Drone(
                serial_number="DRONE-A002",
                model="DJI-Agriculture-T40",
                owner_id=1,
                max_altitude=50.0,
                max_range=3000.0
            ),
            models.Drone(
                serial_number="DRONE-B001",
                model="Autel-EVO-II",
                owner_id=2,
                max_altitude=120.0,
                max_range=9000.0
            ),
        ]
        for d in sample_drones:
            db.add(d)

        sample_zones = [
            models.AirspaceZone(
                name="市中心管制区-A1",
                zone_type=models.AirspaceZoneType.CONTROLLED,
                min_latitude=30.65,
                max_latitude=30.75,
                min_longitude=104.05,
                max_longitude=104.15,
                min_altitude=0,
                max_altitude=120,
                priority=10,
                description="市中心商业管制区，需提前24小时申报"
            ),
            models.AirspaceZone(
                name="机场净空区-R1",
                zone_type=models.AirspaceZoneType.RESTRICTED,
                min_latitude=30.55,
                max_latitude=30.63,
                min_longitude=103.92,
                max_longitude=104.02,
                min_altitude=0,
                max_altitude=500,
                priority=100,
                description="双流机场净空保护区，严禁进入"
            ),
            models.AirspaceZone(
                name="军事禁区-P1",
                zone_type=models.AirspaceZoneType.PROHIBITED,
                center_latitude=30.70,
                center_longitude=104.20,
                radius=2000,
                min_latitude=30.68,
                max_latitude=30.72,
                min_longitude=104.18,
                max_longitude=104.22,
                min_altitude=0,
                max_altitude=1000,
                priority=200,
                description="军事管理区，禁止任何无人机飞行"
            ),
            models.AirspaceZone(
                name="农业作业区-AG1",
                zone_type=models.AirspaceZoneType.AGRICULTURAL,
                min_latitude=30.45,
                max_latitude=30.55,
                min_longitude=104.15,
                max_longitude=104.30,
                min_altitude=0,
                max_altitude=50,
                priority=1,
                description="农业植保专用作业区"
            ),
            models.AirspaceZone(
                name="自由飞行区-F1",
                zone_type=models.AirspaceZoneType.FREELY_USABLE,
                min_latitude=30.35,
                max_latitude=30.45,
                min_longitude=104.00,
                max_longitude=104.15,
                min_altitude=0,
                max_altitude=120,
                priority=0,
                description="休闲娱乐飞行区，无需审批"
            ),
        ]
        for z in sample_zones:
            db.add(z)

        sample_weather = [
            models.WeatherCondition(
                latitude=30.60,
                longitude=104.08,
                temperature=22.5,
                humidity=65.0,
                wind_speed=3.5,
                wind_direction=180,
                visibility=8000.0,
                precipitation=0.0,
                thunderstorm=False,
                fog=False,
                is_safe_for_flight=True,
                remarks="天气晴好，适合飞行"
            )
        ]
        for w in sample_weather:
            db.add(w)

        db.commit()
    except Exception as e:
        print(f"Init sample data error: {e}")
        db.rollback()
    finally:
        db.close()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    print("正在初始化数据库...")
    Base.metadata.create_all(bind=engine)
    init_db_sample_data()
    print("系统启动完成，API文档: http://127.0.0.1:8000/docs")
    yield


app = FastAPI(
    title="智慧低空空域管理与无人机调度系统 API",
    description="""
    低空空域管理系统后端API，提供以下核心功能：
    
    🛫 **飞行计划管理**: 根据空域、气象、历史冲突自动生成推荐航线并校验合规性
    
    📡 **无人机实时监控**: 位置上报、电子围栏越界检测、实时告警
    
    🚦 **智能调度系统**: 多机冲突检测、优先级调度、起降时序分配
    
    ⚠️ **突发事件处理**: 空域临时关闭、改航/返航建议推送
    
    💳 **信用分系统**: 违规自动扣分、低于阈值限制飞行权限
    
    💰 **计费系统**: 农业植保等任务自动计费、对账单生成
    
    📊 **统计报告**: 每日空域运行报告、多维度统计、数据导出
    
    🔔 **实时推送**: WebSocket通知飞手、空管、监管三方
    """,
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["系统"])
def root():
    return {
        "name": "智慧低空空域管理与无人机调度系统",
        "version": "1.0.0",
        "status": "running",
        "docs": {
            "swagger_ui": "/docs",
            "redoc": "/redoc"
        },
        "api_modules": [
            "飞行计划管理 (/api/flight-plans)",
            "无人机管理 (/api/drones)",
            "空域管理与调度 (/api/airspace)",
            "信用分系统 (/api/credits)",
            "计费系统 (/api/billing)",
            "报告统计 (/api/reports)",
            "用户管理 (/api/users)",
            "WebSocket实时推送 (/ws/{role})"
        ],
        "sample_accounts": {
            "飞手": "pilot_zhang (信用分95) / pilot_li (信用分72)",
            "空管": "atc_wang",
            "监管": "regulator_admin"
        }
    }


@app.get("/health", tags=["系统"])
def health_check():
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat()
    }


app.include_router(flight_plans_router)
app.include_router(drones_router)
app.include_router(airspace_router)
app.include_router(credits_router)
app.include_router(billing_router)
app.include_router(report_router)
app.include_router(user_router)
app.include_router(ws_router)
