"""Request-size and pacing regressions, with no model requests or real waits."""
from copy import deepcopy
import json
import unittest
from app.agent_context import (MAX_INPUT_TOKENS, TokenAllowance, compact_result,
                               input_tokens, prepare_messages, rate_headers, centered_excerpt, saved_proposal_messages)


class ContextTests(unittest.TestCase):
    def test_duplicate_source_lookup_keeps_latest_evidence_without_mutating_trace(self):
        messages = [{'role': 'system', 'content': 'Review.'}, {'role': 'user', 'content': 'Goal'}]
        for index in range(2):
            messages.extend([{'role': 'assistant', 'tool_calls': [{'id': str(index), 'function':
                {'name': 'get_balance_sources', 'arguments': '{"term":"Sett"}'}}]},
                {'role': 'tool', 'tool_call_id': str(index), 'content': json.dumps({'result':
                    [{'document_id': 1, 'kind': 'patch_notes', 'excerpt': 'Sett health change.'}], 'rows': 1})}])
        before = deepcopy(messages)
        prepared, count = prepare_messages(messages, [])
        self.assertEqual(json.loads(prepared[3]['content'])['rows'], 0)
        self.assertEqual(json.loads(prepared[5]['content'])['rows'], 1)
        self.assertEqual(messages, before)

    def test_summary_retains_saved_proposal_and_tool_confirmation(self):
        messages = [{'role': 'system', 'content': 'Review'}, {'role': 'user', 'content': 'Goal'},
                    {'role': 'assistant', 'tool_calls': [{'id': 'lookup', 'function': {'name': 'get_balance_sources'}}]},
                    {'role': 'tool', 'tool_call_id': 'lookup', 'content': '{"rows":10}'},
                    {'role': 'assistant', 'tool_calls': [{'id': 'save', 'function': {'name': 'save_proposal', 'arguments': 'Complete saved text'}}]},
                    {'role': 'tool', 'tool_call_id': 'save', 'content': '{"proposal_id":1}'}]
        summary = saved_proposal_messages(messages)
        self.assertEqual(summary, messages[:2] + messages[4:])
        self.assertEqual(len(messages), 6)

    def test_source_excerpt_keeps_the_champion_and_change_after_the_leading_context(self):
        text = 'Unrelated introductory context. ' * 30 + 'Sett: base health increased from 600 to 620. ' + 'Other information. ' * 30
        shown = centered_excerpt(text, 250, {'sett'})
        self.assertIn('Sett: base health increased from 600 to 620.', shown)
        self.assertLessEqual(len(shown), 250)

    def test_large_evidence_fits_without_mutating_full_audit_results(self):
        stats = {'rows': 20, 'result': [{'kind': 'scope', 'previous_start': '2026-11-21',
                                       'recent_start': '2026-11-28', 'end_exclusive': '2026-12-05'}] + [
            {'champion': f'Champion {i}', 'champion_id': i + 1, 'previous_picks': 40, 'recent_picks': 60,
             'previous_win_pct': '43.0000000000000000', 'recent_win_pct': '54.0000000000000000',
             'previous_match_ids': [f'NA1_{i*100+j}' for j in range(5)]} for i in range(19)]}
        sources = {'rows': 10, 'result': [{'document_id': i + 1, 'kind': 'patch_notes',
            'version': '16.23', 'source_url': 'https://example.test/official-notes',
            'recently_verified': True, 'excerpt': 'A long exact evidence excerpt. ' * 200} for i in range(10)]}
        messages = [{'role': 'system', 'content': 'Use evidence and report missing context.'},
                    {'role': 'assistant', 'reasoning': 'private', 'tool_calls': [
                        {'id': 'c1', 'type': 'function', 'function': {'name': 'get_balance_sources', 'arguments': '{"term":"Champion 9"}'}}]},
                    {'role': 'tool', 'tool_call_id': 's', 'content': json.dumps(stats)},
                    {'role': 'tool', 'tool_call_id': 'c1', 'content': json.dumps(sources)}]
        before = deepcopy(messages)
        self.assertGreater(input_tokens(messages, []), MAX_INPUT_TOKENS)
        prepared, count = prepare_messages(messages, [])
        self.assertLessEqual(count, MAX_INPUT_TOKENS)
        self.assertEqual(messages, before)
        self.assertNotIn('reasoning', prepared[1])
        shown = json.loads(prepared[2]['content'])
        self.assertEqual(shown['available_candidates'], 19)
        self.assertEqual(shown['result'][1]['champion'], 'Champion 9')
        source_view = json.loads(prepared[3]['content'])
        self.assertTrue(source_view['result'][0]['excerpt_truncated_for_context'])
        self.assertEqual(source_view['result'][0]['source_url'], sources['result'][0]['source_url'])

    def test_oversized_instructions_stop_before_a_provider_call(self):
        with self.assertRaisesRegex(TimeoutError, 'cannot fit'):
            prepare_messages([{'role': 'system', 'content': 'uncompressible instruction ' * 10000}], [])

    def test_failed_tool_output_is_not_reinterpreted_as_evidence(self):
        output = {'is_error': True, 'result': 'Database unavailable', 'rows': 0}
        self.assertEqual(compact_result(output, 1, 1, 10, set()), output)

    def test_wait_uses_reset_header_and_never_sleeps_past_deadline(self):
        now, sleeps, notices = [0.0], [], []
        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds
        allowance = TokenAllowance(lambda: now[0], sleep)
        limits = rate_headers({'x-ratelimit-remaining-tokens': '100', 'x-ratelimit-reset-tokens': '12.5s'})
        allowance.update(1000, limits)
        allowance.wait(6500, 600, notices.append)
        self.assertEqual(notices, [13.0])
        self.assertEqual(sum(sleeps), 13.0)
        self.assertLessEqual(max(sleeps), 5)
        self.assertEqual(allowance.remaining, 8000)
        allowance.update(1000, {'remaining_tokens': 0, 'reset_after_seconds': 600})
        with self.assertRaises(TimeoutError):
            allowance.wait(6500, 600, notices.append)

    def test_missing_headers_use_actual_usage_and_valid_headers_are_bounded(self):
        allowance = TokenAllowance(lambda: 0, lambda seconds: None)
        allowance.update(2000, None)
        self.assertEqual(allowance.remaining, 6000)
        self.assertIsNone(rate_headers({'x-ratelimit-remaining-tokens': 'invalid'}))
        self.assertEqual(rate_headers({'x-ratelimit-remaining-tokens': '999999',
                                      'x-ratelimit-reset-tokens': '1m2s'})['remaining_tokens'], 8000)
