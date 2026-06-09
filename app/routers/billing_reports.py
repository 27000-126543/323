from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime, date
from typing import List, Optional
from fastapi.responses import PlainTextResponse

from ..database import get_db
from .. import models, schemas
from ..services.billing_service import (
    calculate_flight_billing,
    generate_monthly_statement,
    process_payment,
    BILLING_RATES
)
from ..services.report_service import (
    generate_daily_report,
    get_report_statistics,
    export_report_csv
)
from ..notification_manager import manager

router = APIRouter(tags=["计费与报告"])

billing_router = APIRouter(prefix="/api/billing", tags=["计费系统"])
report_router = APIRouter(prefix="/api/reports", tags=["报告统计"])


@billing_router.post("/calculate/{flight_plan_id}", response_model=schemas.BillingResponse, summary="计算飞行费用")
async def calculate_billing(flight_plan_id: int, db: Session = Depends(get_db)):
    billing = calculate_flight_billing(db, flight_plan_id)
    if not billing:
        raise HTTPException(status_code=404, detail="飞行计划不存在")

    user = db.query(models.User).filter(models.User.id == billing.user_id).first()

    await manager.notify_pilot(billing.user_id, {
        "type": "billing_generated",
        "level": "info",
        "billing_id": billing.id,
        "invoice_number": billing.invoice_number,
        "total_amount": billing.total_amount,
        "message": f"费用账单已生成：{billing.invoice_number}，金额¥{billing.total_amount}"
    })

    return billing


@billing_router.get("/rates", summary="获取计费费率")
def get_billing_rates():
    return {
        "rates": {
            k.value: v for k, v in BILLING_RATES.items()
        },
        "notes": {
            "credit_discount": "信用分≥90享95折，≥80享98折",
            "emergency_rescue_free": "应急救援任务免费"
        }
    }


@billing_router.get("", response_model=List[schemas.BillingResponse], summary="获取账单列表")
def list_billings(
    skip: int = 0,
    limit: int = 100,
    user_id: Optional[int] = None,
    status: Optional[schemas.BillingStatusEnum] = None,
    db: Session = Depends(get_db)
):
    query = db.query(models.Billing)
    if user_id:
        query = query.filter(models.Billing.user_id == user_id)
    if status:
        query = query.filter(models.Billing.status == status)
    return query.order_by(models.Billing.generated_at.desc()).offset(skip).limit(limit).all()


