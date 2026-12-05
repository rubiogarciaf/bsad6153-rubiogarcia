"""Real Streamlit form interactions with mocked database/provider boundaries."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest
from app import agent_ui


class AgentUiTests(unittest.TestCase):
    def page(self, signed_in=True):
        source = f'''
import streamlit as st
from app.agent_ui import agent_panel
st.session_state['signed_in'] = {signed_in!r}
agent_panel()
'''
        return AppTest.from_string(source, default_timeout=10).run()

    def test_signed_out_does_not_load_history_or_run(self):
        with patch.object(agent_ui, "history") as history, patch.object(agent_ui, "enqueue") as run:
            at = self.page(False)
        self.assertFalse(at.exception)
        self.assertEqual(len(at.button), 0)
        history.assert_not_called()
        run.assert_not_called()

    def test_run_queues_selected_settings_without_executing_model(self):
        with patch.object(agent_ui, "enqueue", return_value=12) as runner, \
             patch.object(agent_ui, "start_worker") as start, \
             patch.object(agent_ui, "requests", return_value=[]), \
             patch.object(agent_ui, "history", return_value=([], [])):
            at = self.page()
            next(b for b in at.button if b.label == "Run agent").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(runner.call_args.args[0], dict(rank_range="ALL", min_picks=30, win_change_pp=3, pick_change_pp=2))
        self.assertEqual(at.session_state["assistant_last_request"], 12)
        start.assert_called_once_with(12)
        self.assertTrue(any('Starting request 12' in item.value for item in at.success))

    def test_failed_start_preserves_request_and_exposes_explicit_start_button(self):
        queued = dict(request_id=7, status='queued', run_id=None, failure_reason=None)
        with patch.object(agent_ui, 'enqueue', return_value=7) as enqueue, \
             patch.object(agent_ui, 'start_worker', side_effect=[agent_ui.WorkerStartError('Your request is saved. Startup unavailable.'), None]) as start, \
             patch.object(agent_ui, 'requests', return_value=[queued]), \
             patch.object(agent_ui, 'history', return_value=([], [])):
            at = self.page()
            next(b for b in at.button if b.label == 'Run agent').click().run()
            self.assertTrue(any('Startup unavailable' in item.value for item in at.error))
            self.assertEqual(at.session_state['assistant_last_request'], 7)
            next(b for b in at.button if b.label == 'Start saved request').click().run()
        self.assertFalse(at.exception)
        enqueue.assert_called_once()
        self.assertEqual(start.call_count, 2)
        self.assertEqual(at.session_state['assistant_worker_start_requested'], 7)

    def test_failed_run_shows_explanation_and_candidates_before_technical_trace(self):
        from test_agent_display import failed_run
        with patch.object(agent_ui, 'history', return_value=([failed_run()], [])), \
             patch.object(agent_ui, 'requests', return_value=[]):
            at = self.page()
            next(b for b in at.button if b.label == 'Refresh runs and proposals').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any('specific service error' in error.value for error in at.error))
        self.assertTrue(any('candidate champions retrieved' in item.value for item in at.markdown))
        self.assertTrue(any('Sett' in str(frame.value) for frame in at.dataframe))
        technical = next(exp for exp in at.expander if exp.label == 'Technical details')
        self.assertFalse(technical.proto.expanded)

    def test_accept_and_reject_require_note_then_save_decision(self):
        proposal = dict(proposal_id=1, run_id=1, status="pending", content="Investigate",
                        evidence={"record_ids": {"champions": [1]}}, reviewed_at=None, reviewer_note=None)
        for label, decision in [("Accept", "accepted"), ("Reject", "rejected")]:
            with self.subTest(label=label), patch.object(agent_ui, "history", return_value=([], [proposal])), \
                 patch.object(agent_ui, "requests", return_value=[]), \
                 patch.object(agent_ui, "review") as review:
                at = self.page()
                next(b for b in at.button if b.label == "Refresh runs and proposals").click().run()
                next(b for b in at.button if b.label == label).click().run()
                review.assert_not_called()
                self.assertTrue(any("Enter a review note" in w.value for w in at.warning))
                at.text_area(key="assistant_review_note_1").input("Needs a larger sample")
                next(b for b in at.button if b.label == label).click().run()
                self.assertFalse(at.exception)
                review.assert_called_once_with(1, decision, "Needs a larger sample")


if __name__ == "__main__":
    unittest.main()
