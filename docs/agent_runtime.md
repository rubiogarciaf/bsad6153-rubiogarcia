# Champion review agent

Execution now uses the GitHub-only request queue described in
[the hosted-agent guide](hosted_agent.md). The web app submits requests and
displays progress/review; it does not execute the agent. The GitHub CLI entry
point refuses desktop execution.

The existing sidebar sign-in now protects **Champion balance review agent**,
its **Run agent** button, saved run traces, proposals and human reviews. Open
the expander after signing in. Choose the rank range, minimum observations and
percentage-point thresholds. Region (NA), source (stored Riot API sample) and
mode (ranked solo queue, 420) are fixed to the database's collection scope.
Select **Refresh runs and proposals** to load recent history without starting
another run. Accept or Reject requires a note. Decisions do not execute proposals;
the reader login can update only review columns, and only pending rows are updated.

## Implementation plan recorded before coding

Reuse the four Milestone 5 read tools; add a two-period option to the existing
statistics tool; introduce a bounded loop and a single new model-facing write
tool, `save_proposal(content, evidence)`; validate evidence in code through the
agent writer; expose progress and human review behind the existing sign-in; test
resource limits, fabricated evidence, permissions and the interface.

## Runtime and limits

`app/agent.py` reads `docs/agent_design.md` into the agent's instructions. The
Python dispatcher enforces 20 combined model/tool calls, $1 and 600 seconds.
Every attempt is persisted as a `started` step before dispatch, then updated with
arguments, results and outcome. Final findings/stop reasons are an additional
audit event, not a model call. Failed calls, rejected proposals and unknown tool
attempts consume steps. Automatic retries are disabled (zero is within the
design's maximum of one). Nothing automatically restarts a completed run.

Calls run sequentially. Model, read-tool and proposal-save operations use disposable
subprocesses, killed at the remaining run deadline. A 2,000-token completion
limit and conservative input bound (serialized UTF-8 bytes plus 4,096 framing
tokens) reserve a maximum model cost before dispatch. Input above 100,000 bound
tokens is refused. Both token prices must be finite, nonnegative and configured
for `GROQ_MODEL`; there is no unpriced/unknown-cost mode for the agent. Current
database tools have no metered provider charge. Any future paid tool must add a
maximum-cost reservation before it can be exposed to this loop.

Provider usage replaces a successful call's reservation. Missing usage, failures
and timeouts retain the full reservation, so `cost_usd` is conservative accounted
cost rather than necessarily an invoice total. A local timeout cannot cancel
provider work already in progress; its full token allowance remains reserved.
No further investigation starts after a limit. Database audit/finalization writes
have their own bounded connection/statement timeouts and can finish after the
investigation deadline. If the process is killed or audit storage becomes
unavailable, its last persisted `started` step may remain on a `running` row;
there is no background recovery service or automatic retry. Inspect that trace
before manually starting another run. The sign-in is the existing shared owner/
instructor password; it does not establish individual reviewer identities.

## Comparison scope and evidence

The comparison option uses the latest 7 complete **UTC** days and preceding 7
days. A participant qualifies through a ladder snapshot in the 24 hours after
the game, with the same rank filter in both periods. `EXISTS` avoids multiplying
observations when multiple snapshots match. Counts are selected-player
observations, not a census, and pick share is the share of these observations.
Each candidate must meet the minimum in both periods and at least one change
threshold. Up to 19 candidates are returned, sorted by absolute win-rate change;
the agent may save at most three proposals. Results include IDs, sample sizes,
rates, period boundaries, observed patch coverage and sample match IDs.
Coverage counts describe all stored games, not the filtered participant cohort.
The first/last stored game for a patch is not an official patch release boundary.

The tools now read stored official Riot patch notes and Data Dragon snapshots
through `get_balance_sources`; see [storage and daily checks](riot_sources.md).
The agent must verify relevant versions, dates, modes and source freshness.
Missing coverage must be reported as insufficient evidence. A zero-candidate
result does not establish that the game's champions are balanced. Patch notes
document changes but do not establish the cause of observed performance shifts.

`save_proposal` accepts evidence in this shape:

```json
{"record_ids": {"champions": [1], "matches": ["NA1_1234567890"]}}
```

These are format examples, not claims that the IDs exist. At least one ID is
required. Only public match, champion and `riot_documents` IDs are supported; unsupported tables,
empty lists, malformed IDs and any missing record cause rejection. Each ID is
looked up with bound parameters against fixed tables in the same repeatable-read
transaction as insertion. Match IDs appearing in prose must also appear in the
structured evidence. The loop logs rejected attempts. Inserted proposals always
use database defaults for pending status and timestamps; model arguments cannot
set review fields. ID existence establishes referential evidence only; human
review still needs to assess relevance, causation and the proposal's claims.

## Configuration and verification

The six reader/writer/model/pricing settings are stored as encrypted GitHub
repository secrets. The existing reader/password settings protect the Render
app. The additive `agent_requests` table and narrow submission/status grants
were applied through the manual GitHub setup job. Runtime checks actual login
and effective identities and never falls back to the loader/owner URL.

Use the **Champion balance agent** Actions workflow for tests and worker runs.
On the deployed website, sign in and press **Run agent** to save a request and
immediately dispatch the worker. This requires the server-only GitHub connection
described in `hosted_agent.md`. The worker targets the request ID and claims it
only if still queued, so duplicate dispatches cannot restart ended requests or
consume a different pending request. A scheduled check remains a fallback.
Progress refreshes every ten seconds while the signed-in history area is open.
Nothing needs to execute on the user's computer.

## Verification observed December 5, 2026

- 45 relevant offline tests passed: agent (13), agent UI (3), existing sign-in/
  dashboard boundary (14), statistics tools (7), existing chatbot loop (8).
- Actual-login permission checks passed for both roles, including the four
  expected PostgreSQL 42501 denials. All permission probes rolled back.
- The live comparison returned zero candidates for November 7 through December
  5, 2026 (exclusive, UTC) at the default thresholds. Configured prices were
  present. This result is a coverage-limited observation, not a balance verdict.
- The live runtime rehearsal accepted existing champion evidence, rejected a
  fabricated match ID, and successfully inserted a pending proposal through
  `Store.save_proposal`. The transaction rolled back; no probe rows persisted.
- Initial model tests were blocked pending explicit authorization. After the
  user approved the exact secrets transfer and one bounded real test, GitHub
  run 47492442645 passed setup and the model test: request 1 / run 5 completed
  in five calls at $0.00284993 accounted model cost. All 52 hosted agent, queue,
  tool and UI tests passed. The queue worker is enabled.

Subsequent source integration added stored official Riot evidence and daily
refreshes as described in `riot_sources.md`. The 57 relevant offline tests passed
(the original 45 plus 11 source tests and one source-citation test). The final
repeat refresh checked 12 endpoints: all 12 were unchanged, reusing stored
snapshots. Source permission/evidence probes passed using both real logins.


## Readable results and failure diagnostics

Run history opens the newest result with a plain-language summary, scope,
comparison dates, candidate table, saved proposal count and partial-result
warning when incomplete. JSON is available only under Technical details;
private model reasoning is omitted from that display. Old generic model
failures are explicitly described as having an unrecorded specific cause.
Future subprocess failures return an allowlisted category (rate limit,
authentication, rejected request, unavailable provider, connection, timeout
or unknown worker failure), without raw provider error text. No automatic
retry is added and failed calls retain their conservative cost reservation.


## Provider request limits and pacing

A user-approved replay of the failed Run 13 follow-up confirmed HTTP 413: the
provider counted 16,227 tokens against an 8,000-token allowance. The agent now
uses the GPT-OSS tokenizer to bound each model input to 5,000 estimated tokens
(including a framing margin), leaving 2,000 completion tokens and extra headroom.
Exact evidence excerpts are selected deterministically; candidate/document
omissions and excerpt truncation are labeled. Full tool results stay in the
audit trace and UI. Champions already under investigation remain prioritized.
If the input still cannot fit, the agent stops before sending it.

The worker reads only numeric token-allowance headers and waits for their reset
when needed, within the original ten-minute deadline. Waits appear in history
and are split into intervals no longer than five seconds. Missing headers use
a conservative local allowance based on actual usage. HTTP calls have no
automatic retries; the recorded step-limit and $1 gates still apply. Response-only model
reasoning is omitted from subsequent messages. Provider bodies stay private;
HTTP 413 has a distinct readable error. The tokenizer is pinned and warmed in
the GitHub environment before the investigation starts.


### Hosted request-limit verification

GitHub verification 47541742554 processed approved Request 10 as Run 15.
All four model calls completed: actual input token counts were 1,874, 2,707,
3,647 and 3,942; preflight estimates were 2,457, 3,408, 4,471 and 4,886.
The worker waited 32 and 27 seconds for allowance resets. No request-size
rejection occurred. Accounted cost was $0.004373. The run stopped at the
existing eight-call cap before saving a proposal, so this verifies the
request-size repair, not completed balance recommendations. No second
verification run or automatic retry was submitted. All 76 hosted checks
passed (47 agent, 7 statistics, 14 app boundary and 8 chatbot checks).

Worker source: 7301690; website source: f02cb02. After automatic approval
review rejected a deployment as redundant, list_deploys and list_events
showed no deployment for the release push. The user explicitly authorized
one manual website deployment. Render deployment dep-dca3m2u8bjmc738r2pe0
then reached live on f02cb02. The token and all other service secrets were
preserved. Website health returned HTTP 200 / ok.
