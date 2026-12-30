"""Repository CLI. The standalone Skill uses the same registration modules."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from registration.cli import main

    main()
