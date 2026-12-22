import json
import os
import subprocess

p = subprocess.Popen(
    ["codex", "app-server"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    text=True,
)


def call(i, m, a):
    print(json.dumps({"id": i, "method": m, "params": a}), file=p.stdin, flush=True)
    for line in p.stdout:
        r = json.loads(line)
        if r.get("id") == i:
            return r


try:
    call(
        1,
        "initialize",
        {
            "clientInfo": {"name": "inspect_feedback", "version": "1"},
            "capabilities": {"experimentalApi": True},
        },
    )
    r = call(2, "hooks/list", {"cwds": [os.getcwd()]})
    for entry in r["result"]["data"]:
        for h in entry["hooks"]:
            print(h["eventName"], h["enabled"], h["trustStatus"], h.get("command", ""))
        print(entry["errors"], entry["warnings"])
finally:
    p.stdin.close()
    p.terminate()
    p.wait()
