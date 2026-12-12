"""Loopback-only UI for the existing offline GENESIS research runner and journal."""
from argparse import ArgumentParser
from base64 import b64encode
from hmac import compare_digest
from ipaddress import ip_address
import re
import ssl
from urllib.parse import urlsplit
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import json
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.genesis import forward as f
from research.genesis.run import APP_MODES
MAX_REQUEST = 750_000
MAX_ARCHIVE = 8_000_000
AUDIT_PACKAGES = {
    "KOELN-LEIPZIG-PREMATCH-LAB": "58979351a06a38852eb79f29e78f2be45ac91845373d55c5ecfbc382ac850f33",
    "GLADBACH-PREMATCH-SEAL-LAB": "cb4c9b45d5f836f522d5f29e53f7c527266126c3c2498cf95bd91736b6b68282",
    "OPENLIGA-ADAPTER-COHORT-13DEC-LAB": "b4fd35b994e90f5cea9af9aa8c9d9850d6dbf7e2fc3d1fb0014bfb4aef9bb373",
}
NAMES = {"83270": "Кёльн — Лейпциг", "83268": "Гладбах — Франкфурт",
         "83267": "Майнц — Фрайбург", "83266": "Хоффенхайм — Бавария"}


def zip_read(bundle, member):
    entries = [e for e in bundle.infolist() if e.filename == member]
    f.check(len(entries) == 1 and entries[0].file_size <= MAX_ARCHIVE, "некорректный файл в архиве")
    return bundle.read(entries[0])


def snapshot(report, match, state, *, at=None, metrics=None):
    return {"match": match, "name": NAMES.get(match["id"].split(":")[-1],
                                              match["home"] + " — " + match["away"]),
            "synthetic": report["synthetic"], "model": report["r0"]["forecast"]["model"],
            "probabilities": f.probabilities(report), "state": state,
            "provenance_note": "локальная проверка, не внешняя аттестация",
            "at": at, "score": metrics}


def open_audit(path):
    """Verify known nested packages, never extract paths or write into source files."""
    with ZipFile(path) as audit, TemporaryDirectory() as td:
        root = Path(td)
        packs = {}
        try:
            for name, expected in AUDIT_PACKAGES.items():
                raw = zip_read(audit, "packages/SEFIROT-GENESIS-" + name + ".zip")
                f.check(f.sha(raw) == expected, "исторический архив не совпал с известной контрольной суммой")
                packs[name] = ZipFile(BytesIO(raw))
            old = packs["KOELN-LEIPZIG-PREMATCH-LAB"]
            for name in ("input.json", "output.json", "receipt.json"):
                (root / name).write_bytes(zip_read(old, name))
            raw, data = f.legacy(root)
            match, synthetic, _, at, _ = data
            ft_raw = zip_read(audit, "koeln/ft.json")
            existing = f.read(zip_read(audit, "koeln/score.json"))
            observed = max(f.source(existing["ft_provenance"][kind], kind, synthetic, match)
                           for kind in ("provider", "dfl"))
            verified = f.score(data, f.sha(raw), ft_raw, f.clock())
            f.check(observed <= f.clock() and existing == verified, "оценка Кёльна не воспроизводится")
            league = zip_read(audit, "koeln/league-visible-final.txt")
            provider = zip_read(audit, "koeln/openliga.json")
            f.check(f.sha(league) == existing["ft_provenance"]["dfl"]["sha256"] and
                    f.sha(provider) == existing["ft_provenance"]["provider"]["sha256"],
                    "источники результата не совпадают с хешами записи")
            entries = [snapshot(f.read((root / "output.json").read_bytes()), match,
                                "Итог подтверждён; оценка записана", at=f.z(at), metrics=existing)]
            glad = packs["GLADBACH-PREMATCH-SEAL-LAB"]
            seal_file, ledger = root / "seal.json", root / "ledger.sqlite3"
            seal_file.write_bytes(zip_read(glad, "seal.json"))
            ledger.write_bytes(zip_read(glad, "forward.sqlite3"))
            with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as db:
                (match, _, _, at, _), _ = f.trusted_seal(db, seal_file)
            entries.append(snapshot(f.read(seal_file.read_bytes())["output"], match,
                                    "Предматчевая печать проверена; в архиве нет итога", at=f.z(at)))
            cohort = packs["OPENLIGA-ADAPTER-COHORT-13DEC-LAB"]
            for fixture in ("83267", "83266"):
                prefix = f"live-{fixture}/"
                sports = f.read(zip_read(cohort, prefix + "sports.json"))
                recorded = f.read(zip_read(cohort, prefix + "output.json"))
                f.check(f.run(sports, mode="quick") == recorded, "предматчевый прогноз не воспроизводится")
                match, _, kickoff, cutoff = f.identity(sports)
                f.check(cutoff < kickoff, "нарушена отсечка данных")
                entries.append(snapshot(recorded, match,
                                        "Архивный вход и выход; без печати нового журнала"))
            return entries
        finally:
            for bundle in packs.values():
                bundle.close()


