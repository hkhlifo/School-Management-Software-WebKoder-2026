import enum
import re
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


class PeriodSlotTypeEnum(str, enum.Enum):
    ACADEMIC = "ACADEMIC"
    BREAK = "BREAK"
    ASSEMBLY = "ASSEMBLY"
    ACTIVITY = "ACTIVITY"
    OTHER = "OTHER"


TIME_REGEX = r"^([01]\d|2[0-3]):([0-5]\d)$"


def time_to_minutes(time_str: str) -> int:
    match = re.match(TIME_REGEX, time_str)
    if not match:
        raise ValueError(f"Time '{time_str}' must be in 24-hour HH:MM format.")
    hh, mm = map(int, time_str.split(":"))
    return hh * 60 + mm


class BellScheduleSlotCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    slot_type: PeriodSlotTypeEnum = Field(default=PeriodSlotTypeEnum.ACADEMIC)
    start_time: str = Field(..., pattern=TIME_REGEX)
    end_time: str = Field(..., pattern=TIME_REGEX)
    order_index: int = Field(default=1, ge=1)

    @field_validator("end_time")
    @classmethod
    def validate_times(cls, end_time: str, info):
        start_time = info.data.get("start_time")
        if start_time:
            s_min = time_to_minutes(start_time)
            e_min = time_to_minutes(end_time)
            if e_min <= s_min:
                raise ValueError(f"Slot end_time ({end_time}) must be strictly after start_time ({start_time}).")
        return end_time


class BellScheduleSlotResponse(BaseModel):
    id: str
    name: str
    slot_type: str
    start_time: str
    end_time: str
    order_index: int


class BellScheduleTemplateCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = True
    slots: List[BellScheduleSlotCreate] = Field(..., min_length=1)


class BellScheduleTemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=255)
    is_active: Optional[bool] = None
    slots: Optional[List[BellScheduleSlotCreate]] = None


class BellScheduleTemplateResponse(BaseModel):
    id: str
    name: str
    description: Optional[str]
    is_active: bool
    slot_count: int
    slots: List[BellScheduleSlotResponse]
    mapped_classes: List[dict]


class ClassAllocationItem(BaseModel):
    class_id: str
    template_id: str


class ClassAllocationBulkUpdate(BaseModel):
    allocations: List[ClassAllocationItem]
