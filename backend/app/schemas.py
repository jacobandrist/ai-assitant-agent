from datetime import datetime, timezone, date
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

Name = Annotated[str, Field(min_length=1, max_length=200)]
Nutrient = Annotated[float, Field(ge=0, le=20000, allow_inf_nan=False)]


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='forbid', str_strip_whitespace=True)


class RecordIn(Schema):
    occurred_at: datetime
    notes: str = Field(default='', max_length=4000)

    @field_validator('occurred_at')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError('Include a timezone offset in timestamps.')
        return value.astimezone(timezone.utc)


class MealIn(RecordIn):
    name: Name
    portions: Name = '1 serving'
    calories: Nutrient
    protein: Nutrient
    carbs: Nutrient
    fat: Nutrient
    uncertainty_note: str = Field(default='', max_length=2000)


class MealOut(MealIn):
    id: int
    photo: str | None


class ExerciseIn(Schema):
    name: Name
    sets: int = Field(ge=1, le=100)
    reps: int = Field(ge=0, le=1000)
    weight_kg: float = Field(ge=0, le=2000, allow_inf_nan=False)


class WorkoutIn(RecordIn):
    workout_type: Name
    minutes: int = Field(ge=1, le=1440)
    exercises: list[ExerciseIn] = Field(default_factory=list, max_length=100)


class WorkoutOut(WorkoutIn):
    id: int


class StudyIn(RecordIn):
    subject: Name
    minutes: int = Field(ge=1, le=1440)


class StudyOut(StudyIn):
    id: int


class WaterIn(RecordIn):
    milliliters: int = Field(ge=1, le=10000)


class WaterOut(WaterIn):
    id: int


class ActivityIn(RecordIn):
    name: Name
    category: Name
    minutes: int = Field(default=0, ge=0, le=1440)


class ActivityOut(ActivityIn):
    id: int


class GoalsIn(Schema):
    calories: int = Field(default=2200, ge=1, le=20000)
    protein: int = Field(default=120, ge=1, le=2000)
    carbs: int = Field(default=250, ge=1, le=2000)
    fat: int = Field(default=70, ge=1, le=2000)
    water_ml: int = Field(default=2500, ge=1, le=20000)
    workout_minutes: int = Field(default=30, ge=1, le=1440)
    study_minutes: int = Field(default=60, ge=1, le=1440)
    activity_count: int = Field(default=3, ge=1, le=100)


class Estimate(Schema):
    name: Name
    portions: Name
    calories: Nutrient
    protein: Nutrient
    carbs: Nutrient
    fat: Nutrient
    uncertainty_note: str = Field(min_length=1, max_length=2000)


class ChatIn(Schema):
    message: str = Field(min_length=1, max_length=4000)


class ChatOut(Schema):
    id: int
    role: Literal['user', 'assistant']
    content: str
    occurred_at: datetime


class DataQuery(Schema):
    start: date
    end: date
    category: Literal['all', 'meals', 'workouts', 'study', 'water', 'activities']


class Totals(Schema):
    calories: float = 0
    protein: float = 0
    carbs: float = 0
    fat: float = 0
    water_ml: int = 0
    workout_minutes: int = 0
    study_minutes: int = 0
    activity_count: int = 0


class Day(Totals):
    date: date


class Timeline(Schema):
    id: int
    kind: str
    title: str
    detail: str
    occurred_at: datetime


class Dashboard(Schema):
    whoop_energy_kcal: int | None = None
    whoop_energy_at: datetime | None = None
    whoop_sleep_performance: float | None = None
    whoop_sleep_at: datetime | None = None
    whoop_cycle_strain: float | None = None
    whoop_cycle_at: datetime | None = None
    date: date
    today: Totals
    week: Totals
    month: Totals
    month_start: date
    days: list[Day]
    goals: GoalsIn
    timeline: list[Timeline]
    week_start: date
    active_days: int
