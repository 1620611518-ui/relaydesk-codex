"""Global install regression checks, no changes to user settings."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish_global as g


class GlobalInstall(unittest.TestCase):
    def test_first_install_and_idempotence(self):
        for raw in (b"", b'[mcp_servers.other]\r\ncommand = "keep"'):
            result = g.config(raw)
            self.assertTrue(result.startswith(raw))
            self.assertEqual(g.config(result), result)
            entry = tomllib.loads(result.decode())["mcp_servers"]["relaydesk"]
            self.assertEqual(entry["args"][-1], str(g.ROOT / "app/relay_mcp.py"))
        self.assertTrue(g.instructions(b"", b"a").startswith(g.BEGIN))

    def test_keep_user_rules_and_newlines(self):
        original = "## 风格\r\n自定义规则\r\n".encode()
        data = g.instructions(original, b"one\ntwo")
        self.assertTrue(data.startswith(original))
        self.assertIn(b"one\r\ntwo", data)
        self.assertEqual(g.instructions(data, b"one\ntwo"), data)
        edited = g.instructions(data + b"\r\nextra\r\n", b"updated")
        self.assertEqual(edited.count(g.BEGIN), 1)
        self.assertTrue(edited.endswith(b"extra\r\n"))
        with self.assertRaises(ValueError):
            g.instructions(data + g.END, b"bad")

    def test_preserve_unrelated_mcp_settings(self):
        with patch.object(g, "ROOT", Path("Local")):
            old = g.HERE / "relay_mcp.py"
            venv = g.ROOT / "mcp-env/Scripts/python.exe"
            new = g.ROOT / "app/relay_mcp.py"
            original = (
                f"# user settings\n[mcp_servers.relaydesk]\ncommand = '{venv}'\n"
                f"args = ['-I', '-X', 'utf8', '{old}']\n"
                "[mcp_servers.other]\ncommand = 'other'\n"
            ).encode()
            data = g.config(original)
            self.assertEqual(data, original.replace(bytes(old), bytes(new)))
            self.assertEqual(g.config(data), data)
            self.assertEqual(
                tomllib.loads(data.decode())["mcp_servers"]["other"]["command"], "other"
            )
            with self.assertRaises(ValueError):
                g.config(original.replace(bytes(old), b"unrelated.py"))

    def test_runtime_allowlist(self):
        self.assertEqual(len(g.RUNTIME), len(set(g.RUNTIME)))
        for name in g.RUNTIME:
            self.assertTrue((g.HERE / name).is_file())
            self.assertFalse(Path(name).is_absolute() or ".." in Path(name).parts)
            self.assertFalse(name.endswith((".db", ".toml", ".env")))
        for name in [
            "relay_mcp.py",
            "desk.py",
            "local_ocr.ps1",
            "local_repair.py",
            "web/capture.html",
        ]:
            self.assertIn(name, g.RUNTIME)
