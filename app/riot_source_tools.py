"""Bounded, read-only stored source access; no network calls on model demand."""
import json


def excerpt(payload, kind, term):
    if kind == 'patch_notes':
        text = payload['text']
        if not term:
            return text[:6000]
        lower, target, offset, pieces = text.casefold(), term.casefold(), 0, []
        while len(pieces) < 3:
            position = lower.find(target, offset)
            if position < 0:
                break
            pieces.append(text[max(0, position - 700):position + 1300])
            offset = position + len(target)
        return '\n[excerpt break]\n'.join(pieces)[:6000]
    if kind in ('champions', 'items'):
        rows = [dict(row, source_key=key) for key, row in payload['data'].items()
                if term and term.casefold() in (row.get('name', '') + ' ' + str(row.get('key', key))).casefold()]
        return json.dumps(rows[:5], ensure_ascii=True)[:6000]
    return ''


def get_balance_sources(document_id=None, term='', limit=12):
    from app.chatbot_tools import reader, bounded_integer
    bounded_integer(limit, 1, 20)
    if document_id is not None:
        bounded_integer(document_id, 1, 9223372036854775807)
    if not isinstance(term, str) or len(term) > 80:
        raise ValueError('Search term must contain at most 80 characters')
    with reader() as conn:
        rows = conn.execute('''with latest as (
                select distinct on(source_url) * from public.riot_source_checks
                order by source_url,checked_at desc,check_id desc
            ), good as (
                select distinct on(source_url) source_url, document_id, checked_at as last_success_at
                from public.riot_source_checks where status<>'failed'
                order by source_url,checked_at desc,check_id desc
            )
            select d.document_id,d.source_url,d.kind,d.version,d.content_sha256,
                   d.fetched_at,d.payload,c.status as latest_check_status,c.checked_at,
                   c.error_code,g.last_success_at,
                   (c.status<>'failed' and g.document_id=d.document_id
                    and g.last_success_at > now()-interval '48 hours') as recently_verified
            from public.riot_documents d join good g on d.source_url=g.source_url
            join latest c on d.source_url=c.source_url
            where (%s::bigint is null and d.document_id=g.document_id
                   and d.kind in ('champions','items','patch_notes')) or d.document_id=%s
            order by d.kind desc,d.version desc,d.document_id desc limit %s''',
            (document_id, document_id, limit)).fetchall()
    for row in rows:
        payload = row.pop('payload')
        row['published_at'] = payload.get('published_at') if isinstance(payload, dict) else None
        row['excerpt'] = excerpt(payload, row['kind'], term) if (term or document_id) else ''
        row['excerpt_is_partial'] = True
        row['caveat'] = ('Static snapshots are not patch change logs. Data Dragon and public patch labels can differ; '
            'do not assume a mapping. Publication is not verified regional rollout time. '
            'Excerpts may omit mode/hotfix context. Empty item names are source placeholders.')
    return rows


SOURCE_TOOL = {'type': 'function', 'function': {
    'name': 'get_balance_sources',
    'description': 'Read stored official Riot patch notes and champion/item snapshots: document IDs, URLs, version, status and age. Use term=champion or item name for excerpts. Without term returns source inventory only. document_id retrieves a revision. recently_verified=false means stale/failed/historical. Check version, mode and dates. No live network calls.',
    'parameters': {'type': 'object', 'additionalProperties': False, 'properties': {
        'document_id': {'type': 'integer', 'minimum': 1, 'maximum': 9223372036854775807},
        'term': {'type': 'string'}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20}}}}}
