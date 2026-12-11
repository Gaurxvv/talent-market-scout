"""CLI entrypoint for Talent Market Scout."""

from __future__ import annotations

import sys
from scout.config import ConfigError, load_settings


def main() -> int:
    """Validate configuration and start the CLI."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Talent Market Scout ready (provider={settings.llm_provider}, model={settings.llm_model})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
