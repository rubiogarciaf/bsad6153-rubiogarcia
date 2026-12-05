# Stored Riot balance sources

Implemented and applied December 5, 2026. The database now stores the authorized
Data Dragon champion/item JSON and official League of Legends patch notes.
Existing match, participant, champion and player records were preserved.

## Storage and checks

`public.riot_documents` holds validated, versioned snapshots: public source URL,
kind, version/patch label, canonical-content SHA-256, JSONB payload, retrieval
time and HTTP cache validators. Champion/item payloads retain the complete source
JSON. Patch-note payloads contain visible article text, publication metadata when
available and scope caveats. Only the patch-note container is extracted; rotating
related-article cards and scripts are excluded. A changed payload gets a new ID;
existing snapshots are not overwritten. Identical URL/content pairs reuse an ID.

`public.riot_source_checks` records each attempt, including changed, unchanged,
HTTP-not-modified and failed retrieval/validation outcomes. A failure preserves
the last good snapshot and marks the current source check as failed. Failed
initial validation checks remain visible in the audit history after fixes.
The initial import correctly exposed source edge cases: legacy version labels,
unnamed item placeholders and index links without trailing slashes. These are
now handled explicitly without treating placeholders as usable items.

The importer checks the official versions list and patch-note index. It stores
champion/item data for the latest three supported versions, plus the supplied
`16.23.1` if it falls outside that set. It checks the latest four linked official
patch articles, plus supplied Patch 26.23 if necessary, capped at five articles.
Older downloaded revisions remain in the database. This is bounded recent
coverage, not a full historical archive. New versions are discovered automatically.

Validation checks required structure, matching reference versions, IDs/names,
nonempty datasets, matching article patch titles and a usable article body.
Requests are restricted to exact public Riot URL patterns, with TLS, no redirects,
request/time/response-size limits and no API key or model calls. The refresh is
capped at 16 requests and a five-minute processing budget, with HTTP timeouts.
Concurrent refreshes use a database advisory lock. Each source commits separately
so a failed source cannot erase successful checks of other sources.

## Agent access

The agent and chatbot now have `get_balance_sources(document_id, term, limit)`.
It reads stored metadata, check times and bounded relevant excerpts through
`app_reader`; it cannot fetch arbitrary pages or write sources. The agent can
cite `evidence.record_ids.riot_documents`. Proposal-saving code checks every
cited source ID against the database, alongside champion/match IDs, before insert.
The signed-in agent panel includes **Check stored Riot sources**.

Both `app_reader` and `agent_writer` have SELECT only on the new tables. The
existing private loader connection performs ingestion. Source freshness is
reported separately from document creation; a failed latest check or a last
successful check older than 48 hours sets `recently_verified=false`. Historical
revisions also carry that flag. A fresh retrieval does not establish that the
article's version, game mode or rollout date matches a performance comparison.
Data Dragon `16.23.1` and public label `26.23` use different numbering conventions;
the tool does not silently map arbitrary versions by their minor number.

## Periodic operation

All recurring execution uses **GitHub-hosted Actions runners**. The previous
device-based Codex automation has been deleted. No local scheduler is required.

`.github/workflows/riot-sources.yml` checks daily at **09:32 UTC**, independently
of match collection: **3:32 a.m. CST / 4:32 a.m. CDT** in America/Chicago. It also
runs after changes to source-refresh code on `main`. GitHub can delay scheduled
starts. It uses the existing repository `DATABASE_URL` secret and lightweight
ingestion dependencies; no Riot API key or model-provider credential is needed.
The source tables have already been created in the configured database; the
recurring workflow never applies migrations or changes business records.

For an immediate refresh, open **Actions → Daily Riot reference and patch checks
→ Run workflow**, selecting `main`. Each run installs dependencies, executes the
offline source-validation tests, refreshes public Riot sources and uploads the
aggregate report as a 14-day Actions artifact. Every source attempt is also
recorded in the database. A database advisory lock prevents overlapping refreshes.
The command runs only on the GitHub runner; nothing needs to execute on your
computer. It does not run the model agent or create proposals.

## Setup and verification

The additive migration is `db/riot_sources.sql`. It has already been applied to
the configured database. Do not rerun the fresh-database schema. For a separate
database, `scripts/setup_riot_sources.py` rehearses and rolls back by default;
`--apply` commits. It refuses to recreate existing source tables.

The initial successful import checked 12 sources and stored three champion/item
versions (`16.21.1`, `16.22.1`, `16.23.1`) and four patch articles (`26.20`–`26.23`),
along with both discovery indexes. Actual-login checks verified source reads,
42501 write denials for both app roles, valid source-ID acceptance and fabricated
source-ID rejection. All permission/evidence probes rolled back. No model-provider
run or website deployment was performed.

The Actions job runs `python -m unittest discover -s tests -p test_riot_sources.py`
before it receives the database secret. Check its job log and report artifact
for validation and refresh results. Secrets are available only to the refresh step.
