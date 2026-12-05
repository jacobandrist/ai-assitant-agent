from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI, Depends, HTTPException, Request, Query, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select, delete
from pydantic import ValidationError
from .config import settings as default_settings
from .database import database, initialize
from . import models as m, schemas as s, services
from .ai import AIService, AIUnavailable
from .images import read_image
from .security import Guard


def create_app(settings=default_settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    images = settings.data_dir / 'images'
    images.mkdir(exist_ok=True)
    engine, sessions = database(settings.data_dir / 'assistant.sqlite3')

    @asynccontextmanager
    async def lifespan(app):
        initialize(engine)
        yield
        engine.dispose()

    app = FastAPI(title='Pi Life Assistant', lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ai = AIService(settings)
    app.state.sessions = sessions
    app.add_middleware(Guard, settings=settings)
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins.split(','),
                       allow_methods=['GET', 'POST', 'PUT', 'DELETE'], allow_headers=['Content-Type', 'Authorization'])

    def db():
        with sessions() as session:
            yield session

    from .knowledge_routes import install
    install(app, db, settings)
    from .whoop import install as install_whoop
    install_whoop(app, settings)

    @app.exception_handler(AIUnavailable)
    async def ai_error(_, error):
        return JSONResponse({'detail': str(error)}, status_code=503)

    from .quick_log import QuickIn, draft

    @app.post('/api/ai/log-draft')
    def log_draft(payload: QuickIn):
        try:
            return draft(app.state.ai, payload.message)
        except ValidationError:
            raise HTTPException(422, 'Include a valid duration or amount, for example “worked out for 43 minutes”.') from None

    @app.get('/api/health')
    def health():
        return {'status': 'ok', 'application': 'pi-life-assistant'}

    @app.get('/api/status')
    def status():
        return {'ai_configured': bool(settings.openai_api_key), 'timezone': 'America/Chicago'}

    @app.get('/api/dashboard', response_model=s.Dashboard)
    def dashboard(day: date | None = None, days: int = Query(7, ge=7, le=30), session=Depends(db)):
        if days not in (7, 14, 30):
            raise HTTPException(422, 'Choose 7, 14, or 30 days.')
        result = services.dashboard(session, day or services.today(), days)
        whoop_status = app.state.whoop.status()
        if whoop_status['connected']:
            manual = services.records(session, 'workouts', min(result['week_start'], result['month_start'], result['days'][0]['date']), result['date'], limit=None)
            result = services.add_whoop_to_dashboard(result, manual, whoop_status['data'])
        return result

    @app.get('/api/goals', response_model=s.GoalsIn)
    def get_goals(session=Depends(db)):
        return services.goals(session)

    @app.put('/api/goals', response_model=s.GoalsIn)
    def update_goals(payload: s.GoalsIn, session=Depends(db)):
        item = services.goals(session)
        for key, value in payload.model_dump().items():
            setattr(item, key, value)
        session.commit()
        return item

    @app.post('/api/ai/meal', response_model=s.Estimate)
    async def analyze(file: UploadFile = File(...)):
        photo = await read_image(file)
        return await run_in_threadpool(app.state.ai.analyze, photo)

    @app.post('/api/meals/confirm', response_model=s.MealOut, status_code=201)
    async def confirm(payload: str = Form(...), file: UploadFile | None = File(default=None), session=Depends(db)):
        try:
            meal = s.MealIn.model_validate_json(payload)
        except ValidationError:
            raise HTTPException(422, 'Invalid meal details. Check all required fields and numeric values.') from None
        photo = await read_image(file) if file else None
        filename = uuid4().hex + '.jpg' if photo else None
        if photo:
            (images / filename).write_bytes(photo)
        try:
            return services.save(session, m.Meal, meal, m.Meal(photo=filename))
        except Exception:
            session.rollback()
            if filename:
                (images / filename).unlink(missing_ok=True)
            raise

    @app.get('/api/meals/{record_id}/photo')
    def photo(record_id: int, session=Depends(db)):
        item = session.get(m.Meal, record_id)
        if not item or not item.photo or not (images / item.photo).is_file():
            raise HTTPException(404, 'Photo not found.')
        return FileResponse(images / item.photo, media_type='image/jpeg')

    def register(kind, model, input_schema, output_schema):
        def listing(start: date | None = None, end: date | None = None,
                    limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0), session=Depends(db)):
            if start and end and end < start:
                raise HTTPException(422, 'End date must be on or after start date.')
            return services.records(session, kind, start, end, limit, offset)

        def create(payload: input_schema, session=Depends(db)):
            return services.save(session, model, payload)

        def get_one(record_id: int, session=Depends(db)):
            item = session.get(model, record_id)
            if not item:
                raise HTTPException(404, 'Record not found.')
            return item

        def update(record_id: int, payload: input_schema, session=Depends(db)):
            item = session.get(model, record_id)
            if not item:
                raise HTTPException(404, 'Record not found.')
            return services.save(session, model, payload, item)

        def remove(record_id: int, session=Depends(db)):
            item = session.get(model, record_id)
            if not item:
                raise HTTPException(404, 'Record not found.')
            filename = getattr(item, 'photo', None)
            session.delete(item)
            session.commit()
            if filename:
                (images / filename).unlink(missing_ok=True)
            return {'deleted': True}

        app.add_api_route(f'/api/{kind}', listing, methods=['GET'], response_model=list[output_schema], name=f'list_{kind}')
        app.add_api_route(f'/api/{kind}', create, methods=['POST'], response_model=output_schema, status_code=201, name=f'create_{kind}')
        app.add_api_route(f'/api/{kind}/{{record_id}}', get_one, methods=['GET'], response_model=output_schema, name=f'get_{kind}')
        app.add_api_route(f'/api/{kind}/{{record_id}}', update, methods=['PUT'], response_model=output_schema, name=f'update_{kind}')
        app.add_api_route(f'/api/{kind}/{{record_id}}', remove, methods=['DELETE'], name=f'delete_{kind}')

    for kind, model in m.RECORDS.items():
        register(kind, model, {'meals': s.MealIn, 'workouts': s.WorkoutIn, 'study': s.StudyIn,
                             'water': s.WaterIn, 'activities': s.ActivityIn}[kind], services.OUTPUTS[kind])

    @app.get('/api/chat', response_model=list[s.ChatOut])
    def chat_history(session=Depends(db)):
        return list(reversed(session.scalars(select(m.Chat).order_by(m.Chat.id.desc()).limit(100)).all()))

    @app.delete('/api/chat')
    def clear_history(session=Depends(db)):
        session.execute(delete(m.Chat))
        session.commit()
        return {'deleted': True}

    @app.post('/api/chat', response_model=s.ChatOut)
    def chat(payload: s.ChatIn, session=Depends(db)):
        history = list(reversed(session.scalars(select(m.Chat).order_by(m.Chat.id.desc()).limit(6)).all()))
        answer = app.state.ai.chat(session, payload.message, history)
        session.add(m.Chat(role='user', content=payload.message))
        reply = m.Chat(role='assistant', content=answer)
        session.add(reply)
        session.commit()
        return reply

    @app.get('/{path:path}')
    def frontend(path: str):
        if path == 'api' or path.startswith('api/'):
            raise HTTPException(404, 'API route not found.')
        root = settings.frontend_dir.resolve()
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(404, 'Not found.')
        if target.is_file():
            return FileResponse(target)
        if '.' in Path(path).name:
            raise HTTPException(404, 'Not found.')
        if (root / 'index.html').is_file():
            return FileResponse(root / 'index.html')
        raise HTTPException(503, 'Frontend not built. Run npm ci and npm run build in frontend/.')

    return app


app = create_app()
