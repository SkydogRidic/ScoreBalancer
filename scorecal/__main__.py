from __future__ import annotations

import sys

from .gui import launch


def main() -> None:
    startup_path = sys.argv[1] if len(sys.argv) > 1 else None
    launch(startup_path)


if __name__ == "__main__":
    main()
