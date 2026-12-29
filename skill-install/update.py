"""Embedded in the single-file distribution. No third-party Python dependencies."""

import base64
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.request import HTTPRedirectHandler, Request, build_opener

NAME = "ai-event-radar"
ORIGIN = "https://radar.yangzhao.tech/skill/"
PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEWSy7c5hgDe3WLNyp8qHny0h8APLA
2JH6KhnCJqNAMH8/1fivAQcQwaDyqQyG8/sVogJVe57dbYpFxuwTjPlNYw==
-----END PUBLIC KEY-----
"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(filename, limit):
    request = Request(ORIGIN + filename, headers={"Cache-Control": "no-cache"})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        data = response.read(limit + 1)
        if response.status != 200 or len(data) > limit:
            raise ValueError("invalid response")
        return data


def canonical(info):
    return json.dumps(info, sort_keys=True, separators=(",", ":")).encode()


def verify(info):
    info = dict(info)
    signature = base64.b64decode(info.pop("signature"), validate=True)
    with tempfile.TemporaryDirectory() as folder:
        key, sig = Path(folder) / "key.pem", Path(folder) / "signature"
        key.write_bytes(PUBLIC_KEY)
        sig.write_bytes(signature)
        subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(key), "-signature", str(sig)],
            input=canonical(info),
            capture_output=True,
            check=True,
            timeout=4,
        )
    if info["name"] != NAME:
        raise ValueError("wrong skill")
    return info


def version(value):
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", value):
        raise ValueError("invalid version")
    return tuple(map(int, value.split(".")))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def install(path, old, data):
    mode = stat.S_IMODE(path.stat().st_mode) & 0o777
    if not mode & 0o222 or not os.access(path, os.W_OK):
        raise PermissionError()
    out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(out.name)
    try:
        with out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        staged.chmod(mode)
        if path.is_symlink() or path.read_bytes() != old:
            return "changed"
        os.replace(staged, path)
        return "updated"
    finally:
        if staged.exists():
            staged.unlink()


def check(path, read_only=False):
    if path.name != "SKILL.md" or path.is_symlink():
        return "skip"
    if not read_only and path.parent.name != NAME:
        return "skip"
    old = path.read_bytes()
    info = verify(json.loads(fetch("version.json", 65536)))
    latest = info["version"]
    target = version(latest)
    current = digest(old)
    if current == info["sha256"]:
        return "current " + latest
    previous = info["previous"].get(current)
    if previous is None or version(previous) >= target:
        return "preserved"
    data = fetch("SKILL.md", 262144)
    if digest(data) != info["sha256"] or not data.startswith(
        b"---\nname: ai-event-radar\n"
    ):
        raise ValueError("invalid release")
    text = data.decode("utf-8")
    if f'\n  version: "{latest}"\n' not in text.split("\n---\n", 1)[0] + "\n":
        raise ValueError("version mismatch")
    if not read_only:
        try:
            return install(path, old, data) + " " + latest
        except OSError:
            pass
    return "session " + latest + "\n" + text


if __name__ == "__main__":
    try:
        print(check(Path(sys.argv[1]).absolute(), "--read-only" in sys.argv[2:]))
    except (
        OSError,
        HTTPException,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ):
        print("offline")
