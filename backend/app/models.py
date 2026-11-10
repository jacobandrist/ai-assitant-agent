from datetime import datetime, timezone
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def now():
    return datetime.now(timezone.utc).isoformat()


class Record:
    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[str] = mapped_column(String(40), index=True)
    notes: Mapped[str] = mapped_column(Text, default='')


class Meal(Record, Base):
    __tablename__ = 'meals'
    name: Mapped[str]
    portions: Mapped[str]
    calories: Mapped[float]
    protein: Mapped[float]
    carbs: Mapped[float]
    fat: Mapped[float]
    uncertainty_note: Mapped[str] = mapped_column(Text, default='')
    photo: Mapped[str | None]


class Workout(Record, Base):
    __tablename__ = 'workouts'
    workout_type: Mapped[str]
    minutes: Mapped[int]
    exercises: Mapped[list['Exercise']] = relationship(cascade='all, delete-orphan', lazy='selectin')


class Exercise(Base):
    __tablename__ = 'workout_exercises'
    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey('workouts.id', ondelete='CASCADE'))
    name: Mapped[str]
    sets: Mapped[int]
    reps: Mapped[int]
    weight_kg: Mapped[float]


class Study(Record, Base):
    __tablename__ = 'study_sessions'
    subject: Mapped[str]
    minutes: Mapped[int]


class Water(Record, Base):
    __tablename__ = 'water_entries'
    milliliters: Mapped[int]


class Activity(Record, Base):
    __tablename__ = 'activities'
    name: Mapped[str]
    category: Mapped[str]
    minutes: Mapped[int]


class Goals(Base):
    __tablename__ = 'daily_goals'
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    calories: Mapped[int] = mapped_column(default=2200)
    protein: Mapped[int] = mapped_column(default=120)
    carbs: Mapped[int] = mapped_column(default=250)
    fat: Mapped[int] = mapped_column(default=70)
    water_ml: Mapped[int] = mapped_column(default=2500)
    workout_minutes: Mapped[int] = mapped_column(default=30)
    study_minutes: Mapped[int] = mapped_column(default=60)
    activity_count: Mapped[int] = mapped_column(default=3)


class Chat(Base):
    __tablename__ = 'chat_history'
    id: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str]
    content: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[str] = mapped_column(default=now)


RECORDS = {'meals': Meal, 'workouts': Workout, 'study': Study, 'water': Water, 'activities': Activity}
