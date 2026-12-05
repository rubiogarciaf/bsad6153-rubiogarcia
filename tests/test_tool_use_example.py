"""Offline checks for the Groq protocol, limits, and database boundary."""

from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples import tool_use_example as example
from openai.types.chat import ChatCompletionMessage


def response(calls=None, reason=None, content=None):
    message = ChatCompletionMessage(
        role="assistant", content=content, tool_calls=calls,
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=reason or "tool_calls")],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
    )


def call(identifier="call_1", arguments='{"limit": 2}'):
    return {"id": identifier, "type": "function", "function": {
        "name": "get_recent_match_loads", "arguments": arguments,
    }}


class ToolUseTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model",
            "APP_DATABASE_URL": "postgresql://app_reader:dummy@localhost/example",
            "GROQ_PRICE_INPUT_PER_MTOK": "", "GROQ_PRICE_OUTPUT_PER_MTOK": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def ask_with(self, responses):
        client = MagicMock()
        client.chat.completions.create.side_effect = responses
        with patch.object(example.openai, "OpenAI") as factory, \
                patch.object(example, "load_dotenv"), redirect_stdout(StringIO()) as trace:
            factory.return_value.__enter__.return_value = client
            result = example.ask("When was match data last loaded?")
        return result, client, trace.getvalue(), factory

    def test_bad_inputs_never_connect(self):
        for arguments in ('{"limit": true}', '{"limit": 0}', '{"limit": 21}',
                          '{"limit": 2.5}', '{"limit": "2"}', '[]', 'null',
                          '{"limit": 1, "sql": "DELETE"}', '{', '{}'):
            with self.subTest(arguments=arguments), patch.object(example.psycopg, "connect") as connect:
                _, count, failed = example.run_tool("get_recent_match_loads", arguments)
                self.assertTrue(failed)
                self.assertEqual(count, 0)
                connect.assert_not_called()

    def test_unknown_tool_is_blocked(self):
        with patch.object(example.psycopg, "connect") as connect:
            self.assertTrue(example.run_tool("execute_sql", '{}')[2])
            connect.assert_not_called()

    def test_reader_and_fixed_parameterized_query(self):
        with patch.object(example.psycopg, "connect") as connect:
            conn = connect.return_value.__enter__.return_value
            cursor = MagicMock()
            cursor.description = [SimpleNamespace(name="match_id")]
            cursor.fetchall.return_value = [("NA1_example",)]
            conn.execute.side_effect = [None, SimpleNamespace(fetchone=lambda: ("app_reader", "app_reader")), cursor]
            self.assertEqual(example.get_recent_match_loads(2), [{"match_id": "NA1_example"}])
            self.assertIn("default_transaction_read_only=on", connect.call_args.kwargs["options"])
            self.assertEqual(conn.execute.call_args.args[1], (2,))
            self.assertIn("limit %s", conn.execute.call_args.args[0])
            self.assertEqual(conn.execute.call_args_list[0].args, ("SET TRANSACTION READ ONLY",))

    def test_owner_credentials_and_wrong_actual_role_are_rejected(self):
        with patch.dict(os.environ, {"APP_DATABASE_URL": "postgresql://postgres:dummy@localhost/db"}), \
                patch.object(example.psycopg, "connect") as connect:
            self.assertTrue(example.run_tool("get_recent_match_loads", '{"limit": 1}')[2])
            connect.assert_not_called()
        with patch.object(example.psycopg, "connect") as connect:
            conn = connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.return_value = ("postgres", "app_reader")
            self.assertTrue(example.run_tool("get_recent_match_loads", '{"limit": 1}')[2])
            self.assertEqual(conn.execute.call_count, 2)

    def test_database_errors_are_sanitized(self):
        with patch.object(example.psycopg, "connect", side_effect=example.psycopg.OperationalError("private password")):
            output, _, failed = example.run_tool("get_recent_match_loads", '{"limit": 1}')
            self.assertTrue(failed)
            self.assertNotIn("private password", output)

    def test_tool_result_protocol_and_trace(self):
        snapshots = []
        def next_response(**kwargs):
            snapshots.append(list(kwargs["messages"]))
            if len(snapshots) == 1:
                return response([call(), call("call_2")])
            return response(reason="stop", content="Loaded today. Sources: get_recent_match_loads, 2 records.")
        with patch.dict(example.TOOL_FUNCTIONS, {"get_recent_match_loads": lambda limit: [{"match_id": "example"}]}):
            (answer, cost), client, trace, factory = self.ask_with(next_response)
        self.assertIn("Sources:", answer)
        self.assertIsNone(cost)
        self.assertEqual([m["tool_call_id"] for m in snapshots[1] if m["role"] == "tool"], ["call_1", "call_2"])
        self.assertEqual(snapshots[1][2]["tool_calls"][0]["id"], "call_1")
        self.assertIn("1 rows", trace)
        self.assertIn("tokens in/out=100/20", trace)
        self.assertIn("cost=unavailable", trace)
        self.assertEqual(factory.call_args.kwargs["base_url"], "https://api.groq.com/openai/v1")
        self.assertEqual(factory.call_args.kwargs["max_retries"], 0)
        self.assertEqual(client.chat.completions.create.call_args.kwargs["max_completion_tokens"], example.MAX_TOKENS)

    def test_limits_and_truncation(self):
        with patch.object(example, "run_tool", return_value=("[]", 0, False)) as tool:
            (answer, _), client, _, _ = self.ask_with([response([call()])] * example.MAX_STEPS)
            self.assertIn("Stopped after", answer)
            self.assertEqual(client.chat.completions.create.call_count, example.MAX_STEPS)
            self.assertEqual(tool.call_count, example.MAX_STEPS - 1)
        with patch.object(example, "run_tool") as tool:
            (answer, _), _, _, _ = self.ask_with([response([call()], reason="length")])
            self.assertIn("length limit", answer)
            tool.assert_not_called()
            (answer, _), _, _, _ = self.ask_with([response([call(str(i)) for i in range(5)])])
            self.assertIn("too many tool calls", answer)
            tool.assert_not_called()

    def test_explicit_costs_and_invalid_prices(self):
        with patch.dict(os.environ, {"GROQ_PRICE_INPUT_PER_MTOK": "1", "GROQ_PRICE_OUTPUT_PER_MTOK": "2"}):
            (_, cost), _, _, _ = self.ask_with([response(reason="stop", content="Done")])
            self.assertAlmostEqual(cost, 0.000140)
        for value in ("nan", "inf", "-1", "oops", "1"):
            with patch.dict(os.environ, {"GROQ_PRICE_INPUT_PER_MTOK": value}):
                with self.assertRaises(ValueError):
                    example.token_prices()


if __name__ == "__main__":
    unittest.main()
