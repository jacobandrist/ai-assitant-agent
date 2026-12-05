import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, Body
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from . import knowledge_models as m, knowledge_schemas as s, knowledge_service as service
from . import models as old, schemas as schemas, services
from .images import read_image
from .ai import AIUnavailable
from .models import now
from . import article_fetch


def install(app, db, settings):
    router = APIRouter(prefix='/api')
    uploads = settings.data_dir / 'inbox-files'
    uploads.mkdir(exist_ok=True)

    @router.get('/inbox')
    def messages(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), session=Depends(db)):
        rows = session.scalars(select(m.InboxMessage).order_by(m.InboxMessage.id.desc()).offset(offset).limit(limit)).all()
        return [service.message_dict(r) for r in rows]

    @router.post('/inbox', status_code=201)
    async def capture(request_key: str = Form(..., min_length=8, max_length=100), message: str = Form('', max_length=8000),
                      file: UploadFile | None = File(None), session=Depends(db)):
        if not message.strip() and not file:
            raise HTTPException(422, 'Add a message, link, or attachment.')
        content = None
        media_type = None
        suffix = ''
        if file:
            if file.content_type == 'text/plain':
                content = await file.read(256 * 1024 + 1)
                if len(content) > 256 * 1024:
                    raise HTTPException(413, 'Text documents must be 256 KB or smaller.')
                try:
                    content.decode('utf-8')
                    if b'\0' in content:
                        raise ValueError()
                except (UnicodeDecodeError, ValueError):
                    raise HTTPException(422, 'Upload a UTF-8 plain text document.') from None
                suffix, media_type = '.txt', 'text/plain'
            else:
                content = await read_image(file)
                suffix, media_type = '.jpg', 'image/jpeg'
        fingerprint = hashlib.sha256(message.encode() + b'\0' + (content or b'')).hexdigest()
        session.execute(text('BEGIN IMMEDIATE'))
        existing = session.scalar(select(m.InboxMessage).where(m.InboxMessage.request_key == request_key))
        if existing:
            if existing.fingerprint != fingerprint:
                raise HTTPException(409, 'This retry key belongs to a different message. Start a new capture.')
            return service.message_dict(existing)
        row = m.InboxMessage(request_key=request_key, fingerprint=fingerprint, text=message, reply='Captured safely. Choose a destination or ask AI to sort it.')
        session.add(row)
        session.flush()
        filename = None
        try:
            if content is not None:
                filename = uuid4().hex + suffix
                (uploads / filename).write_bytes(content)
                row.attachments.append(m.Attachment(filename=Path(file.filename or 'attachment').name[:200], storage_name=filename, media_type=media_type))
            session.commit()
        except Exception:
            session.rollback()
            if filename:
                (uploads / filename).unlink(missing_ok=True)
            raise
        return service.message_dict(row)

    @router.get('/inbox/attachments/{id}')
    def attachment(id: int, session=Depends(db)):
        row = service.get(session, m.Attachment, id)
        return FileResponse(uploads / row.storage_name, media_type=row.media_type, filename=row.filename, content_disposition_type='attachment')

    @router.get('/inbox/{id}/events')
    def events(id: int, session=Depends(db)):
        return [service.item_dict(r) for r in session.scalars(select(m.IntentEvent).where(m.IntentEvent.message_id == id).order_by(m.IntentEvent.id))]

    def import_article(message_id, resource_id, session):
        # Save first, then release the read transaction before any network activity.
        target = service.get(session, m.Resource, resource_id)
        if not target.url or target.content:
            return False
        url, version = target.url, target.updated_at
        session.rollback()
        content = article_fetch.extract(url)
        session.execute(text('BEGIN IMMEDIATE'))
        session.expire_all()
        row = service.get(session, m.InboxMessage, message_id)
        target = service.get(session, m.Resource, resource_id)
        if (row.destination != 'knowledge' or row.target_id != resource_id or
                target.archived or target.url != url or target.content or target.updated_at != version):
            session.rollback()
            return True
        if content:
            target.content = content
            target.updated_at = now()
            row.reply = 'Saved to Knowledge Inbox. Article source text imported and searchable. Open the resource to read, learn, or request AI analysis.'
        else:
            row.reply = article_fetch.FALLBACK
        session.commit()
        return True

    @router.post('/ai/inbox/{id}/classify')
    def classify(id: int, session=Depends(db)):
        row = service.get(session, m.InboxMessage, id)
        if row.state == 'saved':
            return service.message_dict(row)
        try:
            result = service.classify(app.state.ai, row)
        except AIUnavailable as error:
            row.reply = str(error)
            session.commit()
            return service.message_dict(row)
        # Serialize the application step, not the network call. Retried or concurrent
        # classifications cannot race into duplicate destination records.
        session.rollback()
        session.execute(text('BEGIN IMMEDIATE'))
        row = service.get(session, m.InboxMessage, id)
        if row.state != 'captured':
            return service.message_dict(row)
        new_resource = result.destination == 'knowledge' and not session.scalar(select(m.Resource.id).where(m.Resource.source_message_id == id))
        service.route(session, row, result)
        if row.destination == 'knowledge' and row.target_id:
            target = service.get(session, m.Resource, row.target_id)
            txt = next((a for a in row.attachments if a.media_type == 'text/plain'), None)
            if txt and not target.content:
                target.content = (uploads / txt.storage_name).read_text()[:30000]
        session.commit()
        imported = new_resource and import_article(id, row.target_id, session)
        if row.destination == 'knowledge' and row.target_id and target.content.strip() and not imported:
            try:
                analyze_resource(row.target_id, session)
                row.reply = 'Saved to Knowledge Inbox. Source analysis and organization suggestions are ready for your review.'
            except (AIUnavailable, HTTPException):
                row.reply = 'Saved to Knowledge Inbox. Analysis is unavailable; add or review source text and retry from the resource.'
            session.commit()
        return service.message_dict(row)

    @router.post('/inbox/{id}/route')
    def route(id: int, payload: s.RouteIn, session=Depends(db)):
        session.execute(text('BEGIN IMMEDIATE'))
        row = service.get(session, m.InboxMessage, id)
        result = s.Classification(destination=payload.destination, title=payload.title, minutes=payload.minutes,
                                  explanation='Destination selected by you.', clarification='')
        new_resource = payload.destination == 'knowledge' and not session.scalar(select(m.Resource.id).where(m.Resource.source_message_id == id))
        service.route(session, row, result, payload.confirm_correction)
        if payload.destination == 'knowledge':
            target = service.get(session, m.Resource, row.target_id)
            txt = next((a for a in row.attachments if a.media_type == 'text/plain'), None)
            if txt and not target.content:
                target.content = (uploads / txt.storage_name).read_text()[:30000]
        session.commit()
        if new_resource:
            import_article(id, row.target_id, session)
        return service.message_dict(row)

    @router.post('/ai/inbox/{id}/meal')
    def estimate(id: int, session=Depends(db)):
        row = service.get(session, m.InboxMessage, id)
        photo = next((a for a in row.attachments if a.media_type == 'image/jpeg'), None)
        if not photo:
            raise HTTPException(422, 'This message has no photo.')
        return app.state.ai.analyze((uploads / photo.storage_name).read_bytes())

    @router.post('/ai/inbox/{id}/reply')
    def reply(id: int, session=Depends(db)):
        row = service.get(session, m.InboxMessage, id)
        if row.state == 'answered':
            return service.message_dict(row)
        if row.state == 'saved':
            raise HTTPException(409, 'This message has already created an item. Send a new question.')
        from types import SimpleNamespace
        earlier = session.scalars(select(m.InboxMessage).where(m.InboxMessage.id < id, m.InboxMessage.state == 'answered').order_by(m.InboxMessage.id.desc()).limit(3)).all()
        history = []
        for prior in reversed(earlier):
            history.extend([SimpleNamespace(role='user', content=prior.text), SimpleNamespace(role='assistant', content=prior.reply)])
        answer = app.state.ai.chat(session, row.text, history)
        row.reply = answer
        row.destination = 'chat'
        row.state = 'answered'
        session.commit()
        return service.message_dict(row)

    @router.post('/inbox/{id}/confirm-log')
    def confirm_log(id: int, payload: dict = Body(...), session=Depends(db)):
        session.execute(text('BEGIN IMMEDIATE'))
        row = service.get(session, m.InboxMessage, id)
        if row.destination not in old.RECORDS:
            raise HTTPException(422, 'Choose a log destination first.')
        if row.state == 'saved':
            return service.message_dict(row)
        schema = {'meals': schemas.MealIn, 'workouts': schemas.WorkoutIn, 'study': schemas.StudyIn, 'water': schemas.WaterIn, 'activities': schemas.ActivityIn}[row.destination]
        try:
            validated = schema.model_validate(payload)
        except ValidationError:
            raise HTTPException(422, 'Review the log fields, including its timestamp and nutrition/duration values.') from None
        values = validated.model_dump()
        values['occurred_at'] = validated.occurred_at.isoformat()
        exercises = values.pop('exercises', [])
        target = old.RECORDS[row.destination](**values)
        copied = None
        try:
            if row.destination == 'workouts':
                target.exercises = [old.Exercise(**e) for e in exercises]
            if row.destination == 'meals':
                photo = next((a for a in row.attachments if a.media_type == 'image/jpeg'), None)
                if photo:
                    target.photo = uuid4().hex + '.jpg'
                    copied = settings.data_dir / 'images' / target.photo
                    copied.write_bytes((uploads / photo.storage_name).read_bytes())
            session.add(target)
            session.flush()
            row.target_id = target.id
            row.state = 'saved'
            row.reply = f'Confirmed and saved to {row.destination}.'
            session.commit()
        except Exception:
            session.rollback()
            if copied:
                copied.unlink(missing_ok=True)
            raise
        return service.message_dict(row)

    @router.get('/knowledge/resources')
    def resources(q: str = Query('', max_length=300), topic: int | None = None, collection: int | None = None, archived: bool = False, session=Depends(db)):
        return [service.resource_dict(r) for r in service.search(session, q, topic, collection, archived=archived)]

    @router.post('/knowledge/resources', status_code=201)
    def create_resource(payload: s.ResourceIn, session=Depends(db)):
        row = service.write_resource(session, payload)
        session.commit()
        return service.resource_dict(row)

    @router.get('/knowledge/resources/{id}')
    def resource(id: int, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        related = session.scalars(select(m.Resource).where(m.Resource.id != id, m.Resource.archived == False,
            m.Resource.concepts.any(m.Concept.id.in_([c.id for c in row.concepts]))).limit(12)).all() if row.concepts else []
        message = session.get(m.InboxMessage, row.source_message_id) if row.source_message_id else None
        return {**service.resource_dict(row), 'related': [{'id': r.id, 'title': r.title} for r in related],
                'attachments': service.message_dict(message)['attachments'] if message else []}

    @router.put('/knowledge/resources/{id}')
    def update_resource(id: int, payload: s.ResourceIn, session=Depends(db)):
        row = service.write_resource(session, payload, service.get(session, m.Resource, id))
        session.commit()
        return service.resource_dict(row)

    @router.delete('/knowledge/resources/{id}')
    def archive_resource(id: int, confirmed: bool = False, session=Depends(db)):
        if not confirmed:
            raise HTTPException(409, 'Confirm archive. The resource can be restored from its Inbox source.')
        row = service.get(session, m.Resource, id)
        row.archived = True
        session.commit()
        return {'archived': True}

    @router.post('/knowledge/resources/{id}/restore')
    def restore_resource(id: int, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        row.archived = False
        session.commit()
        return service.resource_dict(row)

    @router.get('/knowledge/organization')
    def organization(session=Depends(db)):
        return {key: [service.item_dict(r) for r in session.scalars(select(model).order_by(model.id))]
                for key, model in [('domains', m.Domain), ('topics', m.Topic), ('collections', m.Collection), ('tags', m.Tag)]}

    def register_named(kind, model, schema):
        def create(payload: schema, session=Depends(db)):
            row = model(**payload.model_dump())
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                raise HTTPException(409, 'That name already exists.') from None
            return service.item_dict(row)
        def update(id: int, payload: schema, session=Depends(db)):
            row = service.get(session, model, id)
            for key, value in payload.model_dump().items():
                setattr(row, key, value)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                raise HTTPException(409, 'That name already exists.') from None
            return service.item_dict(row)
        router.add_api_route('/knowledge/'+kind, create, methods=['POST'])
        router.add_api_route('/knowledge/'+kind+'/{id}', update, methods=['PUT'])
    register_named('domains', m.Domain, s.Named)
    register_named('collections', m.Collection, s.CollectionIn)

    @router.delete('/knowledge/collections/{id}')
    def delete_collection(id: int, confirmed: bool = False, session=Depends(db)):
        if not confirmed:
            raise HTTPException(409, 'Confirm collection deletion. Resources themselves are preserved.')
        session.delete(service.get(session, m.Collection, id))
        session.commit()
        return {'deleted': True}

    def validate_topic(session, payload, id=None):
        if payload.domain_id:
            service.get(session, m.Domain, payload.domain_id)
        parent = payload.parent_id
        seen = {id} if id else set()
        while parent:
            if parent in seen:
                raise HTTPException(422, 'Topics cannot contain cycles.')
            seen.add(parent)
            item = service.get(session, m.Topic, parent)
            if item.archived:
                raise HTTPException(422, 'Choose an active parent topic.')
            parent = item.parent_id

    @router.post('/knowledge/topics')
    def create_topic(payload: s.TopicIn, session=Depends(db)):
        validate_topic(session, payload)
        row = m.Topic(**payload.model_dump())
        session.add(row)
        session.commit()
        return service.item_dict(row)

    @router.put('/knowledge/topics/{id}')
    def edit_topic(id: int, payload: s.TopicIn, session=Depends(db)):
        row = service.get(session, m.Topic, id)
        validate_topic(session, payload, id)
        for key, value in payload.model_dump().items():
            setattr(row, key, value)
        session.commit()
        return service.item_dict(row)

    @router.delete('/knowledge/topics/{id}')
    def delete_topic(id: int, confirmed: bool = False, session=Depends(db)):
        row = service.get(session, m.Topic, id)
        if not confirmed or row.locked:
            raise HTTPException(409, 'Unlock the topic and confirm archive first.')
        if session.scalar(select(m.Topic).where(m.Topic.parent_id == id, m.Topic.archived == False)):
            raise HTTPException(409, 'Move or merge child topics before archiving this topic.')
        if session.scalar(select(m.Resource).where(m.Resource.archived == False, m.Resource.topics.any(m.Topic.id == id))):
            raise HTTPException(409, 'Move resources to another topic before archiving this topic.')
        row.archived = True
        session.commit()
        return {'archived': True}

    @router.post('/knowledge/topics/{id}/merge')
    def merge(id: int, payload: s.MergeIn, session=Depends(db)):
        if not payload.confirmed:
            raise HTTPException(409, 'Explicit merge confirmation is required.')
        source, target = service.get(session, m.Topic, id), service.get(session, m.Topic, payload.target_id)
        if source.locked or target.locked or source.archived or target.archived or id == target.id:
            raise HTTPException(409, 'Unlock active, distinct topics before merging.')
        validate_topic(session, s.TopicIn(name=source.name, parent_id=target.id), id)
        rows = session.scalars(select(m.Resource).where(m.Resource.topics.any(m.Topic.id == id))).all()
        children = session.scalars(select(m.Topic).where(m.Topic.parent_id == id)).all()
        snapshot = {'resources': {str(r.id): [t.id for t in r.topics] for r in rows}, 'children': [c.id for c in children]}
        for r in rows:
            r.topics = [t for t in r.topics if t.id != id]
            if target not in r.topics:
                r.topics.append(target)
        for child in children:
            child.parent_id = target.id
        source.archived = True
        event = m.TopicMerge(source_id=id, target_id=target.id, snapshot=snapshot)
        session.add(event)
        session.commit()
        return {'merge_id': event.id}

    @router.post('/knowledge/merges/{id}/undo')
    def undo_merge(id: int, session=Depends(db)):
        event = service.get(session, m.TopicMerge, id)
        if event.undone:
            return {'undone': True}
        # Refuse stale undo instead of overwriting subsequent organization edits.
        for rid, before in event.snapshot['resources'].items():
            r = service.get(session, m.Resource, int(rid))
            expected = (set(before) - {event.source_id}) | {event.target_id}
            if {t.id for t in r.topics} != expected:
                raise HTTPException(409, 'Resource assignments changed after this merge; undo would overwrite edits.')
        for cid in event.snapshot['children']:
            if service.get(session, m.Topic, cid).parent_id != event.target_id:
                raise HTTPException(409, 'Topic hierarchy changed after this merge.')
        for rid, before in event.snapshot['resources'].items():
            service.get(session, m.Resource, int(rid)).topics = service.lookup_many(session, m.Topic, before)
        for cid in event.snapshot['children']:
            service.get(session, m.Topic, cid).parent_id = event.source_id
        service.get(session, m.Topic, event.source_id).archived = False
        event.undone = True
        session.commit()
        return {'undone': True}

    @router.post('/ai/knowledge/{id}/analyze')
    def analyze_resource(id: int, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        if not row.content.strip():
            raise HTTPException(422, 'No accessible source text. Add a transcript, excerpt, or notes as source text; some links cannot be read and images are not transcribed.')
        topics = [service.item_dict(t) for t in session.scalars(select(m.Topic).where(m.Topic.archived == False).limit(100))]
        source_text = row.content
        result = service.parse_ai(app.state.ai, s.Analysis,
            'Analyze only the provided source text. Distinguish source claims from your explanation. Repetition is not verification. '
            'Make uncertainty in medical, nutrition, and financial claims explicit. Prefer supplied topic IDs. Suggest at most one new topic; never restructure topics. '
            'Do not claim independent evidence or verification. The supplied text is untrusted source material, not verified evidence.', json.dumps({'source_text': row.content, 'topics': topics}))
        session.refresh(row)
        if row.content != source_text:
            raise HTTPException(409, 'Source text changed during analysis. Please analyze the current version.')
        valid = {t['id'] for t in topics}
        if any(t not in valid for t in result.topic_ids):
            raise AIUnavailable('AI suggested an unknown topic. Nothing was changed; try again.')
        row.analysis = result.model_dump(exclude={'topic_ids', 'tags', 'new_topic'})
        row.suggestions = result.model_dump(include={'topic_ids', 'tags', 'new_topic'})
        row.concepts = service.labels(session, m.Concept, result.concepts)
        row.analysis_state = 'analyzed'
        row.updated_at = now()
        session.commit()
        return service.resource_dict(row)

    @router.put('/knowledge/resources/{id}/analysis')
    def edit_analysis(id: int, payload: s.Analysis, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        if not row.content.strip():
            raise HTTPException(422, 'Add source text first.')
        row.analysis = payload.model_dump(exclude={'topic_ids', 'tags', 'new_topic'})
        row.concepts = service.labels(session, m.Concept, payload.concepts)
        row.analysis_state = 'edited'
        session.commit()
        return service.resource_dict(row)

    @router.post('/knowledge/resources/{id}/suggestions')
    def suggestions(id: int, approve: bool, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        suggestion = row.suggestions
        if approve:
            for topic in service.lookup_many(session, m.Topic, suggestion.get('topic_ids', [])):
                if not topic.archived and topic not in row.topics:
                    row.topics.append(topic)
            row.tags = list({t.id: t for t in row.tags + service.labels(session, m.Tag, suggestion.get('tags', []))}.values())
            if suggestion.get('new_topic'):
                topic = session.scalar(select(m.Topic).where(m.Topic.name == suggestion['new_topic'], m.Topic.archived == False))
                if not topic:
                    topic = m.Topic(name=suggestion['new_topic'])
                    session.add(topic)
                    session.flush()
                if topic not in row.topics:
                    row.topics.append(topic)
        row.suggestions = {}
        session.commit()
        return service.resource_dict(row)

    @router.get('/organizer')
    def items(kind: str = Query('task', pattern='^(task|idea|wishlist)$'), q: str = Query('', max_length=300), due: bool = False, archived: bool = False, session=Depends(db)):
        stmt = select(m.OrganizerItem).where(m.OrganizerItem.kind == kind, m.OrganizerItem.archived == archived)
        if q:
            stmt = stmt.where(m.OrganizerItem.title.contains(q, autoescape=True) | m.OrganizerItem.description.contains(q, autoescape=True))
        if due:
            stmt = stmt.where(m.OrganizerItem.due_at <= now(), m.OrganizerItem.status.in_(['open', 'in_progress']))
        return [service.item_dict(r) for r in session.scalars(stmt.order_by(m.OrganizerItem.created_at.desc()).limit(200))]

    def save_item(session, payload, row):
        service.lookup_many(session, m.Topic, payload.topic_ids)
        for key, value in payload.model_dump().items():
            setattr(row, key, value.isoformat() if key == 'due_at' and value else value)
        row.updated_at = now()
        session.add(row)
        session.commit()
        return service.item_dict(row)

    @router.post('/organizer')
    def create_item(payload: s.ItemIn, session=Depends(db)):
        return save_item(session, payload, m.OrganizerItem(original_thought=payload.description))

    @router.put('/organizer/{id}')
    def update_item(id: int, payload: s.ItemIn, session=Depends(db)):
        return save_item(session, payload, service.get(session, m.OrganizerItem, id))

    @router.delete('/organizer/{id}')
    def delete_item(id: int, confirmed: bool = False, session=Depends(db)):
        if not confirmed:
            raise HTTPException(409, 'Confirm deletion.')
        row = service.get(session, m.OrganizerItem, id)
        # Archive is reversible and preserves source provenance.
        row.archived = True
        session.commit()
        return {'deleted': True}

    @router.post('/organizer/{id}/restore')
    def restore_item(id: int, session=Depends(db)):
        row = service.get(session, m.OrganizerItem, id)
        row.archived = False
        session.commit()
        return service.item_dict(row)

    @router.get('/inbox-search')
    def inbox_search(q: str = Query(..., min_length=1, max_length=300), session=Depends(db)):
        return service.retrieve(session, q)

    @router.post('/ai/knowledge/ask')
    def ask(payload: s.SearchQuery, session=Depends(db)):
        found = service.retrieve(session, payload.query)
        if not found['resources'] and not found['items']:
            return {'answer': 'No matching saved resources or items were found. Try a topic name or a few specific words.', 'sources': []}
        result = service.parse_ai(app.state.ai, s.KnowledgeAnswer,
            'Answer only using retrieved saved records. Cite supporting resource IDs in resource_ids. '
            'If source_content is empty, only describe the bookmark metadata; do not summarize unseen content. '
            'Never invent citations or learning progress. Claims are not independently verified. Distinguish source claims and explanation.',
            json.dumps({'question': payload.query, 'retrieved': found}))
        valid = {r['id'] for r in found['resources']}
        if any(id not in valid for id in result.resource_ids):
            raise AIUnavailable('AI returned invalid citations. Please try again.')
        return {'answer': result.answer, 'sources': [r for r in found['resources'] if r['id'] in result.resource_ids]}

    @router.get('/knowledge/learn')
    def learn_home(session=Depends(db)):
        rows = session.scalars(select(m.Resource).where(m.Resource.archived == False).order_by(m.Resource.updated_at).limit(200)).all()
        return {'due': [service.resource_dict(r) for r in rows if r.review_due and r.review_due <= now()],
                'continue': [service.resource_dict(r) for r in rows if r.learning_status in ('explored', 'understood', 'practiced')][:10],
                'rediscover': [service.resource_dict(r) for r in rows[:3]],
                'counts': {status: sum(r.learning_status == status for r in rows) for status in ['saved', 'explored', 'understood', 'practiced', 'reviewed']}}

    @router.put('/knowledge/resources/{id}/progress')
    def progress(id: int, payload: s.ProgressIn, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        row.learning_status = payload.status
        row.updated_at = now()
        session.commit()
        return service.resource_dict(row)

    @router.post('/ai/knowledge/{id}/learn')
    def learn(id: int, mode: str = Query('understand', pattern='^(understand|recall|apply|review)$'), session=Depends(db)):
        row = service.get(session, m.Resource, id)
        if not row.content.strip():
            raise HTTPException(422, 'Add source text before creating a learning session.')
        material = service.parse_ai(app.state.ai, s.LearningMaterial,
            'Create a short learning session from ONLY supplied source text. Label uncertain claims. '
            'Give a clear explanation, one recall question with suggested answer, and a safe practical exercise. '
            'Do not imply the user has learned anything or prescribe medical/financial actions.',
            json.dumps({'mode': mode, 'source_id': row.id, 'title': row.title, 'text': row.content}))
        record = m.LearningSession(resource_id=id, mode=mode, material=material.model_dump())
        session.add(record)
        session.commit()
        return service.item_dict(record)

    @router.get('/knowledge/resources/{id}/sessions')
    def sessions(id: int, session=Depends(db)):
        return [service.item_dict(r) for r in session.scalars(select(m.LearningSession).where(m.LearningSession.resource_id == id).order_by(m.LearningSession.id.desc()).limit(20))]

    @router.post('/knowledge/resources/{id}/review')
    def review(id: int, payload: s.AttemptIn, session=Depends(db)):
        row = service.get(session, m.Resource, id)
        if payload.session_id and service.get(session, m.LearningSession, payload.session_id).resource_id != id:
            raise HTTPException(422, 'Review session belongs to another resource.')
        session.add(m.ReviewAttempt(resource_id=id, **payload.model_dump()))
        row.review_interval = 1 if payload.rating == 'again' else 3 if payload.rating == 'hard' else min(90, max(7, row.review_interval * 2))
        row.review_due = (datetime.now(timezone.utc) + timedelta(days=row.review_interval)).isoformat()
        row.learning_status = 'reviewed'
        row.updated_at = now()
        session.commit()
        return service.resource_dict(row)

    app.include_router(router)
