from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, ForeignKey, Text, Enum
from sqlalchemy.orm import relationship
from datetime import datetime
import enum

from .database import Base


class UserRole(str, enum.Enum):
    PILOT = "pilot"
    ATC = "atc"
    REGULATOR = "regulator"
    ADMIN = "admin"


class FlightPlanStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    MODIFIED = "modified"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DroneStatus(str, enum.Enum):
    IDLE = "idle"
    FLYING = "flying"
    GROUNDED = "grounded"
    MAINTENANCE = "maintenance"
    EMERGENCY = "emergency"


class AlertType(str, enum.Enum):
    GEOFENCE_BREACH = "geofence_breach"
    FLIGHT_CONFLICT = "flight_conflict"
    EMERGENCY_LANDING = "emergency_landing"
    LOW_BATTERY = "low_battery"
    WEATHER_HAZARD = "weather_hazard"
    AIRSPACE_CLOSED = "airspace_closed"
    CREDIT_WARNING = "credit_warning"


class AlertLevel(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AirspaceZoneType(str, enum.Enum):
    CONTROLLED = "controlled"
    RESTRICTED = "restricted"
    DANGER = "danger"
    PROHIBITED = "prohibited"
    AGRICULTURAL = "agricultural"
    FREELY_USABLE = "freely_usable"


class TaskType(str, enum.Enum):
    AERIAL_PHOTOGRAPHY = "aerial_photography"
    AGRICULTURAL_SPRAYING = "agricultural_spraying"
    SURVEILLANCE = "surveillance"
    LOGISTICS = "logistics"
    EMERGENCY_RESCUE = "emergency_rescue"
    RECREATIONAL = "recreational"
    OTHER = "other"


class ViolationType(str, enum.Enum):
    GEOFENCE_VIOLATION = "geofence_violation"
    HEIGHT_VIOLATION = "height_violation"
    TIME_VIOLATION = "time_violation"
    NO_FLIGHT_PLAN = "no_flight_plan"
    LICENSE_EXPIRED = "license_expired"
    OTHER = "other"


class BillingStatus(str, enum.Enum):
    PENDING = "pending"
    PAID = "paid"
    OVERDUE = "overdue"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(100), unique=True, index=True, nullable=False)
    phone = Column(String(20))
    role = Column(Enum(UserRole), default=UserRole.PILOT)
    license_number = Column(String(50))
    license_expiry = Column(DateTime)
    credit_score = Column(Float, default=100.0)
    credit_threshold = Column(Float, default=60.0)
    flight_restricted = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    flight_plans = relationship("FlightPlan", back_populates="pilot", foreign_keys="FlightPlan.pilot_id")
    drones = relationship("Drone", back_populates="owner")
    violations = relationship("ViolationRecord", back_populates="user")
    billings = relationship("Billing", back_populates="user")


class Drone(Base):
    __tablename__ = "drones"

    id = Column(Integer, primary_key=True, index=True)
    serial_number = Column(String(50), unique=True, index=True, nullable=False)
    model = Column(String(50))
    owner_id = Column(Integer, ForeignKey("users.id"))
    status = Column(Enum(DroneStatus), default=DroneStatus.IDLE)
    max_altitude = Column(Float, default=120.0)
    max_range = Column(Float, default=5000.0)
    battery_capacity = Column(Float, default=100.0)
    current_battery = Column(Float, default=100.0)
    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="drones")
    flight_plans = relationship("FlightPlan", back_populates="drone")
    position_reports = relationship("PositionReport", back_populates="drone")


class AirspaceZone(Base):
    __tablename__ = "airspace_zones"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    zone_type = Column(Enum(AirspaceZoneType), nullable=False)
    min_latitude = Column(Float, nullable=False)
    max_latitude = Column(Float, nullable=False)
    min_longitude = Column(Float, nullable=False)
    max_longitude = Column(Float, nullable=False)
    min_altitude = Column(Float, default=0.0)
    max_altitude = Column(Float, default=120.0)
    center_latitude = Column(Float)
    center_longitude = Column(Float)
    radius = Column(Float)
    active_start = Column(DateTime)
    active_end = Column(DateTime)
    is_active = Column(Boolean, default=True)
    temporarily_closed = Column(Boolean, default=False)
    close_reason = Column(String(200))
    close_until = Column(DateTime)
    description = Column(Text)
    priority = Column(Integer, default=0)


class FlightPlan(Base):
    __tablename__ = "flight_plans"

    id = Column(Integer, primary_key=True, index=True)
    plan_number = Column(String(50), unique=True, index=True, nullable=False)
    pilot_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    drone_id = Column(Integer, ForeignKey("drones.id"), nullable=False)
    task_type = Column(Enum(TaskType), default=TaskType.OTHER)
    purpose = Column(String(200))
    start_latitude = Column(Float, nullable=False)
    start_longitude = Column(Float, nullable=False)
    end_latitude = Column(Float, nullable=False)
    end_longitude = Column(Float, nullable=False)
    planned_departure_time = Column(DateTime, nullable=False)
    planned_arrival_time = Column(DateTime, nullable=False)
    planned_altitude = Column(Float, nullable=False)
    planned_route = Column(Text)
    recommended_route = Column(Text)
    priority = Column(Integer, default=5)
    status = Column(Enum(FlightPlanStatus), default=FlightPlanStatus.PENDING)
    conflict_detected = Column(Boolean, default=False)
    conflict_details = Column(Text)
    compliance_checked = Column(Boolean, default=False)
    compliance_result = Column(Text)
    area_size = Column(Float)
    service_duration_minutes = Column(Integer)
    reviewed_by = Column(Integer, ForeignKey("users.id"))
    review_notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    pilot = relationship("User", back_populates="flight_plans", foreign_keys=[pilot_id])
    drone = relationship("Drone", back_populates="flight_plans")
    position_reports = relationship("PositionReport", back_populates="flight_plan")
    billings = relationship("Billing", back_populates="flight_plan")


