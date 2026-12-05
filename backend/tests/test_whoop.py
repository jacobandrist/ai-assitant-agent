import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, parse_qs
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import whoop
from app.config import Settings
from app.main import create_app

@pytest.fixture
def connected_app(tmp_path):
    return create_app(Settings(data_dir=tmp_path, frontend_dir=tmp_path/'dist', app_token='private', whoop_client_id='client', whoop_client_secret='secret', whoop_redirect_uri='https://pi.example.ts.net/whoop/callback', _env_file=None))

@pytest.fixture
def secured(connected_app):
    with TestClient(connected_app, base_url='https://pi.example.ts.net', headers={'Authorization':'Bearer private'}) as client:
        yield client

@pytest.fixture(autouse=True)
def offline_whoop(monkeypatch):
    monkeypatch.setattr(whoop,'request',Mock(side_effect=AssertionError('Unexpected live WHOOP request')))

def authorize(secured,monkeypatch):
    start=secured.post('/api/whoop/connect')
    assert start.status_code==200,start.text
    state=parse_qs(urlsplit(start.json()['url']).query)['state'][0]
    provider=Mock(return_value={'access_token':'access-secret','refresh_token':'refresh-secret','expires_in':3600})
    monkeypatch.setattr(whoop,'request',provider)
    result=secured.get('/whoop/callback',params={'state':state,'code':'code'},headers={'Authorization':''},follow_redirects=False)
    assert result.status_code==303,result.text
    assert 'connected' in result.headers['location']
    return state,provider

def test_unconfigured_and_protected(client,secured):
    assert client.get('/api/whoop').json()['configured'] is False
    assert client.post('/api/whoop/connect').status_code==409
    assert secured.post('/api/whoop/connect',headers={'Authorization':''}).status_code==401
    assert secured.post('/api/whoop/sync',headers={'Origin':'https://evil.example'}).status_code==403
    assert secured.post('/api/whoop/connect',headers={'Host':'127.0.0.1:8011'}).status_code==409

def test_oauth_cookie_replay_secrets_and_permissions(secured,connected_app,monkeypatch):
    state,provider=authorize(secured,monkeypatch)
    status=secured.get('/api/whoop')
    assert status.json()['connected'] is True
    assert 'secret' not in status.text
    assert connected_app.state.whoop.path.stat().st_mode & 0o777 == 0o600
    assert secured.get('/whoop/callback',params={'state':state,'code':'code'}).status_code==400
    assert provider.call_count==1

def test_callback_wrong_state_missing_cookie_expiry(secured,connected_app):
    start=secured.post('/api/whoop/connect')
    state=parse_qs(urlsplit(start.json()['url']).query)['state'][0]
    assert secured.get('/whoop/callback?state=wrong&code=code').status_code==400
    saved=connected_app.state.whoop.load()
    saved['pending']['expires']=0
    connected_app.state.whoop.save(saved)
    assert secured.get('/whoop/callback',params={'state':state,'code':'code'}).status_code==400

def test_cancel_callback(secured):
    start=secured.post('/api/whoop/connect')
    state=parse_qs(urlsplit(start.json()['url']).query)['state'][0]
    result=secured.get('/whoop/callback',params={'state':state,'error':'access_denied'},follow_redirects=False)
    assert 'cancelled' in result.headers['location']
    assert not secured.get('/api/whoop').json()['connected']

def record(id=1):
    return {'id':id,'start':'2026-12-04T18:00:00Z','end':'2026-12-04T18:43:00Z','created_at':'2026-12-04T18:00:00Z','sport_name':'running','score_state':'SCORED','score':{'strain':8.2}}

def test_sync_pagination_refresh_dedup_and_failure_preserves(secured,connected_app,monkeypatch):
    authorize(secured,monkeypatch)
    service=connected_app.state.whoop
    state=service.load();state['token']['expires_at']=0;service.save(state)
    def request(method,path,**kwargs):
        if method=='POST':
            return {'access_token':'rotated','refresh_token':'rotated-refresh','expires_in':3600}
        if path.endswith('/activity/workout') and 'nextToken' not in kwargs['params']:
            return {'records':[record()], 'next_token':'page2'}
        return {'records':[record()], 'next_token':None}
    provider=Mock(side_effect=request)
    monkeypatch.setattr(whoop,'request',provider)
    result=secured.post('/api/whoop/sync')
    assert result.status_code==200,result.text
    assert len(result.json()['data']['workouts'])==1
    assert service.load()['token']['refresh_token']=='rotated-refresh'


