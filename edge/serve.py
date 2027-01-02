"""Production entry point: `python -m edge.serve`.

Checks settings, migrates the database and cleans up (api.startup), then serves the
Flask app with waitress: one process, a few threads. Runs execute in background
threads, so no request has to last as long as a run. PORT is set by the host
(Render); locally it defaults to 5000.
"""

from __future__ import annotations

import os
import sys

THREADS = 8


def port() -> int:
    return int(os.getenv("PORT", "5000"))


def main(serve=None) -> int:
    import config
    from api import app, startup, warm_up_in_background
    from edge.console import force_utf8
    from edge.logging_setup import configure_logging

    force_utf8("stdout", "stderr")
    configure_logging()
    try:
        startup()
    except config.ConfigError as e:
        print(f"EDGE did not start: {e}", file=sys.stderr)
        return 2
    warm_up_in_background()
    if serve is None:
        from waitress import serve
    serve(app, host="0.0.0.0", port=port(), threads=THREADS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
