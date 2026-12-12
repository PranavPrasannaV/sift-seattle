"""One command starts everything: the web app and the SFTP drop poller, in one
process.
"""

from __future__ import annotations

import argparse
import threading

import uvicorn

from pullsheet.adapters.sftp_drop import watch

_stop = threading.Event()


def start_watcher(interval: float = 2.0) -> threading.Thread:
    thread = threading.Thread(target=watch, args=(interval, _stop), daemon=True,
                              name="sftp-drop")
    thread.start()
    return thread


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m pullsheet.main", description=__doc__)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--poll-interval", type=float, default=2.0)
    ap.add_argument("--no-watch", action="store_true", help="serve without polling")
    ap.add_argument("--no-live", action="store_true",
                    help="serve without watching the agency pages")
    args = ap.parse_args()

    if not args.no_watch:
        start_watcher(args.poll_interval)
        print(f"[sftp-drop] polling data/watched/ every {args.poll_interval}s")

    if not args.no_live:
        from pullsheet.live import config as live_config, pipeline as live_pipeline

        live_pipeline.start()
        print(f"[live] watching {len(live_pipeline.sources.SOURCES)} agency pages every "
              f"{live_config.INTERVAL}s; open http://{args.host}:{args.port}/live")

    uvicorn.run("pullsheet.app:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
