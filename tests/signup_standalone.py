"""Exercise the single-file build in an isolated namespace without local imports."""

import runpy
from pathlib import Path

bundle = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "skill-install/bundle.py")
)["bundle"]
exec(compile(bundle(), "<standalone signup>", "exec"))  # noqa: S102