def test_open_sync_skips_recent_snapshot_but_manual_sync_forces_refresh(secured,connected_app,monkeypatch):
    authorize(secured,monkeypatch)
    service=connected_app.state.whoop
    state=service.load()
    state['synced_at']=datetime.now(timezone.utc).isoformat()
    state['data']={'workouts':[record()]}
    service.save(state)
    provider=Mock(return_value={'records':[]})
    monkeypatch.setattr(whoop,'request',provider)
    recent=secured.post('/api/whoop/sync?auto=true')
    assert recent.status_code==200
    assert recent.json()['data']==state['data']
    assert recent.json()['synced_at']==state['synced_at']
    provider.assert_not_called()
    forced=secured.post('/api/whoop/sync')
    assert forced.status_code==200
    assert provider.call_count==4
    assert forced.json()['data']['workouts']==[]


def test_open_sync_refreshes_stale_snapshot(secured,connected_app,monkeypatch):
    authorize(secured,monkeypatch)
    service=connected_app.state.whoop
    state=service.load()
    state['synced_at']=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()
    service.save(state)
    provider=Mock(return_value={'records':[]})
    monkeypatch.setattr(whoop,'request',provider)
    result=secured.post('/api/whoop/sync?auto=true')
    assert result.status_code==200
    assert provider.call_count==4
    assert result.json()['synced_at']!=state['synced_at']
    assert 'rotated' not in result.text
    assert secured.get('/api/workouts').json()==[]  # No duplicate manual logs.
    before=result.json()['data']
    monkeypatch.setattr(whoop,'request',Mock(side_effect=HTTPException(503,'Provider unavailable')))
    assert secured.post('/api/whoop/sync').status_code==503
    assert secured.get('/api/whoop').json()['data']==before

def test_disconnect_requires_confirmation_and_revocation(secured,monkeypatch):
    authorize(secured,monkeypatch)
    assert secured.delete('/api/whoop').status_code==409
    provider=Mock(return_value={});monkeypatch.setattr(whoop,'request',provider)
    assert secured.delete('/api/whoop?confirmed=true').status_code==200
    assert provider.call_args.args==('DELETE','/developer/v2/user/access')
    assert not secured.get('/api/whoop').json()['connected']

def test_pagination_failure_preserves_snapshot(secured,monkeypatch):
    authorize(secured,monkeypatch)
    monkeypatch.setattr(whoop,'request',Mock(return_value={'records':[record()], 'next_token':'repeated'}))
    assert secured.post('/api/whoop/sync').status_code==503
    assert secured.get('/api/whoop').json()['data']=={}


def test_dashboard_includes_whoop_movement_without_counting_matching_manual_workout(secured,connected_app):
    service=connected_app.state.whoop
    from datetime import datetime, timezone
    state={'token':{'access_token':'test','refresh_token':'test','expires_at':time.time()+3600},
           'synced_at':'2026-11-04T21:00:00Z',
           'data':{'workouts':[
                {'id':'whoop-1','start':'2026-11-04T18:00:00Z','end':'2026-11-04T18:43:00Z','sport_name':'running','score_state':'SCORED','score':{'strain':8}},
                {'id':'whoop-1','start':'2026-11-04T18:00:00Z','end':'2026-11-04T18:43:00Z','sport_name':'running','score_state':'SCORED','score':{'strain':8}},
                {'id':'whoop-2','start':'2026-11-03T23:00:00Z','end':'2026-11-03T23:30:00Z','sport_name':'cycling','score_state':'SCORED','score':{'strain':6}}],
                'cycles':[{'id':1,'start':'2026-11-04T12:00:00Z','score_state':'SCORED','score':{'kilojoule':4184,'strain':10.3}}],
                'sleep':[{'id':1,'start':'2026-11-04T06:00:00Z','score_state':'SCORED','score':{'sleep_performance_percentage':83}}]}}
    service.save(state)
    result=secured.get('/api/dashboard?day=2026-11-04').json()
    assert result['today']['workout_minutes']==43
    assert result['week']['workout_minutes']==73
    assert result['days'][-1]['workout_minutes']==43
    assert result['whoop_energy_kcal']==1000
    assert result['whoop_sleep_performance']==83
    assert result['whoop_cycle_strain']==10.3
    assert result['month']['workout_minutes']==73
    assert result['today']['calories']==0  # Burn is not food intake.
    assert sum(item['title'].startswith('WHOOP') for item in result['timeline'])==2
    manual={'workout_type':'Run','minutes':43,'occurred_at':'2026-11-04T18:00:00Z','notes':'Same session','exercises':[]}
    assert secured.post('/api/workouts',json=manual).status_code==201
    result=secured.get('/api/dashboard?day=2026-11-04').json()
    assert result['today']['workout_minutes']==43
    assert result['week']['workout_minutes']==73
    assert sum(item['title'].startswith('WHOOP') for item in result['timeline'])==1
    assert len(secured.get('/api/workouts').json())==1
