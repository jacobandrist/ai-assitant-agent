import socket
import time
from email.message import Message
from unittest.mock import Mock
import pytest
from app import article_fetch as reader
from app.article_fetch import extract
from app.knowledge_schemas import Classification
from test_knowledge import capture, route, provider

TEXT = 'Quasar orchards illustrate how searchable source text can support a personal learning library. ' * 4
HTML = f'<nav>navigation</nav><article><p>{TEXT}</p><script>evil()</script><div hidden>secret</div></article>'

class Response:
    def __init__(self, body=HTML.encode(), status=200, headers=None):
        self.status, self.body, self.closed = status, body, False
        self.headers = Message()
        for k, v in (headers or {'Content-Type': 'text/html'}).items():
            self.headers[k] = v
    def getheader(self, key, default=None):
        return self.headers.get(key, default)
    def close(self):
        self.closed = True
    def isclosed(self):
        return self.closed
    def read1(self, n):
        data, self.body = self.body[:n], self.body[n:]
        self.closed = not self.body
        return data

@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setattr(reader.socket, 'getaddrinfo', lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))])
    connections, responses = [], [Response()]
    def connection(*args):
        conn = Mock()
        conn.getresponse.side_effect = lambda: responses.pop(0)
        connections.append((args, conn))
        return conn
    monkeypatch.setattr(reader, 'PublicConnection', connection)
    return responses, connections

def test_readable_article(transport):
    result = extract('https://example.com/article')
    assert TEXT.strip() in result
    assert all(x not in result for x in ['evil', 'navigation', 'secret'])
    args, conn = transport[1][0]
    assert args[2][4][0] == '93.184.216.34'
    headers = conn.request.call_args.kwargs['headers']
    assert not any(k in headers for k in ('Cookie', 'Authorization', 'Referer'))
    conn.close.assert_called_once()

@pytest.mark.parametrize('url', ['http://127.0.0.1/', 'http://169.254.169.254/', 'http://[::1]/',
    'https://user:pass@example.com/', 'https://example.com:8000/', 'file:///etc/passwd',
    'http://machine.ts.net/', 'http://example.com/\r\nHeader:secret', 'https://www.tiktok.com/video/1'])
def test_unsafe_urls(url, transport):
    assert extract(url) is None
    assert transport[1] == []

def test_mixed_private_dns(transport, monkeypatch):
    monkeypatch.setattr(reader.socket, 'getaddrinfo', lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('10.0.0.1', 443))])
    assert extract('https://example.com') is None
    assert not transport[1]

def test_redirects(transport):
    responses, connections = transport
    responses[:] = [Response(status=302, headers={'Location': 'https://127.0.0.1/private'})]
    assert extract('https://example.com') is None
    assert len(connections) == 1
    responses[:] = [Response(status=302, headers={'Location': '/next'}), Response()]
    assert TEXT.strip() in extract('https://example.com/start')
    responses[:] = [Response(status=302, headers={'Location': '/loop'}) for _ in range(4)]
    assert extract('https://example.com') is None

@pytest.mark.parametrize('response', [Response(status=403), Response(body=b'login'),
    Response(headers={'Content-Type': 'application/pdf'}),
    Response(headers={'Content-Type': 'text/html', 'Content-Length': str(reader.MAX_BYTES + 1)}),
    Response(headers={'Content-Type': 'text/html', 'Content-Encoding': 'gzip'}),
    Response(body=b'x' * (reader.MAX_BYTES + 1))])
def test_failures_and_limits(response, transport):
    transport[0][:] = [response]
    assert extract('https://example.com') is None

def test_timeout(transport, monkeypatch):
    monkeypatch.setattr(reader, 'PublicConnection', Mock(side_effect=TimeoutError()))
    assert extract('https://example.com') is None

def test_pinned_tls_connection(monkeypatch):
    sock, context = Mock(), Mock()
    monkeypatch.setattr(reader.socket, 'socket', Mock(return_value=sock))
    monkeypatch.setattr(reader.ssl, 'create_default_context', Mock(return_value=context))
    address = (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))
    conn = reader.PublicConnection('example.com', 443, address, True, time.monotonic() + 8)
    conn.connect()
    sock.connect.assert_called_once_with(('93.184.216.34', 443))
    context.wrap_socket.assert_called_once_with(sock, server_hostname='example.com')
    conn.close()

def test_inbox_search_retry(client, monkeypatch):
    fetch = Mock(return_value=TEXT)
    monkeypatch.setattr(reader, 'extract', fetch)
    row = capture(client, 'Keep my note https://example.com/article')
    saved = route(client, row['id'], 'knowledge').json()
    assert 'imported and searchable' in saved['reply']
    resource = client.get(f'/api/knowledge/resources/{saved["target_id"]}').json()
    assert resource['url'] == 'https://example.com/article'
    assert resource['capture_notes'] == row['text']
    assert resource['content'] == TEXT
    assert client.get('/api/knowledge/resources?q=Quasar').json()[0]['id'] == resource['id']
    assert client.get('/api/inbox-search?q=Quasar').json()['resources'][0]['url'] == resource['url']
    route(client, row['id'], 'knowledge')
    assert capture(client, row['text'])['id'] == row['id']
    fetch.assert_called_once()

def test_ai_route_does_not_send_extracted_text(client, app, monkeypatch):
    fetch = Mock(return_value=TEXT)
    monkeypatch.setattr(reader, 'extract', fetch)
    ai = provider(app, Classification(destination='knowledge', title='Article', explanation='Link', clarification='', minutes=None))
    row = capture(client, 'Save https://example.com/article')
    result = client.post(f'/api/ai/inbox/{row["id"]}/classify')
    assert result.status_code == 200
    assert 'imported and searchable' in result.json()['reply']
    assert ai.responses.parse.call_count == 1
    client.post(f'/api/ai/inbox/{row["id"]}/classify')
    fetch.assert_called_once()

