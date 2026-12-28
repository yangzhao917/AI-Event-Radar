"""Build the single-file Agent Skill archive served beside SKILL.md."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

public = Path(__file__).resolve().parent / "public"
with ZipFile(public / "ai-event-radar.zip", "w", compression=ZIP_DEFLATED) as archive:
    archive.write(public / "SKILL.md", "ai-event-radar/SKILL.md")
