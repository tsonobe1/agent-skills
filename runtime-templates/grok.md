# Grok host mapping

Use Grok Build's spawn_subagent with prompt, description, run_in_background,
and task-owned cwd or worktree isolation as supported. Retrieve results with
get_command_or_subagent_output. Use send_subagent_message only when exposed.
The default agent is general-purpose; pass the bundled agent role file plus
the absolute poteto-mode and worker paths in its prompt instead of requesting
an unregistered Cursor agent type.

Use models this host explicitly exposes; otherwise inherit the parent model.
Record unavailable vendors rather than fabricating cross-vendor verification.
Read ~/.grok/pstack-models.md when present; setup-pstack stores confirmed role
choices there instead of the upstream Cursor rules path. Do not change host
permissions or global instructions.

Map checklist, questions, shell and file operations to the actual host tools.
Cursor cloud, /loop, automations and transcript directories require an available
host equivalent; otherwise use bounded task-local polling and the repository's
real-app harness, reporting missing capabilities. Read delegated role files from
the paths in the brief rather than searching Cursor's plugin cache.
