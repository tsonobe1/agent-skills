# Claude host mapping

Use Claude Code's available Agent/Task tool with a general-purpose agent and
the bundled agents/poteto-agent.md or agents/comment-sicko.md as its role brief.
Pass the absolute installed skill and worker paths in the prompt. Map checklist
and question operations to the host's available tools. These shared skills are
installed directly. Use the name shown by the host's skill catalog, with a
pstack namespace when the host supplies one.

Use only models accepted by this Claude session, otherwise inherit its model.
Do not treat a Claude-only panel as cross-vendor verification. Read
~/.claude/pstack-models.md when present; setup-pstack stores confirmed role
choices there instead of the upstream Cursor rule path. It does not change
permissions or global CLAUDE.md.

Cursor cloud Projects, automations and /loop exist only when this host actually
exposes an equivalent. Keep unavailable lanes visible and use the repository's
real-app harness. Resolve transcripts only within the current task's authorized
record. Read delegated role files by the path passed by the parent, not from a
Cursor plugin-cache search.
