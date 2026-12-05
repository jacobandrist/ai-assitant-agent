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


def dashboard(db, day, chart_days=7):
    week_start = day - timedelta(days=day.weekday())
    month_start = day.replace(day=1)
    chart_start = day - timedelta(days=chart_days-1)
    data = {kind: records(db, kind, min(week_start, month_start, chart_start), day, limit=None) for kind in m.RECORDS}
    filter_data = lambda start, end: {kind: [r for r in rows if start <= local_date(r) <= end] for kind, rows in data.items()}
    days = [chart_start + timedelta(days=i) for i in range(chart_days)]
    timeline = []
    for kind, rows in data.items():
        for row in rows:
            title = getattr(row, 'name', getattr(row, 'subject', getattr(row, 'workout_type', 'Water')))
            detail = (f'{row.calories:g} kcal' if kind == 'meals' else
                      f'{row.milliliters} ml' if kind == 'water' else f'{row.minutes} min')
            timeline.append(dict(id=row.id, kind=kind, title=title, detail=detail, occurred_at=row.occurred_at))
    return dict(date=day, today=summarize(filter_data(day, day)), week=summarize(filter_data(week_start, day)),
                month=summarize(filter_data(month_start, day)), month_start=month_start,
                days=[dict(date=d, **summarize(filter_data(d, d))) for d in days], goals=goals(db),
                timeline=sorted(timeline, key=lambda r: r['occurred_at'], reverse=True)[:12], week_start=week_start,
                active_days=len({local_date(r) for rows in data.values() for r in rows if chart_start <= local_date(r) <= day}))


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


def add_whoop_to_dashboard(summary, manual_workouts, whoop_data):
    """Read-only WHOOP overlay; matched manual sessions remain the single counted workout."""
    from .whoop import workout_intervals
    intervals = workout_intervals(whoop_data.get('workouts', []))
    for start, end, record in intervals:
        stamp = start.astimezone(CHICAGO).date()
        if stamp < min(summary['week_start'], summary['month_start'], summary['days'][0]['date']) or stamp > summary['date']:
            continue
        duration = round((end-start).total_seconds()/60)
        matched = False
        for manual in manual_workouts:
            manual_start = datetime.fromisoformat(manual.occurred_at)
            manual_end = manual_start + timedelta(minutes=manual.minutes)
            overlap = max(0, (min(end,manual_end)-max(start,manual_start)).total_seconds()/60)
            end_anchored_start = manual_start - timedelta(minutes=manual.minutes)
            end_overlap = max(0, (min(end,manual_start)-max(start,end_anchored_start)).total_seconds()/60)
            if max(overlap,end_overlap) >= min(duration,manual.minutes)*0.5:
                matched = True
                break
        if matched:
            continue
        if stamp == summary['date']:
            summary['today']['workout_minutes'] += duration
        if stamp >= summary['week_start']:
            summary['week']['workout_minutes'] += duration
        if stamp >= summary['month_start']:
            summary['month']['workout_minutes'] += duration
        for day in summary['days']:
            if day['date'] == stamp:
                day['workout_minutes'] += duration
        summary['timeline'].append(dict(id=0, kind='workouts', title='WHOOP · '+record['sport_name'],
                                       detail=f'{duration} min', occurred_at=start.isoformat()))
    for cycle in whoop_data.get('cycles', []):
        try:
            start = datetime.fromisoformat(cycle['start'].replace('Z', '+00:00'))
            energy = cycle.get('score', {}).get('kilojoule')
            if (start.astimezone(CHICAGO).date() <= summary['date'] and
                    cycle.get('score_state') == 'SCORED' and isinstance(energy, (int,float)) and
                    0 <= energy <= 100000):
                summary['whoop_energy_kcal'] = round(energy / 4.184)
                summary['whoop_energy_at'] = cycle['start']
                break
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    for source, key, output, stamp_key in (('sleep','sleep_performance_percentage','whoop_sleep_performance','whoop_sleep_at'),
                                            ('cycles','strain','whoop_cycle_strain','whoop_cycle_at')):
        for record in whoop_data.get(source, []):
            try:
                stamp = datetime.fromisoformat(record['start'].replace('Z', '+00:00'))
                value = record.get('score', {}).get(key)
                if (stamp.astimezone(CHICAGO).date() <= summary['date'] and record.get('score_state') == 'SCORED'
                        and isinstance(value, (int, float)) and 0 <= value <= (100 if source == 'sleep' else 21)):
                    summary[output] = value
                    summary[stamp_key] = record['start']
                    break
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    summary['timeline'] = sorted(summary['timeline'], key=lambda row: row['occurred_at'], reverse=True)[:12]
    summary['active_days'] = len({day['date'] for day in summary['days'] if any(day[key] for key in ('calories','water_ml','workout_minutes','study_minutes','activity_count'))})
    return summary
