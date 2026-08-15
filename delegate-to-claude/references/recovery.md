# Recovery and inspection

## Unexpected result

1. Check whether the outer Codex exec process is still running. Do not equate silence with failure.
2. Inspect `metadata.json`, `stream.jsonl`, `stderr.log`, and any owned-file diff.
3. Find the final structured `result` event. Record subtype, error, stop reason, turns, session ID,
   observed `modelUsage`, usage/cache counters, and permission denials when present.
4. Preserve partial artifacts. Never overwrite a previous attempt.
5. Classify the failure: packet, auth, permission/classifier, tool, refusal, turn/budget limit,
   transport, interruption, or validation.
6. Disposition the artifact before asking for another paid call.

## Resume decision

Resume only when all hold:

- same objective and owned files;
- same trust/permission boundary;
- prior session ID and requested controls are present;
- the partial result is useful and continuation is cheaper than a clean task;
- the user has authorized any additional paid call required by local policy.

Use a new session when the objective, ownership, model, effort, permission mode, or system context
must change. Use a fork only for an intentional alternative reasoning branch.

## Logs

The wrapper stores content-bearing run logs under a private user-level state root, not telemetry.
Metadata excludes prompt text and raw command strings. `inspect` hides final response text unless
`--include-result` is explicit.

For read-only reviews, prefer `materialize RUN_ID --output <exact-path>` over granting Claude write
access. Materialization only accepts a successful, untruncated latest result and refuses to
overwrite an existing path unless `--overwrite` is explicit.

If an attempt's stream was truncated before its final result event, `inspect --include-result` may
show `null` even though sanitized result metadata was captured during execution. Inspect the
attempt's `stream_truncated` flag and retained artifacts; do not launch another call just to recover
formatting.

The MVP refuses to start when its configured state root is already at the preflight threshold. It
does not delete or rotate files and cannot guarantee a hard aggregate cap under concurrent runs.