def local_records(path):
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT stage, source_id, record_digest, record FROM records").fetchall()
    forecasts = {}
    scores = {}
    for stage, source_id, stored_digest, raw in rows:
        obj = f.read(raw)
        f.check(f.digest(obj) == stored_digest and f.dump(obj) == raw, "повреждена локальная запись")
        if stage == "seal":
            match, synthetic, _, at, _ = f.verify_seal(obj)
            ns = "synthetic" if synthetic else "real"
            f.check(source_id == ns + ":" + match["id"], "ID локальной записи не совпал")
            forecasts[source_id] = (obj, snapshot(obj["output"], match, "Локальная печать", at=f.z(at)))
        elif stage == "score":
            scores[source_id] = obj
    for source_id, obj in scores.items():
        f.check(source_id in forecasts, "у локальной оценки нет исходной печати")
        seal, view = forecasts[source_id]
        data = f.verify_seal(seal)
        repeated = f.score(data, f.digest(seal), f.dump(obj["ft_provenance"]).encode(), f.clock())
        repeated["ft_sha256"] = obj["ft_sha256"]  # original input byte hash is not replayed from the stored object
        f.check(repeated == obj, "локальная оценка не воспроизводится")
        view.update(state="Локальная оценка записана", score=obj)
    return [view for _, view in forecasts.values()]


def input_bytes(payload, name):
    raw = payload[name]
    f.check(isinstance(raw, str), "требуются исходные байты JSON")
    return raw.encode("utf-8")


def action(payload, ledger):
    operation = payload["action"]
    if operation == "run":
        mode = APP_MODES[payload["mode"]]
        return f.run(f.read(input_bytes(payload, "sports")), mode=mode,
                     artifacts=[f.read(raw.encode("utf-8")) for raw in payload.get("artifacts", ())],
                     season=payload.get("season"))
    if operation == "seal":
        result = f.build_seal(input_bytes(payload, "sports"), input_bytes(payload, "schedule"), f.clock())
        match, synthetic, kickoff, _, _ = f.verify_seal(result)
        with closing(f.open_ledger(ledger)) as db:
            f.register(db, "seal", match, synthetic, result, kickoff=kickoff)
        return {"status": "SEALED", "match": match["id"], "digest": f.digest(result),
                "sealed_at": result["sealed_at"]}
    if operation == "score":
        ft_raw = input_bytes(payload, "ft")
        ft = f.read(ft_raw)
        match = ft["match"]
        f.check(type(ft["synthetic"]) is bool, "не указан тип данных")
        ns = "synthetic" if ft["synthetic"] else "real"
        f.check(ledger.is_file(), "нет локальной печати для этой оценки")
        with closing(f.open_ledger(ledger)) as db:
            row = db.execute("SELECT record_digest, record FROM records WHERE stage='seal' AND source_id=?",
                             (ns + ":" + match["id"],)).fetchone()
            f.check(row is not None, "нет локальной печати для этой оценки")
            seal = f.read(row[1])
            f.check(row == (f.digest(seal), f.dump(seal)), "повреждена локальная печать")
            result = f.score(f.verify_seal(seal), row[0], ft_raw, f.clock())
            f.register(db, "score", match, ft["synthetic"], result)
        return result
    raise ValueError("неизвестная операция")



def worker_status(path):
    # This is a receipt, never a claim that the worker process is currently alive.
    if path.is_symlink() or not path.is_file():
        return {"status": "NO_RECEIPT", "outcomes": {}}
    try:
        with path.open("rb") as handle:
            raw = handle.read(8193)
        f.check(len(raw) <= 8192, "invalid worker receipt")
        body = f.read(raw)
        f.check(body["mode"] == "semiautomatic_inbox" and body["status"] in {
            "CHECKED", "INPUT_ATTENTION", "NO_JOBS", "POLL_UNAVAILABLE"}, "invalid worker receipt")
        stamp = f.timestamp(body["poll_finished_at"])
        f.check(stamp <= f.clock(), "invalid worker timestamp")
        counts = body["outcomes"]
        f.check(isinstance(counts, dict) and len(counts) <= 24 and all(
            re.fullmatch(r"[A-Z_]{1,40}", name) and type(count) is int and 0 <= count <= 1000
            for name, count in counts.items()), "invalid worker outcomes")
        return {"status": body["status"], "outcomes": counts, "at": f.z(stamp)}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {"status": "BAD_RECEIPT", "outcomes": {}}


