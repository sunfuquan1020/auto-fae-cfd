"""Allow ``python -m auto_fae ...`` alongside the ``autofae`` entry point."""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