def test_fallback_manual_edit(client):
    row = capture(client, 'Save https://www.tiktok.com/video/123')
    saved = route(client, row['id'], 'knowledge').json()
    assert saved['state'] == 'saved'
    assert 'paste source text / a transcript' in saved['reply']
    rid = saved['target_id']
    assert client.put(f'/api/knowledge/resources/{rid}', json={'title': 'Transcript', 'content': TEXT}).status_code == 200
    route(client, row['id'], 'knowledge')
    assert client.get(f'/api/knowledge/resources/{rid}').json()['content'] == TEXT.strip()

def test_concurrent_edits_and_organization_preserved(client, monkeypatch):
    topic = client.post('/api/knowledge/topics', json={'name': 'My topic', 'locked': True}).json()
    collection = client.post('/api/knowledge/collections', json={'name': 'My collection'}).json()
    def fetch(url):
        resource = client.get('/api/knowledge/resources').json()[0]
        result = client.put(f'/api/knowledge/resources/{resource["id"]}', json={
            'title': 'Edited', 'url': url, 'content': 'My source text', 'capture_notes': 'My notes',
            'topic_ids': [topic['id']], 'collection_ids': [collection['id']], 'tags': ['manual']})
        assert result.status_code == 200
        return TEXT
    monkeypatch.setattr(reader, 'extract', fetch)
    row = capture(client, 'Save https://example.com/article')
    saved = route(client, row['id'], 'knowledge').json()
    resource = client.get(f'/api/knowledge/resources/{saved["target_id"]}').json()
    assert resource['content'] == 'My source text'
    assert resource['capture_notes'] == 'My notes'
    assert resource['topics'][0]['id'] == topic['id']
    assert resource['collections'][0]['id'] == collection['id']
    assert resource['tags'][0]['name'] == 'manual'
    route(client, row['id'], 'idea', True)
    route(client, row['id'], 'knowledge', True)
    assert client.get(f'/api/knowledge/resources/{saved["target_id"]}').json()['content'] == 'My source text'

def test_attachment_preserved(client, monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(reader, 'extract', fetch)
    row = capture(client, 'Save https://example.com/article', files={'file': ('source.txt', TEXT.encode(), 'text/plain')})
    saved = route(client, row['id'], 'knowledge').json()
    assert client.get(f'/api/knowledge/resources/{saved["target_id"]}').json()['content'] == TEXT
    fetch.assert_not_called()


def test_plain_text_and_truncation(transport):
    transport[0][:] = [Response(body=(TEXT * 200).encode(), headers={'Content-Type': 'text/plain'})]
    result = extract('https://example.com/article')
    assert result.startswith('Quasar')
    assert len(result) == reader.MAX_TEXT


def test_downgrade_redirect_and_nesting_limit(transport):
    transport[0][:] = [Response(status=302, headers={'Location': 'http://example.com/insecure'})]
    assert extract('https://example.com') is None
    transport[0][:] = [Response(body=('<div>' * 300 + TEXT).encode())]
    assert extract('https://example.com') is None


def test_dns_deadline(monkeypatch):
    from concurrent.futures import Future
    future = Future()
    monkeypatch.setattr(reader._DNS, 'submit', lambda *args: future)
    monkeypatch.setattr(reader, 'TIMEOUT', 0.01)
    try:
        assert extract('https://example.com') is None
    finally:
        future.cancel()


def test_multicast_dns(transport, monkeypatch):
    monkeypatch.setattr(reader.socket, 'getaddrinfo', lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('224.0.0.1', 443))])
    assert extract('https://example.com') is None
    assert not transport[1]


def test_import_available_to_citations(client, app, monkeypatch):
    from app.knowledge_schemas import KnowledgeAnswer
    monkeypatch.setattr(reader, 'extract', lambda url: TEXT)
    row = capture(client, 'Save https://example.com/article')
    rid = route(client, row['id'], 'knowledge').json()['target_id']
    ai = provider(app, KnowledgeAnswer(answer='Saved article about Quasar orchards.', resource_ids=[rid]))
    answer = client.post('/api/ai/knowledge/ask', json={'query': 'Quasar'}).json()
    assert answer['sources'][0]['url'] == 'https://example.com/article'
    assert TEXT in ai.responses.parse.call_args.kwargs['input']


def test_http_client_response_lifecycle(monkeypatch):
    import io
    body = HTML.encode()
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
    monkeypatch.setattr(reader.socket, 'socket', Mock(return_value=sock))
    monkeypatch.setattr(reader.socket, 'getaddrinfo', lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 80))])
    assert TEXT.strip() in extract('http://example.com/article')
    sock.connect.assert_called_once_with(('93.184.216.34', 80))


def test_import_available_to_learning(client, app, monkeypatch):
    from app.knowledge_schemas import LearningMaterial
    monkeypatch.setattr(reader, 'extract', lambda url: TEXT)
    row = capture(client, 'Save https://example.com/article')
    rid = route(client, row['id'], 'knowledge').json()['target_id']
    ai = provider(app, LearningMaterial(explanation='Example material', question='What is illustrated?', suggested_answer='Searchable text', exercise='Search your library'))
    result = client.post(f'/api/ai/knowledge/{rid}/learn')
    assert result.status_code == 200
    assert TEXT in ai.responses.parse.call_args.kwargs['input']
