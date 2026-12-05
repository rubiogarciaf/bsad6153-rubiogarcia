"""Bounded public Riot-source refresh with version history and failure audit.

No API key, model calls, arbitrary URLs or business-table updates. The loader
credential writes only the dedicated source tables. Application roles read them.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import time
from urllib.parse import urljoin

import requests
from psycopg.types.json import Jsonb

DDRAGON = 'https://ddragon.leagueoflegends.com'
VERSIONS = DDRAGON + '/api/versions.json'
INDEX = 'https://www.leagueoflegends.com/en-us/news/tags/patch-notes/'
PINNED_VERSION = '16.23.1'
PINNED_NOTE = 'https://www.leagueoflegends.com/en-us/news/game-updates/league-of-legends-patch-26-23-notes/'
VERSION_RE = r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,10}'
NOTE_RE = r'https://www\.leagueoflegends\.com/en-us/news/game-updates/(?:league-of-legends-)?patch-([0-9]{1,3})-([0-9]{1,3})-notes/'
MAX_BYTES, MAX_REQUESTS, MAX_SECONDS = 2_000_000, 16, 300
ARTICLE_FORMAT = 1


class SourceError(ValueError):
    """Locally authored error codes only; never HTTP response bodies."""


def reference_versions(versions):
    supported = [v for v in (versions or []) if re.fullmatch(VERSION_RE, v)]
    return list(dict.fromkeys([PINNED_VERSION] + supported[:3]))


def note_urls(index):
    return list(dict.fromkeys([PINNED_NOTE] + (index['links'][:4] if index else [])))[:5]


def allowed_url(url):
    return (url in (VERSIONS, INDEX) or re.fullmatch(NOTE_RE, url) is not None
            or re.fullmatch(re.escape(DDRAGON) + '/cdn/' + VERSION_RE + r'/data/en_US/(?:champion|item)\.json', url) is not None)


class RiotPage(HTMLParser):
    """Extract visible main text and official links, without scripts/styles/HTML."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.skip = 0
        self.parts, self.links, self.dates = [], [], []
        self.article_parts, self.article_tags = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        void = tag in ('br', 'hr', 'img', 'input', 'meta', 'link', 'source', 'area', 'wbr', 'embed', 'param', 'col', 'base', 'track')
        if attrs.get('id') == 'patch-notes-container':
            self.article_tags = [tag]
        elif self.article_tags and not void:
            self.article_tags.append(tag)
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1
        if tag == 'main':
            self.main = True
        if tag == 'a' and not self.skip:
            url = urljoin('https://www.leagueoflegends.com', attrs.get('href', ''))
            if not url.endswith('/'):
                url += '/'
            if re.fullmatch(NOTE_RE, url) and url not in self.links:
                self.links.append(url)
        if tag == 'time' and attrs.get('datetime'):
            self.dates.append(attrs['datetime'])
        if self.main and tag in ('h1', 'h2', 'h3', 'h4', 'li', 'p', 'br', 'blockquote'):
            self.parts.append('\n')
        if self.article_tags and tag in ('h1', 'h2', 'h3', 'h4', 'li', 'p', 'br', 'blockquote'):
            self.article_parts.append('\n')

    def handle_endtag(self, tag):
        if self.article_tags:
            if tag in ('h1', 'h2', 'h3', 'h4', 'li', 'p', 'blockquote'):
                self.article_parts.append('\n')
            if tag in self.article_tags:
                index = len(self.article_tags) - 1 - self.article_tags[::-1].index(tag)
                self.article_tags = self.article_tags[:index]
        if tag in ('script', 'style', 'noscript'):
            self.skip = max(0, self.skip - 1)
        if tag == 'main':
            self.main = False
        if self.main and tag in ('h1', 'h2', 'h3', 'h4', 'li', 'p', 'blockquote'):
            self.parts.append('\n')

    def handle_data(self, data):
        if self.main and not self.skip:
            self.parts.append(data)
        if self.article_tags and not self.skip:
            self.article_parts.append(data)

    @property
    def text(self):
        return '\n'.join(line for part in ''.join(self.parts).splitlines()
                         if (line := re.sub(r'\s+', ' ', part).strip()))

    @property
    def article_text(self):
        return '\n'.join(line for part in ''.join(self.article_parts).splitlines()
                         if (line := re.sub(r'\s+', ' ', part).strip()))


