"""Queue validation, idempotency, concurrency and credential boundaries."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import agent_queue as queue

SETTINGS=dict(rank_range='ALL',min_picks=30,win_change_pp=3,pick_change_pp=2)


class QueueTests(unittest.TestCase):
    def test_invalid_settings_rejected_before_connecting(self):
        with patch.object(queue,'connection') as connect:
            for value in ({},dict(SETTINGS,min_picks=True),dict(SETTINGS,rank_range='IRON'),dict(SETTINGS,sql='drop')):
                with self.assertRaises(ValueError):
                    queue.enqueue(value)
        connect.assert_not_called()

    def test_retry_key_reuses_original_request(self):
        with patch.object(queue,'connection') as connect:
            conn=connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.return_value={'request_id':12}
            self.assertEqual(queue.enqueue(SETTINGS,'11111111-1111-1111-1111-111111111111'),12)
            self.assertFalse(any('insert into' in call.args[0] for call in conn.execute.call_args_list))

    def test_existing_active_request_does_not_start_another(self):
        with patch.object(queue,'connection') as connect:
            conn=connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.side_effect=[None,{'request_id':2}]
            with self.assertRaisesRegex(ValueError,'already queued'):
                queue.enqueue(SETTINGS)

    def test_submission_uses_reader_and_only_insertable_fields(self):
        with patch.object(queue,'connection') as connect:
            conn=connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.side_effect=[None,None,None,{'request_id':5}]
            self.assertEqual(queue.enqueue(SETTINGS),5)
        connect.assert_called_once_with('app_reader')
        self.assertIn('(request_key,settings)',conn.execute.call_args.args[0])
        self.assertNotIn('status,',conn.execute.call_args.args[0])

    def test_worker_claim_is_atomic_and_uses_writer(self):
        with patch.object(queue,'connection') as connect:
            conn=connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchall.return_value=[]
            queue.claim()
        connect.assert_called_once_with('agent_writer')
        self.assertIn('for update skip locked',conn.execute.call_args.args[0])

    def test_cli_refuses_execution_outside_actions(self):
        from scripts import run_agent
        with patch.dict(os.environ,{'GITHUB_ACTIONS':''}), patch.object(run_agent,'claim') as claim:
            with self.assertRaises(RuntimeError):
                run_agent.main()
        claim.assert_not_called()

    def test_targeted_worker_cannot_consume_a_different_request(self):
        with patch.object(queue, 'connection') as connect:
            conn = connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchall.return_value = []
            queue.claim(7)
        sql, params = conn.execute.call_args.args
        self.assertIn('and request_id=%s', sql)
        self.assertIn("status='queued'", sql)
        self.assertEqual(params, (7,))

    def test_invalid_target_never_connects(self):
        with patch.object(queue, 'connection') as connect:
            for value in (True, 0, -1, '7'):
                with self.assertRaises(ValueError):
                    queue.claim(value)
        connect.assert_not_called()
