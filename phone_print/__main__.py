"""Start the helper: ``python -m phone_print [--config config.toml]``.

``--set-password`` sets the username and password (and removes paired phones).
"""

import argparse
import getpass
import ipaddress
import logging
import sys
from pathlib import Path

def _default_studio(cfg):
    from .studio_win import WinStudio

    return WinStudio(cfg)


def _default_elevated() -> bool:
    from .studio_win import is_elevated

    return is_elevated()


def _default_serve(app, **kwargs):
    from .security import serve

    serve(app, **kwargs)


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main(argv=None, *, serve=_default_serve, elevated=_default_elevated,
         studio_factory=_default_studio, ask=input, ask_secret=getpass.getpass) -> int:
    from .api import create_app
    from .config import load_config
    from .security import (Accounts, Pairing, accounts_path, ensure_certificate,
                           server_options)

    parser = argparse.ArgumentParser(prog="python -m phone_print")
    parser.add_argument("--config", default="config.toml", type=Path,
                        help="settings file (default: config.toml)")
    parser.add_argument("--set-password", action="store_true",
                        help="set the username and password, then exit")
    args = parser.parse_args(argv)

    def fail(message: str) -> int:
        print(f"phone_print: {message}", file=sys.stderr)
        return 2

    if not args.config.is_file():
        return fail(f"{args.config} not found; copy config.example.toml to config.toml "
                    "and edit it")
    try:
        cfg = load_config(args.config)
    except (ValueError, TypeError, OSError) as error:
        return fail(f"{args.config}: {error}")
    if elevated():
        return fail("running as administrator; start the helper from a normal (not "
                    "elevated) window, or Bambu Studio cannot be driven")

    accounts = Accounts(accounts_path(cfg.data_dir))
    if args.set_password:
        username = ask("Username: ")
        password = ask_secret("Password (at least 10 characters): ")
        if ask_secret("The same password again: ") != password:
            return fail("the two passwords are not the same; nothing was changed")
        try:
            accounts.set_password(username, password)
        except (ValueError, OSError) as error:
            return fail(str(error))
        print("Saved. Phones paired before must be paired again.")
        return 0
    if not accounts.has_account():
        return fail("no username and password yet; run: python -m phone_print "
                    f"--config {args.config} --set-password")

    # Shown at once, also when the output goes to a file.
    sys.stdout.reconfigure(line_buffering=True)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    print("Phone Print helper")
    print("  Runs as a normal user, not as administrator (required by the Studio driver).")
    print(f"  Listening on https://{cfg.listen_host}:{cfg.port}")
    if cfg.remote:
        print("  remote is on: only the Phone Print window forwards the router's port.")
    if not _loopback(cfg.listen_host):
        print("  Reachable from other machines: only paired phones are let in.")
    print("  allow_send is " + ("ON: a send can start a real print" if cfg.allow_send
                                else "off: sends stop before pressing Send"))
    cert = ensure_certificate(cfg.data_dir)
    # This command line has no "Pair a phone" button: pairing stays closed here.
    app = create_app(cfg, studio_factory(cfg), accounts=accounts, pairing=Pairing(),
                     urls=lambda: [f"https://{cfg.host}:{cfg.port}"])
    try:
        serve(app, host=cfg.listen_host, port=cfg.port, log_level="info",
              **server_options(cert))
    except OSError as error:
        return fail(f"cannot listen on {cfg.listen_host}:{cfg.port}: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
