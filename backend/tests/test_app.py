import io
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from PIL import Image
from sqlalchemy import select
from app import models as m
from app.schemas import DataQuery, Estimate
from app.services import bounds, retrieve_data
from app.ai import AIService, AIUnavailable
from app.config import Settings
from openai import APIConnectionError
import httpx

WHEN = '2026-11-04T18:30:00Z'
MEAL = dict(name='Lunch', portions='1 bowl', calories=600, protein=35, carbs=70, fat=20, occurred_at=WHEN)


def image_bytes():
    output=io.BytesIO()
    Image.new('RGB',(32,32),'green').save(output,'JPEG')
    return output.getvalue()


@pytest.mark.parametrize('kind,payload,field,new',[
    ('activities',dict(name='Walk',category='Outdoors',minutes=20),'name','Evening walk'),
    ('study',dict(subject='Math',minutes=45),'minutes',60),
    ('water',dict(milliliters=250),'milliliters',500),
    ('meals',MEAL,'calories',700),
    ('workouts',dict(workout_type='Strength',minutes=35,exercises=[dict(name='Squat',sets=3,reps=8,weight_kg=40)]),'minutes',45),
])
def test_crud(client,app,kind,payload,field,new):
    payload={**payload,'occurred_at':WHEN}
    response=client.post('/api/'+kind,json=payload)
    assert response.status_code==201,response.text
    record=response.json()
    assert client.get(f'/api/{kind}/{record["id"]}').json()['id']==record['id']
    assert client.get('/api/'+kind).json()[0]['id']==record['id']
    with app.state.sessions() as db:
        assert db.get(m.RECORDS[kind],record['id']) is not None
    updated=client.put(f'/api/{kind}/{record["id"]}',json={**payload,field:new})
    assert updated.status_code==200,updated.text
    assert updated.json()[field]==new
    assert client.delete(f'/api/{kind}/{record["id"]}').status_code==200
    assert client.get('/api/'+kind).json()==[]
    assert client.delete(f'/api/{kind}/{record["id"]}').status_code==404


def test_workout_exercises_replacement_and_cascade(client,app):
    payload=dict(occurred_at=WHEN,workout_type='Lift',minutes=20,exercises=[dict(name='Squat',sets=3,reps=10,weight_kg=35)])
    record=client.post('/api/workouts',json=payload).json()
    payload['exercises']=[dict(name='Press',sets=2,reps=8,weight_kg=15)]
    assert client.put(f'/api/workouts/{record["id"]}',json=payload).json()['exercises'][0]['name']=='Press'
    with app.state.sessions() as db:
        assert len(db.scalars(select(m.Exercise)).all())==1
    client.delete(f'/api/workouts/{record["id"]}')
    with app.state.sessions() as db:
        assert db.scalars(select(m.Exercise)).all()==[]


def test_dashboard_boundaries(client):
    for when,calories in [('2026-11-04T05:59:59Z',111),('2026-11-04T06:00:00Z',222),('2026-11-05T05:59:59Z',333),('2026-11-05T06:00:00Z',444)]:
        assert client.post('/api/meals',json={**MEAL,'occurred_at':when,'calories':calories}).status_code==201
    for kind,payload in [('study',dict(subject='CS',minutes=40)),('water',dict(milliliters=600)),('workouts',dict(workout_type='Run',minutes=30)),('activities',dict(name='Read',category='Life'))]:
        client.post('/api/'+kind,json={**payload,'occurred_at':WHEN})
    result=client.get('/api/dashboard?day=2026-11-04').json()
    assert result['today']==dict(calories=555,protein=70,carbs=140,fat=40,water_ml=600,workout_minutes=30,study_minutes=40,activity_count=1)
    assert result['week']['calories']==666
    assert result['week_start']=='2026-11-02'
    assert result['active_days']==2
    assert len(result['days'])==7
    assert result['days'][-1]['calories']==555


