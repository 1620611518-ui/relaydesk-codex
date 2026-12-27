"""Install or update RelayDesk for the current Windows user."""

import argparse
import json
import sys
import datetime
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["LOCALAPPDATA"]) / "RelayDesk"
HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
SKILL = HERE / "skills/relaydesk"
BEGIN = b"<!-- relaydesk:begin -->"
END = b"<!-- relaydesk:end -->"
RUNTIME = """capture.py delegation.py desk.py dispatch.py handoff.py local_ocr.ps1 local_repair.py
relay.py relay_mcp.py team.py vault.py
web/capture.css web/capture.html web/capture.js web/desk.js web/index.html web/logo.svg
web/rework.css web/rework.html web/rework.js web/style.css
segno/__init__.py segno/cli.py segno/consts.py segno/encoder.py segno/helpers.py
segno/LICENSE segno/utils.py segno/writers.py examples/rework-010/scenarios.json""".split()


def instructions(current, content):
    nl = b"\r\n" if b"\r\n" in current else b"\n"
    body = nl.join([BEGIN, *content.strip().splitlines(), END])
    if BEGIN not in current and END not in current:
        prefix = (nl if current.endswith(b"\n") else nl * 2) if current else b""
        return current + prefix + body + nl
    if (
        current.count(BEGIN) != 1
        or current.count(END) != 1
        or current.index(BEGIN) > current.index(END)
    ):
        raise ValueError("Check managed markers in AGENTS.md")
    return current.split(BEGIN)[0] + body + current.split(END)[1]


def config(data):
    old = HERE / "relay_mcp.py"
    new = ROOT / "app/relay_mcp.py"
    doc = tomllib.loads(data.decode("utf-8-sig"))
    if "relaydesk" not in doc.get("mcp_servers", {}):
        entry = dict(command=str(ROOT / "mcp-env/Scripts/python.exe"),
                     args=["-I", "-X", "utf8", str(new)])
        lines = ["[mcp_servers.relaydesk]"] + [
            f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in entry.items()
        ]
        nl = b"\r\n" if b"\r\n" in data else b"\n"
        result = data + (nl * 2 if data else b"") + nl.join(x.encode() for x in lines) + nl
        doc.setdefault("mcp_servers", {})["relaydesk"] = entry
        if tomllib.loads(result.decode("utf-8-sig")) != doc:
            raise ValueError("Cannot append RelayDesk configuration")
        return result
    server = doc["mcp_servers"]["relaydesk"]
    if Path(server["command"]) != ROOT / "mcp-env/Scripts/python.exe" or not server.get(
        "enabled", True
    ):
        raise ValueError("Check existing MCP registration")
    if server["args"] == ["-I", "-X", "utf8", str(new)]:
        return data
    if server["args"] != ["-I", "-X", "utf8", str(old)] or data.count(bytes(old)) != 1:
        raise ValueError("Unexpected MCP path; no changes made")
    updated = data.replace(bytes(old), bytes(new))
    server["args"][-1] = str(new)
    if tomllib.loads(updated.decode("utf-8-sig")) != doc:
        raise ValueError("Unexpected config change")
    return updated


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        fp.write(data)
    tmp = Path(fp.name)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def publish(apply=False):
    python = ROOT / "mcp-env/Scripts/python.exe"
    if (HOME / "AGENTS.override.md").exists():
        raise ValueError("Global override present")
    files = {}
    for name in RUNTIME:
        content = (HERE / name).read_bytes()
        if name.endswith(".py"):
            compile(content, name, "exec")
        files[ROOT / "app" / name] = content
    for name in ["SKILL.md", "references/formats.md", "agents/openai.yaml"]:
        files[HOME / "skills/relaydesk" / name] = (SKILL / name).read_bytes()
    cfg = HOME / "config.toml"
    policy = HOME / "AGENTS.md"
    files[cfg] = config(cfg.read_bytes() if cfg.exists() else b"")
    files[policy] = instructions(
        policy.read_bytes() if policy.exists() else b"", (HERE / "global-instructions.md").read_bytes()
    )
    changes = []
    for path, data in files.items():
        if path.is_symlink() or not any(
            path.resolve().is_relative_to(parent.resolve()) for parent in (ROOT, HOME)
        ):
            raise ValueError(f"Unexpected destination: {path}")
        old = path.read_bytes() if path.exists() else None
        if old != data:
            changes.append((path, old, data))
    print("Managed files:", len(files), "pending:", len(changes))
    if not apply:
        return
    if not python.exists():
        subprocess.run([sys.executable, "-I", "-m", "venv", str(ROOT / "mcp-env")], check=True)
    subprocess.run([python, "-I", "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", str(HERE / "requirements-mcp.txt")], check=True)
    subprocess.run([python, "-I", "-B", "-c", "import mcp.server.fastmcp"], check=True)
    if not changes:
        return
    backup = (
        ROOT / "backups" / datetime.datetime.now().strftime("global-%Y%m%d-%H%M%S-%f")
    )
    backup.mkdir(parents=True)
    done = []
    try:
        for path, old, data in changes:
            if old is not None:
                if path == cfg and b"[mcp_servers.relaydesk]" in old:
                    # Save only the old RelayDesk registration, never other providers' settings.
                    snippet = old.split(b"[mcp_servers.relaydesk]", 1)[1].split(
                        b"\n[", 1
                    )[0]
                    write(
                        backup / "relaydesk-before.toml",
                        b"[mcp_servers.relaydesk]" + snippet,
                    )
                elif path != cfg:
                    rel = (
                        path.relative_to(HOME)
                        if path.is_relative_to(HOME)
                        else path.relative_to(ROOT)
                    )
                    write(backup / rel, old)
            if (path.read_bytes() if path.exists() else None) != old:
                raise RuntimeError(f"File changed since preflight: {path}")
            write(path, data)
            done.append((path, old, data))
        if not all(p.read_bytes() == data for p, data in files.items()):
            raise RuntimeError("Verification failed")
    except Exception:
        for path, old, data in reversed(done):
            if path.read_bytes() == data:
                if old is None:
                    path.unlink()
                else:
                    write(path, old)
        raise
    print("Backup:", backup)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    publish(parser.parse_args().apply)
