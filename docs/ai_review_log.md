# AI review log

## Weekly champion comparison — December 5, 2026

At the user's request, Codex changed the comparison from two 14-day periods
to two 7-day periods of complete UTC days. Updated tool instructions, interface
caption, design, runtime documentation and the existing boundary regression
check. Minimum samples, filters, thresholds, resource limits and human review
are unchanged. Historical traces retain their original comparison dates.


## Readable agent results and safe failures — December 5, 2026

At the user's request, Codex replaced the default raw JSON history with plain
status and failure explanations, dated comparison evidence, candidate tables,
proposal counts and partial-result notices. Technical traces remain available
in a collapsed expander with private model reasoning removed from the display.
The worker now carries only allowlisted provider error categories across its
process boundary; no raw SDK message, provider body or credential is retained.
Historical generic errors cannot be reconstructed. Resource limits, permissions,
manual review and no-automatic-retry behavior are unchanged. All 32 local agent,
queue, display and UI checks passed. No model call or proposal review was made.


## Immediate Run agent startup — December 5, 2026

At the user's request, Codex connected submission to a server-side GitHub
workflow dispatch targeting the saved request ID. Existing queued work can be
started explicitly without resubmission. Startup errors preserve the request
and show a plain-language message. The immediate worker path skips push-time
tests; normal code pushes still run them. Targeted atomic claiming prevents
duplicate dispatches from consuming a different request or restarting ended
work. Resource limits, writer/reviewer permissions and no automatic analysis
retry are unchanged. All 40 local agent/dispatch/queue/UI checks passed.
The hosted connection still requires a repository-scoped Actions credential;
no desktop OAuth token has been copied to Render or committed.


## Oversized agent request repair — December 5, 2026

The user explicitly approved one Run 13 replay and then one bounded hosted
verification. The replay confirmed HTTP 413 / rate_limit_exceeded: 16,227
requested tokens versus an 8,000-token limit. No raw provider body or secret
was printed. Codex added deterministic evidence compaction, tokenizer-based
preflight limits, safe allowance headers and deadline-bounded pacing. The full
evidence remains in the audit trace; truncation and omitted rows are labeled
for the model. No automatic analysis retry, privilege or budget increase was
introduced. All 47 local agent checks passed. An offline reconstruction of
the failed follow-up now estimates 4,456 input tokens plus 2,000 reserved
completion tokens. Main and website publication and the approved real hosted
verification are tracked separately from this offline result.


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


## Complete proposal allowance — December 5, 2026

At the user's explicit request for a full proposal, increased the combined
model/tool allowance from eight to twenty calls. The $1 cost ceiling and
ten-minute investigation deadline remain. The model receives remaining-budget
updates; retrievals stop after six calls or sooner near the budget/deadline,
then the available tool schema focuses on saving and summarizing. With actual
candidates, an unsaved draft triggers the proposal-writing phase within the
same active run; no ended run is automatically retried. Missing balance
evidence requires a complete labeled investigation plan, never invented
numeric changes. Historical runs keep their recorded step allowances.
Champion-focused excerpts retain the matching passage after its context.
All 52 local agent checks passed, including full save/completion and empty-data
stop cases. A hosted proposal-generation run is required for final proof.


### Context-aware proposal completion

The first twenty-step live attempt (Request 12 / Run 17) stopped at the input
preflight guard after six calls. The worker now enters writing immediately
when research context cannot fit, drops repeated same-document/same-term
excerpts from model context only, and uses a smaller labeled excerpt tier
when necessary. After a successful save, the final summary receives the saved
proposal and its tool confirmation instead of all earlier research. Full audit
evidence is retained. Each source excerpt is centered on its own lookup term.
All 55 local checks passed. The website twenty-step controls are already live
on 4981b65; this is a worker-only correction deployed through main.
