"""Offline safety regression tests: dispatch limits, durable trace and evidence."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import agent


def model_call(name="get_dataset_scope", arguments=None):
    return {"message": {"role": "assistant", "tool_calls": [{"id": "call_1", "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments or {})}}]},
        "finish_reason": "tool_calls", "usage": {"input": 10, "output": 10}}


class MemoryStore:
    def __init__(self):
        self.history = []
        self.proposals = []

    def create(self, goal):
        return 1

    def persist(self, run):
        self.history.append(deepcopy(run))

    def save_proposal(self, run_id, content, evidence, deadline):
        conn = MagicMock()
        conn.execute.return_value.fetchall.return_value = [{"id": 1}]
        agent.validate_evidence(conn, content, evidence)
        self.proposals.append(content)
        return {"proposal_id": 1}


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"GROQ_API_KEY": "test", "GROQ_MODEL": "test",
            "GROQ_PRICE_INPUT_PER_MTOK": "1", "GROQ_PRICE_OUTPUT_PER_MTOK": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = MemoryStore()

    def test_eight_steps_include_models_and_tools_and_trace_before_dispatch(self):
        kinds = []

        def execute(kind, payload, timeout):
            kinds.append(kind)
            self.assertEqual(self.store.history[-1]["steps"][-1]["state"], "started")
            return model_call() if kind == "model" else {"result": [], "is_error": False}

        run = agent.run_agent({}, store=self.store, execute=execute)
        self.assertEqual(kinds, ["model", "tool"] * 4)
        self.assertEqual(run["status"], "stopped")
        self.assertIn("Eight-step", run["steps"][-1]["reason"])
        self.assertTrue(all(s["state"] == "completed" for s in run["steps"][:-1]))

    def test_budget_prevents_first_dispatch(self):
        with patch.dict(os.environ, {"GROQ_PRICE_INPUT_PER_MTOK": "1000000"}):
            execute = MagicMock()
            run = agent.run_agent({}, store=self.store, execute=execute)
        execute.assert_not_called()
        self.assertEqual(run["status"], "stopped")
        self.assertEqual(run["cost_usd"], 0)

    def test_missing_prices_fails_closed(self):
        with patch.dict(os.environ, {"GROQ_PRICE_INPUT_PER_MTOK": "", "GROQ_PRICE_OUTPUT_PER_MTOK": ""}):
            with self.assertRaises(ValueError):
                agent.run_agent({}, store=self.store)
        self.assertEqual(self.store.history, [])

    def test_timeout_keeps_reserved_cost_and_does_not_retry(self):
        execute = MagicMock(side_effect=subprocess.TimeoutExpired("worker", 600))
        run = agent.run_agent({}, store=self.store, execute=execute)
        execute.assert_called_once()
        self.assertEqual(run["status"], "stopped")
        self.assertEqual(run["steps"][0]["state"], "timed_out")
        self.assertGreater(run["cost_usd"], 0)

    def test_elapsed_deadline_blocks_next_call(self):
        ticks = [0]

        def execute(*args):
            ticks[0] = 601
            return model_call()

        run = agent.run_agent({}, store=self.store, execute=execute, clock=lambda: ticks[0])
        self.assertEqual(len([s for s in run["steps"] if "step" in s]), 1)
        self.assertEqual(run["status"], "stopped")

    def test_missing_usage_retains_reservation_and_stops(self):
        result = model_call()
        result["usage"] = None
        run = agent.run_agent({}, store=self.store, execute=lambda *args: result)
        self.assertEqual(run["status"], "failed")
        self.assertGreater(run["cost_usd"], 0)

    def test_fabricated_evidence_is_rejected_and_logged(self):
        responses = iter([model_call("save_proposal", {"content": "Investigate champion 99",
                          "evidence": {"record_ids": {"champions": [99]}}}),
                          {"message": {"role": "assistant", "content": "Evidence rejected; investigation incomplete"},
                           "finish_reason": "stop", "usage": {"input": 10, "output": 10}}])
        def execute(kind, payload, remaining):
            if kind == "save_proposal":
                return self.store.save_proposal(deadline=None, **payload)
            return next(responses)

        run = agent.run_agent({}, store=self.store, execute=execute)
        self.assertEqual(run["steps"][1]["state"], "rejected")
        self.assertIn("do not exist", run["steps"][1]["result"]["error"])
        self.assertEqual(self.store.proposals, [])

    def test_model_cannot_change_comparison_settings(self):
        settings = {"rank_range": "MASTER", "min_picks": 100, "win_change_pp": 5, "pick_change_pp": 3}
        calls = []

        def execute(kind, payload, timeout):
            if kind == "tool":
                calls.append(json.loads(payload["arguments"]))
                return {"result": [], "is_error": False}
            return model_call("get_champion_statistics", {"metric": "period_comparison", "min_picks": 1})

        agent.run_agent(settings, store=self.store, execute=execute)
        self.assertEqual(calls[0], dict(settings, metric="period_comparison"))

    def test_external_worker_receives_remaining_timeout(self):
        with patch.object(agent.subprocess, "run", return_value=MagicMock(returncode=0, stdout='{}')) as run:
            agent.external_call("tool", {}, 0.25)
        self.assertEqual(run.call_args.kwargs["timeout"], 0.25)

    def test_provider_failure_records_safe_category_without_retry(self):
        execute = MagicMock(side_effect=agent.AgentCallError('rate_limit'))
        run = agent.run_agent({}, store=self.store, execute=execute)
        execute.assert_called_once()
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(run['steps'][0]['result']['error_code'], 'rate_limit')
        self.assertIn('usage limit', run['steps'][-1]['reason'])
        self.assertGreater(run['cost_usd'], 0)

    def test_worker_error_payload_cannot_inject_arbitrary_provider_text(self):
        with patch.object(agent.subprocess, 'run', return_value=MagicMock(
                returncode=0, stdout='{"worker_error":"sensitive provider response"}')):
            with self.assertRaises(agent.AgentCallError) as error:
                agent.external_call('model', {}, 5)
        self.assertEqual(error.exception.code, 'worker_failed')

    def test_error_classification_discards_provider_body(self):
        for status, code in [(429, 'rate_limit'), (401, 'authentication'),
                             (400, 'request_rejected'), (413, 'request_too_large'), (503, 'provider_unavailable')]:
            error = RuntimeError('private provider body')
            error.status_code = status
            self.assertEqual(agent.safe_error_code(error), code)

    def test_worker_records_safe_rate_headers_and_strips_response_reasoning(self):
        response = MagicMock(status_code=200, headers={'x-ratelimit-remaining-tokens': '2500',
                                                     'x-ratelimit-reset-tokens': '20s'})
        response.json.return_value = {'choices': [{'message': {'role': 'assistant', 'content': 'Done',
            'reasoning': 'private'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 200, 'completion_tokens': 20}}
        with patch.object(agent.sys, 'stdin', io.StringIO('{"messages":[],"tools":[]}')), \
             patch('requests.post', return_value=response) as post:
            result = agent.worker('model')
        self.assertNotIn('reasoning', result['message'])
        self.assertEqual(result['rate_limit']['remaining_tokens'], 2500)
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_worker_never_reads_or_logs_rejected_response_body(self):
        response = MagicMock(status_code=413)
        with patch.object(agent.sys, 'stdin', io.StringIO('{"messages":[],"tools":[]}')), \
             patch('requests.post', return_value=response) as post:
            with self.assertRaises(agent.AgentCallError) as error:
                agent.worker('model')
        self.assertEqual(error.exception.code, 'request_too_large')
        response.json.assert_not_called()
        post.assert_called_once()


class EvidenceTests(unittest.TestCase):
    def test_proposal_document_ids_are_validated_against_database(self):
        conn = MagicMock()
        conn.execute.return_value.fetchall.return_value = [{"id": 12}]
        agent.validate_evidence(conn, "Official notes", {"record_ids": {"riot_documents": [12]}})
        self.assertIn("public.riot_documents", conn.execute.call_args.args[0])
        with self.assertRaises(agent.EvidenceError):
            agent.validate_evidence(conn, "Bad citation", {"record_ids": {"riot_documents": [999]}})

    def test_every_id_checked_using_bound_fixed_queries(self):
        conn = MagicMock()
        conn.execute.return_value.fetchall.side_effect = [[{"id": "NA1_123"}], [{"id": 1}]]
        agent.validate_evidence(conn, "Investigate NA1_123", {"record_ids": {"matches": ["NA1_123"], "champions": [1]}})
        self.assertEqual(conn.execute.call_count, 2)
        self.assertEqual(conn.execute.call_args.args[1], ([1],))

    def test_empty_unknown_private_malformed_and_uncited_ids_fail(self):
        conn = MagicMock()
        invalid = [{}, {"record_ids": {}}, {"record_ids": {"matches": []}},
                   {"record_ids": {"players": ["private"]}},
                   {"record_ids": {"champions": [True]}},
                   {"record_ids": {"matches": ["NA1_1'; drop table matches"]}}]
        for evidence in invalid:
            with self.subTest(evidence=evidence), self.assertRaises(agent.EvidenceError):
                agent.validate_evidence(conn, "Investigate", evidence)
        conn.execute.assert_not_called()
        conn.execute.return_value.fetchall.return_value = [{"id": 1}]
        with self.assertRaises(agent.EvidenceError):
            agent.validate_evidence(conn, "NA1_999", {"record_ids": {"champions": [1]}})

    def test_review_requires_note_and_only_updates_pending_review_fields(self):
        with patch.object(agent, "connection") as connection:
            with self.assertRaises(ValueError):
                agent.review(1, "accepted", " ")
            connection.assert_not_called()
            agent.review(1, "accepted", "Investigate with more data")
        connection.assert_called_once_with("app_reader")
        sql, params = connection.return_value.__enter__.return_value.execute.call_args.args
        self.assertIn("status='pending'", sql)
        self.assertNotIn("content=", sql)
        self.assertNotIn("evidence=", sql)
        self.assertEqual(params, ("accepted", "Investigate with more data", 1))

    def test_writer_rejects_owner_without_connecting(self):
        with patch.dict(os.environ, {"AGENT_DATABASE_URL": "postgresql://postgres:secret@example.test/db"}), \
             patch.object(agent.psycopg, "connect") as connect:
            with self.assertRaises(RuntimeError):
                with agent.connection("agent_writer"):
                    self.fail("Owner login reached agent")
        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
