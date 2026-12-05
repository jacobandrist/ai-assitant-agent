"""Natural-language drafts. Parsing never creates a record."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Literal
from fastapi import HTTPException
from pydantic import Field
from .schemas import Schema, WorkoutIn, StudyIn, ActivityIn, WaterIn
from .knowledge_service import parse_ai

ZONE = ZoneInfo('America/Chicago')

class QuickIn(Schema):
    message: str = Field(min_length=1, max_length=2000)

class Draft(Schema):
    kind: Literal['workouts', 'study', 'activities', 'water', 'clarify']
    title: str = Field(max_length=200)
    category: str = Field(max_length=200)
    minutes: int | None = Field(ge=1, le=1440)
    milliliters: int | None = Field(ge=1, le=10000)
    clarification: str = Field(max_length=500)


def timestamp(message, current):
    local = current.astimezone(ZONE)
    text = message.lower().replace('at noon', 'at 12 pm').replace('at midnight', 'at 12 am')
    day = local.date()
    explicit_date = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', text)
    if explicit_date:
        try:
            day = datetime.strptime(explicit_date[1], '%Y-%m-%d').date()
        except ValueError:
            raise HTTPException(422, 'Use a valid date, such as 2026-12-04.') from None
    elif 'yesterday' in text:
        day -= timedelta(days=1)
    elif re.search(r'\b(january|february|march|april|may|june|july|august|september|october|november|december|tomorrow|last|next|monday|tuesday|wednesday|thursday|friday|saturday|sunday|ago)\b', text):
        raise HTTPException(422, 'Use today, yesterday, or an explicit date (YYYY-MM-DD), then review the date field.')
    if len(re.findall(r'\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b', text)) > 1:
        raise HTTPException(422, 'Use one start time and an explicit duration.')
    clock = re.search(r'\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b', text)
    military = re.search(r'\b(?:at\s+)?(\d{1,2}):(\d{2})\b', text) if not clock else None
    hour, minute = local.hour, local.minute
    if clock:
        hour, minute = int(clock[1]), int(clock[2] or 0)
        if not 1 <= hour <= 12 or minute > 59:
            raise HTTPException(422, 'Use a valid time, such as 6:30 pm.')
        hour = hour % 12 + (12 if clock[3] == 'pm' else 0)
    elif military:
        hour, minute = int(military[1]), int(military[2])
        if hour > 23 or minute > 59:
            raise HTTPException(422, 'Use a valid 24-hour time.')
    elif re.search(r'\b(at|morning|afternoon|evening|tonight|noon|midnight)\b', text):
        raise HTTPException(422, 'Please specify the time, for example “at 6 pm” or “at 18:30”.')
    naive = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    candidates = {naive.replace(tzinfo=ZONE, fold=fold).astimezone(timezone.utc) for fold in (0, 1)
                  if naive.replace(tzinfo=ZONE, fold=fold).astimezone(timezone.utc).astimezone(ZONE).replace(tzinfo=None) == naive}
    if len(candidates) != 1:
        raise HTTPException(422, 'This Chicago time is missing or repeated due to daylight saving time. Choose another time.')
    return candidates.pop()


def draft(ai, message, current=None):
    current = current or datetime.now(timezone.utc)
    when = timestamp(message, current)
    text = message.lower()
    if re.search(r'\b(will|plan to|want to|remind|didn.t|not|don.t)\b', text):
        raise HTTPException(422, 'Describe one completed activity. Plans and reminders belong in Inbox.')
    minutes = re.findall(r'\b(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b', text)
    hours = re.findall(r'\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b', text)
    if len(minutes) > 1 or len(hours) > 1:
        raise HTTPException(422, 'Log one activity at a time.')
    duration = (float(minutes[0]) if minutes else 0) + (float(hours[0]) * 60 if hours else 0)
    if duration and (duration != int(duration) or not 1 <= duration <= 1440):
        raise HTTPException(422, 'Duration must be a whole number of minutes from 1 to 1440.')
    kind, title, category = None, '', ''
    workout = re.search(r'\b(worked out|workout|lifted|lifting|ran|running|cycled|cycling|walked|walking|swam|swimming|yoga)\b', text)
    study = re.search(r'\b(?:studied|studying)\s+(.+?)(?:\s+for\b|\s+\d|\s+yesterday\b|\s+today\b|\s+at\b|$)', text)
    water = re.search(r'\b(\d+)\s*(?:ml|milliliters?)\b', text)
    home = re.search(r'\b(cleaned|cleaning|cooked|cooking|gardened|gardening|meditated|meditating)\b', text)
    if sum(bool(x) for x in (workout, study, water, home)) > 1:
        raise HTTPException(422, 'Log one activity at a time.')
    if workout:
        kind, title = 'workouts', {'worked out': 'Workout', 'workout': 'Workout', 'ran': 'Running', 'walked': 'Walking', 'cycled': 'Cycling', 'swam': 'Swimming', 'lifted': 'Strength', 'lifting': 'Strength'}.get(workout[1], workout[1].title())
    elif study:
        if study[1].strip() in ('for', 'a', 'an'):
            raise HTTPException(422, 'Include the subject you studied.')
        kind, title = 'study', study[1].strip().capitalize()
    elif water and re.search(r'\b(water|drank|drinking)\b', text):
        kind = 'water'
    elif re.search(r'\b(cleaned|cleaning|cooked|cooking|gardened|gardening|meditated|meditating)\b', text):
        kind, title = 'activities', message[:200]
        category = 'Mindfulness' if 'meditat' in text else 'Home'
    if not kind:
        if not ai.settings.openai_api_key:
            raise HTTPException(422, 'Try “I worked out for 43 minutes” or “Studied Python for 30 minutes”, or use the fields below. Other phrasing needs AI configured.')
        result = parse_ai(ai, Draft, 'Extract ONE completed activity; never a plan. Use clarify for multiple actions, missing duration/subject, meals, ambiguous or unsupported requests. Do not invent quantities. Time is parsed separately. Return null for missing numbers.', message)
        if result.kind == 'clarify':
            raise HTTPException(422, result.clarification or 'Please describe one completed activity with its duration.')
        kind, title, category = result.kind, result.title, result.category
        duration = result.minutes or 0
        water_value = result.milliliters
    else:
        water_value = int(water[1]) if water else None
    base = {'occurred_at': when, 'notes': message}
    if kind == 'workouts':
        payload = WorkoutIn(**base, workout_type=title, minutes=int(duration))
    elif kind == 'study':
        payload = StudyIn(**base, subject=title, minutes=int(duration))
    elif kind == 'water':
        payload = WaterIn(**base, milliliters=water_value)
    else:
        payload = ActivityIn(**base, name=title, category=category or 'Personal', minutes=int(duration))
    return {'kind': kind, 'payload': payload.model_dump(mode='json'), 'message': 'Review the category, duration and Chicago time, then save. Nothing has been logged yet.'}
