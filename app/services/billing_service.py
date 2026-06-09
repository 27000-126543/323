from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from .. import models, schemas
import uuid


BILLING_RATES = {
    models.TaskType.AERIAL_PHOTOGRAPHY: {
        "base_fee": 500.0,
        "area_rate_per_sqm": 0.002,
        "duration_rate_per_minute": 2.0,
        "emergency_multiplier": 1.5
    },
    models.TaskType.AGRICULTURAL_SPRAYING: {
        "base_fee": 300.0,
        "area_rate_per_sqm": 0.005,
        "duration_rate_per_minute": 1.5,
        "emergency_multiplier": 1.0
    },
    models.TaskType.SURVEILLANCE: {
        "base_fee": 800.0,
        "area_rate_per_sqm": 0.001,
        "duration_rate_per_minute": 3.0,
        "emergency_multiplier": 2.0
    },
    models.TaskType.LOGISTICS: {
        "base_fee": 200.0,
        "area_rate_per_sqm": 0.0,
        "duration_rate_per_minute": 1.0,
        "emergency_multiplier": 1.3
    },
    models.TaskType.EMERGENCY_RESCUE: {
        "base_fee": 0.0,
        "area_rate_per_sqm": 0.0,
        "duration_rate_per_minute": 0.0,
        "emergency_multiplier": 1.0
    },
    models.TaskType.RECREATIONAL: {
        "base_fee": 50.0,
        "area_rate_per_sqm": 0.0,
        "duration_rate_per_minute": 0.5,
        "emergency_multiplier": 1.0
    },
    models.TaskType.OTHER: {
        "base_fee": 100.0,
        "area_rate_per_sqm": 0.001,
        "duration_rate_per_minute": 1.0,
        "emergency_multiplier": 1.0
    },
}


def generate_invoice_number() -> str:
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    unique = uuid.uuid4().hex[:6].upper()
    return f"INV-{timestamp}-{unique}"


def calculate_flight_billing(db: Session, flight_plan_id: int) -> models.Billing:
    plan = db.query(models.FlightPlan).filter(
        models.FlightPlan.id == flight_plan_id
    ).first()

    if not plan:
        return None

    existing = db.query(models.Billing).filter(
        models.Billing.flight_plan_id == flight_plan_id
    ).first()
    if existing:
        return existing

    task_type = plan.task_type
    rates = BILLING_RATES.get(task_type, BILLING_RATES[models.TaskType.OTHER])

    area_size = plan.area_size or 0.0
    duration = plan.service_duration_minutes or 0

    if duration == 0:
        duration = int((plan.planned_arrival_time - plan.planned_departure_time).total_seconds() / 60)

    base_fee = rates["base_fee"]
    area_fee = area_size * rates["area_rate_per_sqm"]
    duration_fee = duration * rates["duration_rate_per_minute"]

    emergency_fee = 0.0
    if task_type in [models.TaskType.EMERGENCY_RESCUE, models.TaskType.SURVEILLANCE]:
        subtotal = base_fee + area_fee + duration_fee
        emergency_fee = subtotal * (rates["emergency_multiplier"] - 1)

    user = db.query(models.User).filter(models.User.id == plan.pilot_id).first()
    discount = 0.0
    if user and user.credit_score >= 90:
        subtotal = base_fee + area_fee + duration_fee + emergency_fee
        discount = subtotal * 0.05
    elif user and user.credit_score >= 80:
        subtotal = base_fee + area_fee + duration_fee + emergency_fee
        discount = subtotal * 0.02

    total_amount = base_fee + area_fee + duration_fee + emergency_fee - discount

    invoice_number = generate_invoice_number()
    billing_period = plan.planned_departure_time.strftime("%Y-%m")

    billing = models.Billing(
        user_id=plan.pilot_id,
        flight_plan_id=plan.id,
        invoice_number=invoice_number,
        task_type=task_type,
        area_size_sqm=area_size,
        service_duration_minutes=duration,
        base_fee=round(base_fee, 2),
        area_fee=round(area_fee, 2),
        duration_fee=round(duration_fee, 2),
        emergency_fee=round(emergency_fee, 2),
        discount=round(discount, 2),
        total_amount=round(total_amount, 2),
        status=models.BillingStatus.PENDING,
        billing_period=billing_period
    )

    db.add(billing)
    db.commit()
    db.refresh(billing)

    return billing


def generate_monthly_statement(db: Session, user_id: int, year: int, month: int) -> dict:
    start_date = datetime(year, month, 1)
    if month == 12:
        end_date = datetime(year + 1, 1, 1)
    else:
        end_date = datetime(year, month + 1, 1)

    billings = db.query(models.Billing).filter(
        models.Billing.user_id == user_id,
        models.Billing.generated_at >= start_date,
        models.Billing.generated_at < end_date
    ).all()

    total_amount = sum(b.total_amount for b in billings)
    paid_amount = sum(b.total_amount for b in billings if b.status == models.BillingStatus.PAID)
    pending_amount = sum(b.total_amount for b in billings if b.status == models.BillingStatus.PENDING)
    overdue_amount = sum(b.total_amount for b in billings if b.status == models.BillingStatus.OVERDUE)

    task_breakdown = {}
    for b in billings:
        tt = b.task_type.value if b.task_type else "unknown"
        if tt not in task_breakdown:
            task_breakdown[tt] = {"count": 0, "amount": 0.0}
        task_breakdown[tt]["count"] += 1
        task_breakdown[tt]["amount"] += b.total_amount

    flights_count = db.query(models.FlightPlan).filter(
        models.FlightPlan.pilot_id == user_id,
        models.FlightPlan.planned_departure_time >= start_date,
        models.FlightPlan.planned_departure_time < end_date,
        models.FlightPlan.status == models.FlightPlanStatus.COMPLETED
    ).count()

    user = db.query(models.User).filter(models.User.id == user_id).first()

    return {
        "user_id": user_id,
        "username": user.username if user else "Unknown",
        "billing_period": f"{year}-{month:02d}",
        "statement_generated_at": datetime.utcnow().isoformat(),
        "flights_completed": flights_count,
        "invoices_count": len(billings),
        "task_breakdown": task_breakdown,
        "financial_summary": {
            "total_amount": round(total_amount, 2),
            "paid_amount": round(paid_amount, 2),
            "pending_amount": round(pending_amount, 2),
            "overdue_amount": round(overdue_amount, 2),
            "outstanding_balance": round(pending_amount + overdue_amount, 2)
        },
        "invoices": [
            {
                "invoice_number": b.invoice_number,
                "flight_plan_id": b.flight_plan_id,
                "task_type": b.task_type.value if b.task_type else None,
                "generated_at": b.generated_at.isoformat(),
                "total_amount": b.total_amount,
                "status": b.status.value
            }
            for b in billings
        ]
    }


def process_payment(db: Session, billing_id: int) -> models.Billing:
    billing = db.query(models.Billing).filter(models.Billing.id == billing_id).first()
    if not billing:
        return None

    billing.status = models.BillingStatus.PAID
    billing.paid_at = datetime.utcnow()
    db.commit()
    db.refresh(billing)
    return billing
