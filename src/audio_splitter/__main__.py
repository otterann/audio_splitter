"""Punkt wejścia pakietu (`python -m audio_splitter` oraz plik wykonywalny PyInstaller)."""

from __future__ import annotations

import sys

from audio_splitter.bootstrap import run_app


def main() -> int:
    return run_app(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
