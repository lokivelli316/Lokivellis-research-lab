#!/usr/bin/env python3
"""Public-boundary regression tests (Duet review 2026-12-02).

Run: python3 scripts/test_public_boundary.py
Each test works on a throwaway copy of this repo with a fake .env planted in it.
"""
from __future__ import annotations

import http.client
import os
import pathlib
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

REPO = pathlib.Path(__file__).resolve().parents[1]
FAKE_KEY = "nvapi-" + "Z" * 40          # key-shaped, not a real key


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Copy:
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "lab"
        files = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True).stdout.split()
        for rel in files:
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, dst)
        git = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], capture_output=True, check=True)
        git("init", "-q"); git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "copy")
        (self.root / ".env").write_text(f'NVIDIA_API_KEY="{FAKE_KEY}"\n')
        (self.root / "runtime").mkdir(exist_ok=True)
        (self.root / "runtime" / "state.json").write_text("{}")
        return self.root

    def __exit__(self, *exc):
        self.tmp.cleanup()


class FrontDoor(unittest.TestCase):
    def test_server_never_hands_out_private_files(self):
        with Copy() as root:
            port = free_port()
            p = subprocess.Popen([sys.executable, str(root / "forge_server.py"), "--port", str(port)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(50):
                    try:
                        socket.create_connection(("127.0.0.1", port), 0.2).close(); break
                    except OSError:
                        time.sleep(0.1)

                def get(path, host=None):
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    c.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
                    r = c.getresponse(); body = r.read(); c.close()
                    return r.status, body

                for path in ("/.env", "/%2Eenv", "/.git/config", "/.git/HEAD", "/runtime/state.json",
                             "/scripts/../.env", "/.gitignore"):
                    status, body = get(path)
                    self.assertNotEqual(status, 200, path)
                    self.assertNotIn(FAKE_KEY.encode(), body, path)
                self.assertEqual(get("/index.html")[0], 200)
                self.assertEqual(get("/api/status")[0], 200)
                self.assertEqual(get("/index.html", host="rebind.evil.example")[0], 403)
            finally:
                p.terminate(); p.wait()


class Importer(unittest.TestCase):
    def test_owner_only_and_stable_across_reruns(self):
        with Copy() as root:
            src = root.parent / "donor.env"
            tricky = 'ab\\cd"ef\\\\gh'
            src.write_text(f'XAI_API_KEY="{tricky}"\n'.replace('"ab', '"ab'))
            (root / ".env").unlink()
            old = os.umask(0o000)                      # worst case: world-writable default
            try:
                for _ in range(3):
                    subprocess.run([sys.executable, str(root / "scripts/configure_local_secrets.py"), str(src)],
                                   capture_output=True, check=True)
            finally:
                os.umask(old)
            env = root / ".env"
            self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
            sys.path.insert(0, str(root / "scripts"))
            import importlib
            mod = importlib.import_module("configure_local_secrets")
            first = mod.parse_env(src)["XAI_API_KEY"]
            self.assertEqual(mod.parse_env(env)["XAI_API_KEY"], first, "value must survive re-runs unchanged")
            self.assertFalse((root / ".env.tmp").exists())


class Packager(unittest.TestCase):
    def test_release_zip_never_contains_local_secrets(self):
        with Copy() as root:
            out = subprocess.run([sys.executable, str(root / "scripts/package_public_release.py")],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            zips = list((root / "dist").glob("*.zip"))
            with zipfile.ZipFile(zips[0]) as z:
                names = z.namelist()
                self.assertFalse(any(n.endswith("/.env") or "/runtime/" in n for n in names), names)
                self.assertFalse(any(FAKE_KEY.encode() in z.read(n) for n in names))

    def test_packager_refuses_when_a_tracked_file_holds_a_key(self):
        with Copy() as root:
            (root / "notes.md").write_text(f"oops {FAKE_KEY}\n")
            subprocess.run(["git", "-C", str(root), "add", "notes.md"], check=True)
            out = subprocess.run([sys.executable, str(root / "scripts/package_public_release.py")],
                                 capture_output=True, text=True)
            self.assertNotEqual(out.returncode, 0)
            self.assertIn("notes.md", out.stdout)
            self.assertNotIn(FAKE_KEY, out.stdout, "the refusal must name the file, never print the value")


if __name__ == "__main__":
    unittest.main(verbosity=2)