def validate(kind, version, raw):
    """Reject malformed, empty, wrong-version or unexpected-format downloads."""
    if kind in ('versions', 'champions', 'items'):
        data = json.loads(raw)
        if kind == 'versions':
            if (not isinstance(data, list) or not data or len(data) > 2000
                    or any(not isinstance(v, str) or not re.fullmatch(r'(?:' + VERSION_RE + r'|lolpatch_[0-9]{1,3}\.[0-9]{1,3})', v) for v in data)):
                raise SourceError('invalid_versions')
        else:
            if (not isinstance(data, dict) or data.get('version') != version
                    or not isinstance(data.get('data'), dict) or not data['data']):
                raise SourceError('invalid_reference_version_or_data')
            for key, row in data['data'].items():
                if (not isinstance(row, dict) or not isinstance(row.get('name'), str)
                        or (kind == 'champions' and not row['name'].strip())):
                    raise SourceError('invalid_reference_row')
                if kind == 'champions' and (not str(row.get('key', '')).isdigit() or not isinstance(row.get('stats'), dict)):
                    raise SourceError('invalid_champion_row')
                if kind == 'items' and (not key.isdigit() or not isinstance(row.get('stats'), dict) or not isinstance(row.get('gold'), dict)):
                    raise SourceError('invalid_item_row')
        return data
    page = RiotPage()
    page.feed(raw)
    if kind == 'patch_index':
        if not page.links:
            raise SourceError('no_official_patch_links')
        return {'links': page.links[:12]}
    if len(page.article_text) < 300 or not re.search(r'Patch\s+' + re.escape(version) + r'\s+Notes', page.text, re.I):
        raise SourceError('patch_article_missing_or_mismatched')
    # Publication is metadata, not the date of every hotfix or regional rollout.
    match = re.search(r'"datePublished"\s*:\s*"([^"]+)"', raw)
    published = match.group(1) if match else (page.dates[0] if page.dates else None)
    if published:
        try:
            datetime.fromisoformat(published.replace('Z', '+00:00'))
        except ValueError:
            published = None
    return {'text': f'League of Legends Patch {version} Notes\n' + page.article_text,
            'published_at': published, 'patch_label': version,
            'article_format': ARTICLE_FORMAT,
            'caveat': 'Publication date is not a verified regional rollout time. Modes may differ; preserve section headings.'}


