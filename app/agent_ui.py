"""Protected agent controls; rendered only after the existing server-side sign-in."""
import streamlit as st
from app.agent import history, review
from app.agent_queue import enqueue, requests


def agent_panel():
    # Also guard this entry point so later callers cannot accidentally expose it.
    if not st.session_state.get("signed_in", False):
        return
    with st.expander("Champion balance review agent"):
        st.caption("NA · ranked solo queue · stored Riot API sample · latest 7 complete UTC days versus preceding 7 days. "
                   "Up to 8 model/tool calls, $1, 10 minutes. Approval records your decision only.")
        st.caption("Runs execute on GitHub Actions. Requests are checked every five minutes; GitHub may delay a scheduled start.")
        st.info("The agent reads stored official Riot patch notes and champion/item snapshots. "
                "Proposals require matching versions, dates and modes; stale or missing evidence calls for investigation.")
        if st.button("Check stored Riot sources", key="assistant_riot_status"):
            try:
                from app.riot_source_tools import get_balance_sources
                sources = get_balance_sources()
                if sources:
                    st.dataframe([{k: row[k] for k in ('document_id', 'kind', 'version', 'source_url',
                        'checked_at', 'latest_check_status', 'recently_verified')} for row in sources], hide_index=True)
                else:
                    st.info("No validated source snapshots are stored yet.")
            except Exception:
                st.warning("Stored source status is temporarily unavailable.")
        with st.form("assistant_agent_run"):
            rank = st.selectbox("Rank range", ["ALL", "MASTER", "GRANDMASTER", "CHALLENGER"], key="assistant_agent_rank")
            minimum = st.number_input("Minimum observations per champion in each period", 1, 1000, 30, key="assistant_agent_min")
            win = st.number_input("Win rate change threshold (percentage points)", 0, 100, 3, key="assistant_agent_win")
            pick = st.number_input("Pick share change threshold (percentage points)", 0, 100, 2, key="assistant_agent_pick")
            submitted = st.form_submit_button("Run agent")
        if submitted:
            try:
                request_id = enqueue(dict(rank_range=rank, min_picks=int(minimum),
                                          win_change_pp=int(win), pick_change_pp=int(pick)))
                st.session_state['assistant_last_request'] = request_id
                st.success(f'Request {request_id} queued for GitHub Actions.')
            except ValueError as exc:
                st.warning(str(exc))
            except Exception:
                st.error('Could not queue the request. Please try again later.')
        # Avoid automatic database work on every chat message or public rerun.
        if st.button("Refresh runs and proposals", key="assistant_agent_refresh"):
            st.session_state["assistant_agent_show_history"] = True
        if not (st.session_state.get("assistant_agent_show_history") or st.session_state.get("assistant_last_request")):
            return
        live_history()


@st.fragment(run_every='10s')
def live_history():
        if not st.session_state.get('signed_in', False):
            return
        try:
            queued = requests()
            for request in queued:
                st.write(f"Request {request['request_id']}: {request['status']}" +
                         (f" · Run {request['run_id']}" if request['run_id'] else ''))
                if request['failure_reason']:
                    st.warning(request['failure_reason'])
        except Exception:
            st.warning('Request progress is temporarily unavailable.')
        try:
            runs, proposals = history()
        except Exception:
            st.warning("Run history is temporarily unavailable.")
            return
        st.caption("Latest 10 runs and 30 proposals. Refresh to see decisions from other sessions.")
        for run in runs:
            with st.expander(f"Run {run['run_id']} · {run['status']} · ${run['cost_usd']}"):
                st.progress(min(1.0,len([s for s in run['steps'] if 'step' in s])/8),
                            text=f"{len([s for s in run['steps'] if 'step' in s])}/8 calls · {run['status']}")
                st.write(run["goal"])
                st.json(run["steps"])
        if not proposals:
            st.info("No saved proposals. See run traces for findings and incomplete investigations.")
        for proposal in proposals:
            pid = proposal["proposal_id"]
            st.markdown(f"**Proposal {pid} · Run {proposal['run_id']} · {proposal['status']}**")
            st.markdown(proposal["content"])
            st.json(proposal["evidence"])
            if proposal["status"] != "pending":
                st.write(f"Reviewed {proposal['reviewed_at']}: {proposal['reviewer_note']}")
                continue
            with st.form(f"assistant_review_{pid}"):
                note = st.text_area("Review note", max_chars=2000, key=f"assistant_review_note_{pid}")
                accept = st.form_submit_button("Accept")
                reject = st.form_submit_button("Reject")
                if accept or reject:
                    if not note.strip():
                        st.warning("Enter a review note before deciding.")
                    else:
                        try:
                            review(pid, "accepted" if accept else "rejected", note)
                        except ValueError as exc:
                            st.warning(str(exc))
                        except Exception:
                            st.error("Could not save the review. Refresh and try again.")
                        else:
                            st.rerun()
