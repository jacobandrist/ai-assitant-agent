from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from . import models as m, schemas as s

CHICAGO = ZoneInfo('America/Chicago')


def today():
    return datetime.now(CHICAGO).date()


def bounds(start: date, end: date):
    return tuple(datetime.combine(day, datetime.min.time(), CHICAGO).astimezone(timezone.utc).isoformat()
                 for day in (start, end + timedelta(days=1)))


def records(db, kind, start=None, end=None, limit=100, offset=0):
    model = m.RECORDS[kind]
    query = select(model)
    if start:
        query = query.where(model.occurred_at >= bounds(start, start)[0])
    if end:
        query = query.where(model.occurred_at < bounds(end, end)[1])
    query = query.order_by(model.occurred_at.desc(), model.id.desc()).offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return db.scalars(query).all()


def save(db, model, payload, record=None):
    values = payload.model_dump()
    values['occurred_at'] = payload.occurred_at.isoformat()
    exercises = values.pop('exercises', None)
    record = record or model()
    for key, value in values.items():
        setattr(record, key, value)
    if exercises is not None:
        record.exercises = [m.Exercise(**item) for item in exercises]
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def goals(db):
    item = db.get(m.Goals, 1)
    if item is None:
        item = m.Goals(id=1)
        db.add(item)
        db.commit()
        db.refresh(item)
    return item


def summarize(data):
    totals = s.Totals().model_dump()
    for kind, rows in data.items():
        for row in rows:
            if kind == 'meals':
                for key in ('calories', 'protein', 'carbs', 'fat'):
                    totals[key] += getattr(row, key)
            elif kind == 'water':
                totals['water_ml'] += row.milliliters
            elif kind == 'workouts':
                totals['workout_minutes'] += row.minutes
            elif kind == 'study':
                totals['study_minutes'] += row.minutes
            elif kind == 'activities':
                totals['activity_count'] += 1
    return totals


def local_date(row):
    return datetime.fromisoformat(row.occurred_at).astimezone(CHICAGO).date()


def dashboard(db, day):
    week_start = day - timedelta(days=day.weekday())
    chart_start = day - timedelta(days=6)
    data = {kind: records(db, kind, min(week_start, chart_start), day, limit=None) for kind in m.RECORDS}
    filter_data = lambda start, end: {kind: [r for r in rows if start <= local_date(r) <= end] for kind, rows in data.items()}
    days = [chart_start + timedelta(days=i) for i in range(7)]
    timeline = []
    for kind, rows in data.items():
        for row in rows:
            title = getattr(row, 'name', getattr(row, 'subject', getattr(row, 'workout_type', 'Water')))
            detail = (f'{row.calories:g} kcal' if kind == 'meals' else
                      f'{row.milliliters} ml' if kind == 'water' else f'{row.minutes} min')
            timeline.append(dict(id=row.id, kind=kind, title=title, detail=detail, occurred_at=row.occurred_at))
    return dict(date=day, today=summarize(filter_data(day, day)), week=summarize(filter_data(week_start, day)),
                days=[dict(date=d, **summarize(filter_data(d, d))) for d in days], goals=goals(db),
                timeline=sorted(timeline, key=lambda r: r['occurred_at'], reverse=True)[:12], week_start=week_start,
                active_days=len({local_date(r) for rows in data.values() for r in rows if local_date(r) >= week_start}))


OUTPUTS = {'meals': s.MealOut, 'workouts': s.WorkoutOut, 'study': s.StudyOut, 'water': s.WaterOut, 'activities': s.ActivityOut}


def retrieve_data(db, query: s.DataQuery):
    if query.end < query.start or (query.end - query.start).days > 30:
        raise ValueError('Choose an ordered range of at most 31 days.')
    kinds = m.RECORDS if query.category == 'all' else [query.category]
    data = {kind: records(db, kind, query.start, query.end, limit=None) for kind in kinds}
    # Exact aggregates, bounded detail, and no photos or private freeform notes.
    details = {kind: [OUTPUTS[kind].model_validate(r).model_dump(mode='json', exclude={'photo', 'notes', 'uncertainty_note'})
                      for r in rows[:50]] for kind, rows in data.items()}
    return dict(start=str(query.start), end=str(query.end), timezone='America/Chicago', totals=summarize(data),
                counts={kind: len(rows) for kind, rows in data.items()}, records=details,
                detail_limit_per_category=50, active_days=len({local_date(r) for rows in data.values() for r in rows}))
