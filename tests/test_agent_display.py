"""Failure explanations must retain partial evidence without claiming completion."""
import unittest
from app.agent_display import readable_run, public_trace


def failed_run():
    return dict(run_id=11, status='failed', cost_usd=0.01, goal='Champion balance review: {}', steps=[
        dict(step=1, kind='model', state='completed', result={'message': {'reasoning': 'private'}}),
        dict(step=2, kind='tool', state='completed', arguments={'name': 'get_champion_statistics'},
             result={'is_error': False, 'result': [
                 {'kind': 'scope', 'patch_coverage': [{'previous_matches': 12, 'recent_matches': 20}]},
                 {'champion': 'Sett', 'previous_picks': 5, 'recent_picks': 8}]}),
        dict(step=3, kind='model', state='failed', result={'error': 'Call failed; outcome may be unknown'}),
        dict(event='run_end', reason='Agent failed; inspect the saved trace and retry manually')])


class DisplayTests(unittest.TestCase):
    def test_historical_runs_keep_their_original_allowance(self):
        run = failed_run()
        self.assertEqual(readable_run(run)['max_steps'], 8)
        run['steps'][0]['max_steps'] = 20
        self.assertEqual(readable_run(run)['max_steps'], 20)

    def test_old_failure_explains_unknown_cause_and_keeps_retrieved_candidates(self):
        result = readable_run(failed_run())
        self.assertTrue(result['incomplete'])
        self.assertIn('specific service error', result['summary'])
        self.assertEqual(result['candidates'][0]['champion'], 'Sett')
        self.assertEqual(len(result['timeline']), 3)

    def test_known_rate_limit_has_actionable_explanation(self):
        run = failed_run()
        run['steps'][2]['result']['error_code'] = 'rate_limit'
        self.assertIn('usage limit', readable_run(run)['summary'])

    def test_technical_trace_removes_nested_private_reasoning_without_mutating_evidence(self):
        run = failed_run()
        trace = public_trace(run['steps'])
        self.assertNotIn('reasoning', trace[0]['result']['message'])
        self.assertIn('reasoning', run['steps'][0]['result']['message'])
        self.assertEqual(trace[1]['result'], run['steps'][1]['result'])

    def test_failed_tool_results_are_not_presented_as_candidate_evidence(self):
        run = failed_run()
        run['steps'][1]['result']['is_error'] = True
        self.assertIsNone(readable_run(run)['scope'])

    def test_finished_run_displays_saved_findings(self):
        run = failed_run()
        run['status'] = 'completed'
        run['steps'][-1]['reason'] = 'More official evidence is needed.'
        result = readable_run(run)
        self.assertFalse(result['incomplete'])
        self.assertEqual(result['summary'], 'More official evidence is needed.')
