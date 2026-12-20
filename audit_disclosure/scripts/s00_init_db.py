"""s00 DB·테이블 만들기 — sql/schema.sql 을 그대로 실행한다 (CREATE … IF NOT EXISTS 라 여러 번 돌려도 안전)."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ROOT, connect, log  # noqa: E402


def main():
    sql = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    sql = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    conn = connect(database=None)
    cur = conn.cursor()
    for stmt in (s.strip() for s in sql.split(";")):
        if stmt:
            cur.execute(stmt)
    conn.commit()
    cur.execute("SHOW TABLES FROM dart_audit")
    log("dart_audit 테이블: " + ", ".join(r[0] for r in cur.fetchall()))


if __name__ == "__main__":
    main()
