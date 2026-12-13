"""Verify and restore a GENESIS backup into a clean app-private journal."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sqlite3

from research.genesis import dashboard, forward as f

MAX_FILE = 32 * 1024 * 1024
MAX_RECORDS = 1000
MAX_ARTIFACT = 16 * 1024 * 1024
EXPECT = {"records": ["stage", "source_id", "fixture_key", "record_digest", "record"],
          "cycle_artifacts": ["sha", "raw"]}


def reconnect(path, *, immutable=False):
    mode = "ro&immutable=1" if immutable else "ro"
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        return db
    except BaseException:
        db.close()
        raise


def empty_destination(ledger, inbox):
    f.check(not ledger.is_symlink() and not any(inbox.iterdir()),
            "Восстановление доступно только в пустом журнале и очереди")
    if ledger.exists():
        with closing(reconnect(ledger)) as db:
            f.check(db.execute("SELECT 1 FROM records LIMIT 1").fetchone() is None,
                    "Журнал не пуст: текущие данные не перезаписаны")
            artifacts = db.execute("SELECT 1 FROM sqlite_schema WHERE name='cycle_artifacts'").fetchone()
            if artifacts:
                f.check(db.execute("SELECT 1 FROM cycle_artifacts LIMIT 1").fetchone() is None,
                        "Архив доказательств не пуст")
    f.check(not any(Path(str(ledger) + kind).exists() for kind in ("-wal", "-shm", "-journal")),
            "Активная транзакция или незакрытая база")


def restore_paths(src, data, ledger, inbox, *, research_table=None):
    src = Path(src).resolve(strict=True)
    f.check(src != ledger and src.is_file() and 512 <= src.stat().st_size <= MAX_FILE,
            "Неподдерживаемый размер или путь резервной копии")
    empty_destination(ledger, inbox)
    with TemporaryDirectory(prefix=".restore-", dir=data) as folder:
        tmp = Path(folder) / "validated.sqlite3"
        with closing(reconnect(src, immutable=True)) as original, closing(f.open_ledger(tmp)) as db:
            schema = original.execute(
                "SELECT name,type FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if research_table is not None:
                f.check(research_table == 'genesis_research_backup_v2' and
                        (research_table,'table') in schema, "Отсутствует раздел RESEARCH")
                schema.remove((research_table,'table'))
            tables = {name for name, kind in schema if name in EXPECT and kind == "table"}
            f.check("records" in tables and len(tables) == len(schema),
                    "Копия содержит неподдерживаемые таблицы или объекты")
            f.check(original.execute("PRAGMA quick_check(1)").fetchone() == ("ok",),
                    "Резервная копия повреждена")
            for name in tables:
                cols = [row[1] for row in original.execute(f"PRAGMA table_info({name})")]
                f.check(cols == EXPECT[name], "Формат копии несовместим")
            with db:
                size = 0
                records = original.execute("SELECT stage,source_id,fixture_key,record_digest,record FROM records")
                for i, (stage, source, key, digest, raw) in enumerate(records, 1):
                    f.check(i <= MAX_RECORDS and all(type(v) is str for v in (stage, source, key, digest, raw))
                            and stage in ("seal", "score") and len(raw) <= MAX_ARTIFACT,
                            "Неверная запись журнала")
                    obj = f.read(raw)
                    f.check(raw == f.dump(obj) and digest == f.digest(obj),
                            "Контрольная сумма записи не совпала")
                    match = obj["match"] if stage == "score" else f.verify_seal(obj)[0]
                    synthetic = obj["synthetic"]
                    f.check(type(synthetic) is bool, "Тип происхождения записи не указан")
                    ns = "synthetic" if synthetic else "real"
                    expect = f.dump([ns, match["league"], match["competition_profile"],
                                     f.z(f.timestamp(match["kickoff"])),
                                     *sorted((match["home"], match["away"]))])
                    f.check(key == expect and source == f"{ns}:{match['id']}",
                            "Несовпадение идентичности матча")
                    db.execute("INSERT INTO records VALUES (?,?,?,?,?)", (stage, source, key, digest, raw))
                    size += 1
                if "cycle_artifacts" in tables:
                    db.execute("CREATE TABLE cycle_artifacts (sha TEXT PRIMARY KEY NOT NULL, raw BLOB NOT NULL)")
                    for j, (digest, raw) in enumerate(original.execute("SELECT sha,raw FROM cycle_artifacts"), 1):
                        f.check(j <= MAX_RECORDS * 3 and type(raw) is bytes and len(raw) <= MAX_ARTIFACT
                                and digest == f.sha(raw), "Повреждено доказательство цикла")
                        db.execute("INSERT INTO cycle_artifacts VALUES (?,?)", (digest, raw))
        # A score must be linked to its exact original seal, not only internally hashed.
        views = dashboard.local_records(tmp)
        with closing(reconnect(tmp)) as verifier:
            for row, in verifier.execute("SELECT record FROM records WHERE stage='score'"):
                score = f.read(row)
                match, ns = score["match"], "synthetic" if score["synthetic"] else "real"
                old = verifier.execute("SELECT record_digest FROM records WHERE stage='seal' AND source_id=?",
                                       (ns + ":" + match["id"],)).fetchone()
                f.check(old == (score["sealed_forecast_reference"],), "Оценка не связана с исходной печатью")
            f.check(verifier.execute("PRAGMA integrity_check").fetchone() == ("ok",),
                    "Восстановленная база повреждена")
        empty_destination(ledger, inbox)
        os.chmod(tmp, 0o600)
        os.replace(tmp, ledger)
    return {"status": "RESTORED", "matches": len(views), "records": size,
            "queue_restored": False, "scope": f.SCOPE}