@billing_router.get("/statement/{user_id}", summary="生成月度对账单")
def get_monthly_statement(
    user_id: int,
    year: int,
    month: int,
    db: Session = Depends(get_db)
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    statement = generate_monthly_statement(db, user_id, year, month)
    return statement


@billing_router.get("/{billing_id}", response_model=schemas.BillingResponse, summary="获取账单详情")
def get_billing(billing_id: int, db: Session = Depends(get_db)):
    billing = db.query(models.Billing).filter(models.Billing.id == billing_id).first()
    if not billing:
        raise HTTPException(status_code=404, detail="账单不存在")
    return billing


@billing_router.post("/{billing_id}/pay", response_model=schemas.BillingResponse, summary="支付账单")
async def pay_billing(billing_id: int, db: Session = Depends(get_db)):
    billing = process_payment(db, billing_id)
    if not billing:
        raise HTTPException(status_code=404, detail="账单不存在")

    await manager.notify_pilot(billing.user_id, {
        "type": "payment_received",
        "level": "info",
        "billing_id": billing.id,
        "invoice_number": billing.invoice_number,
        "paid_amount": billing.total_amount,
        "message": f"账单{billing.invoice_number}已支付，金额¥{billing.total_amount}"
    })

    return billing


@report_router.get("/alerts", response_model=List[schemas.AlertResponse], summary="获取告警列表")
def list_alerts(
    skip: int = 0,
    limit: int = 100,
    alert_type: Optional[schemas.AlertTypeEnum] = None,
    alert_level: Optional[schemas.AlertLevelEnum] = None,
    user_id: Optional[int] = None,
    unacknowledged_only: bool = False,
    db: Session = Depends(get_db)
):
    query = db.query(models.Alert)
    if alert_type:
        query = query.filter(models.Alert.alert_type == alert_type)
    if alert_level:
        query = query.filter(models.Alert.alert_level == alert_level)
    if user_id:
        query = query.filter(models.Alert.user_id == user_id)
    if unacknowledged_only:
        query = query.filter(models.Alert.is_acknowledged == False)
    return query.order_by(models.Alert.created_at.desc()).offset(skip).limit(limit).all()


@report_router.post("/alerts/{alert_id}/acknowledge", response_model=schemas.AlertResponse, summary="确认告警")
async def acknowledge_alert(alert_id: int, acknowledged_by: int, db: Session = Depends(get_db)):
    alert = db.query(models.Alert).filter(models.Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="告警不存在")

    alert.is_acknowledged = True
    alert.acknowledged_by = acknowledged_by
    alert.acknowledged_at = datetime.utcnow()
    db.commit()
    db.refresh(alert)

    if alert.user_id:
        await manager.notify_pilot(alert.user_id, {
            "type": "alert_acknowledged",
            "alert_id": alert.id,
            "message": f"告警已确认"
        })

    return alert


def _parse_date_param(value, default_start=True):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        if default_start:
            return datetime.combine(value, datetime.min.time())
        else:
            return datetime.combine(value, datetime.max.time())
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(value, fmt)
            if "%d" not in fmt or "%H" not in fmt:
                if default_start:
                    return datetime.combine(dt.date(), datetime.min.time())
                else:
                    return datetime.combine(dt.date(), datetime.max.time())
            return dt
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return datetime.utcnow()


@report_router.get("/export", summary="导出报告为CSV")
def export_report(
    start_date: str = Query(..., description="开始日期，支持 YYYY-MM-DD 或 ISO 格式"),
    end_date: str = Query(..., description="结束日期，支持 YYYY-MM-DD 或 ISO 格式"),
    zone_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    start_dt = _parse_date_param(start_date, default_start=True)
    end_dt = _parse_date_param(end_date, default_start=False)
    if start_dt is None or end_dt is None:
        raise HTTPException(status_code=400, detail="日期格式无效，请使用 YYYY-MM-DD")
    stats = get_report_statistics(db, start_dt, end_dt, zone_id)
    if not stats:
        raise HTTPException(status_code=404, detail="无数据")

    csv_content = export_report_csv(stats)
    filename = f"airspace_report_{start_dt.strftime('%Y%m%d')}_{end_dt.strftime('%Y%m%d')}.csv"

    return PlainTextResponse(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@report_router.post("/daily", response_model=schemas.DailyReportResponse, summary="生成每日空域运行报告")
def create_daily_report(
    report_date: Optional[str] = Query(None, description="报告日期，支持 YYYY-MM-DD，为空则生成今日报告"),
    db: Session = Depends(get_db)
):
    report_dt = None
    if report_date:
        report_dt = _parse_date_param(report_date, default_start=True)
        if report_dt is None:
            raise HTTPException(status_code=400, detail="日期格式无效，请使用 YYYY-MM-DD")
    report = generate_daily_report(db, report_dt)
    return report


@report_router.get("", summary="获取统计报告")
def get_reports(
    start_date: str = Query(..., description="开始日期，支持 YYYY-MM-DD 或 ISO 格式"),
    end_date: str = Query(..., description="结束日期，支持 YYYY-MM-DD 或 ISO 格式"),
    zone_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    start_dt = _parse_date_param(start_date, default_start=True)
    end_dt = _parse_date_param(end_date, default_start=False)
    if start_dt is None or end_dt is None:
        raise HTTPException(status_code=400, detail="日期格式无效，请使用 YYYY-MM-DD")
    stats = get_report_statistics(db, start_dt, end_dt, zone_id)
    if not stats:
        raise HTTPException(status_code=404, detail="无数据")
    return stats


@report_router.get("/daily/{report_id}", response_model=schemas.DailyReportResponse, summary="获取每日报告详情")
def get_daily_report(report_id: int, db: Session = Depends(get_db)):
    report = db.query(models.DailyReport).filter(models.DailyReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report
