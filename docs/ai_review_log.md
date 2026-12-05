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
