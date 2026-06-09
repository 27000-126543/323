from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List
from enum import Enum


class UserRoleEnum(str, Enum):
    PILOT = "pilot"
    ATC = "atc"
    REGULATOR = "regulator"
    ADMIN = "admin"


class FlightPlanStatusEnum(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    MODIFIED = "modified"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DroneStatusEnum(str, Enum):
    IDLE = "idle"
    FLYING = "flying"
    GROUNDED = "grounded"
    MAINTENANCE = "maintenance"
    EMERGENCY = "emergency"


class AlertTypeEnum(str, Enum):
    GEOFENCE_BREACH = "geofence_breach"
    FLIGHT_CONFLICT = "flight_conflict"
    EMERGENCY_LANDING = "emergency_landing"
    LOW_BATTERY = "low_battery"
    WEATHER_HAZARD = "weather_hazard"
    AIRSPACE_CLOSED = "airspace_closed"
    CREDIT_WARNING = "credit_warning"


class AlertLevelEnum(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AirspaceZoneTypeEnum(str, Enum):
    CONTROLLED = "controlled"
    RESTRICTED = "restricted"
    DANGER = "danger"
    PROHIBITED = "prohibited"
    AGRICULTURAL = "agricultural"
    FREELY_USABLE = "freely_usable"


class TaskTypeEnum(str, Enum):
    AERIAL_PHOTOGRAPHY = "aerial_photography"
    AGRICULTURAL_SPRAYING = "agricultural_spraying"
    SURVEILLANCE = "surveillance"
    LOGISTICS = "logistics"
    EMERGENCY_RESCUE = "emergency_rescue"
    RECREATIONAL = "recreational"
    OTHER = "other"


class ViolationTypeEnum(str, Enum):
    GEOFENCE_VIOLATION = "geofence_violation"
    HEIGHT_VIOLATION = "height_violation"
    TIME_VIOLATION = "time_violation"
    NO_FLIGHT_PLAN = "no_flight_plan"
    LICENSE_EXPIRED = "license_expired"
    OTHER = "other"


class BillingStatusEnum(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    OVERDUE = "overdue"


class UserBase(BaseModel):
    username: str = Field(..., max_length=50)
    email: str = Field(..., max_length=100)
    phone: Optional[str] = Field(None, max_length=20)
    role: UserRoleEnum = UserRoleEnum.PILOT
    license_number: Optional[str] = Field(None, max_length=50)
    license_expiry: Optional[datetime] = None


class UserCreate(UserBase):
    pass


class UserResponse(UserBase):
    id: int
    credit_score: float
    credit_threshold: float
    flight_restricted: bool
    created_at: datetime

    class Config:
        from_attributes = True


class DroneBase(BaseModel):
    serial_number: str = Field(..., max_length=50)
    model: Optional[str] = Field(None, max_length=50)
    max_altitude: Optional[float] = 120.0
    max_range: Optional[float] = 5000.0
    battery_capacity: Optional[float] = 100.0


class DroneCreate(DroneBase):
    owner_id: int


class DroneResponse(DroneBase):
    id: int
    owner_id: int
    status: DroneStatusEnum
    current_battery: float
    created_at: datetime

    class Config:
        from_attributes = True


class Waypoint(BaseModel):
    latitude: float
    longitude: float
    altitude: Optional[float] = None
    estimated_time: Optional[datetime] = None


class AirspaceZoneBase(BaseModel):
    name: str = Field(..., max_length=100)
    zone_type: AirspaceZoneTypeEnum
    min_latitude: float
    max_latitude: float
    min_longitude: float
    max_longitude: float
    min_altitude: Optional[float] = 0.0
    max_altitude: Optional[float] = 120.0
    center_latitude: Optional[float] = None
    center_longitude: Optional[float] = None
    radius: Optional[float] = None
    active_start: Optional[datetime] = None
    active_end: Optional[datetime] = None
    is_active: Optional[bool] = True
    description: Optional[str] = None
    priority: Optional[int] = 0


class AirspaceZoneCreate(AirspaceZoneBase):
    pass


class AirspaceZoneResponse(AirspaceZoneBase):
    id: int
    temporarily_closed: bool
    close_reason: Optional[str] = None
    close_until: Optional[datetime] = None

    class Config:
        from_attributes = True


class FlightPlanBase(BaseModel):
    pilot_id: int
    drone_id: int
    task_type: TaskTypeEnum = TaskTypeEnum.OTHER
    purpose: Optional[str] = Field(None, max_length=200)
    start_latitude: float
    start_longitude: float
    end_latitude: float
    end_longitude: float
    planned_departure_time: datetime
    planned_arrival_time: datetime
    planned_altitude: float
    planned_route: Optional[str] = None
    priority: Optional[int] = 5
    area_size: Optional[float] = None
    service_duration_minutes: Optional[int] = None


class FlightPlanCreate(FlightPlanBase):
    pass


class FlightPlanReview(BaseModel):
    status: FlightPlanStatusEnum
    review_notes: Optional[str] = None


class ConflictSuggestion(BaseModel):
    type: str
    suggested_time: Optional[datetime] = None
    suggested_altitude: Optional[float] = None
    description: str


class FlightPlanResponse(FlightPlanBase):
    id: int
    plan_number: str
    status: FlightPlanStatusEnum
    conflict_detected: bool
    conflict_details: Optional[str] = None
    recommended_route: Optional[str] = None
    compliance_checked: bool
    compliance_result: Optional[str] = None
    conflict_suggestions: Optional[List[ConflictSuggestion]] = None
    reviewed_by: Optional[int] = None
    review_notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class PositionReportBase(BaseModel):
    drone_id: Optional[int] = None
    flight_plan_id: Optional[int] = None
    latitude: float
    longitude: float
    altitude: float
    speed: Optional[float] = None
    heading: Optional[float] = None
    battery_level: Optional[float] = None


class PositionReportCreate(PositionReportBase):
    pass


class PositionReportResponse(PositionReportBase):
    id: int
    timestamp: datetime
    is_inside_geofence: bool
    zone_id: Optional[int] = None

    class Config:
        from_attributes = True


class AlertBase(BaseModel):
    alert_type: AlertTypeEnum
    alert_level: AlertLevelEnum = AlertLevelEnum.WARNING
    title: str = Field(..., max_length=200)
    message: str
    flight_plan_id: Optional[int] = None
    drone_id: Optional[int] = None
    user_id: Optional[int] = None
    zone_id: Optional[int] = None


class AlertCreate(AlertBase):
    pass


class AlertResponse(AlertBase):
    id: int
    is_acknowledged: bool
    acknowledged_by: Optional[int] = None
    acknowledged_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ScheduleSlotBase(BaseModel):
    flight_plan_id: int
    slot_start: datetime
    slot_end: datetime
    runway_takeoff: Optional[str] = Field(None, max_length=20)
    runway_landing: Optional[str] = Field(None, max_length=20)
    takeoff_sequence: Optional[int] = None
    landing_sequence: Optional[int] = None
    instructions: Optional[str] = None


class ScheduleSlotCreate(ScheduleSlotBase):
    pass


class ScheduleSlotResponse(ScheduleSlotBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


class ViolationRecordBase(BaseModel):
    user_id: int
    flight_plan_id: Optional[int] = None
    drone_id: Optional[int] = None
    violation_type: ViolationTypeEnum
    description: Optional[str] = None
    location_latitude: Optional[float] = None
    location_longitude: Optional[float] = None
    altitude: Optional[float] = None


class ViolationRecordResponse(ViolationRecordBase):
    id: int
    timestamp: datetime
    credit_deduction: float
    notified: bool

    class Config:
        from_attributes = True


class BillingBase(BaseModel):
    user_id: int
    flight_plan_id: int
    task_type: Optional[TaskTypeEnum] = None
    area_size_sqm: float = 0.0
    service_duration_minutes: int = 0


class BillingResponse(BillingBase):
    id: int
    invoice_number: str
    base_fee: float
    area_fee: float
    duration_fee: float
    emergency_fee: float
    discount: float
    total_amount: float
    status: BillingStatusEnum
    paid_at: Optional[datetime] = None
    generated_at: datetime
    billing_period: Optional[str] = None

    class Config:
        from_attributes = True


class DailyReportBase(BaseModel):
    report_date: datetime


class RegionalStat(BaseModel):
    zone_name: str
    flight_count: int
    utilization_rate: float


class DailyReportResponse(DailyReportBase):
    id: int
    total_flights: int
    approved_plans: int
    rejected_plans: int
    completed_flights: int
    cancelled_flights: int
    conflict_count: int
    violation_count: int
    violation_rate: float
    alert_count: int
    airspace_utilization_rate: float
    total_flight_minutes: int
    active_drones: int
    regional_stats: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class WeatherConditionBase(BaseModel):
    zone_id: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    wind_speed: Optional[float] = None
    wind_direction: Optional[float] = None
    visibility: Optional[float] = None
    precipitation: Optional[float] = None
    thunderstorm: bool = False
    fog: bool = False
    remarks: Optional[str] = Field(None, max_length=200)


class WeatherConditionResponse(WeatherConditionBase):
    id: int
    timestamp: datetime
    is_safe_for_flight: bool

    class Config:
        from_attributes = True


class AirspaceClosureRequest(BaseModel):
    zone_id: int
    reason: str
    close_until: datetime


class RerouteSuggestion(BaseModel):
    flight_plan_id: int
    original_route: str
    suggested_route: str
    waypoints: List[Waypoint]
    reason: str
    estimated_delay_minutes: int
    action: str


class NotificationResponse(BaseModel):
    id: int
    user_id: int
    title: str
    message: str
    notification_type: Optional[str] = None
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class WebSocketMessage(BaseModel):
    type: str
    data: dict
    timestamp: datetime = Field(default_factory=datetime.utcnow)
