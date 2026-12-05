"""Immediate startup preserves the queue and never exposes server credentials."""
import os
import unittest
from unittest.mock import MagicMock, patch
import requests
from app import agent_dispatch as dispatch


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'AGENT_GITHUB_TOKEN': 'test-server-only-token'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.connection = patch.object(dispatch, 'connection')
        self.db = self.connection.start()
        self.addCleanup(self.connection.stop)
        self.conn = self.db.return_value.__enter__.return_value
        self.conn.execute.return_value.fetchone.return_value = {'status': 'queued'}

    def test_dispatch_targets_only_the_saved_request_on_main(self):
        for status in (200, 204):
            with patch.object(dispatch.requests, 'post', return_value=MagicMock(status_code=status)) as post:
                dispatch.start_worker(7)
            self.assertEqual(post.call_args.args, (dispatch.DISPATCH_URL,))
            self.assertEqual(post.call_args.kwargs['json'], {'ref': 'main', 'inputs':
                {'start_now': True, 'request_id': '7', 'setup': False, 'smoke': False}})
            self.assertFalse(post.call_args.kwargs['allow_redirects'])
        self.assertTrue(all(call.args[0] == 'app_reader' for call in self.db.call_args_list))
        self.assertFalse(any('test-server-only-token' in str(call) for call in self.conn.execute.call_args_list))

    def test_missing_token_does_not_send_request(self):
        with patch.dict(os.environ, {'AGENT_GITHUB_TOKEN': ''}), patch.object(dispatch.requests, 'post') as post:
            with self.assertRaisesRegex(dispatch.WorkerStartError, 'one-time connection'):
                dispatch.start_worker(7)
        post.assert_not_called()

    def test_ended_or_running_request_is_never_restarted(self):
        with patch.object(dispatch.requests, 'post') as post:
            for status in ('completed', 'failed', 'running'):
                self.conn.execute.return_value.fetchone.return_value = {'status': status}
                with self.assertRaises(dispatch.WorkerStartError):
                    dispatch.start_worker(7)
        post.assert_not_called()

    def test_provider_errors_do_not_leak_response_or_token(self):
        for status in (401, 403, 404, 422, 429, 503, 302):
            with patch.object(dispatch.requests, 'post', return_value=MagicMock(status_code=status, text='private response')):
                with self.assertRaises(dispatch.WorkerStartError) as error:
                    dispatch.start_worker(7)
                self.assertNotIn('private response', str(error.exception))
                self.assertNotIn('test-server-only-token', str(error.exception))

    def test_connection_failure_is_reported_without_automatic_retry(self):
        with patch.object(dispatch.requests, 'post', side_effect=requests.ConnectionError('private request details')) as post:
            with self.assertRaisesRegex(dispatch.WorkerStartError, 'did not confirm startup'):
                dispatch.start_worker(7)
        post.assert_called_once()
