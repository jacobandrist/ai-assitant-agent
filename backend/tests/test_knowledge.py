import io
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.config import Settings
from app.database import Base, database, V1
from app.main import create_app
from app import knowledge_models as m, knowledge_service as service
from app.knowledge_schemas import Classification
from app.ai import AIUnavailable
from sqlalchemy import select


def capture(client, text='Remember this app idea: car maintenance tracker.', key='request-key-0001', files=None):
    r=client.post('/api/inbox',data={'message':text,'request_key':key},files=files)
    assert r.status_code==201,r.text
    return r.json()


def route(client,id,dest,confirmed=False):
    return client.post(f'/api/inbox/{id}/route',json={'destination':dest,'title':'My capture','confirm_correction':confirmed})


def resource(client,**changes):
    r=client.post('/api/knowledge/resources',json={'title':'REST APIs','content':'REST APIs expose resources over HTTP. GET retrieves a resource.',**changes})
    assert r.status_code==201,r.text
    return r.json()


def provider(app,result):
    client=Mock()
    client.responses.parse.return_value=SimpleNamespace(output_parsed=result)
    app.state.ai.client=lambda:client
    return client


def test_inbox_idempotency_and_correction(client):
    first=capture(client)
    assert capture(client)['id']==first['id']
    assert client.post('/api/inbox',data={'message':'different','request_key':'request-key-0001'}).status_code==409
    saved=route(client,first['id'],'idea')
    assert saved.status_code==200,saved.text
    assert len(client.get('/api/organizer?kind=idea').json())==1
    route(client,first['id'],'idea')
    assert len(client.get('/api/organizer?kind=idea').json())==1
    assert route(client,first['id'],'knowledge').status_code==409
    corrected=route(client,first['id'],'knowledge',True).json()
    assert corrected['state']=='saved'
    assert client.get('/api/organizer?kind=idea').json()==[]
    assert len(client.get('/api/knowledge/resources').json())==1
    route(client,first['id'],'idea',True)
    assert len(client.get('/api/organizer?kind=idea').json())==1
    assert client.get('/api/knowledge/resources').json()==[]
    assert client.get('/api/inbox').json()[0]['text']==first['text']
    assert len(client.get(f'/api/inbox/{first["id"]}/events').json())==3


def test_structured_classification_and_failure(client,app):
    row=capture(client)
    provider(app,Classification(destination='idea',title='Car tracker',explanation='Project idea',clarification='',minutes=None))
    result=client.post(f'/api/ai/inbox/{row["id"]}/classify')
    assert result.status_code==200,result.text
    assert result.json()['state']=='saved'
    assert client.get('/api/organizer?kind=idea').json()[0]['title']=='Car tracker'
    row2=capture(client,'What about this?',key='request-key-0002')
    provider(app,Classification(destination='clarify',title='Clarify',explanation='Ambiguous',clarification='Would you like to save an idea or ask a question?',minutes=None))
    assert 'question?' in client.post(f'/api/ai/inbox/{row2["id"]}/classify').json()['reply']
    row3=capture(client,'Something',key='request-key-0003')
    provider(app,{'destination':'purchase','title':'Unsafe'})
    result=client.post(f'/api/ai/inbox/{row3["id"]}/classify').json()
    assert result['state']=='captured'
    assert 'invalid' in result['reply']


def test_no_ai_preserves_capture(client):
    row=capture(client)
    result=client.post(f'/api/ai/inbox/{row["id"]}/classify').json()
    assert result['state']=='captured'
    assert 'not configured' in result['reply']
    assert route(client,row['id'],'task').json()['state']=='saved'
    assert client.get('/api/organizer?kind=task').json()[0]['due_at'] is None


def test_confirm_logs_only_once(client):
    row=capture(client,'Studied cybersecurity for 45 minutes.')
    route(client,row['id'],'study')
    assert client.get('/api/study').json()==[]
    body={'subject':'Cybersecurity','minutes':45,'occurred_at':'2026-11-09T18:00:00Z'}
    for _ in range(2):
        r=client.post(f'/api/inbox/{row["id"]}/confirm-log',json=body)
        assert r.status_code==200,r.text
    assert len(client.get('/api/study').json())==1
    assert route(client,row['id'],'idea',True).status_code==409


def test_meal_attachment_and_confirmation(client,app):
    image=io.BytesIO();Image.new('RGB',(8,8),'green').save(image,'JPEG')
    row=capture(client,'Log this meal',files={'file':('meal.jpg',image.getvalue(),'image/jpeg')})
    assert len(row['attachments'])==1
    assert client.get(f'/api/inbox/attachments/{row["attachments"][0]["id"]}').status_code==200
    route(client,row['id'],'meals')
    assert client.get('/api/meals').json()==[]
    body={'name':'Rice','portions':'1 bowl','calories':300,'protein':8,'carbs':55,'fat':5,'occurred_at':'2026-11-09T18:00:00Z'}
    response=client.post(f'/api/inbox/{row["id"]}/confirm-log',json=body)
    assert response.status_code==200,response.text
    meal=client.get('/api/meals').json()[0]
    assert meal['photo']
    assert client.get(f'/api/meals/{meal["id"]}/photo').status_code==200