def handler(ledger, archive, *, staging_origin=None, authorization=None):
    public_files = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
    }
    static = Path(__file__).with_name("dashboard_assets")

    class Web(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, format, *args):
            # Never log request lines, headers, user-supplied paths or credentials.
            pass

        def send_payload(self, status, content_type, content):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="GENESIS staging", charset="UTF-8"')
            if staging_origin:
                self.send_header("Strict-Transport-Security", "max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                             "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(content)

        def json_response(self, obj, status=200):
            self.send_payload(status, "application/json; charset=utf-8", f.dump(obj).encode())

        def origin(self):
            return staging_origin or f"http://127.0.0.1:{self.server.server_port}"

        def check_access(self):
            if self.headers.get_all("Host") != [urlsplit(self.origin()).netloc]:
                self.json_response({"error": "неверный адрес панели"}, 403)
                return False
            if authorization is not None:
                offered = self.headers.get_all("Authorization", [])
                if len(offered) != 1 or not compare_digest(offered[0].encode("latin-1"), authorization):
                    self.json_response({"error": "требуется вход владельца"}, 401)
                    return False
            return True

        def do_GET(self):
            if not self.check_access():
                return
            if self.path == "/api/worker-status":
                return self.json_response(worker_status(ledger.with_name("worker-status.json")))
            if self.path == "/api/journal":
                try:
                    return self.json_response({"archive": archive, "local": local_records(ledger)})
                except (OSError, sqlite3.Error, KeyError, ValueError, TypeError) as exc:
                    return self.json_response({"error": str(exc)}, 422)
            if self.path not in public_files:
                return self.json_response({"error": "страница не найдена"}, 404)
            name, typ = public_files[self.path]
            return self.send_payload(200, typ, (static / name).read_bytes())

        def do_POST(self):
            if not self.check_access():
                return
            if self.headers.get_all("Origin") != [self.origin()]:
                return self.json_response({"error": "запрос должен исходить из панели"}, 403)
            if self.path != "/api/action":
                return self.json_response({"error": "страница не найдена"}, 404)
            try:
                f.check(self.headers.get("Content-Type") == "application/json", "требуется application/json")
                sizes = self.headers.get_all("Content-Length", [])
                f.check(len(sizes) == 1 and not self.headers.get("Transfer-Encoding"), "неизвестный размер")
                size = int(sizes[0])
                f.check(0 < size <= MAX_REQUEST, "размер запроса превышает лимит или пуст")
                return self.json_response(action(f.read(self.rfile.read(size)), ledger))
            except (OSError, ValueError, OverflowError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
                return self.json_response({"error": str(exc)}, 422)
    return Web


def staging_config(args):
    settings = (args.staging_origin, args.staging_password_file, args.tls_cert, args.tls_key)
    bind = ip_address(args.bind)
    f.check(bind.version == 4, "dashboard supports IPv4 bind addresses")
    if any(settings) or str(bind) != "127.0.0.1":
        f.check(all(settings), "external staging requires HTTPS origin, TLS certificate/key, and owner password file")
        u = urlsplit(args.staging_origin)
        f.check(u.scheme == "https" and not u.username and not u.password and
                u.hostname and re.fullmatch(r"[a-z0-9.-]+", u.hostname) and
                not any((u.path, u.query, u.fragment)) and
                u.netloc == u.hostname + (f":{u.port}" if u.port else ""),
                "staging origin must be canonical https://host[:port]")
        try:
            with args.staging_password_file.open("rb") as handle:
                password = handle.read(130).removesuffix(b"\n").removesuffix(b"\r")
        except OSError as exc:
            raise ValueError("owner password file is unavailable") from exc
        f.check(bool(re.fullmatch(rb"[A-Za-z0-9_-]{32,128}", password)),
                "owner password format invalid; provision a random base64url secret of at least 32 characters")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(args.tls_cert, args.tls_key)
        return tls, b"Basic " + b64encode(b"owner:" + password)
    return None, None


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--staging-origin")
    parser.add_argument("--staging-password-file", type=Path)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--ledger", required=True, type=Path, help="отдельная записываемая SQLite-база")
    parser.add_argument("--audit-pack", type=Path, help="исходный ZIP отчёта GENESIS от 12 декабря")
    args = parser.parse_args(argv)
    try:
        tls, authorization = staging_config(args)
        ledger = args.ledger.resolve()
        archive = open_audit(args.audit_pack) if args.audit_pack else []
        with ThreadingHTTPServer((args.bind, args.port),
                                 handler(ledger, archive, staging_origin=args.staging_origin,
                                         authorization=authorization)) as server:
            if tls:
                server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
                # Bound the handshake in the request thread's first socket IO.
            public = args.staging_origin or f"http://127.0.0.1:{server.server_port}"
            print(f"SEFIROT GENESIS: {public}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