class PositionReport(Base):
    __tablename__ = "position_reports"

    id = Column(Integer, primary_key=True, index=True)
    drone_id = Column(Integer, ForeignKey("drones.id"), nullable=False)
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"))
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    altitude = Column(Float, nullable=False)
    speed = Column(Float)
    heading = Column(Float)
    battery_level = Column(Float)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    is_inside_geofence = Column(Boolean, default=True)
    zone_id = Column(Integer, ForeignKey("airspace_zones.id"))

    drone = relationship("Drone", back_populates="position_reports")
    flight_plan = relationship("FlightPlan", back_populates="position_reports")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    alert_type = Column(Enum(AlertType), nullable=False)
    alert_level = Column(Enum(AlertLevel), default=AlertLevel.WARNING)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"))
    drone_id = Column(Integer, ForeignKey("drones.id"))
    user_id = Column(Integer, ForeignKey("users.id"))
    zone_id = Column(Integer, ForeignKey("airspace_zones.id"))
    is_acknowledged = Column(Boolean, default=False)
    acknowledged_by = Column(Integer)
    acknowledged_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class ScheduleSlot(Base):
    __tablename__ = "schedule_slots"

    id = Column(Integer, primary_key=True, index=True)
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"), nullable=False)
    slot_start = Column(DateTime, nullable=False)
    slot_end = Column(DateTime, nullable=False)
    runway_takeoff = Column(String(20))
    runway_landing = Column(String(20))
    takeoff_sequence = Column(Integer)
    landing_sequence = Column(Integer)
    instructions = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class ViolationRecord(Base):
    __tablename__ = "violation_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"))
    drone_id = Column(Integer, ForeignKey("drones.id"))
    violation_type = Column(Enum(ViolationType), nullable=False)
    description = Column(Text)
    location_latitude = Column(Float)
    location_longitude = Column(Float)
    altitude = Column(Float)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    credit_deduction = Column(Float, default=0.0)
    notified = Column(Boolean, default=False)

    user = relationship("User", back_populates="violations")


class Billing(Base):
    __tablename__ = "billings"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"), nullable=False)
    invoice_number = Column(String(50), unique=True, index=True, nullable=False)
    task_type = Column(Enum(TaskType))
    area_size_sqm = Column(Float, default=0.0)
    service_duration_minutes = Column(Integer, default=0)
    base_fee = Column(Float, default=0.0)
    area_fee = Column(Float, default=0.0)
    duration_fee = Column(Float, default=0.0)
    emergency_fee = Column(Float, default=0.0)
    discount = Column(Float, default=0.0)
    total_amount = Column(Float, nullable=False)
    status = Column(Enum(BillingStatus), default=BillingStatus.PENDING)
    paid_at = Column(DateTime)
    generated_at = Column(DateTime, default=datetime.utcnow)
    billing_period = Column(String(20))

    user = relationship("User", back_populates="billings")
    flight_plan = relationship("FlightPlan", back_populates="billings")


class DailyReport(Base):
    __tablename__ = "daily_reports"

    id = Column(Integer, primary_key=True, index=True)
    report_date = Column(DateTime, unique=True, index=True, nullable=False)
    total_flights = Column(Integer, default=0)
    approved_plans = Column(Integer, default=0)
    rejected_plans = Column(Integer, default=0)
    completed_flights = Column(Integer, default=0)
    cancelled_flights = Column(Integer, default=0)
    conflict_count = Column(Integer, default=0)
    violation_count = Column(Integer, default=0)
    violation_rate = Column(Float, default=0.0)
    alert_count = Column(Integer, default=0)
    airspace_utilization_rate = Column(Float, default=0.0)
    total_flight_minutes = Column(Integer, default=0)
    active_drones = Column(Integer, default=0)
    regional_stats = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class WeatherCondition(Base):
    __tablename__ = "weather_conditions"

    id = Column(Integer, primary_key=True, index=True)
    zone_id = Column(Integer, ForeignKey("airspace_zones.id"))
    latitude = Column(Float)
    longitude = Column(Float)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    temperature = Column(Float)
    humidity = Column(Float)
    wind_speed = Column(Float)
    wind_direction = Column(Float)
    visibility = Column(Float)
    precipitation = Column(Float)
    thunderstorm = Column(Boolean, default=False)
    fog = Column(Boolean, default=False)
    is_safe_for_flight = Column(Boolean, default=True)
    remarks = Column(String(200))


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    alert_id = Column(Integer, ForeignKey("alerts.id"))
    flight_plan_id = Column(Integer, ForeignKey("flight_plans.id"))
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    notification_type = Column(String(50))
    is_read = Column(Boolean, default=False)
    read_at = Column(DateTime)
    delivered = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
