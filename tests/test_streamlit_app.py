"""Reader and instructor sign-in checks; no external services are needed."""
import importlib.util
import os
import re
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("league_app", ROOT / "app/streamlit_app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class SignInTests(unittest.TestCase):
    """Exercise real form submissions and session isolation without network access."""

    def setUp(self):
        self.env = patch.dict(os.environ, {"APP_PASSWORD": "instructor-test-🔑"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.dotenv = patch("dotenv.load_dotenv")
        self.dotenv.start()
        self.addCleanup(self.dotenv.stop)

    def dashboard(self, empty=False):
        # Run the real page with fixed data so public rendering is also covered.
        source = f'''
import runpy
from datetime import datetime, timezone
ns = runpy.run_path({str(ROOT / "app/streamlit_app.py")!r})
page = ns["main"]
now = datetime.now(timezone.utc)
page.__globals__.update(
    database_url=lambda: "test-reader",
    metadata=lambda key: {{"snapshots": [] if {empty!r} else [now], "loaded_at": now, "checked_at": now}},
    patches=lambda *args: [{{"patch": "26.1", "games": 10, "performances": 20, "players": 5}}],
    champion_art=lambda *args: {{}},
    result=lambda *args: [{{"champion": "Lux", "picks": 10, "win_pct": 60.0, "pick_share_pct": 50.0}}],
)
page()
'''
        return AppTest.from_string(source, default_timeout=30).run()

    def submit(self, at, password):
        at.text_input(key="assistant_password").input(password)
        next(button for button in at.button if button.label == "Sign in").click().run()
        self.assertFalse(at.exception)

    def has_assistant(self, at):
        return any(heading.value == "Assistant" for heading in at.subheader)

    def test_signed_out_sees_data_but_no_assistant_or_chat(self):
        at = self.dashboard()
        self.assertFalse(at.exception)
        self.assertEqual(at.dataframe[0].value.iloc[0]["champion"], "Lux")
        self.assertFalse(self.has_assistant(at))
        self.assertEqual(len(at.chat_input), 0)
        self.assertFalse(any(button.label == "Run agent" for button in at.button))
        password = at.text_input(key="assistant_password").proto
        self.assertEqual(password.type, password.PASSWORD)

    def test_wrong_and_empty_passwords_stay_signed_out(self):
        at = self.dashboard()
        for password in ("", "incorrect"):
            self.submit(at, password)
            self.assertFalse(self.has_assistant(at))
            self.assertEqual(at.error[0].value, "That password is incorrect.")
            self.assertEqual(at.text_input(key="assistant_password").value, "")
            self.assertEqual(len(at.dataframe), 1)

    def test_login_persists_but_other_visitors_stay_signed_out(self):
        at = self.dashboard()
        self.submit(at, os.environ["APP_PASSWORD"])
        self.assertTrue(self.has_assistant(at))
        self.assertTrue(any(button.label == "Run agent" for button in at.button))
        self.assertNotIn("assistant_password", at.session_state)
        at.run()
        self.assertTrue(self.has_assistant(at))
        self.assertFalse(self.has_assistant(self.dashboard()))

    def test_sign_out_removes_private_state_and_preserves_public_filters(self):
        at = self.dashboard()
        self.submit(at, os.environ["APP_PASSWORD"])
        at.session_state["messages"] = [{"role": "user", "content": "private"}]
        at.session_state["assistant_pending_action"] = "private action"
        at.session_state["chat_history"] = "private history"
        at.text_input(key="search_Q2").input("Lux").run()
        next(button for button in at.button if button.label == "Sign out").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(self.has_assistant(at))
        for key in ("messages", "assistant_pending_action", "chat_history", "signed_in"):
            self.assertNotIn(key, at.session_state)
        self.assertEqual(at.text_input(key="search_Q2").value, "Lux")
        self.assertEqual(len(at.dataframe), 1)

    def test_missing_password_revokes_access_and_keeps_data_public(self):
        at = self.dashboard()
        self.submit(at, os.environ["APP_PASSWORD"])
        os.environ["APP_PASSWORD"] = ""
        at.run()
        self.assertFalse(at.exception)
        self.assertFalse(self.has_assistant(at))
        self.assertNotIn("signed_in", at.session_state)
        self.assertEqual(len(at.dataframe), 1)
        self.assertFalse(any(button.label == "Sign in" for button in at.button))

    def test_sign_in_remains_available_without_snapshots(self):
        at = self.dashboard(empty=True)
        self.submit(at, os.environ["APP_PASSWORD"])
        self.assertTrue(self.has_assistant(at))

    def test_signed_in_chat_calls_shared_function_and_clears_on_sign_out(self):
        at = self.dashboard()
        self.submit(at, os.environ["APP_PASSWORD"])
        with patch("examples.tool_use_example.ask", return_value=("Last loaded today. Sources: test", None)) as ask:
            at.chat_input(key="chat_question").set_value("When was data loaded?").run()
        self.assertFalse(at.exception)
        ask.assert_called_once_with("When was data loaded?", trace={})
        self.assertEqual(at.session_state["messages"][-1]["content"], "Last loaded today. Sources: test")
        next(button for button in at.button if button.label == "Sign out").click().run()
        self.assertNotIn("messages", at.session_state)
        self.assertEqual(len(at.chat_input), 0)


class ReaderTests(unittest.TestCase):
    def test_owner_url_is_rejected_without_connecting(self):
        with patch.object(app, "load_dotenv"), patch.dict(os.environ, {
            "APP_DATABASE_URL": "postgresql://postgres:private@example.test/db"
        }), patch.object(app.psycopg, "connect") as connect:
            with self.assertRaises(app.DataUnavailable):
                with app.reader():
                    self.fail("Owner credentials must never reach application queries")
            connect.assert_not_called()

    def test_missing_reader_url_does_not_fall_back_to_owner(self):
        with patch.object(app, "load_dotenv"), patch.dict(os.environ, {
            "APP_DATABASE_URL": "", "DATABASE_URL": "postgresql://postgres:private@example.test/db"
        }), patch.object(app.psycopg, "connect") as connect:
            with self.assertRaises(app.DataUnavailable):
                with app.reader():
                    self.fail("Missing reader must stop")
            connect.assert_not_called()

    def test_actual_identity_checked_before_yield(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"session_user": "postgres", "current_user": "app_reader"}
        with patch.object(app, "database_url", return_value="reader-url"), patch.object(app.psycopg, "connect") as connect:
            connect.return_value.__enter__.return_value = conn
            with self.assertRaises(app.DataUnavailable):
                with app.reader():
                    self.fail("Session impersonation must be rejected")
            self.assertEqual(conn.execute.call_count, 2)

    def test_read_only_transaction_and_connection(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"session_user": "app_reader", "current_user": "app_reader"}
        with patch.object(app, "database_url", return_value="reader-url"), patch.object(app.psycopg, "connect") as connect:
            connect.return_value.__enter__.return_value = conn
            with app.reader() as actual:
                self.assertIs(actual, conn)
            self.assertIn("default_transaction_read_only=on", connect.call_args.kwargs["options"])
            self.assertEqual(connect.call_args.kwargs["sslmode"], "require")
            self.assertEqual(conn.execute.call_args_list[0].args[0],
                             "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

    def test_driver_error_is_sanitized(self):
        with patch.object(app, "database_url", return_value="reader-url"), \
             patch.object(app.psycopg, "connect", side_effect=RuntimeError("private-password")):
            with self.assertRaises(app.DataUnavailable) as caught:
                with app.reader():
                    pass
            self.assertEqual(str(caught.exception), "")
            self.assertTrue(caught.exception.__suppress_context__)

    def test_all_five_query_definitions_are_loaded(self):
        self.assertEqual(list(app.query_source()), ["Q1", "Q2", "Q3", "Q4", "Q5"])

    def test_comment_percentages_do_not_become_driver_placeholders(self):
        for sql in app.query_source().values():
            self.assertNotIn("%", re.sub(r"%\([a-z_]+\)s", "", sql))
        self.assertIn("%(snapshot_at)s", app.query_source()["Q5"])


if __name__ == "__main__":
    unittest.main()
