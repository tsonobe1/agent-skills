#!/usr/bin/env python3
"""Check skill discovery through a local Codex app-server without a model run."""

import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time


root = Path(__file__).resolve().parents[1]
expected = {path.parent.name for path in (root / "vendor/pstack/skills").glob("*/SKILL.md")}
messages = queue.Queue()
with tempfile.TemporaryFile(mode="w+") as errors:
    process = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=errors, text=True, cwd=root, env=os.environ)

    def read_messages():
        for line in process.stdout:
            messages.put(json.loads(line))
        messages.put(None)

    reader = threading.Thread(target=read_messages, daemon=True)
    reader.start()

    def request(identifier, method, params):
        process.stdin.write(json.dumps({"id": identifier, "method": method, "params": params}) + "\n")
        process.stdin.flush()
        deadline = time.monotonic() + 20
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(method + " timed out waiting for app-server")
            try:
                message = messages.get(timeout=remaining)
            except queue.Empty:
                raise RuntimeError(method + " timed out waiting for app-server")
            if message is None:
                raise RuntimeError(method + " failed: app-server closed its output")
            if message.get("id") == identifier:
                if "error" in message:
                    raise RuntimeError(method + ": " + str(message["error"]))
                return message["result"]

    try:
        request(1, "initialize", {"clientInfo": {"name": "pstack-discovery-check", "version": "1.0"}})
        process.stdin.write(json.dumps({"method": "initialized"}) + "\n")
        process.stdin.flush()
        result = request(2, "skills/list", {"cwds": [str(root)], "forceReload": True})
        skills = [skill for item in result.get("data", []) for skill in item.get("skills", [])]
        generated = root / ".generated/pstack/codex"
        discovered = set()
        for skill in skills:
            try:
                Path(skill["path"]).resolve().relative_to(generated)
                if skill.get("enabled", True):
                    discovered.add(skill["name"].removeprefix("pstack:"))
            except ValueError:
                pass
        missing = expected - discovered
        if missing:
            loader_errors = [error for item in result.get("data", []) for error in item.get("errors", [])]
            raise RuntimeError("Missing pstack skills: " + ", ".join(sorted(missing)) +
                               "; loader errors: " + json.dumps(loader_errors))
        print("Codex discovered all " + str(len(expected)) + " pstack skills from the adapted source")
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
        reader.join(timeout=1)