@pytest.mark.parametrize('body,mime,expected',[(b'fake','image/jpeg',422),(b'%PDF-1.4','application/pdf',415),(b'\xff','text/plain',422),(b'\0bad','text/plain',422),(b'a'*262145,'text/plain',413),(b'a'*(8*1024*1024+1),'image/jpeg',413)])
def test_attachment_rejections(client,body,mime,expected):
    r=client.post('/api/inbox',data={'message':'file','request_key':'file-test-001'},files={'file':('file',body,mime)})
    assert r.status_code==expected,r.text
    assert client.get('/api/inbox').json()==[]


def test_text_document_and_inaccessible_video(client):
    row=capture(client,'Save this https://www.tiktok.com/@creator/video/123')
    response=route(client,row['id'],'knowledge').json()
    r=client.get(f'/api/knowledge/resources/{response["target_id"]}').json()
    assert r['url']=='https://www.tiktok.com/@creator/video/123'
    assert r['source_type']=='tiktok'
    assert r['content']=='' and r['analysis']=={} and r['analysis_state']=='not_analyzed'
    assert client.post(f'/api/ai/knowledge/{r["id"]}/analyze').status_code==422
    txt=capture(client,'Article notes',key='doc-request-0002',files={'file':('notes.txt',b'Python APIs are useful.','text/plain')})
    dest=route(client,txt['id'],'knowledge').json()
    assert client.get(f'/api/knowledge/resources/{dest["target_id"]}').json()['content']=='Python APIs are useful.'


@pytest.mark.parametrize('url',['file:///etc/passwd','javascript:alert(1)','http://127.0.0.1','http://192.168.1.2','http://[::1]','http://localhost','http://pi.local','https://user:password@example.com','https://example.com:8000'])
def test_unsafe_urls(client,url):
    assert client.post('/api/knowledge/resources',json={'title':'Bad','url':url}).status_code==422


def test_topics_multi_assignment_merge_and_undo(client):
    domain=client.post('/api/knowledge/domains',json={'name':'Technology'}).json()
    a=client.post('/api/knowledge/topics',json={'name':'Programming','domain_id':domain['id']}).json()
    b=client.post('/api/knowledge/topics',json={'name':'Python','parent_id':a['id']}).json()
    c=client.post('/api/knowledge/topics',json={'name':'APIs'}).json()
    assert client.put(f'/api/knowledge/topics/{a["id"]}',json={'name':'Programming','parent_id':b['id']}).status_code==422
    collection=client.post('/api/knowledge/collections',json={'name':'Better developer'}).json()
    r=resource(client,topic_ids=[a['id'],c['id']],collection_ids=[collection['id']],tags=['web','coding'])
    assert len(r['topics'])==2 and len(r['collections'])==1
    assert len(client.get(f'/api/knowledge/resources?topic={a["id"]}').json())==1
    assert client.post(f'/api/knowledge/topics/{a["id"]}/merge',json={'target_id':c['id'],'confirmed':False}).status_code==409
    merged=client.post(f'/api/knowledge/topics/{a["id"]}/merge',json={'target_id':c['id'],'confirmed':True})
    assert merged.status_code==200,merged.text
    assert len(client.get(f'/api/knowledge/resources/{r["id"]}').json()['topics'])==1
    org=client.get('/api/knowledge/organization').json()
    assert next(t for t in org['topics'] if t['id']==b['id'])['parent_id']==c['id']
    assert client.post(f'/api/knowledge/merges/{merged.json()["merge_id"]}/undo').status_code==200
    assert len(client.get(f'/api/knowledge/resources/{r["id"]}').json()['topics'])==2
    client.put(f'/api/knowledge/topics/{a["id"]}',json={'name':'Programming','locked':True})
    assert client.post(f'/api/knowledge/topics/{a["id"]}/merge',json={'target_id':c['id'],'confirmed':True}).status_code==409


def test_fts_search_updates_and_archive(client):
    r=resource(client,title='Web concepts',content='Cybersecurity and Python tutorials')
    assert client.get('/api/knowledge/resources?q=cybersecurity').json()[0]['id']==r['id']
    assert client.put(f'/api/knowledge/resources/{r["id"]}',json={'title':'Web concepts','content':'Gardening'}).status_code==200
    assert client.get('/api/knowledge/resources?q=cybersecurity').json()==[]
    assert client.get('/api/knowledge/resources?q=" OR *').status_code==200
    assert client.delete(f'/api/knowledge/resources/{r["id"]}').status_code==409
    client.delete(f'/api/knowledge/resources/{r["id"]}?confirmed=true')
    assert client.get('/api/knowledge/resources?q=gardening').json()==[]
    assert client.post(f'/api/knowledge/resources/{r["id"]}/restore').status_code==200


