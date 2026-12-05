"""Single-user WHOOP OAuth and on-open/manual sync; secrets never leave this service."""
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit
import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError

BASE = 'https://api.prod.whoop.com'
SCOPES = 'offline read:recovery read:sleep read:cycles read:workout'

class Token(BaseModel):
    access_token: str = Field(min_length=1, max_length=10000)
    refresh_token: str = Field(min_length=1, max_length=10000)
    expires_in: int = Field(gt=0, le=31536000)

class Record(BaseModel):
    id: str | int | None = None
    cycle_id: int | None = None
    start: datetime | None = None
    end: datetime | None = None
    created_at: datetime | None = None
    sport_name: str = Field(default='Workout', max_length=200)
    score_state: str = Field(default='PENDING_SCORE', max_length=50)
    score: dict | None = None


def request(method, path, **kwargs):
    try:
        with httpx.Client(timeout=12, follow_redirects=False, trust_env=False) as client:
            with client.stream(method, BASE + path, **kwargs) as response:
                if response.status_code == 429:
                    raise HTTPException(503, 'WHOOP is rate limiting requests. Try syncing later; previous data is safe.')
                if response.status_code in (401, 403):
                    raise HTTPException(503, 'WHOOP authorization expired or was denied. Reconnect in Settings.')
                if not 200 <= response.status_code < 300:
                    raise HTTPException(503, 'WHOOP is unavailable. Previous synced data is safe.')
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 2 * 1024 * 1024:
                        raise ValueError('Oversized response')
                return json.loads(body) if body else {}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, 'WHOOP returned an unavailable or invalid response. Try again later.') from None


