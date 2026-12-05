import hmac
import time
from collections import deque
from urllib.parse import urlparse
from starlette.responses import JSONResponse


class Guard:
    """Bound bodies before multipart parsing; reject cross-origin writes and rate-limit AI."""
    def __init__(self, app, settings):
        self.app, self.settings = app, settings
        self.ai_requests = deque()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = dict(scope['headers'])
        path = scope['path']
        api = path.startswith('/api/')

        async def reject(status, detail):
            await JSONResponse({'detail': detail}, status_code=status)(scope, receive, send)

        if api and path != '/api/health' and self.settings.app_token:
            supplied = headers.get(b'authorization', b'').decode()
            if not hmac.compare_digest(supplied, 'Bearer ' + self.settings.app_token):
                return await reject(401, 'Unlock the app with your access token.')
        if api and scope['method'] not in ('GET', 'HEAD', 'OPTIONS'):
            origin = headers.get(b'origin', b'').decode()
            host = headers.get(b'host', b'').decode()
            allowed = self.settings.allowed_origins.split(',')
            if origin and origin not in allowed and urlparse(origin).netloc != host:
                return await reject(403, 'Cross-origin requests are not allowed.')
            if headers.get(b'sec-fetch-site') == b'cross-site':
                return await reject(403, 'Cross-site requests are not allowed.')
            limit = 9 * 1024 * 1024 if path in ('/api/meals/confirm', '/api/ai/meal', '/api/inbox') else 256 * 1024 if path.startswith('/api/knowledge/resources') else 64 * 1024
            body, size = [], 0
            while True:
                message = await receive()
                if message['type'] == 'http.disconnect':
                    return
                chunk = message.get('body', b'')
                size += len(chunk)
                if size > limit:
                    return await reject(413, 'Request body exceeds the allowed size.')
                body.append(chunk)
                if not message.get('more_body'):
                    break
            if scope['method'] == 'POST' and (path.startswith('/api/ai/') or path == '/api/chat'):
                now = time.monotonic()
                while self.ai_requests and self.ai_requests[0] < now - 60:
                    self.ai_requests.popleft()
                if len(self.ai_requests) >= 10:
                    return await reject(429, 'Please wait a minute before making more AI requests.')
                self.ai_requests.append(now)
            delivered = False
            original_receive = receive

            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {'type': 'http.request', 'body': b''.join(body), 'more_body': False}
                return await original_receive()

            receive = replay

        async def secure_send(message):
            if message['type'] == 'http.response.start':
                message['headers'] += [(b'x-content-type-options', b'nosniff'), (b'x-frame-options', b'DENY'),
                    (b'referrer-policy', b'no-referrer'), (b'cache-control', b'no-store' if api or path == '/whoop/callback' else b'no-cache'),
                    (b'content-security-policy', b"default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")]
            await send(message)

        await self.app(scope, receive, secure_send)
