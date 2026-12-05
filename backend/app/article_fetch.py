"""Bounded public article reader. No database, AI, cookies, proxies or scripts."""
import concurrent.futures
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .knowledge_schemas import safe_url

MAX_BYTES = 1024 * 1024
MAX_TEXT = 30000
TIMEOUT = 8
_DNS = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix='article-dns')
_SLOTS = threading.BoundedSemaphore(4)
FALLBACK = 'Link saved. Readable article text could not be imported. Open the resource to add a note or paste source text / a transcript.'


class Unavailable(ValueError):
    pass


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise Unavailable('Time limit')
    return seconds


def public_address(value):
    address = ipaddress.ip_address(value)
    return address.is_global and not address.is_multicast and not address.is_reserved


def destination(url, deadline):
    safe_url(url)
    if len(url) > 4096 or any(ord(c) < 33 for c in url) or '\\' in url:
        raise Unavailable('Invalid URL')
    parts = urlsplit(url)
    host = parts.hostname.encode('idna').decode('ascii').lower().rstrip('.')
    if any(host == d or host.endswith('.' + d) for d in ('tiktok.com', 'instagram.com', 'youtube.com', 'youtu.be')):
        raise Unavailable('Unsupported video')
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    if not _SLOTS.acquire(blocking=False):
        raise Unavailable('Resolver busy')
    future = _DNS.submit(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM)
    future.add_done_callback(lambda _: _SLOTS.release())
    addresses = future.result(timeout=remaining(deadline))
    if not addresses or any(not public_address(a[4][0]) for a in addresses):
        raise Unavailable('Non-public destination')
    # Pin the validated address: connect never resolves the hostname again.
    return parts, host, port, addresses[0]


class PublicConnection(http.client.HTTPConnection):
    def __init__(self, host, port, address, secure, deadline):
        super().__init__(host, port, timeout=remaining(deadline))
        self.address, self.secure, self.deadline = address, secure, deadline

    def connect(self):
        family, kind, proto, _, address = self.address
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(remaining(self.deadline))
            sock.connect(address)
            if self.secure:
                sock.settimeout(remaining(self.deadline))
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
            self.sock = sock
        except Exception:
            sock.close()
            raise


class ArticleParser(HTMLParser):
    ignored = {'script', 'style', 'noscript', 'nav', 'footer', 'header', 'aside', 'form', 'svg', 'template', 'head'}
    void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
    blocks = {'p', 'div', 'section', 'article', 'main', 'h1', 'h2', 'h3', 'h4', 'li', 'blockquote', 'pre', 'br'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.all_text, self.article, self.main = [], [], []

    def append(self, value):
        if any(tag in self.ignored or hidden for tag, hidden in self.stack):
            return
        self.all_text.append(value)
        if any(tag == 'article' for tag, _ in self.stack):
            self.article.append(value)
        if any(tag == 'main' for tag, _ in self.stack):
            self.main.append(value)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if len(self.stack) >= 256:
            raise Unavailable('HTML nesting limit')
        if tag not in self.void:
            self.stack.append((tag, 'hidden' in attrs or attrs.get('aria-hidden') == 'true'))
        if tag in self.blocks:
            self.append('\n')

    def handle_endtag(self, tag):
        if tag in self.blocks:
            self.append('\n')
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.append(data)

    def text(self):
        for chunks in (self.article, self.main, self.all_text):
            value = '\n'.join(filter(None, (re.sub(r'\s+', ' ', line).strip() for line in ''.join(chunks).splitlines())))
            if len(value) >= 100:
                return value[:MAX_TEXT]
        raise Unavailable('No readable article')


def extract(url):
    """Return source text or None. Never expose network errors or private addresses."""
    deadline = time.monotonic() + TIMEOUT
    try:
        for hop in range(4):
            parts, host, port, address = destination(url, deadline)
            conn = PublicConnection(host, port, address, parts.scheme == 'https', deadline)
            timer = None
            response = None
            try:
                conn.connect()
                transport = conn.sock
                def expire(transport=transport):
                    try:
                        transport.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                timer = threading.Timer(remaining(deadline), expire)
                timer.daemon = True
                timer.start()
                path = parts.path or '/'
                if parts.query:
                    path += '?' + parts.query
                conn.request('GET', path, headers={'User-Agent': 'PiLifeArticleReader/1.0',
                    'Accept': 'text/html, text/plain', 'Accept-Encoding': 'identity', 'Connection': 'close'})
                conn.sock.settimeout(remaining(deadline))
                response = conn.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader('Location')
                    if not location or hop == 3:
                        raise Unavailable('Redirect limit')
                    next_url = urljoin(url, location)
                    if parts.scheme == 'https' and urlsplit(next_url).scheme != 'https':
                        raise Unavailable('Insecure redirect')
                    url = next_url
                    continue
                if response.status != 200:
                    raise Unavailable('Unavailable')
                media = response.headers.get_content_type()
                if media not in ('text/html', 'text/plain') or response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                    raise Unavailable('Unsupported content')
                if int(response.getheader('Content-Length', '0')) > MAX_BYTES:
                    raise Unavailable('Too large')
                data = bytearray()
                while not response.isclosed():
                    transport.settimeout(remaining(deadline))
                    chunk = response.read1(min(16384, MAX_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise Unavailable('Too large')
                remaining(deadline)
                decoded = data.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')
                if media == 'text/plain':
                    if len(decoded.strip()) < 100:
                        raise Unavailable('No readable text')
                    return decoded.strip()[:MAX_TEXT]
                parser = ArticleParser()
                parser.feed(decoded)
                return parser.text()
            finally:
                if timer:
                    timer.cancel()
                if response is not None:
                    response.close()
                conn.close()
        return None
    except (ValueError, OSError, http.client.HTTPException, concurrent.futures.TimeoutError, LookupError):
        return None
