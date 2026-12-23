"""Migrations, runbook seeding, hybrid search and durable checkpoints."""
import hashlib
import math
import os
import re
from contextlib import contextmanager
from pathlib import Path

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.types.json import Jsonb

from .agents import RUNBOOKS

ROOT = Path(__file__).parents[1]
URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/incidents")


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def embed(text: str) -> str:
    """Mock embedding: hashed bag of words. It is not semantic."""
    v = [0.0] * 64
    for w in words(text):
        v[int(hashlib.sha256(w.encode()).hexdigest(), 16) % 64] += 1
    norm = math.sqrt(sum(x * x for x in v)) or 1
    return str([x / norm for x in v])


def migrate(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(1)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if not conn.execute("SELECT 1 FROM schema_migrations WHERE name=%s", [path.name]).fetchone():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", [path.name])


def seed(conn: psycopg.Connection) -> None:
    with conn.transaction():
        for r in RUNBOOKS:
            text = f'{r["cause"].replace("_", " ")}. {" ".join(r["keywords"])}. {r["remediation"]}'
            conn.execute("INSERT INTO runbooks (id,version,service,environment,data) VALUES (%s,%s,%s,%s,%s) "
                         "ON CONFLICT DO NOTHING",
                         [r["id"], r["version"], r["service"], r["environment"], Jsonb(r)])
            conn.execute("INSERT INTO runbook_chunks (runbook_id,version,chunk_no,content,embedding) "
                         "VALUES (%s,%s,0,%s,%s) ON CONFLICT DO NOTHING",
                         [r["id"], r["version"], text, embed(text)])


SEARCH = """
WITH latest AS (
  SELECT DISTINCT ON (id) * FROM runbooks
  WHERE service IN (%(service)s,'*') AND environment IN (%(env)s,'*') ORDER BY id, version DESC),
c AS (SELECT c.*, l.data FROM runbook_chunks c JOIN latest l ON l.id=c.runbook_id AND l.version=c.version),
kw AS (SELECT runbook_id, chunk_no, row_number() OVER (ORDER BY ts_rank(tsv,q) DESC, runbook_id) r
       FROM c, to_tsquery('english', %(tsq)s) q WHERE tsv @@ q LIMIT 20),
vec AS (SELECT runbook_id, chunk_no, row_number() OVER (ORDER BY embedding <=> %(vec)s::vector, runbook_id) r
        FROM c LIMIT 20),
fused AS (SELECT runbook_id, chunk_no, sum(1.0/(60+r)) score
          FROM (SELECT * FROM kw UNION ALL SELECT * FROM vec) x GROUP BY 1,2)
SELECT c.data, c.content, c.version, f.score FROM fused f JOIN c USING (runbook_id, chunk_no)
ORDER BY f.score DESC, c.runbook_id
"""


def hybrid_search(conn, query: str, service: str, environment: str, k: int) -> list[dict]:
    rows = conn.execute(SEARCH, {"service": service, "env": environment, "vec": embed(query),
                                 "tsq": " | ".join(sorted(set(words(query))))}).fetchall()
    found: dict[str, dict] = {}
    for data, passage, version, score in rows:  # best chunk per runbook
        found.setdefault(data["id"], {**data, "passage": passage, "score": float(score),
                                      "source_ref": f'{data["id"]}@v{version}'})
    return list(found.values())[:k]


@contextmanager
def checkpointer(url: str = URL):
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
        yield saver


if __name__ == "__main__":
    with psycopg.connect(URL, autocommit=True) as c:
        migrate(c)
        seed(c)
    print("migrated and seeded")
