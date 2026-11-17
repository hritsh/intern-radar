"""
    python -m radar_ig login            # one-time interactive login (handles 2FA), saves the session
    python -m radar_ig run              # poll forever + admin page on ADMIN_HOST:ADMIN_PORT
    python -m radar_ig once             # a single poll, for testing
    python -m radar_ig extract IMG...   # run extraction on local images, no Instagram needed
"""

from __future__ import annotations

import argparse
import getpass
import logging
import sys
import threading
from pathlib import Path

from .config import Config


def main() -> None:
    ap = argparse.ArgumentParser(prog="radar_ig")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login")
    sub.add_parser("run")
    sub.add_parser("once")
    ex = sub.add_parser("extract")
    ex.add_argument("images", nargs="+", type=Path)
    ex.add_argument("--link", action="append", default=[])
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = Config()

    if args.cmd == "extract":
        import httpx

        from .extract import extract

        result = extract(httpx.Client(), cfg.openrouter_key, cfg.model, args.images, args.link)
        print(result.model_dump_json(indent=2))
        return

    if args.cmd == "login":
        from instagrapi import Client
        from instagrapi.exceptions import TwoFactorRequired

        username = cfg.ig_username or input("Instagram username: ")
        password = cfg.ig_password or getpass.getpass("Instagram password: ")
        cl = Client()
        try:
            cl.login(username, password)
        except TwoFactorRequired:
            cl.login(username, password, verification_code=input("2FA code: ").strip())
        cfg.session_path.parent.mkdir(parents=True, exist_ok=True)
        cl.dump_settings(cfg.session_path)
        print(f"Saved session to {cfg.session_path}")
        return

    from .poller import Poller
    from .publish import Publisher
    from .store import Store

    store = Store(cfg.db_path)
    poller = Poller(cfg, store, Publisher(cfg, store))

    if args.cmd == "once":
        poller.ig.login()
        print(f"{poller.poll_once()} new stories")
        return

    import uvicorn

    from .admin import create_app

    threading.Thread(target=poller.run, daemon=True, name="poller").start()
    uvicorn.run(create_app(poller), host=cfg.admin_host, port=cfg.admin_port, log_level="warning")


if __name__ == "__main__":
    sys.exit(main())