@pytest.mark.parametrize('kind',['task','idea','wishlist'])
def test_organizer_crud(client,kind):
    body={'kind':kind,'title':'Torque wrench','description':'Original thought','due_at':'2026-11-01T12:00:00-06:00' if kind=='task' else None}
    response=client.post('/api/organizer',json=body)
    assert response.status_code==200,response.text
    row=response.json()
    assert row['price'] is None
    result=client.put(f'/api/organizer/{row["id"]}',json={**body,'title':'Updated','status':'done'})
    assert result.status_code==200,result.text
    assert result.json()['original_thought']=='Original thought'
    assert client.get(f'/api/organizer?kind={kind}').json()[0]['title']=='Updated'
    assert client.delete(f'/api/organizer/{row["id"]}').status_code==409
    assert client.delete(f'/api/organizer/{row["id"]}?confirmed=true').status_code==200
    assert client.get(f'/api/organizer?kind={kind}').json()==[]


def test_analysis_suggestions_concepts_and_learning(client,app):
    r=resource(client)
    topic=client.post('/api/knowledge/topics',json={'name':'APIs','locked':True}).json()
    analysis={'summary':'REST overview','explanation':'HTTP endpoints expose resources.','claims':['GET retrieves a resource.'],'uncertainty':'Source not independently verified.','concepts':['REST'],'topic_ids':[topic['id']],'tags':['web'],'new_topic':'HTTP'}
    provider(app,analysis)
    response=client.post(f'/api/ai/knowledge/{r["id"]}/analyze')
    assert response.status_code==200,response.text
    assert response.json()['topics']==[]
    assert len(client.get('/api/knowledge/organization').json()['topics'])==1
    assert client.post(f'/api/knowledge/resources/{r["id"]}/suggestions?approve=true').status_code==200
    assert len(client.get('/api/knowledge/organization').json()['topics'])==2
    assert len(client.get(f'/api/knowledge/resources/{r["id"]}').json()['topics'])==2
    r2=resource(client,title='More REST')
    client.post(f'/api/ai/knowledge/{r2["id"]}/analyze')
    assert client.get(f'/api/knowledge/resources/{r["id"]}').json()['related'][0]['id']==r2['id']
    assert client.get(f'/api/knowledge/resources/{r["id"]}').json()['learning_status']=='saved'
    provider(app,{'explanation':'HTTP resources','question':'What does GET do?','suggested_answer':'Retrieves a resource','exercise':'Build a read-only endpoint'})
    lesson=client.post(f'/api/ai/knowledge/{r["id"]}/learn?mode=recall')
    assert lesson.status_code==200,lesson.text
    assert client.get(f'/api/knowledge/resources/{r["id"]}').json()['learning_status']=='saved'
    review=client.post(f'/api/knowledge/resources/{r["id"]}/review',json={'session_id':lesson.json()['id'],'answer':'Read','rating':'good'}).json()
    assert review['learning_status']=='reviewed' and review['review_due']
    assert client.get('/api/knowledge/learn').json()['counts']['reviewed']==1


def test_knowledge_answer_citations(client,app):
    r=resource(client)
    provider(app,{'answer':'You saved REST information.','resource_ids':[r['id']]})
    response=client.post('/api/ai/knowledge/ask',json={'query':'REST'})
    assert response.status_code==200,response.text
    assert response.json()['sources'][0]['id']==r['id']
    provider(app,{'answer':'Fake','resource_ids':[99999]})
    assert client.post('/api/ai/knowledge/ask',json={'query':'REST'}).status_code==503


def test_v1_migration_preserves_records_and_backup(tmp_path):
    engine,sessions=database(tmp_path/'assistant.sqlite3')
    from app import models as old
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name in V1: table.create(conn)
        conn.exec_driver_sql('PRAGMA user_version=1')
    with sessions() as db:
        db.add(old.Meal(name='Existing meal',portions='bowl',calories=500,protein=20,carbs=50,fat=15,occurred_at='2026-11-04T18:00:00+00:00',photo=None))
        db.add(old.Chat(role='user',content='Old conversation'))
        db.commit()
    engine.dispose()
    settings=Settings(data_dir=tmp_path,app_token='',openai_api_key='',_env_file=None)
    for _ in range(2):
        with TestClient(create_app(settings)) as client:
            assert client.get('/api/meals').json()[0]['name']=='Existing meal'
            assert client.get('/api/chat').json()[0]['content']=='Old conversation'
            assert client.get('/api/knowledge/resources').status_code==200
    with sqlite3.connect(tmp_path/'assistant.sqlite3') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==2
    with sqlite3.connect(tmp_path/'assistant.sqlite3.pre-v2.bak') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==1
        assert db.execute('SELECT name FROM meals').fetchone()[0]=='Existing meal'


