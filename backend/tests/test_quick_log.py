from datetime import datetime, timezone
import pytest
from fastapi import HTTPException
from app.quick_log import draft
from app.knowledge_schemas import Classification
from app.quick_log import Draft
from test_knowledge import provider

NOW = datetime(2026, 12, 5, 1, 38, tzinfo=timezone.utc)

@pytest.mark.parametrize('phrase,kind,field,value', [
 ('I worked out for 43 minutes', 'workouts', 'minutes', 43),
 ('I ran for 1 hour and 5 minutes', 'workouts', 'minutes', 65),
 ('Studied cybersecurity for 45 minutes', 'study', 'subject', 'Cybersecurity'),
 ('I drank 500 ml water', 'water', 'milliliters', 500),
 ('I cleaned for 20 minutes', 'activities', 'category', 'Home'),
])
def test_categorize_and_default_time(app, phrase, kind, field, value):
    result = draft(app.state.ai, phrase, NOW)
    assert result['kind'] == kind
    assert result['payload'][field] == value
    assert result['payload']['occurred_at'] == '2026-12-05T01:38:00Z'

@pytest.mark.parametrize('phrase,expected', [
 ('I worked out for 43 minutes yesterday at 6 pm','2026-12-04T00:00:00Z'),
 ('I worked out for 43 minutes at 18:30','2026-12-05T00:30:00Z'),
 ('I worked out for 43 minutes 2026-07-04 at 6 pm','2026-07-04T23:00:00Z'),
])
def test_explicit_times(app,phrase,expected):
    assert draft(app.state.ai,phrase,NOW)['payload']['occurred_at'] == expected

@pytest.mark.parametrize('phrase', [
 'I worked out for 43 minutes at 5', 'I worked out for 43 minutes last Tuesday',
 'I worked out for 43 minutes 2026-03-08 at 2:30 am',
 'I worked out for 43 minutes 2026-11-01 at 1:30 am',
 'I worked out for 43 minutes on December 1',
 'I worked out for 30.5 minutes', 'I worked out for 1441 minutes',
 'I worked out for 30 minutes and studied Python for 20 minutes',
 'I will work out for 43 minutes', 'I did not work out for 43 minutes',
 'I worked out for 43 minutes and cleaned for 10 minutes',
 'I studied for 45 minutes',
])
def test_ambiguous_or_invalid_requests(app,phrase):
    with pytest.raises(HTTPException):
        draft(app.state.ai,phrase,NOW)

def test_draft_never_saves_and_ai_failure(client,app):
    result=client.post('/api/ai/log-draft',json={'message':'I worked out for 43 minutes'})
    assert result.status_code == 200
    assert client.get('/api/workouts').json() == []
    assert client.post('/api/ai/log-draft',json={'message':'I worked out'}).status_code==422
    assert client.post('/api/ai/log-draft',json={'message':'Something unclear'}).status_code==422
    app.state.ai.settings.openai_api_key='mock'
    provider(app,None)
    assert client.post('/api/ai/log-draft',json={'message':'Something unclear'}).status_code==503

def test_ai_fallback_validated(app):
    app.state.ai.settings.openai_api_key='mock'
    provider(app,Draft(kind='activities',title='Volunteer work',category='Community',minutes=60,milliliters=None,clarification=''))
    result=draft(app.state.ai,'Volunteered for 60 minutes',NOW)
    assert result['payload']['category']=='Community'
    assert result['payload']['occurred_at']=='2026-12-05T01:38:00Z'
