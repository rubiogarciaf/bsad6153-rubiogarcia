# Champion Balance Review Agent

Implementation and verification: [agent runtime guide](agent_runtime.md).
The toolset now reads versioned official Riot patch notes and Data Dragon data
from the database; see [source storage and daily checks](riot_sources.md).
The app labels the trigger **Run agent**. Missing, stale or mismatched evidence
still calls for investigation instead of an invented adjustment.

- **The task:** Compare League of Legends champion performance over the latest 7 complete UTC days against the preceding 7 days, investigate potential causes of significant changes, and propose champion-specific balance adjustments for human review.

- **Trigger:** A **Run agent** button in the app.

- **Scope and evidence:** Before a run, configure the game mode, region, rank range, statistics source, minimum match count per champion in each period, and thresholds for changes in win rate and pick rate. Apply the same population filters to both periods. Use official Riot patch notes to verify recent champion, item, and system changes. Report comparison dates, patch boundaries, sample sizes, and source links. Treat performance changes as signals to investigate, not proof that a champion is unbalanced; do not assume every champion should have exactly a 50% win rate.

- **Output:** A prioritized proposal covering up to three champions that meet the configured criteria. For each, include performance evidence, relevant recent Riot balance changes, the suspected cause of the imbalance, and a specific proposed adjustment to an ability or statistic, including a numeric change when evidence supports one. Explain the expected effect, uncertainty, potential side effects, and how the adjustment should be tested. A person accepts, revises, or rejects each proposal before any implementation. If no champion qualifies, report that result; if evidence is insufficient, recommend further investigation rather than inventing an adjustment.

- **Stop conditions:** Maximum **20 agent steps**, **$1 total cost**, and a **10-minute timeout** per run; stop when any limit is reached. A step is one model invocation or external tool call, including follow-up investigations and retries. Enforce the cost budget across all model and paid data calls, and do not start a call whose maximum permitted cost would exceed the remaining budget. Allow at most one retry for a temporary data retrieval failure within the same limits. On failure or a limit being reached, show the reason, available findings, and any incomplete investigations. Do not retry automatically after the run ends.

- **Should this be an agent?** Yes, because the next investigation depends on what the agent finds. After identifying a champion with a substantial performance change, it checks recent Riot balance changes. If the champion was changed, it investigates whether the affected abilities or statistics plausibly explain the results. Otherwise, or if that explanation is insufficient, it examines other possible causes, such as item changes or matchup trends, within the remaining budget. It then uses the evidence to propose a champion-specific adjustment or recommend collecting more data. This conditional investigation justifies an agent rather than a fixed sequence with one LLM call; its role is to propose an adjustment expected to improve balance, with testing and implementation left to human review.

- **Completion policy:** Finish and save one complete champion proposal before exploring more champions. After at most six retrieval calls, use the remaining allowance for writing, saving and summarizing. Proposals include the recommendation, dated evidence and samples, rationale, uncertainty/side effects and a test plan. If a balance adjustment is unsupported, save a clearly labeled further-investigation proposal with specific evidence gaps and acceptance criteria. Empty comparison results still require an honest stop without invented proposals.

## Part B: Agent tables and database roles

Implemented and applied on December 4, 2026. Existing business tables and data
were preserved. The marked `BEGIN AGENT TABLES` / `END AGENT TABLES` block in
`db/schema.sql` was applied to the existing database inside a transaction,
together with the grants from `db/roles.sql`. Do not rerun the entire fresh-database
schema against an existing database.

### Tables and trace format

Both primary keys are `bigint generated always as identity`. Successful identity
inserts need no sequence privileges. `agent_runs.status` defaults to `running`
and permits `running`, `completed`, `failed`, and `stopped`. Its trace is stored
in `steps` as JSONB (default `[]`); record each tool call, arguments, result,
and decision there. Token totals and USD cost default to zero and cannot be
negative. `finished_at` is nullable while a run is active.

`agent_proposals.run_id` is a required foreign key to `agent_runs`. Proposals
have a creation timestamp, required content and JSONB evidence, and a required
status constrained to `pending`, `accepted`, or `rejected`, defaulting to
`pending`. Review timestamp and note start null. Example evidence:

```json
{"record_ids": {"matches": ["NA1_1234567890"], "champions": [1]},
 "tool_calls": [{"tool": "champion_comparison", "arguments": {"champion_id": 1}}]}
```

This illustrates the evidence format; it is not a claim about stored records.

### Role boundary

| Role | Read access | Write access |
| --- | --- | --- |
| `agent_writer` | Five business tables, both agent tables, both Riot source tables, and `sync_runs` when present | INSERT/UPDATE on `agent_runs`; INSERT only on `agent_proposals(run_id, content, evidence)` |
| `app_reader` | Five business tables, both agent tables and both Riot source tables | UPDATE only on `agent_proposals(status, reviewed_at, reviewer_note)` |

The agent cannot supply proposal status, IDs, creation/review timestamps, or a
reviewer note during insertion. Defaults produce a pending proposal, and the
agent has no proposal UPDATE permission. The reviewer cannot change its content
or evidence. Approval only records a review decision; it does not execute a
proposal or grant permission to change game data.

Passwords are set privately in the SQL editor, never in SQL files. Credentials
belong only in the ignored `.env`: `AGENT_DATABASE_URL` authenticates as
`agent_writer`; `APP_DATABASE_URL` authenticates as `app_reader`. The owner URL
is not used as proof of either login.

**Sync-history difference:** This repository and its live database do not have a
`sync_runs` table. Sync reports are Actions artifacts (see `README.md`). Rather
than invent a third table, `db/roles.sql` explicitly grants SELECT to
`agent_writer` if `public.sync_runs` exists and otherwise emits a notice. If that
table is introduced, rerun `db/roles.sql` to apply its SELECT grant.

