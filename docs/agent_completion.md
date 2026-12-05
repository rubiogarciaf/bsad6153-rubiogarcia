# Agent delivery and completion report

Prepared December 5, 2026.

**The four requested engineering requirements are implemented and deployed.**
The agent runs on GitHub Actions; the existing Render website provides sign-in,
request submission, progress and human review. The approved real test completed
successfully. This establishes a working implementation, not yet evidence that
its balance recommendations improve decisions or satisfy every course milestone.

## What was delivered against the original request

| Requested requirement | Delivered behavior | Verification |
|---|---|---|
| Read the design, reuse Milestone 5 tools, plan before coding; add `save_proposal(content, evidence)` through `agent_writer` | The implementation plan was shared before code changes. The runner reads the task portion of `agent_design.md`, reuses the fixed read-only tool dispatcher, and exposes one proposal-write tool. | Agent/tool tests; actual GitHub model run. |
| Enforce step, cost and time limits in code; append each step to `agent_runs.steps` | Eight combined model/tool calls, a $1 configured model-cost budget and a ten-minute investigation deadline. Each attempt is saved before execution, followed by its result/state. Final findings or stop reasons are retained. | Tests for step exhaustion, budget refusal, timeout, missing usage and durable trace; saved live run visible through the reader login. |
| Reject fabricated evidence in code and log the rejection | Fixed, parameterized database lookups check every structured match, champion and Riot-document ID before proposal insertion in the same transaction. Invalid IDs reject the save; the loop records the rejection in its trace. | Offline rejection tests and live, rolled-back evidence probes. |
| Behind sign-in, provide Run agent, progress, proposals/evidence and Accept/Reject with a note | Run agent submits a queue request. Progress refreshes while the signed-in history area is open. Pending proposals show content/evidence. Accept/Reject requires a note and updates only review fields. | Hosted Streamlit form/authentication tests; real database permission tests; deployed service health. |

The live test produced **zero proposals**. Consequently, an actual generated
proposal has not yet been accepted/rejected by a person. The review controls
were exercised with test fixtures, and database review permissions were tested
with rolled-back probes. No human review decision was made on the user's behalf.

## How it works

```mermaid
flowchart LR
    U[Signed-in owner or instructor] --> W[Streamlit app on Render]
    W -->|Submit settings| Q[agent_requests queue]
    G[GitHub Actions: check every five minutes] -->|Claim one request| Q
    G --> A[Bounded agent]
    A -->|Read-only tools| D[Business data and stored Riot sources]
    A -->|Validate IDs, then save| P[Pending proposals and run traces]
    P --> W
    W -->|Accept or Reject with note| P
    S[Daily GitHub source refresh] --> D
```

The website's request/review path does not execute the agent or require a GitHub
publishing token. Its reader login can insert only request UUID/settings and update proposal review
columns. The GitHub worker uses the separate `agent_writer` login for run traces,
pending proposal inserts and narrowly scoped queue status/link updates. Neither
app role gains permission to modify the five business tables or Riot snapshots.
Among the new workflows, the owner/loader credential is supplied only to the
source loader and explicit queue setup step, never to the model worker. The
existing match collector continues using its separately configured loader credential.

One request may be queued/running globally. Application submission enforces a
five-minute cooldown. The worker claims atomically, runs sequentially and never
automatically retries an ended request. Cleanup and stale-request handling keep
an interrupted worker from permanently occupying the queue slot.

## Database and source work

The existing five business tables, `agent_runs`, `agent_proposals` and role
credentials were reused. Existing business data was preserved. Three additive
tables were introduced:

- `riot_documents`: versioned champion/item JSON and extracted official patch-note
  bodies, with public source URLs, version labels, content hashes and retrieval metadata.
- `riot_source_checks`: successful, unchanged and failed check history. Failed
  downloads/validation preserve the last good snapshot.
- `agent_requests`: request settings, queue state, timestamps and the resulting run ID.

The importer stores the latest three supported Data Dragon versions plus supplied
`16.23.1` when needed. It checks four recent official patch articles plus supplied
Patch 26.23 when needed, capped at five articles. The verified initial reference
set contained three versions and four articles, plus both discovery indexes:
**12 endpoints checked successfully**. Historical revisions remain stored.

Validation handles Riot's legacy version labels and unnamed item placeholders.
Patch extraction excludes scripts and rotating related-article cards. A repeat
check of unchanged article bodies reused all 12 snapshots instead of duplicating
them. Freshness and failed checks are exposed to the agent and signed-in app.

The existing champion-statistics tool gained a comparison of the latest 14
complete UTC days with the preceding 14 days. The population filter is applied
consistently to both periods. `get_balance_sources` supplies stored official-source
metadata and bounded excerpts; source document IDs can be cited in proposals.

## Hosting, schedules and credentials

