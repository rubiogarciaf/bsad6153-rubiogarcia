# Hosted agent and human review

Configured and verified December 5, 2026. The repository secrets are configured,
the additive queue migration is applied, and `AGENT_ENABLED=true`. The approved
GitHub smoke run completed request 1 / run 5 in five calls at $0.00284993
accounted model cost. Its 52 offline agent, queue, tool and UI tests also passed.
Verification: [GitHub Actions run 47492442645](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/runs/47492442645).

The signed-in web app submits to `agent_requests`; **GitHub Actions alone executes
the agent**. No desktop scheduler or local model run is needed. The app never
receives the agent writer credential. Immediate startup uses a server-only
`AGENT_GITHUB_TOKEN`, restricted to this repository with Actions write permission.
It is never sent to the model, browser, queue records or traces.

1. Open League Lens, sign in with the existing instructor password and expand
   **Champion balance review agent**.
2. Choose scope thresholds and press **Run agent**. One queued/running request is
   allowed globally, with a five-minute cooldown between submissions.
3. The app immediately dispatches **Champion balance agent** on `main`,
   targeting only the saved request ID. GitHub then allocates a runner. The
   immediate path skips the test suite already run on code pushes. A scheduled
   queue check remains a fallback. If startup fails, the app explains why and
   offers **Start saved request**, which never creates a duplicate request.
4. The signed-in progress area refreshes every ten seconds while open. It shows
   queued/running/finished request status, run IDs, accounted cost and saved steps.
5. Review pending proposals and their source IDs/links. **Accept** and **Reject**
   require a note. These decisions only update review fields; they execute no
   balance changes.

The worker retains eight combined model/tool calls, a $1 maximum permitted model
cost and a ten-minute investigation deadline. Failures/timeouts preserve reserved
cost. Every attempted call is recorded before dispatch. Source IDs are checked in
the proposal-insertion transaction. The queue worker claims atomically and does
not automatically retry ended requests. If a GitHub runner is killed, finalization
marks its active request failed; a later poll expires an unfinalized running
request after 25 minutes. Existing findings/proposals remain available for review.

## One-time GitHub setup

Configure encrypted repository secrets `APP_DATABASE_URL`, `AGENT_DATABASE_URL`,
`GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_PRICE_INPUT_PER_MTOK` and
`GROQ_PRICE_OUTPUT_PER_MTOK`. The existing `DATABASE_URL` is used only by the
manual setup step to apply `db/agent_queue.sql`; it is never supplied to the model
worker. Keep the existing reader/password settings on the Render web service.

The setup extends the app role narrowly: INSERT only on queue `request_key` and
`settings`; the writer can update only queue status/link/timestamps/failure fields.
Neither gains business-data writes or extra proposal review privileges. The
queue is a separate table; no existing business/agent tables are recreated.

Run **Champion balance agent → Run workflow** on `main` with `setup=true` and
`smoke=true` to apply the queue and perform one real bounded model run using
the same submission/claim paths as the app. Tests run on GitHub without secrets
before setup/execution. After successful verification, set the repository Actions
variable `AGENT_ENABLED=true`. Until then, scheduled model-worker execution is
disabled. The daily source-refresh workflow remains independent.

The UI is deployed from `release/league-lens-2026-11-24` on Render. Publish only
the reviewed app/tool/query/config changes to that branch after the hosted tests
pass. For this release Render advertised auto-deploy but created no deployment
after the branch update; an explicit deploy was started after confirming no
deployment was queued. Check actual deployment history rather than assuming
the auto-deploy setting establishes a live release.


## One-time immediate-start connection

Create a fine-grained GitHub personal access token with access only to
`rubiogarciaf/bsad6153-rubiogarcia` and repository **Actions: read and write**
(the required Metadata read permission is automatic). Set an expiration and
rotate before it expires. In the league-lens Render service, add the value as
`AGENT_GITHUB_TOKEN` under Environment, then Save and deploy. Keep it out of
chat, source files and logs. `sync: false` documents the secret name but does
not populate it on an existing service. No other environment variables need
to be replaced. A desktop GitHub login is not a hosted-app connection.

Reference: https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event