def test_new_routes_access_control(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path,app_token='private',_env_file=None))) as client:
        for url in ['/api/inbox','/api/knowledge/resources','/api/organizer','/api/inbox/attachments/1']:
            assert client.get(url).status_code==401
        assert client.post('/api/knowledge/resources',json={'title':'x'}).status_code==401


def test_auto_knowledge_analysis_keeps_structure_pending(client,app):
    row=capture(client,'Remember: REST uses HTTP resources.')
    mock=Mock()
    mock.responses.parse.side_effect=[
        SimpleNamespace(output_parsed={'destination':'knowledge','title':'REST','explanation':'Knowledge note','clarification':'','minutes':None}),
        SimpleNamespace(output_parsed={'summary':'REST note','explanation':'Resources are exposed over HTTP.','claims':['REST uses HTTP resources.'],'uncertainty':'No external verification','concepts':['REST'],'topic_ids':[],'tags':['web'],'new_topic':'APIs'})]
    app.state.ai.client=lambda:mock
    response=client.post(f'/api/ai/inbox/{row["id"]}/classify')
    assert response.status_code==200,response.text
    r=client.get(f'/api/knowledge/resources/{response.json()["target_id"]}').json()
    assert r['analysis_state']=='analyzed'
    assert r['suggestions']['new_topic']=='APIs'
    assert client.get('/api/knowledge/organization').json()['topics']==[]
    assert client.get('/api/knowledge/resources?q=web').json()==[]  # suggestion not yet approved
    client.post(f'/api/knowledge/resources/{r["id"]}/suggestions?approve=true')
    assert len(client.get('/api/knowledge/resources?q=web').json())==1


def test_archive_restore_and_collection_delete_preserve_resource(client):
    col=client.post('/api/knowledge/collections',json={'name':'Project'}).json()
    r=resource(client,collection_ids=[col['id']])
    assert client.delete(f'/api/knowledge/collections/{col["id"]}').status_code==409
    assert client.delete(f'/api/knowledge/collections/{col["id"]}?confirmed=true').status_code==200
    assert client.get(f'/api/knowledge/resources/{r["id"]}').json()['collections']==[]
    client.delete(f'/api/knowledge/resources/{r["id"]}?confirmed=true')
    assert len(client.get('/api/knowledge/resources?archived=true').json())==1
    client.post(f'/api/knowledge/resources/{r["id"]}/restore')
    assert len(client.get('/api/knowledge/resources').json())==1
    item=client.post('/api/organizer',json={'kind':'task','title':'Oil change'}).json()
    client.delete(f'/api/organizer/{item["id"]}?confirmed=true')
    assert len(client.get('/api/organizer?archived=true').json())==1
    assert client.post(f'/api/organizer/{item["id"]}/restore').status_code==200


def test_stale_merge_undo_refuses_to_overwrite_new_assignments(client):
    a=client.post('/api/knowledge/topics',json={'name':'A'}).json()
    b=client.post('/api/knowledge/topics',json={'name':'B'}).json()
    r=resource(client,topic_ids=[a['id']])
    merged=client.post(f'/api/knowledge/topics/{a["id"]}/merge',json={'target_id':b['id'],'confirmed':True}).json()
    client.put(f'/api/knowledge/resources/{r["id"]}',json={'title':'Changed','topic_ids':[]})
    assert client.post(f'/api/knowledge/merges/{merged["merge_id"]}/undo').status_code==409
    assert client.get(f'/api/knowledge/resources/{r["id"]}').json()['topics']==[]


def test_general_chat_knowledge_tool(client,app):
    r=resource(client)
    mock=Mock()
    call=SimpleNamespace(type='function_call',name='search_knowledge',call_id='knowledge1',arguments=json.dumps({'query':'REST'}))
    mock.responses.create.side_effect=[SimpleNamespace(output=[call],output_text=''),SimpleNamespace(output=[],output_text=f'You saved REST APIs (resource #{r["id"]}).')]
    app.state.ai.client=lambda:mock
    response=client.post('/api/chat',json={'message':'What have I saved about REST?'})
    assert response.status_code==200,response.text
    outputs=[x for x in mock.responses.create.call_args.kwargs['input'] if isinstance(x,dict) and x.get('type')=='function_call_output']
    assert json.loads(outputs[0]['output'])['resources'][0]['id']==r['id']
