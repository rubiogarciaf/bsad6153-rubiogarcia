"""Readable summaries derived from saved execution evidence, without model calls."""
import json
from datetime import date, timedelta


ERROR_MESSAGES = {
    "request_too_large": "The AI service rejected this request because it exceeded its size limit. The analysis is incomplete.",
    "rate_limit": "The AI service reached a usage limit. Try again later.",
    "authentication": "The AI service rejected the configured credentials. The app owner needs to check its configuration.",
    "request_rejected": "The AI service rejected the analysis request. The app owner needs to check model compatibility and request size.",
    "provider_unavailable": "The AI service was temporarily unavailable. Try again later.",
    "connection": "The worker could not connect to the AI service. Try again later.",
    "timeout": "The AI service did not respond in time. The analysis is incomplete.",
    "worker_failed": "An analysis step could not finish. Its exact cause was not recorded.",
}


def readable_run(run):
    steps = run.get("steps") or []
    failed = next((s for s in reversed(steps) if s.get("state") in ("failed", "timed_out")), None)
    ending = next((s.get("reason", "") for s in reversed(steps) if s.get("event") == "run_end"), "")
    status = run.get("status")
    if status == "failed":
        code = (failed or {}).get("result", {}).get("error_code")
        if code in ERROR_MESSAGES:
            summary = ERROR_MESSAGES[code]
        elif failed and failed.get("kind") == "model":
            summary = "The AI service could not complete a response. This older run did not record the specific service error."
        else:
            summary = "The analysis could not finish. " + (ending or "The exact cause was not recorded.")
    elif status == "running":
        summary = ("Waiting briefly for the AI service's token allowance to replenish. Your analysis will continue automatically."
                   if steps and steps[-1].get('event') == 'provider_wait' and steps[-1].get('state') == 'waiting'
                   else "The agent is checking the data and investigating possible balance changes.")
    else:
        summary = ending or "The review ended without a written summary."
    scope, candidates = None, []
    timeline = []
    for step in steps:
        if "step" not in step:
            continue
        args = step.get("arguments") or {}
        kind = step.get("kind")
        tool_labels = {"get_champion_statistics": "Compare champion performance",
                       "get_balance_sources": "Check official Riot sources",
                       "get_dataset_scope": "Check available match data", "get_matchups": "Check champion matchups"}
        model_action = {'writing': 'Write the proposal', 'summary': 'Summarize the review'}.get(step.get('phase'), 'Analyze evidence')
        action = {"model": model_action, "save_proposal": "Save a proposal for your review"}.get(
            kind, tool_labels.get(args.get("name"), "Read evidence"))
        timeline.append({"Step": step["step"], "Action": action, "Outcome": step.get("state", "unknown").replace("_", " ")})
        if kind != "tool" or step.get("state") != "completed":
            continue
        result = step.get("result") or {}
        if result.get("is_error") or args.get("name") != "get_champion_statistics":
            continue
        rows = result.get("result")
        if isinstance(rows, list) and rows and isinstance(rows[0], dict) and rows[0].get("kind") == "scope":
            scope, candidates = rows[0], rows[1:]
    settings = {}
    try:
        settings = json.loads(run.get("goal", "").split(": ", 1)[1])
    except (ValueError, IndexError, TypeError):
        pass
    limit = next((s['max_steps'] for s in steps if type(s.get('max_steps')) is int and 0 < s['max_steps'] <= 1000), 8)
    return dict(summary=summary, scope=scope, candidates=candidates, timeline=timeline, max_steps=limit,
                settings=settings, incomplete=status != "completed")


def public_trace(value):
    """Keep execution evidence while excluding private model reasoning."""
    if isinstance(value, dict):
        return {k: public_trace(v) for k, v in value.items() if k not in {"reasoning", "reasoning_content"}}
    if isinstance(value, list):
        return [public_trace(v) for v in value]
    return value


def candidate_table(rows):
    fields = {"champion": "Champion", "previous_picks": "Earlier period observations",
              "recent_picks": "Later period observations", "previous_win_pct": "Earlier win rate (%)",
              "recent_win_pct": "Later win rate (%)", "win_change_pp": "Win rate change (pp)",
              "pick_change_pp": "Pick share change (pp)"}
    return [{label: (round(float(row[key]), 2) if key.endswith(('_pct', '_pp')) and row.get(key) is not None
                     else row.get(key)) for key, label in fields.items()} for row in rows]


def period_label(start, end):
    try:
        first = date.fromisoformat(str(start)[:10])
        last = date.fromisoformat(str(end)[:10]) - timedelta(days=1)
        return f"{first:%b %d, %Y} – {last:%b %d, %Y}"
    except (ValueError, TypeError):
        return "Dates unavailable"
