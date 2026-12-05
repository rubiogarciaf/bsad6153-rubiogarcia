# Hosted agent and human review

Configured and verified December 5, 2026. The repository secrets are configured,
the additive queue migration is applied, and `AGENT_ENABLED=true`. The approved
GitHub smoke run completed request 1 / run 5 in five calls at $0.00284993
accounted model cost. Its 52 offline agent, queue, tool and UI tests also passed.
Verification: [GitHub Actions run 47492442645](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/runs/47492442645).

The signed-in web app submits to `agent_requests`; **GitHub Actions alone executes
the agent**. No desktop scheduler or local model run is needed. The app never
receives the agent writer credential or a GitHub dispatch/publishing token.

1. Open League Lens, sign in with the existing instructor password and expand
   **Champion balance review agent**.
2. Choose scope thresholds and press **Run agent**. One queued/running request is
   allowed globally, with a five-minute cooldown between submissions.
3. The **Champion balance agent** Actions workflow checks the queue every five
   minutes. GitHub can delay scheduled starts; use its **Run workflow** button
   for an immediate check of an already queued request.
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
