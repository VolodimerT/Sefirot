"""Local GENESIS launcher for an owner on Android/Termux or desktop."""
from argparse import ArgumentParser
from base64 import b64encode
from http.server import ThreadingHTTPServer
from pathlib import Path
import os
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parent
if not (ROOT / "src").is_dir():
    ROOT = ROOT.parent.parent  # checkout layout
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from research.genesis.dashboard import handler  # noqa: E402
from research.genesis.worker import main as worker_main  # noqa: E402


def password(path):
    if not path.exists():
        try:
            with path.open("x", encoding="ascii") as handle:
                handle.write(secrets.token_urlsafe(32) + "\n")
        except FileExistsError:
            pass
    with path.open("r", encoding="ascii") as handle:
        value = handle.read(130).rstrip("\n")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise ValueError("Invalid GENESIS password file")
    return value


def main():
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--show-password", action="store_true")
    mode.add_argument("--worker", action="store_true")
    mode.add_argument("--worker-once", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.umask(0o077)
    data = Path.home() / ".genesis-android"
    data.mkdir(mode=0o700, exist_ok=True)
    if data.is_symlink() or not data.is_dir() or data.stat().st_mode & 0o077:
        parser.error("GENESIS requires a private mode-0700 home data folder")
    try:
        if args.worker or args.worker_once:
            inbox = data / "inbox"
            inbox.mkdir(mode=0o700, exist_ok=True)
            command = ["--inbox", str(inbox), "--ledger", str(data / "history.sqlite3"),
                       "--status", str(data / "worker-status.json")]
            return worker_main(command + (["--once"] if args.worker_once else []))
        secret = password(data / "password")
        if args.show_password:
            print(secret)
            return
        credential = b"Basic " + b64encode(("owner:" + secret).encode())
        with ThreadingHTTPServer(("127.0.0.1", args.port),
                                 handler(data / "history.sqlite3", [], authorization=credential)) as server:
            print(f"SEFIROT GENESIS: http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
