"""Fit exact evidence excerpts into the provider allowance; never alter audit data."""
from copy import deepcopy
from functools import lru_cache
import json
import re
import time

MAX_INPUT_TOKENS = 5000
RATE_TOKENS = 8000


@lru_cache(maxsize=1)
def encoding():
    import tiktoken
    return tiktoken.get_encoding('o200k_harmony')


def input_tokens(messages, tools):
    wire = json.dumps([messages, tools], ensure_ascii=False, default=str, separators=(',', ':'))
    # Include space for provider-specific chat framing and tool-schema rendering.
    return len(encoding().encode_ordinary(wire)) + 512 + 12 * len(messages)


def protocol_message(message):
    # Provider reasoning and response-only fields are not conversation inputs.
    return deepcopy({key: value for key, value in message.items()
                     if key in {'role', 'content', 'tool_calls', 'tool_call_id', 'name'}})


def saved_proposal_messages(messages):
    for index in range(len(messages) - 1, 1, -1):
        message = messages[index]
        if message.get('role') != 'tool':
            continue
        try:
            result = json.loads(message['content'])
        except (ValueError, TypeError):
            continue
        if not isinstance(result, dict) or not result.get('proposal_id'):
            continue
        for start in range(index - 1, 1, -1):
            if any(call.get('id') == message.get('tool_call_id') for call in messages[start].get('tool_calls', [])):
                # The final summary needs the saved text and save confirmation, not
                # every earlier lookup. All earlier evidence remains in the trace.
                return messages[:2] + messages[start:]
    return messages


