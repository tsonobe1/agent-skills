#!/usr/bin/env python3
"""Publish managed local and adapted pstack skills to each configured host."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("codex", "claude", "grok")


def write_atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == data:
        path.chmod(mode)
        return
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pstack-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def verify_source():
    source = ROOT / "vendor/pstack"
    recorded = json.loads((ROOT / "pstack-source.json").read_text())["files"]
    actual = {}
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError("Upstream source contains a symlink: " + str(path))
        if path.is_file():
            actual[str(path.relative_to(source))] = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != recorded:
        changed = sorted(name for name in actual.keys() | recorded.keys()
                         if actual.get(name) != recorded.get(name))
        raise ValueError("Unrecorded pstack source change: " + ", ".join(changed))
    if not (source / "skills/poteto-mode/SKILL.md").is_file():
        raise ValueError("pstack entry point is missing")
    return source


def with_adapter(text, relative_path, router=False):
    match = re.match(r"\A---\n.*?\n---\n", text, re.DOTALL)
    prefix, body = (text[:match.end()], text[match.end():]) if match else ("", text)
    prefix = re.sub(r"^model:.*\n", "", prefix, flags=re.MULTILINE)
    if router:
        prefix = re.sub(r"^disable-model-invocation:.*\n", "", prefix, flags=re.MULTILINE)
        description = "Default pstack workflow for development, investigation, design, fixes, verification, PR work and resuming tasks."
        prefix = re.sub(r"^description:.*\n", "description: " + json.dumps(description) + "\n",
                        prefix, flags=re.MULTILINE)
    return (prefix + "\nRead [the host execution contract](" + relative_path +
            ") before following this file. Its host mappings and repository contracts "
            "apply to every step and delegate below.\n\n" + body.lstrip("\n"))


def generate(source, host):
    output = ROOT / ".generated/pstack" / host
    files = {}
    for original in source.rglob("*"):
        if not original.is_file():
            continue
        relative = original.relative_to(source)
        data = original.read_bytes()
        if original.suffix == ".md":
            data = data.replace(b"~/.cursor/rules/pstack-models.mdc",
                                ("~/." + host + "/pstack-models.md").encode())
        if original.name == "SKILL.md" and relative.parts[0] == "skills":
            data = with_adapter(data.decode(), "../../runtime.md",
                                relative.parts[1] == "poteto-mode").encode()
            rule = ROOT / "runtime-templates" / host / (relative.parts[1] + ".md")
            if rule.is_file():
                data = data.rstrip() + b"\n\n## Additional instructions\n\n" + rule.read_bytes()
        elif relative.as_posix() == "skills/poteto-mode/worker.md":
            data = with_adapter(data.decode(), "../../runtime.md").encode()
        elif relative.parts[0] == "agents" and original.suffix == ".md":
            data = with_adapter(data.decode(), "../runtime.md").encode()
        destination = output / relative
        mode = 0o755 if data.startswith(b"#!") or original.stat().st_mode & 0o111 else 0o644
        files[destination] = (data, mode)
    common = (ROOT / "runtime-templates/common.md").read_text()
    mapping = (ROOT / "runtime-templates" / (host + ".md")).read_text()
    files[output / "runtime.md"] = ((mapping + "\n" + common).encode(), 0o644)
    skills = {path.parent.name: output / "skills" / path.parent.name
              for path in (source / "skills").glob("*/SKILL.md")}
    if host == "codex":
        for name, path in skills.items():
            metadata = ("interface:\n  display_name: " + json.dumps("Pstack " + name) +
                        "\n  short_description: " + json.dumps(("Pstack: " + name)[:64]) +
                        "\npolicy:\n  allow_implicit_invocation: " +
                        ("true" if name == "poteto-mode" else "false") + "\n")
            files[path / "agents/openai.yaml"] = (metadata.encode(), 0o644)
    return skills, files


def read_state(path):
    values = {line for line in path.read_text().splitlines() if line} if path.is_file() else set()
    for value in values:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value) or value in (".", ".."):
            raise ValueError("Invalid managed name in " + str(path))
    return values


def ours(path):
    if not path.is_symlink():
        return False
    try:
        path.resolve().relative_to(ROOT)
        return True
    except (ValueError, RuntimeError):
        return False


def same_link(path, source):
    return path.is_symlink() and Path(os.path.abspath(path.parent / os.readlink(path))) == source


def check_target(path, source, previous):
    if not os.path.lexists(path):
        return
    if source is not None and same_link(path, source):
        return
    if path.name in previous and ours(path):
        return
    raise ValueError("Preserving unowned target; reconcile before syncing: " + str(path))


def publish_link(path, source, previous):
    check_target(path, source, previous)
    if same_link(path, source):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pstack-link-")
    os.close(descriptor)
    os.unlink(temporary)
    try:
        os.symlink(str(source), temporary)
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def sync_feedback(check):
    """Copy hook code separately so a Git update cannot silently replace a trusted executable."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()
    target = home / "hooks" / "feedback"
    skill = ROOT / "codex" / "feedback-ledger"
    link = home / "skills" / skill.name
    if not (skill / "SKILL.md").is_file():
        raise ValueError("Missing feedback-ledger skill")
    check_target(link, skill, set())
    state = target / ".agent-skills-files.json"
    if target.parent.is_symlink() or target.is_symlink() or state.is_symlink():
        raise ValueError("Refusing symlinked feedback destination")
    previous = json.loads(state.read_text()) if state.exists() else {}
    if not isinstance(previous, dict):
        raise ValueError("Invalid feedback file manifest")
    files = {}
    hashes = {}
    for name in ("feedback.py", "ledger.py", "verify_hooks.py"):
        src = ROOT / "codex" / "feedback" / name
        dst = target / name
        if src.is_symlink() or dst.is_symlink():
            raise ValueError("Refusing symlinked feedback file: " + name)
        data = src.read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        if dst.exists():
            current = hashlib.sha256(dst.read_bytes()).hexdigest()
            if current not in (hashes[name], previous.get(name)):
                raise ValueError("Preserving local feedback file: " + str(dst))
            if current == hashes[name]:
                continue
        files[dst] = data
    if not check:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path, data in files.items():
            write_atomic(path, data, 0o600)
        write_atomic(state, (json.dumps(hashes, sort_keys=True) + "\n").encode(), 0o600)
        publish_link(link, skill, set())
    print(("Checked" if check else "Synced") + " Codex feedback: " +
          str(len(files)) + " file changes. Review AGENTS.md and hooks.json separately.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate and show the plan without changing host links")
    parser.add_argument("--feedback", action="store_true", help="Only install Codex feedback skill and runtime")
    arguments = parser.parse_args()
    if arguments.feedback:
        sync_feedback(arguments.check)
        return
    source = verify_source()
    local = {path.parent.name: path.parent for path in (ROOT / "skills").glob("*/SKILL.md")}
    plans = []
    for host in HOSTS:
        skills, generated = generate(source, host)
        collisions = local.keys() & skills.keys()
        if collisions:
            raise ValueError("Move replaced local skills out of skills/: " + ", ".join(sorted(collisions)))
        desired = dict(local, **skills)
        home = Path(os.environ.get(host.upper() + "_HOME", str(Path.home() / ("." + host)))).expanduser().absolute()
        directory = home / "skills"
        state = directory / ".agent-skills-managed"
        previous = read_state(state)
        for name, path in desired.items():
            check_target(directory / name, path, previous)
        removed = previous - desired.keys()
        for name in removed:
            check_target(directory / name, None, previous)
        files = {path.name: path for path in (ROOT / "skills").iterdir()
                 if path.is_file() and not path.name.startswith(".")} if host == "codex" else {}
        file_state = directory / ".agent-skills-managed-files"
        old_files = read_state(file_state) if host == "codex" else set()
        for name in files.keys() | old_files:
            check_target(directory / name, files.get(name), old_files)
        plans.append((host, directory, state, previous, desired, removed, file_state, old_files, files, generated))
    for host, directory, state, previous, desired, removed, file_state, old_files, files, generated in plans:
        if not arguments.check:
            for path, (data, mode) in generated.items():
                write_atomic(path, data, mode)
            for name, path in desired.items():
                publish_link(directory / name, path, previous)
            for name in removed:
                target = directory / name
                check_target(target, None, previous)
                if target.is_symlink():
                    target.unlink()
            for name, path in files.items():
                publish_link(directory / name, path, old_files)
            for name in old_files - files.keys():
                target = directory / name
                check_target(target, None, old_files)
                if target.is_symlink():
                    target.unlink()
            write_atomic(state, ("\n".join(sorted(desired)) + "\n").encode())
            if host == "codex":
                write_atomic(file_state, ("\n".join(sorted(files)) + "\n").encode())
        print(("Checked " if arguments.check else "Synced ") + host + ": " +
              str(len(desired)) + " skills, " + str(len(removed)) + " retired links")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