def test_dashboard_chart_ranges_and_calendar_month(client):
    for when, minutes in [('2026-10-31T18:00:00Z', 10), ('2026-11-01T18:00:00Z', 20),
                          ('2026-11-15T18:00:00Z', 30), ('2026-11-30T18:00:00Z', 40)]:
        assert client.post('/api/study', json={'subject':'Review','minutes':minutes,'occurred_at':when}).status_code==201
    result=client.get('/api/dashboard?day=2026-11-30&days=30').json()
    assert result['month_start']=='2026-11-01'
    assert result['month']['study_minutes']==90
    assert result['week']['study_minutes']==40
    assert len(result['days'])==30
    assert result['days'][0]['date']=='2026-11-01'
    assert result['active_days']==3
    assert len(client.get('/api/dashboard?day=2026-11-30&days=14').json()['days'])==14
    assert len(client.get('/api/dashboard?day=2026-11-30&days=7').json()['days'])==7
    assert client.get('/api/dashboard?days=31').status_code==422


@pytest.mark.parametrize('day,hours',[(date(2026,3,8),23),(date(2026,11,1),25)])
def test_dst_day_length(day,hours):
    from datetime import datetime
    start,end=bounds(day,day)
    assert (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()==hours*3600


def test_validation_and_utc(client):
    assert client.post('/api/meals',json={**MEAL,'calories':-1}).status_code==422
    assert client.post('/api/meals',json={**MEAL,'occurred_at':'2026-11-04T12:00:00'}).status_code==422
    result=client.post('/api/meals',json={**MEAL,'occurred_at':'2026-11-04T12:00:00-06:00'}).json()
    assert result['occurred_at']=='2026-11-04T18:00:00Z'
    assert client.get('/api/meals?start=2026-11-05&end=2026-11-04').status_code==422


def test_goal_update(client):
    goals=client.get('/api/goals').json()
    goals['study_minutes']=90
    assert client.put('/api/goals',json=goals).status_code==200
    assert client.get('/api/dashboard').json()['goals']['study_minutes']==90
    assert client.put('/api/goals',json={**goals,'calories':0}).status_code==422


@pytest.mark.parametrize('content,mime,status',[(b'fake','image/jpeg',422),(b'<svg/>','image/svg+xml',415),(image_bytes(),'image/png',422),(b'x'*(8*1024*1024+1),'image/jpeg',413)])
def test_upload_validation(client,content,mime,status):
    result=client.post('/api/ai/meal',files={'file':('photo',content,mime)})
    assert result.status_code==status,result.text


def test_estimate_not_saved_until_confirmation(client,app):
    estimate=Estimate(name='Salad',portions='1 bowl',calories=300,protein=10,carbs=20,fat=18,uncertainty_note='Dressing quantity is unclear.')
    app.state.ai.analyze=Mock(return_value=estimate)
    files={'file':('../../secret.jpg',image_bytes(),'image/jpeg')}
    response=client.post('/api/ai/meal',files=files)
    assert response.status_code==200
    assert client.get('/api/meals').json()==[]
    image_dir=app.state.ai.settings.data_dir/'images'
    assert list(image_dir.iterdir())==[]
    response=client.post('/api/meals/confirm',data={'payload':json.dumps({**MEAL,'calories':450})},files=files)
    assert response.status_code==201,response.text
    record=response.json()
    assert record['calories']==450
    assert '/' not in record['photo']
    assert client.get(f'/api/meals/{record["id"]}/photo').headers['content-type']=='image/jpeg'
    client.delete(f'/api/meals/{record["id"]}')
    assert list(image_dir.iterdir())==[]


def test_ai_failure_manual_fallback(client):
    assert client.post('/api/ai/meal',files={'file':('meal.jpg',image_bytes(),'image/jpeg')}).status_code==503
    assert client.post('/api/chat',json={'message':'How was my day?'}).status_code==503
    assert client.get('/api/chat').json()==[]
    assert client.post('/api/meals/confirm',data={'payload':json.dumps(MEAL)}).status_code==201


def test_ai_parsing_and_api_failures():
    ai=AIService(Settings(openai_api_key='test',_env_file=None))
    client=Mock()
    ai.client=lambda:client
    client.responses.parse.return_value=SimpleNamespace(output_parsed=dict(name='Soup',portions='1 bowl',calories=200,protein=9,carbs=20,fat=8,uncertainty_note='Portion uncertain'))
    assert ai.analyze(b'image').calories==200
    assert client.responses.parse.call_args.kwargs['store'] is False
    client.responses.parse.return_value=SimpleNamespace(output_parsed={'calories':-1})
    with pytest.raises(AIUnavailable): ai.analyze(b'image')
    client.responses.parse.return_value=SimpleNamespace(output_parsed=None)
    with pytest.raises(AIUnavailable): ai.analyze(b'image')
    client.responses.parse.side_effect=APIConnectionError(request=httpx.Request('POST','https://api.openai.com'))
    with pytest.raises(AIUnavailable): ai.analyze(b'image')


def test_chat_tool_uses_database_and_persists(client,app):
    client.post('/api/meals',json={**MEAL,'notes':'private note'})
    provider=Mock()
    call=SimpleNamespace(type='function_call',name='retrieve_activity',call_id='call1',arguments=json.dumps(dict(start='2026-11-04',end='2026-11-04',category='meals')))
    provider.responses.create.side_effect=[SimpleNamespace(output=[call],output_text=''),SimpleNamespace(output=[],output_text='You logged 600 calories today.')]
    app.state.ai.client=lambda:provider
    result=client.post('/api/chat',json={'message':'How many calories today?'})
    assert result.status_code==200,result.text
    output=next(i for i in provider.responses.create.call_args.kwargs['input'] if isinstance(i,dict) and i.get('type')=='function_call_output')
    retrieved=json.loads(output['output'])
    assert retrieved['totals']['calories']==600
    assert 'private note' not in output['output']
    assert set(retrieved['records'])=={'meals'}
    assert len(client.get('/api/chat').json())==2
    assert client.delete('/api/chat').status_code==200
    assert client.get('/api/chat').json()==[]


def test_retrieval_bounds_and_complete_totals(client,app):
    with app.state.sessions() as db:
        for i in range(55): db.add(m.Water(occurred_at='2026-11-04T18:00:00+00:00',milliliters=100))
        db.commit()
        result=retrieve_data(db,DataQuery(start=date(2026,11,4),end=date(2026,11,4),category='water'))
        assert result['totals']['water_ml']==5500
        assert len(result['records']['water'])==50
        assert result['counts']['water']==55
        with pytest.raises(ValueError): retrieve_data(db,DataQuery(start=date(2026,1,1),end=date(2026,11,4),category='all'))


def test_security_and_body_limits(client):
    assert client.post('/api/water',json={'milliliters':250,'occurred_at':WHEN},headers={'origin':'https://evil.example'}).status_code==403
    assert client.post('/api/water',content=b'x'*65537).status_code==413
    assert client.get('/api/not-real').status_code==404
    assert client.get('/.env').status_code==404


def test_auth(tmp_path):
    from app.main import create_app
    from fastapi.testclient import TestClient
    app=create_app(Settings(data_dir=tmp_path,app_token='secret-test-token',_env_file=None))
    with TestClient(app) as client:
        assert client.get('/api/health').status_code==200
        assert client.get('/api/dashboard').status_code==401
        assert client.get('/api/dashboard',headers={'Authorization':'Bearer secret-test-token'}).status_code==200


def test_restart_persistence(tmp_path):
    from app.main import create_app
    from fastapi.testclient import TestClient
    settings=Settings(data_dir=tmp_path,app_token='',_env_file=None)
    with TestClient(create_app(settings)) as client:
        assert client.post('/api/meals',json=MEAL).status_code==201
    with TestClient(create_app(settings)) as client:
        assert client.get('/api/meals').json()[0]['name']=='Lunch'


def test_invalid_tool_cannot_produce_ungrounded_answer(client,app):
    provider=Mock()
    call=SimpleNamespace(type='function_call',name='retrieve_activity',call_id='call1',arguments='{}')
    provider.responses.create.side_effect=[SimpleNamespace(output=[call],output_text=''),SimpleNamespace(output=[],output_text='Invented answer')]
    app.state.ai.client=lambda:provider
    assert client.post('/api/chat',json={'message':'My activity?'}).status_code==503
    assert client.get('/api/chat').json()==[]


def test_ai_rate_limit_does_not_block_logging_or_clear(client):
    for _ in range(10):
        assert client.post('/api/chat',json={'message':'Hi'}).status_code==503
    assert client.post('/api/chat',json={'message':'Hi'}).status_code==429
    assert client.post('/api/meals',json=MEAL).status_code==201
    assert client.delete('/api/chat').status_code==200