class Refresher:
    def __init__(self, conn, session=None):
        self.conn = conn
        self.session = session or requests.Session()
        self.calls = 0
        self.deadline = time.monotonic() + MAX_SECONDS
        self.outcomes = []

    def last_good(self, url):
        return self.conn.execute('''select d.* from public.riot_source_checks c
            join public.riot_documents d using(document_id)
            where c.source_url=%s and c.status<>'failed'
            order by c.checked_at desc, c.check_id desc limit 1''', (url,)).fetchone()

    def fetch(self, url, kind, version):
        if not allowed_url(url):
            raise SourceError('unapproved_source_url')
        previous = self.last_good(url)
        http_status = None
        try:
            if self.calls >= MAX_REQUESTS or time.monotonic() >= self.deadline:
                raise SourceError('refresh_budget_exhausted')
            headers = {'User-Agent': 'LeagueLens-course-source-checker/1.0'}
            cache_valid = (previous is not None and
                (kind != 'patch_notes' or previous['payload'].get('article_format') == ARTICLE_FORMAT))
            if cache_valid and previous['etag']:
                headers['If-None-Match'] = previous['etag']
            elif cache_valid and previous['last_modified']:
                headers['If-Modified-Since'] = previous['last_modified']
            self.calls += 1
            with self.session.get(url, headers=headers, timeout=(5, 15),
                                  allow_redirects=False, stream=True) as response:
                http_status = response.status_code
                if http_status == 304 and cache_valid:
                    document_id, payload, status = previous['document_id'], previous['payload'], 'unchanged'
                else:
                    if http_status != 200:
                        raise SourceError('http_' + str(http_status))
                    content = bytearray()
                    for chunk in response.iter_content(65536):
                        if time.monotonic() >= self.deadline:
                            raise SourceError('refresh_budget_exhausted')
                        content.extend(chunk)
                        if len(content) > MAX_BYTES:
                            raise SourceError('response_too_large')
                    payload = validate(kind, version, content.decode('utf-8-sig'))
                    # Hash validated canonical content; changing website chrome
                    # does not create a fake revision of the patch article.
                    digest = sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
                    row = self.conn.execute('''insert into public.riot_documents
                        (source_url,kind,version,content_sha256,payload,etag,last_modified)
                        values (%s,%s,%s,%s,%s,%s,%s) on conflict(source_url,content_sha256) do nothing
                        returning document_id''', (url, kind, version, digest, Jsonb(payload),
                            response.headers.get('ETag'), response.headers.get('Last-Modified'))).fetchone()
                    if row:
                        document_id = row['document_id']
                    else:
                        document_id = self.conn.execute('''select document_id from public.riot_documents
                            where source_url=%s and content_sha256=%s''', (url, digest)).fetchone()['document_id']
                    status = 'unchanged' if previous and previous['document_id'] == document_id else 'changed'
            self.conn.execute('''insert into public.riot_source_checks
                (source_url,status,document_id,http_status) values (%s,%s,%s,%s)''',
                (url, status, document_id, http_status))
            self.conn.commit()
            self.outcomes.append({'url': url, 'status': status, 'document_id': document_id})
            return payload
        except (requests.RequestException, ValueError, UnicodeError) as exc:
            self.conn.rollback()
            error = str(exc) if isinstance(exc, SourceError) else 'invalid_or_unavailable_source'
            self.conn.execute('''insert into public.riot_source_checks
                (source_url,status,document_id,http_status,error_code) values (%s,'failed',%s,%s,%s)''',
                (url, previous['document_id'] if previous else None, http_status, error))
            self.conn.commit()
            self.outcomes.append({'url': url, 'status': 'failed', 'error_code': error})
            # Last good metadata still supports discovery during an index outage.
            return previous['payload'] if previous else None

    def run(self):
        # Advisory lock is session-scoped across per-source commits. No overlap
        # between scheduled/manual refreshes; no lock shared with match collection.
        acquired = self.conn.execute('select pg_try_advisory_lock(6153, 26) as acquired').fetchone()['acquired']
        self.conn.commit()
        if not acquired:
            return {'status': 'skipped', 'reason': 'refresh_already_running'}
        try:
            versions = self.fetch(VERSIONS, 'versions', 'index')
            latest = reference_versions(versions)
            for version in latest:
                for kind, filename in [('champions', 'champion'), ('items', 'item')]:
                    self.fetch(f'{DDRAGON}/cdn/{version}/data/en_US/{filename}.json', kind, version)
            index = self.fetch(INDEX, 'patch_index', 'index')
            links = note_urls(index)
            for url in links:
                match = re.fullmatch(NOTE_RE, url)
                self.fetch(url, 'patch_notes', '.'.join(match.groups()))
            failures = sum(o['status'] == 'failed' for o in self.outcomes)
            return {'status': 'failed' if failures else 'success', 'requests': self.calls,
                    'finished_at_utc': datetime.now(timezone.utc).isoformat(),
                    'failed_sources': failures, 'checks': self.outcomes}
        finally:
            self.conn.execute('select pg_advisory_unlock(6153, 26)')
            self.conn.commit()
