# Claude task packet

Use this positive contract. Omit optional controls only deliberately.

```markdown
# Task: <bounded title>

Invoke `$delegate-triage` before creating descendants. You are not alone in the codebase; never
revert others' work.

## Objective
<one testable outcome>

## Non-goals
<explicit exclusions>

## Ownership
- working directory: <path>
- owned files/artifact: <exact paths>
- allowed writes: <scope>
- forbidden paths/effects: <scope>
- isolation: read-only | exclusive checkout | dedicated worktree

## Route and permissions
- task class / route or W-ID: <value>
- requested model / effort: <value>
- permission mode: plan | acceptEdits | auto | dontAsk | manual
- execution profile: readonly-review | custom direct-write route
- allowed/denied tools: <value>
- descendants: forbidden | bounded definition
- max turns / API budget if applicable: <value>

## Required sources
<ordered files and commands>

## Output and verification
- artifact or expected edits: <paths>
- authoritative artifact owner: delegate | root
- output transport: structured stream | orchestrator-materialized artifact | exact-path worker write
- integration mode: verbatim artifact + root delta ledger | named root synthesis
- commands: <deterministic checks>
- return: status, files, changes/findings, assumptions, verification, risks

## Escalation
If blocked, preserve partial work and return `BLOCKED: <what> | NEED: <input> | TRIED: <steps>`.
Do not retry, broaden permissions, switch model/mode, or spend on a follow-up call.
```

Before launch, state planned and requested route separately. Afterward, derive observed model and
termination only from structured output. The orchestrator owns integration and disposition.