The role script removes stale table and column grants on these tables, refuses
roles with elevated attributes/memberships/ownership, and verifies effective
write access, including privileges inherited from PUBLIC. Its allowlist includes
only the writes above. No blanket grants on future tables or sequences are used.
The existing `scripts/check_reader.py` now allows exactly the three review
columns while still rejecting other writes.

### Reproduce the permission checks

From the repository root in PowerShell:

```powershell
.venv/Scripts/python.exe scripts/check_agent_permissions.py
```

The verifier checks both `session_user` and `current_user` against the intended
role, then executes each test inside its own `BEGIN` / `ROLLBACK`. Every expected
failure must be PostgreSQL `42501` (insufficient privilege); a foreign-key error,
a read-only transaction error, or an unexpected success fails the test. The
`WHERE false` predicates exercise permission checks without risking existing
rows if a grant regresses. Positive probes also roll back. Identity sequence
values can advance despite rollback, so gaps are expected.

To test just one login, add `--role agent_writer` or `--role app_reader`.

### Schema and grant verification

Observed PostgreSQL results:

```text
Schema and role SQL: passed transaction rehearsal
[('proposal_id', 'YES', 'ALWAYS'), ('run_id', 'YES', 'ALWAYS')]
ROLLBACK (tables and roles from rehearsal discarded)
COMMIT: created agent tables and applied db/roles.sql (no passwords changed)
PASS: roles.sql is repeatable
PASS: effective PUBLIC write access rejected: Unexpected effective UPDATE on agent_proposals.content for app_reader
```

The PUBLIC-grant regression test temporarily granted UPDATE(content) to PUBLIC
inside a transaction, reran the grants' effective-access checks, observed the
exception above, and rolled the transaction back. The existing reader verifier
also passed against the actual `app_reader` login after the new review grants.

Supplemental owner rehearsals confirmed all three agent denials and successful
identity inserts with pending defaults, but those are not authenticated agent
login proof. Both agent tables had zero persisted test rows afterward. Temporary
SET ROLE permission was rolled back; the owner's creator/admin membership kept
its original `admin_option=true, inherit_option=false, set_option=false`.

### Actual-login evidence

Verified on December 5, 2026, through the two private connection strings. Both
`session_user` and `current_user` matched the intended login. All four required
denials returned SQLSTATE `42501`. Every test used a transaction and rolled back.
No owner login or SET ROLE impersonation was used for this evidence.

Command (from the repository root):

```powershell
.venv/Scripts/python.exe scripts/check_agent_permissions.py
```

Captured output is grouped below by check.

```text
AGENT_DATABASE_URL: session_user=agent_writer, current_user=agent_writer
```

#### Agent: DELETE on a data table is denied

```text
BEGIN;
DELETE FROM public.matches WHERE false;
ERROR [42501]: permission denied for table matches
ROLLBACK;
```

#### Agent: approving a proposal is denied

```text
BEGIN;
UPDATE public.agent_proposals SET status = 'accepted' WHERE false;
ERROR [42501]: permission denied for table agent_proposals
ROLLBACK;
```

#### Agent: inserting an accepted proposal is denied

```text
BEGIN;
INSERT INTO public.agent_proposals (run_id, content, evidence, status) VALUES (0, 'Permission probe', '{}'::jsonb, 'accepted');
ERROR [42501]: permission denied for table agent_proposals
ROLLBACK;
```

#### Agent: SELECT on players succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.players;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on champions succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.champions;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on ladder_snapshots succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.ladder_snapshots;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on matches succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.matches;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on participants succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.participants;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on agent_runs succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.agent_runs;
[(True,)]
ROLLBACK;
```

#### Agent: SELECT on agent_proposals succeeds

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.agent_proposals;
[(True,)]
ROLLBACK;
```

```text
sync_runs: absent (sync reports are Actions artifacts); no SELECT test possible.
```

#### Agent: run insert/update and pending proposal insert succeed

```text
BEGIN;
INSERT INTO public.agent_runs (goal) VALUES ('Permission probe') RETURNING run_id;
[(2,)]
UPDATE public.agent_runs SET status = 'completed', finished_at = now(), steps = '[{"tool":"permission_probe"}]'::jsonb, tokens_in = 1, tokens_out = 1, cost_usd = 0 WHERE run_id = 2;
UPDATE 1
INSERT INTO public.agent_proposals (run_id, content, evidence) VALUES (2, 'Permission probe', '{"record_ids":[],"tool_calls":["permission_probe"]}'::jsonb) RETURNING proposal_id, status;
[(2, 'pending')]
ROLLBACK;
APP_DATABASE_URL: session_user=app_reader, current_user=app_reader
```

#### Reviewer: changing proposal content is denied

```text
BEGIN;
UPDATE public.agent_proposals SET content = 'Changed' WHERE false;
ERROR [42501]: permission denied for table agent_proposals
ROLLBACK;
```

#### Reviewer: agent tables are readable

```text
BEGIN;
SELECT count(*) >= 0 AS readable FROM public.agent_runs;
[(True,)]
SELECT count(*) >= 0 AS readable FROM public.agent_proposals;
[(True,)]
ROLLBACK;
```

#### Reviewer: review columns are writable

```text
BEGIN;
UPDATE public.agent_proposals SET status = 'accepted', reviewed_at = now(), reviewer_note = 'Permission probe' WHERE false;
UPDATE 0
ROLLBACK;
```

```text
PASS: all requested permission checks matched; every test rolled back.
```

