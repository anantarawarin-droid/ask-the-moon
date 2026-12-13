"""One-off copy of every table from the old database (DATABASE_URL, read-only)
to a new Postgres (MIGRATE_TARGET_URL). Temporary: remove after the cut-over.

Runs in a background thread only when MIGRATE_TARGET_URL is set and points at a
different database than DATABASE_URL. It never raises into the web app, never
writes to the source, and never logs row contents or connection strings.
"""

from __future__ import annotations

import os
import threading
import time
import traceback

# Parents before children (foreign keys point at moon_users).
TABLES = [
    "moon_users",
    "moon_visitors",
    "moon_orders",
    "moon_reservations",
    "moon_daily_draws",
    "moon_poll_votes",
    "moon_feedback",
    "moon_checkins",
    "moon_sessions",
    "moon_streak_grants",
    "moon_reviews",
]
BATCH = 500


def _log(msg: str) -> None:
    print(f"[MIGRATE] {msg}", flush=True)


def _connect(credits, cfg):
    import ssl as _ssl

    ctx = _ssl.create_default_context() if cfg["sslmode"] != "disable" else None
    dbapi = credits._import_pg8000()
    conn = dbapi.connect(
        host=cfg["host"], port=cfg["port"], user=cfg["user"], password=cfg["password"],
        database=cfg["database"], ssl_context=ctx, timeout=30, application_name="ask-the-moon-migrate",
    )
    conn.autocommit = False
    return conn


def _same_db(a: dict, b: dict) -> bool:
    return (a["host"], a["port"], a["database"], a["user"]) == (b["host"], b["port"], b["database"], b["user"])


def _columns(cur, table: str) -> list[str]:
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
        (table,),
    )
    return [r[0] for r in cur.fetchall()]


def _count_and_hash(cur, table: str, cols: list[str]) -> tuple[int, str]:
    row = "ROW(" + ", ".join("t." + c for c in cols) + ")::text"
    cur.execute(f"SELECT count(*), md5(coalesce(string_agg({row}, '|' ORDER BY {row}), '')) FROM {table} t")
    n, h = cur.fetchone()
    return int(n), str(h)


def run() -> bool:
    import credits

    src_raw = os.environ.get("DATABASE_URL", "")
    dst_raw = os.environ.get("MIGRATE_TARGET_URL", "")
    src_cfg = credits.parse_database_url(src_raw)
    dst_cfg = credits.parse_database_url(dst_raw)
    if _same_db(src_cfg, dst_cfg):
        _log("target is the same database as DATABASE_URL; nothing to do")
        return False

    _log(f"starting copy of {len(TABLES)} tables (source read-only, target TLS "
         f"{'off' if dst_cfg['sslmode'] == 'disable' else 'on'})")
    started = time.time()
    src = _connect(credits, src_cfg)
    dst = _connect(credits, dst_cfg)
    try:
        s = src.cursor()
        # Consistent, read-only snapshot of the source; nothing can be written to it.
        s.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        s.execute("SET LOCAL TIME ZONE 'UTC'")  # LOCAL: nothing leaks into a shared pooler session
        d = dst.cursor()
        d.execute("SET TIME ZONE 'UTC'")

        # 0. moon_poll_votes exists in Neon but the app no longer creates it.
        d.execute(
            "CREATE TABLE IF NOT EXISTS moon_poll_votes ("
            "voter_hash TEXT PRIMARY KEY, "
            "\"option\" TEXT NOT NULL CHECK (\"option\" IN ('yes', 'no')), "
            "created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )

        # 1. Same schema, constraints and indexes as the app itself creates.
        for stmt in [x for x in credits.SCHEMA.split(";") if x.strip()]:
            d.execute(stmt)
        dst.commit()
        _log("target schema ready")

        # 2. Column lists must match exactly.
        cols: dict[str, list[str]] = {}
        for t in TABLES:
            sc, dc = _columns(s, t), _columns(d, t)
            if not sc:
                raise RuntimeError(f"{t}: missing on source")
            if set(sc) != set(dc):
                raise RuntimeError(f"{t}: column mismatch source={sc} target={dc}")
            cols[t] = sc

        # 3. Replace target contents in one transaction (safe to re-run).
        d.execute("TRUNCATE " + ", ".join(TABLES) + " CASCADE")
        for t in TABLES:
            collist = ", ".join(cols[t])
            one = "(" + ", ".join(["%s"] * len(cols[t])) + ")"
            s.execute(f"SELECT {collist} FROM {t}")
            total = 0
            while True:
                rows = s.fetchmany(BATCH)
                if not rows:
                    break
                flat = [v for row in rows for v in row]
                d.execute(f"INSERT INTO {t} ({collist}) VALUES " + ", ".join([one] * len(rows)), flat)
                total += len(rows)
            _log(f"copied {t}: {total} rows")
        dst.commit()

        # 4. Verify counts and a content checksum of every table on both sides.
        ok = True
        for t in TABLES:
            sn, sh = _count_and_hash(s, t, cols[t])
            dn, dh = _count_and_hash(d, t, cols[t])
            same = sn == dn and sh == dh
            ok = ok and same
            _log(f"{t}: {sn} -> {dn} {'OK' if same else 'MISMATCH'}")
        src.rollback()
        dst.rollback()
        secs = time.time() - started
        if ok:
            _log(f"DONE all {len(TABLES)} tables match (counts + checksums) in {secs:.1f}s")
        else:
            _log("FAILED: at least one table does not match")
        return ok
    finally:
        for c in (src, dst):
            try:
                c.close()
            except Exception:
                pass


def _worker() -> None:
    try:
        time.sleep(5)  # let the web server come up first
        run()
    except BaseException as exc:  # never take the web app down
        _log(f"ERROR {type(exc).__name__}: {str(exc)[:300]}")
        try:
            traceback.print_exc()
        except Exception:
            pass
        import sys
        sys.stdout.flush()
        sys.stderr.flush()


def start_background() -> None:
    target = os.environ.get("MIGRATE_TARGET_URL", "").strip()
    if not target or target == os.environ.get("DATABASE_URL", "").strip():
        return
    threading.Thread(target=_worker, name="migrate-once", daemon=True).start()
