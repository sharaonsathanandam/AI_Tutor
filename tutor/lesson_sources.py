"""Bounded public-page discovery. Saved links are references, never approved lessons."""
from html.parser import HTMLParser
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit
import urllib.request

MAX_BYTES = 1_000_000
MAX_LINKS = 40


def public_url(value):
    try:
        if not isinstance(value, str) or len(value) > 2048:
            return None
        parts = urlsplit(value)
        host = parts.hostname or ''
        if (parts.scheme != 'https' or parts.username or parts.password
                or parts.port not in (None, 443) or '.' not in host
                or host.endswith(('.local', '.localhost', '.internal'))):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        return urlunsplit((parts.scheme, parts.netloc, parts.path or '/', parts.query, ''))
    except (ValueError, TypeError):
        return None


def check_address(url):
    clean = public_url(url)
    if not clean:
        raise ValueError('Only public HTTPS reference pages are allowed')
    addresses = socket.getaddrinfo(urlsplit(clean).hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise ValueError('Reference page resolves to a non-public address')
    return clean


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, newurl):
        check_address(newurl)
        return super().redirect_request(request, response, code, message, headers, newurl)


class LessonLinks(HTMLParser):
    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links = {}
        self.href = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            self.href = attrs.get('href')
            self.text = [attrs.get('title') or '']
        elif tag == 'img' and self.href:
            self.text.append(attrs.get('alt') or '')

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != 'a' or not self.href:
            return
        url = public_url(urljoin(self.base_url, self.href))
        title = ' '.join(' '.join(self.text).split())[:240]
        self.href = None
        if not url or len(self.links) >= MAX_LINKS or url == self.base_url:
            return
        # Scan only the page the research flow used; don't crawl recursively.
        # Same-site links avoid turning advertisements into future references.
        if urlsplit(url).hostname != urlsplit(self.base_url).hostname:
            return
        path = urlsplit(url).path.lower()
        if any(path.endswith(ext) for ext in ('.png', '.jpg', '.jpeg', '.gif', '.pdf', '.mp4')):
            return
        if any(term in (title + ' ' + path).lower() for term in ('draw', 'sketch')):
            self.links[url] = {'url': url, 'title': title or path.rsplit('/', 1)[-1],
                               'discovered_from': self.base_url}


def extract_lessons(html, base_url):
    base_url = public_url(base_url)
    if not base_url:
        raise ValueError('Invalid source page')
    parser = LessonLinks(base_url)
    parser.feed(html[:MAX_BYTES])
    return list(parser.links.values())


def scan_page(url):
    """Fetch one public HTML page, bounded by size and network timeout."""
    url = check_address(url)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), PublicRedirect())
    request = urllib.request.Request(url, headers={'User-Agent': 'LibbyDrawingReference/1.0',
                                                 'Accept': 'text/html'})
    with opener.open(request, timeout=8) as response:
        if response.headers.get_content_type() != 'text/html':
            return []
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('Reference page exceeds discovery size limit')
        base = check_address(response.geturl())
        return extract_lessons(data.decode(response.headers.get_content_charset() or 'utf-8', errors='replace'), base)


def harvest_page(url, store):
    """Best-effort background work: discovery failures never fail the active lesson."""
    try:
        lessons = scan_page(url)
        store.save_reference_links(lessons)
        print(f'Drawing references: saved_links={len(lessons)}', flush=True)
        return len(lessons)
    except Exception as error:
        print(f'Drawing reference scan unavailable: {type(error).__name__}', flush=True)
        return 0
