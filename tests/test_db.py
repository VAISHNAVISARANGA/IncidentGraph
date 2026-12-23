import os
from functools import partial

import psycopg
import pytest
from langgraph.types import Command

from app.cli import INCIDENTS
from app.db import URL, checkpointer, hybrid_search, migrate, seed
from app.graph import build_graph

pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="DATABASE_URL not set")


@pytest.fixture
def conn():
    with psycopg.connect(URL, autocommit=True) as c:
        migrate(c)
        seed(c)
        migrate(c)  # safe to repeat
        seed(c)
        yield c


def test_hybrid_search_ranks_and_cites(conn):
    top = hybrid_search(conn, "connection pool timeout", "checkout", "prod", 2)[0]
    assert top["source_ref"] == "RB-DB@v1" and top["passage"]


def test_resume_after_reconnect(conn):
    cfg = {"configurable": {"thread_id": f"t-{os.urandom(4).hex()}"}}
    search = partial(hybrid_search, conn)
    with checkpointer() as saver:
        paused = build_graph(saver, search).invoke({"incident": INCIDENTS["pool"]}, cfg)
    assert "__interrupt__" in paused
    with checkpointer() as saver:  # new connection, new graph
        done = build_graph(saver, search).invoke(Command(resume="approve"), cfg)
    assert done["action_state"] == "simulated_executed"
