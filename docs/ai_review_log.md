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