class Whoop:
    def __init__(self, settings):
        self.settings = settings
        self.path = settings.data_dir / 'whoop.sqlite3'
        self.lock = threading.Lock()

    @property
    def configured(self):
        u = urlsplit(self.settings.whoop_redirect_uri)
        return bool(self.settings.whoop_client_id and self.settings.whoop_client_secret and u.scheme == 'https' and u.hostname and not u.username and not u.password and not u.query and not u.fragment and u.path == '/whoop/callback')

    @contextmanager
    def exclusive(self):
        # Serializes rotating refresh tokens across requests and local workers.
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, 'A WHOOP operation is already running. Please wait.')
        fd = None
        try:
            fd = os.open(str(self.path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise HTTPException(409, 'A WHOOP operation is already running. Please wait.') from None
            yield
        finally:
            if fd is not None:
                os.close(fd)
            self.lock.release()

    def load(self):
        if not self.path.exists():
            return {}
        with sqlite3.connect(self.path) as db:
            row = db.execute('SELECT payload FROM integration WHERE id=1').fetchone()
            return json.loads(row[0]) if row else {}

    def save(self, state):
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS integration(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
            db.execute('INSERT INTO integration VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload', (json.dumps(state),))
            db.execute('PRAGMA user_version=1')

    def status(self):
        state = self.load()
        return {'configured': self.configured, 'connected': bool(state.get('token')), 'synced_at': state.get('synced_at'),
                'data': state.get('data', {}), 'redirect_uri': self.settings.whoop_redirect_uri if self.configured else ''}

    def tokens(self, state, **data):
        result = request('POST', '/oauth/oauth2/token', data={'client_id': self.settings.whoop_client_id,
            'client_secret': self.settings.whoop_client_secret, **data})
        try:
            token = Token.model_validate(result)
        except ValidationError:
            raise HTTPException(503, 'WHOOP returned invalid credentials. Reconnect and grant offline access.') from None
        state['token'] = {'access_token': token.access_token, 'refresh_token': token.refresh_token, 'expires_at': time.time() + token.expires_in}
        self.save(state)  # Persist rotation immediately, even if subsequent data requests fail.
        return token.access_token

    def access(self, state):
        token = state.get('token')
        if not token:
            raise HTTPException(409, 'Connect WHOOP first.')
        if token['expires_at'] <= time.time() + 60:
            return self.tokens(state, grant_type='refresh_token', refresh_token=token['refresh_token'], scope='offline')
        return token['access_token']

    def sync(self, *, if_recent=False):
        with self.exclusive():
            state = self.load()
            if if_recent and state.get('synced_at'):
                try:
                    last = datetime.fromisoformat(state['synced_at'].replace('Z', '+00:00'))
                    age = datetime.now(timezone.utc) - last if last.tzinfo else None
                    if age is not None and timedelta(0) <= age < timedelta(minutes=5):
                        return self.status()
                except (ValueError, TypeError, AttributeError):
                    pass
            access = self.access(state)
            now = datetime.now(timezone.utc)
            # Cover every day of a 31-day calendar month, including the start-day boundary.
            start = (now - timedelta(days=32)).isoformat()
            snapshot = {}
            for kind, path in [('recovery', 'recovery'), ('cycles', 'cycle'), ('sleep', 'activity/sleep'), ('workouts', 'activity/workout')]:
                rows, seen, cursor = {}, set(), None
                for page in range(10):
                    params = {'start': start, 'end': now.isoformat(), 'limit': 25}
                    if cursor:
                        params['nextToken'] = cursor
                    payload = request('GET', '/developer/v2/' + path, params=params, headers={'Authorization': 'Bearer ' + access})
                    try:
                        if not isinstance(payload.get('records'), list) or len(payload['records']) > 25:
                            raise ValueError()
                        for value in payload['records']:
                            record = Record.model_validate(value)
                            key = record.id if record.id is not None else record.cycle_id
                            if key is None:
                                raise ValueError()
                            rows[str(key)] = record.model_dump(mode='json')
                        cursor = payload.get('next_token')
                        if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 4000):
                            raise ValueError()
                    except (ValidationError, ValueError, TypeError, AttributeError):
                        raise HTTPException(503, 'WHOOP returned invalid records. Previous data is safe.') from None
                    if not cursor:
                        break
                    if cursor in seen or page == 9:
                        raise HTTPException(503, 'WHOOP pagination could not finish. Previous data is safe.')
                    seen.add(cursor)
                snapshot[kind] = sorted(rows.values(), key=lambda r: r['start'] or r['created_at'] or '', reverse=True)
            state['data'], state['synced_at'] = snapshot, now.isoformat()
            self.save(state)
        return self.status()


def install(app, settings):
    service = Whoop(settings)
    app.state.whoop = service

    @app.get('/api/whoop')
    def status():
        return service.status()

    @app.post('/api/whoop/connect')
    def connect(req: Request):
        if not service.configured:
            raise HTTPException(409, 'Configure WHOOP_CLIENT_ID, WHOOP_CLIENT_SECRET and an HTTPS WHOOP_REDIRECT_URI ending in /whoop/callback on the server.')
        configured_origin = urlsplit(settings.whoop_redirect_uri).netloc
        if req.headers.get('host') != configured_origin:
            raise HTTPException(409, 'Open Pi Life at the HTTPS address registered for WHOOP before connecting. This keeps the connection tied to your browser.')
        nonce, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with service.exclusive():
            state = service.load()
            state['pending'] = {'state': hashlib.sha256(nonce.encode()).hexdigest(), 'browser': hashlib.sha256(browser.encode()).hexdigest(), 'expires': time.time() + 600}
            service.save(state)
        response = JSONResponse({'url': BASE + '/oauth/oauth2/auth?' + urlencode({'client_id': settings.whoop_client_id,
            'redirect_uri': settings.whoop_redirect_uri, 'response_type': 'code', 'scope': SCOPES, 'state': nonce})})
        response.set_cookie('whoop-browser', browser, max_age=600, secure=True, httponly=True, samesite='lax', path='/whoop/callback')
        return response

    # The provider redirect cannot carry the app bearer token. A one-use state AND
    # secure browser cookie issued by the authenticated connect endpoint protect it.
    @app.get('/whoop/callback')
    def callback(req: Request, state: str = '', code: str = '', error: str = ''):
        if len(state) > 200 or len(code) > 4000:
            raise HTTPException(400, 'Invalid WHOOP callback.')
        with service.exclusive():
            stored = service.load()
            pending = stored.get('pending', {})
            browser = req.cookies.get('whoop-browser', '')
            if (not state or not browser or pending.get('expires', 0) < time.time() or
                not hmac.compare_digest(pending.get('state', ''), hashlib.sha256(state.encode()).hexdigest()) or
                not hmac.compare_digest(pending.get('browser', ''), hashlib.sha256(browser.encode()).hexdigest())):
                raise HTTPException(400, 'WHOOP connection expired or belongs to another browser. Start again in Settings.')
            stored.pop('pending', None)
            service.save(stored)
            outcome = 'cancelled'
            if code and not error:
                try:
                    service.tokens(stored, grant_type='authorization_code', code=code, redirect_uri=settings.whoop_redirect_uri)
                    stored.pop('data', None)
                    stored.pop('synced_at', None)
                    service.save(stored)
                    outcome = 'connected'
                except HTTPException:
                    outcome = 'failed'
        response = RedirectResponse('/?whoop=' + outcome + '#settings', status_code=303)
        response.delete_cookie('whoop-browser', path='/whoop/callback', secure=True, httponly=True, samesite='lax')
        return response

    @app.post('/api/whoop/sync')
    def sync(auto: bool = False):
        return service.sync(if_recent=auto)

    @app.delete('/api/whoop')
    def disconnect(confirmed: bool = False):
        if not confirmed:
            raise HTTPException(409, 'Confirm disconnect and removal of locally synced WHOOP data.')
        with service.exclusive():
            state = service.load()
            if state.get('token'):
                access = service.access(state)
                request('DELETE', '/developer/v2/user/access', headers={'Authorization': 'Bearer ' + access})
            service.save({})
        return {'disconnected': True}


def workout_intervals(rows):
    """Deduplicated scored or unscored WHOOP sessions with usable UTC times."""
    result, seen = [], set()
    for row in rows:
        try:
            key = str(row['id'])
            if key in seen:
                continue
            start = datetime.fromisoformat(row['start'].replace('Z', '+00:00'))
            end = datetime.fromisoformat(row['end'].replace('Z', '+00:00'))
            minutes = (end-start).total_seconds()/60
            if start.tzinfo is None or end.tzinfo is None or not 1 <= minutes <= 1440:
                continue
            seen.add(key)
            result.append((start,end,row))
        except (KeyError, TypeError, ValueError):
            continue
    return result