def centered_excerpt(text, limit, terms):
    pieces = text.split('[excerpt break]')
    relevant = [piece for piece in pieces if any(term and term in piece.casefold() for term in terms)]
    if not relevant:
        return text[:limit]
    relevant = relevant[-2:]
    budget = max(1, (limit - 5 * (len(relevant) - 1)) // len(relevant))
    shown = []
    for piece in relevant:
        positions = [piece.casefold().find(term) for term in terms if term and term in piece.casefold()]
        start = max(0, min(positions) - min(100, budget // 4))
        shown.append(piece[start:start + budget])
    return '\n...\n'.join(shown)[:limit]


def compact_result(output, candidates, documents, excerpt_chars, terms):
    result = deepcopy(output)
    rows = result.get('result') if isinstance(result, dict) else None
    if not isinstance(rows, list) or not rows or result.get('is_error'):
        return result
    if isinstance(rows[0], dict) and rows[0].get('kind') == 'scope':
        ranked = rows[1:]
        selected = [r for r in ranked if str(r.get('champion', '')).casefold() in terms]
        others = [r for r in ranked if r not in selected]
        shown = selected + others[:max(0, candidates - len(selected))]
        for row in shown:
            for field in ('previous_match_ids', 'recent_match_ids'):
                if field in row:
                    row[field] = row[field][:3]
        result['result'] = [rows[0]] + shown
        result['available_candidates'] = len(ranked)
        result['model_context_note'] = ('Only the strongest candidates and champions already under investigation are shown. '
            'Match IDs are samples. Full returned evidence remains in the audit trace; omitted candidates were not reviewed.')
    elif all(isinstance(row, dict) and 'document_id' in row for row in rows):
        rows.sort(key=lambda row: (not bool(row.get('excerpt', '').strip('[]{} ')), row.get('kind') != 'patch_notes'))
        shown = rows[:documents]
        for row in shown:
            text = row.get('excerpt', '')
            row['excerpt'] = centered_excerpt(text, excerpt_chars, terms)
            row['excerpt_truncated_for_context'] = len(text) > excerpt_chars
            row.pop('content_sha256', None)
        result['result'] = shown
        result['available_documents'] = len(rows)
        result['model_context_note'] = ('Source excerpts and document inventory are limited for this request. '
            'Preserve IDs, URLs, versions and freshness. Missing mode, ability or patch context requires further investigation; '
            'do not infer omitted facts. Full returned evidence remains in the audit trace.')
    else:
        result['result'] = rows[:candidates]
        result['available_rows'] = len(rows)
    result['rows'] = len(result['result'])
    return result


def prepare_messages(messages, tools):
    terms = set()
    call_terms = {}
    for message in messages:
        for call in message.get('tool_calls', []):
            if call.get('function', {}).get('name') == 'get_balance_sources':
                try:
                    term = json.loads(call['function']['arguments']).get('term')
                    if isinstance(term, str):
                        terms.add(term.casefold())
                        call_terms[call['id']] = term.casefold()
                except (ValueError, TypeError):
                    pass
    latest = {}
    for index, message in enumerate(messages):
        if message.get('role') == 'tool':
            try:
                output = json.loads(message['content'])
                for row in output.get('result', []):
                    if isinstance(row, dict) and 'document_id' in row:
                        latest[(row['document_id'], call_terms.get(message.get('tool_call_id'), ''))] = index
            except (ValueError, TypeError, AttributeError):
                pass
    for candidates, documents, chars in ((3, 4, 700), (2, 3, 450), (1, 2, 250), (1, 1, 160)):
        prepared = []
        for index, message in enumerate(messages):
            item = protocol_message(message)
            if item.get('role') == 'tool':
                try:
                    output = json.loads(item['content'])
                    rows = output.get('result') if isinstance(output, dict) else None
                    if isinstance(rows, list) and rows and all(isinstance(row, dict) and 'document_id' in row for row in rows):
                        term = call_terms.get(message.get('tool_call_id'), '')
                        unique = [row for row in rows if latest.get((row['document_id'], term)) == index]
                        if len(unique) != len(rows):
                            output['result'] = unique
                            output['rows'] = len(unique)
                            output['model_context_note'] = 'Duplicate source excerpts omitted here; the later lookup with the same document ID and search term supplies them. Full evidence remains in the audit trace.'
                    own_term = call_terms.get(message.get('tool_call_id'))
                    excerpt_terms = {own_term} if own_term else terms
                    item['content'] = json.dumps(compact_result(output, candidates, documents, chars, excerpt_terms),
                                                 ensure_ascii=False, default=str, separators=(',', ':'))
                except (ValueError, TypeError):
                    pass
            prepared.append(item)
        count = input_tokens(prepared, tools)
        if count <= MAX_INPUT_TOKENS:
            return prepared, count
    raise TimeoutError('The evidence cannot fit the AI service request limit. Narrow the review scope; full findings remain saved.')


def reset_seconds(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:\d+(?:\.\d+)?(?:ms|s|m|h))+', value):
        return 60.0
    scale = {'ms': .001, 's': 1, 'm': 60, 'h': 3600}
    return min(3600.0, sum(float(n) * scale[unit] for n, unit in re.findall(r'(\d+(?:\.\d+)?)(ms|s|m|h)', value)))


def rate_headers(headers):
    try:
        remaining = int(headers['x-ratelimit-remaining-tokens'])
        if remaining < 0:
            return None
        return {'remaining_tokens': min(RATE_TOKENS, remaining),
                'reset_after_seconds': reset_seconds(headers.get('x-ratelimit-reset-tokens', '60s'))}
    except (KeyError, ValueError, TypeError):
        return None


class TokenAllowance:
    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep = clock, sleep
        self.remaining, self.reset_at = RATE_TOKENS, clock() + 60

    def wait(self, required, deadline, notify):
        if self.clock() >= self.reset_at:
            self.remaining, self.reset_at = RATE_TOKENS, self.clock() + 60
        if required <= self.remaining:
            return
        until = self.reset_at + .5
        if until >= deadline:
            raise TimeoutError('The AI service allowance will not reset before the run timeout. Findings remain saved.')
        notify(round(until - self.clock(), 1))
        while self.clock() < until:
            self.sleep(min(5, until - self.clock()))
        self.remaining, self.reset_at = RATE_TOKENS, self.clock() + 60

    def update(self, usage, limits):
        if limits:
            self.remaining = limits['remaining_tokens']
            self.reset_at = self.clock() + limits['reset_after_seconds']
        else:
            self.remaining = max(0, self.remaining - usage)
