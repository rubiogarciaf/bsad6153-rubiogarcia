"""Server-side startup of one queued request; no model or database write access."""
import os
import requests
from app.agent import connection


DISPATCH_URL = "https://api.github.com/repos/rubiogarciaf/bsad6153-rubiogarcia/actions/workflows/agent.yml/dispatches"


class WorkerStartError(RuntimeError):
    pass


def start_worker(request_id):
    if type(request_id) is not int or request_id <= 0:
        raise ValueError("Invalid request ID")
    # Recheck the saved state before dispatching; never restart an ended request.
    with connection('app_reader') as conn:
        conn.execute('set transaction read only')
        row = conn.execute('select status from public.agent_requests where request_id=%s', (request_id,)).fetchone()
    if not row or row['status'] != 'queued':
        raise WorkerStartError("This request is no longer waiting to start. Refresh its progress.")
    token = os.getenv('AGENT_GITHUB_TOKEN', '').strip()
    if not token:
        raise WorkerStartError("Your request is saved, but immediate startup is not connected to GitHub yet. The app owner must finish the one-time connection.")
    try:
        response = requests.post(DISPATCH_URL,
            headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                     'X-GitHub-Api-Version': '2026-03-10'},
            json={'ref': 'main', 'inputs': {'start_now': True, 'request_id': str(request_id),
                                          'setup': False, 'smoke': False}},
            timeout=15, allow_redirects=False)
    except requests.RequestException:
        raise WorkerStartError("Your request is saved, but GitHub did not confirm startup. Refresh progress before trying Start saved request again.") from None
    if response.status_code not in (200, 204):
        if response.status_code in (401, 403, 404):
            message = "GitHub could not authorize startup. The app owner must check the worker connection and token permissions."
        elif response.status_code == 422:
            message = "GitHub rejected the startup settings. The app owner must check the deployed worker configuration."
        else:
            message = "GitHub could not start the worker right now. Refresh progress before trying again."
        raise WorkerStartError("Your request is saved. " + message)