| Component | Where it runs | Trigger |
|---|---|---|
| Website, request submission and review | Existing Render service | Visitor opens/signs in to the app |
| Agent worker | GitHub-hosted Actions runner | Queue check every five minutes, or manual Run workflow |
| Riot reference/patch refresh | GitHub-hosted Actions runner | Daily at 09:32 UTC, relevant code pushes, or manual Run workflow |
| Agent/UI tests | GitHub Actions | Relevant main-branch pushes and manual agent workflow runs |
| Deployed health, role and citation verification | GitHub Actions | Manual verification workflow |

The device-based Codex automation was deleted. No local scheduler, ingestion job,
test execution or model run is needed for operation. Subsequent execution checks
were performed on GitHub runners, in accordance with the hosting requirement.

After explicit approval, six existing settings were transferred privately into
encrypted GitHub repository secrets: the app reader URL, agent writer URL,
Groq key/model, and two model token prices. Values were not printed or committed.
The queue migration was applied from GitHub and `AGENT_ENABLED=true` was set.

The worker/source workflows use `main`. The website uses
`release/league-lens-2026-11-24`. The reviewed interface release is commit
`b7e0e23197b74097c426666329b92ae9e36f1caf`; Render reported it live. Render did not
create the advertised automatic deployment, so the release was explicitly
triggered after confirming no duplicate deployment was queued.

At report time the worker workflow is active and enabled, but **no autonomous
`schedule`-triggered agent run has yet appeared in the queried Actions history**.
The real manual workflow run proved submission, claiming and execution. A first
scheduled pickup remains an operational confirmation; GitHub can delay schedules.

## Measured verification

| Check | Observed result | Evidence |
|---|---|---|
| Agent, queue, tools and sign-in/review UI tests | 52 passed on GitHub | [Hosted test/model run](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/runs/47492442645) |
| Real request → worker → saved trace | Request 1 / run 5 completed in five combined calls; $0.00284993 accounted model cost | Same hosted test/model run |
| Initial hosted source refresh | 11 source-validation tests passed; 12 checks succeeded | [Source workflow](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/runs/47491112356) |
| Deployed app health | HTTP 200, body `ok` | [Final verification](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/runs/47493299552) |
| Reader sees saved run | Completed request/run, five calls, stored rounded cost $0.002850; zero proposals | Same final verification |
| Role boundaries and invalid source citations | Expected permission denials and fabricated-ID rejection passed; probes rolled back | Same final verification |

The 52 tests and 11 source tests are separate suites, not a claim that one job
executed 63 tests. The real test did not consume the full limits. Limit-exhaustion
behavior was tested with controlled simulated responses/timeouts, rather than
spending $1 or deliberately waiting ten minutes.

## What remains limited or unproven

- The deployment supports the stored NA ranked-solo, high-tier sample. Mode,
  region and statistics source are fixed to that dataset; rank/thresholds are
  selectable. It does not supply arbitrary regions, ranks or complete population coverage.
- The comparison uses complete UTC days and selected-player observations.
  Missing coverage must not be interpreted as evidence that champions are balanced.
- Data Dragon build labels and public patch labels differ. Retrieval and ID
  existence do not establish the correct patch mapping, game-mode relevance,
  causal explanation or validity of a proposed numeric adjustment.
- Source excerpts can omit context. An excerpt's freshness is separate from its
  relevance to the requested historical period. A person must assess the actual evidence.
- The $1 control uses configured model prices and conservative reservations;
  hosting/database/GitHub charges are outside that model budget. Queue waiting
  and bounded audit/finalization work are outside the ten-minute investigation deadline.
- The existing shared password does not identify individual reviewers. The UI
  supports decisions and notes; it does not provide a dedicated proposal-revision editor.
- Useful balance recommendations, a qualifying live proposal, a real human review,
  and a first scheduled pickup remain to be demonstrated. No decision-quality
  improvement, causal correctness or production reliability benchmark is claimed.

## Completion statement and next human steps

**Implementation/deployment scope: complete.** This includes the original four
requirements, stored official Riot evidence and GitHub-hosted execution.
**Acceptance/domain evaluation: still needs human use and evidence.** This report
does not certify the whole course milestone, a user study, evaluation benchmark,
reflection, or any submission items not requested in this chat.

Open [League Lens](https://league-lens.onrender.com), sign in, expand **Champion
balance review agent**, then use **Refresh runs and proposals** to inspect run 5.
Use **Run agent** for a new request and allow for GitHub scheduling delay. Review
any future qualifying proposals with their evidence before deciding. Inspect the
first scheduled worker run when it appears in
[Actions](https://github.com/rubiogarciaf/bsad6153-rubiogarcia/actions/workflows/agent.yml).

For day-to-day operation see [hosted_agent.md](hosted_agent.md); for enforcement
details see [agent_runtime.md](agent_runtime.md); for source storage/refresh see
[riot_sources.md](riot_sources.md).
