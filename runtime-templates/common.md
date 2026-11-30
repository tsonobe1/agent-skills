# Shared pstack execution contract

These execution mappings adapt the bundled Cursor source to this host. Apply
them throughout every playbook and delegated task, including when upstream
wording names another tool, model, PR format, or cleanup command.

## Repository contracts

Read the target repository's AGENTS.md and the guides it routes to before
execution. They own product behavior, scope, commands, verification, PR format,
merge conditions, data protection, and worktree retirement. Use pstack to choose
and run the workflow; call the repository's existing execution tools.

Carry the user's observations, AI assumptions, agreed behavior, and verification
conditions into the work. Reuse accepted decisions. Use the shared
`hypothesis-and-evidence` and `ui-specification` skills where applicable. Resolve
empirical questions with probes; ask about unresolved product or preference
decisions. Follow existing authorization without adding per-step permission gates.

Use `test-case-principles` for test design, `tdd-review` when changing tests,
and `review-standards` for contract and failure-handling review. Interrogate adds
reproduced findings; record relevant unverified risks separately. Repository
test cadence and changed-surface evidence determine which checks apply; docs
alone do not require app or performance checks.

## Execution and authority

External messages, publication, merge, deletion, and shared-branch changes use
the user's actual authorization. A playbook supplies no new authority. Preserve
unrelated edits. Use repository cleanup tools and ownership checks; upstream
force-removal and simulator-wide deletion are replaced by that procedure.

Use repository Issue/PR templates, language, Draft/ready rules and review cycle.
Keep meaningful contract, platform and Why-not comments. Apply cleanup to the
agreed diff; retain explanations until a verified structural replacement covers
their meaning. Existing instruction precedence still applies to every worker.

Pass the absolute path of this runtime.md, poteto-mode/SKILL.md and worker.md
in every delegated brief, with the goal, owned scope, source revision, success
conditions and report. Use a general-purpose delegate with these files when
the host has no named poteto-agent. The parent owns the workflow and reads results.

Use the host's real app/browser/CLI driver or the repository's harness in place
of cursor-team-kit control-ui/control-cli. Report unavailable checks as unverified.
Use existing formatting/lint and a focused diff review when deslop is unavailable.
Use bounded in-task polling for long runs when /loop is unavailable. A missing
tool never becomes a passing check or permission to change another session.

Write user-facing prose with `structured-writing` and report with
`personal-work-report`; use `issue-writing` and `pr-writing` for tracker prose.
Keep evidence in the owning repository's prescribed location.
