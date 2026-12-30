"""Build a signed manifest and reproducible, single-file Agent Skill ZIP."""

import base64
import json
import re
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from bundle import bundle
from update import NAME, canonical, digest, verify, version

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
KEY = Path.home() / ".config" / NAME / "skill-release.pem"
# Official single-file releases that predate version metadata.
LEGACY = {
    "121d737eafaaff1d75533ff6a2f5ff9ea73c989408c320dee2e9b5a22fe005b3": "0.0.0",
    "88a57e49d9b59aa0b42cacf6aa1c49cf44fd21d68853e0c09cc3c237fd36abe6": "0.0.0",
}


def build():
    skill = PUBLIC / "SKILL.md"
    manifest = PUBLIC / "version.json"
    text = skill.read_text(encoding="utf-8")
    prefix, tail = text.split("# radar-signup-start\n")
    _, suffix = tail.split("# radar-signup-end")
    helper = bundle()
    text = prefix + "# radar-signup-start\n" + helper + "# radar-signup-end" + suffix
    start, end = "# radar-records-start\n", "# radar-records-end"
    before, block = text.split(start)
    _, after = block.split(end)
    text = before + start + bundle(("records", "personalization")) + end + after
    start, end = "# radar-update-start\n", "# radar-update-end"
    before, block = text.split(start)
    _, after = block.split(end)
    checker = (ROOT / "update.py").read_text(encoding="utf-8")
    data = (before + start + checker + end + after).encode()
    release = re.search(r'^  version: "([^"]+)"$', before, re.MULTILINE)[1]
    number = version(release)
    previous = dict(LEGACY)
    checksum = digest(data)
    signed = None
    if manifest.exists():
        saved = json.loads(manifest.read_bytes())
        current = verify(saved)
        previous.update(current["previous"])
        if number < version(current["version"]):
            raise ValueError("version rollback")
        if release == current["version"]:
            if checksum != current["sha256"]:
                raise ValueError("increase the Skill version before publishing changes")
            signed = saved
        else:
            previous[current["sha256"]] = current["version"]
    if signed is None:
        info = {
            "name": NAME,
            "version": release,
            "sha256": checksum,
            "previous": previous,
        }
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(KEY)],
            input=canonical(info),
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        signed = dict(info, signature=base64.b64encode(signature).decode())
        verify(signed)
    output = canonical(signed) + b"\n"
    if len(data) > 262144 or len(output) > 65536:
        raise ValueError("release exceeds updater size limit")
    skill.write_bytes(data)
    with ZipFile(PUBLIC / "ai-event-radar.zip", "w") as archive:
        entry = ZipInfo("ai-event-radar/SKILL.md")
        entry.external_attr = 0o100644 << 16
        archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    manifest.write_bytes(output)
    print(release, checksum)


if __name__ == "__main__":
    build()
