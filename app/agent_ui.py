"""Protected agent controls; rendered only after the existing server-side sign-in."""
import streamlit as st
from app.agent import history, review, MAX_STEPS
from app.agent_queue import enqueue, requests
from app.agent_display import readable_run, public_trace, candidate_table, period_label
from app.agent_dispatch import start_worker, WorkerStartError


def start_saved_request(request_id):
    try:
        start_worker(request_id)
    except WorkerStartError as exc:
        st.error(str(exc))
    except Exception:
        st.error("Your request is saved, but startup could not be confirmed. Refresh progress before trying again.")
    else:
        st.session_state['assistant_worker_start_requested'] = request_id
        st.success(f"Starting request {request_id}. GitHub is allocating a worker; progress will update below.")


def agent_panel():
    # Also guard this entry point so later callers cannot accidentally expose it.
    if not st.session_state.get("signed_in", False):
        return
    with st.expander("Champion balance review agent"):
        st.caption("NA · ranked solo queue · stored Riot API sample · latest 7 complete UTC days versus preceding 7 days. "
                   f"Up to {MAX_STEPS} model/tool calls, $1, 10 minutes. Approval records your decision only.")
        st.caption("Run agent saves your request and asks GitHub to start it immediately. Worker allocation can take a short time.")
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
                start_saved_request(request_id)
            except ValueError as exc:
                st.session_state['assistant_agent_show_history'] = True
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
                labels = {"queued": "Waiting for the worker to start", "running": "Analyzing champion data",
                          "completed": "Review finished", "failed": "Review could not finish"}
                st.write(f"Request {request['request_id']}: {labels.get(request['status'], request['status'])}" +
                         (f" · Run {request['run_id']}" if request['run_id'] else ''))
                if request['status'] == 'queued':
                    if st.session_state.get('assistant_worker_start_requested') == request['request_id']:
                        st.caption("Startup was requested. GitHub is allocating a worker; analysis has not begun yet.")
                    else:
                        st.caption("Your request is saved. You can start the worker below without submitting another request.")
                    if st.button("Start saved request", key=f"assistant_start_saved_{request['request_id']}"):
                        start_saved_request(request['request_id'])
        except Exception:
            st.warning('Request progress is temporarily unavailable.')
        try:
            runs, proposals = history()
        except Exception:
            st.warning("Run history is temporarily unavailable.")
            return
        st.caption("Latest 10 runs and 30 proposals. Refresh to see decisions from other sessions.")
        for index, run in enumerate(runs):
            labels = {"completed": "Review finished", "failed": "Analysis incomplete",
                      "stopped": "Stopped at a safety limit", "running": "Analysis in progress"}
            with st.expander(f"Run {run['run_id']} · {labels.get(run['status'], run['status'])}", expanded=index == 0):
                result = readable_run(run)
                if run['status'] == 'failed':
                    st.error(result['summary'])
                elif run['status'] == 'stopped':
                    st.warning(result['summary'])
                else:
                    st.markdown(result['summary'])
                count = len(result['timeline'])
                st.caption(f"{count} of {result['max_steps']} allowed steps used · Accounted cost: ${float(run['cost_usd']):.6f}")
                settings = result['settings']
                if settings:
                    st.caption(f"Rank: {settings.get('rank_range', 'Unknown')} · Minimum observations per champion per period: "
                               f"{settings.get('min_picks', 'Unknown')} · Win rate threshold: {settings.get('win_change_pp', 'Unknown')} pp · "
                               f"Pick share threshold: {settings.get('pick_change_pp', 'Unknown')} pp")
                scope = result['scope']
                if scope:
                    st.markdown("**Evidence retrieved before the run ended**" if result['incomplete'] else "**Comparison evidence**")
                    st.caption(f"Earlier period: {period_label(scope.get('previous_start'), scope.get('recent_start'))}. "
                               f"Later period: {period_label(scope.get('recent_start'), scope.get('end_exclusive'))}. All dates use UTC.")
                    coverage = scope.get('patch_coverage') or []
                    st.write(f"Stored matches: {sum(r.get('previous_matches', 0) for r in coverage):,} in the earlier period; "
                             f"{sum(r.get('recent_matches', 0) for r in coverage):,} in the later period. "
                             "These totals describe stored coverage, before participant filters.")
                    if result['candidates']:
                        st.write(f"{len(result['candidates'])} candidate champions retrieved (at most 19 are shown). "
                                 "These are signals to investigate, not recommended balance changes.")
                        st.dataframe(candidate_table(result['candidates']), hide_index=True)
                    else:
                        st.info("No champions met the comparison rules in the available data. This does not prove the game is balanced.")
                saved = sum(p['run_id'] == run['run_id'] for p in proposals)
                st.write(f"Saved proposals for this run: {saved}.")
                if result['incomplete']:
                    st.caption("This is a partial result. Any saved proposals still need human review. The run will not retry automatically.")
                with st.expander("Technical details"):
                    st.dataframe(result['timeline'], hide_index=True)
                    st.json(public_trace(run['steps']))
        if not proposals:
            st.info("No balance proposals have been saved. Review the findings and any failure explanation above.")
        for proposal in proposals:
            pid = proposal["proposal_id"]
            st.markdown(f"**Proposal {pid} · Run {proposal['run_id']} · {proposal['status']}**")
            st.markdown(proposal["content"])
            with st.expander("Supporting record IDs"):
                for table, ids in proposal["evidence"].get('record_ids', {}).items():
                    st.write(f"{table.replace('_', ' ').title()}: " + ', '.join(map(str, ids)))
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
