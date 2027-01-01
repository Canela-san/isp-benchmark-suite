"""Thousands of rows in a single answer: the same rows, and no waiting for who else is working."""

from __future__ import annotations

import json
import random
import sqlite3
import struct
import threading
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from ispbench.domain import RunBundle
from ispbench.storage import Database
from ispbench.storage.whole_list import lines
from tests.factories import make_run, make_scenario


def test_numbers_and_texts_come_back_as_they_were() -> None:
    chance = random.Random(7)  # noqa: S311 - numbers for a test
    some = [struct.unpack("d", chance.randbytes(8))[0] for _ in range(4000)]
    some = [x for x in some if x == x and abs(x) != float("inf")]
    some += [chance.uniform(-1000, 1000) for _ in range(4000)] + [0.1, 1 / 3, 5.0, -0.0, 1e300]
    texts = ["", "a\nb", 'aspas " e \\ barra', "ação 🏠", "\u2028\u2029\t\r", None]
    rows = [(i, x, texts[i % len(texts)]) for i, x in enumerate(some)]
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE t (n INTEGER, x REAL, s TEXT)")
        conn.executemany("INSERT INTO t VALUES (?, ?, ?)", rows)
        found = lines(conn, "json_array(n, x, s)", "FROM t ORDER BY n DESC")
        assert [tuple(json.loads(line)) for line in found] == rows[::-1]
        assert lines(conn, "json_array(n)", "FROM t WHERE n < ?", (0,)) == []


def test_the_list_is_the_same_as_one_by_one(tmp_path: Path) -> None:
    scenario = make_scenario()
    bundles = [
        RunBundle(run=make_run(scenario.id, title=f'nº {i} "x"\n', notes="uma\noutra",
                               link_mbps=1 / 3, tags=("a", "b\tc")))
        for i in range(3)
    ]  # fmt: skip
    with Database.open(tmp_path / "a.db") as db:
        db.scenarios.add(scenario)
        for bundle in bundles:
            db.runs.add(bundle)
        listed = {r.id: r for r in db.runs.select()}
        for bundle in bundles:
            one, alone = listed[bundle.run.id], db.runs.get(bundle.run.id)
            assert alone is not None
            assert replace(one, context={}) == replace(alone, context={})
            assert dict(one.context) == dict(alone.context)
        two = [b.run.id for b in bundles[:2]]
        assert [r.id for r in db.runs.listed(two)] == two
        again = {r.id: r for r in db.runs.select(scenario_id=scenario.id)}
        db.runs.set_starred(two[:1], True)
        changed = {r.id: r for r in db.runs.select(scenario_id=scenario.id)}
        assert changed[two[0]].starred and not again[two[0]].starred
        assert changed[two[1]] is again[two[1]]  # what did not change is the same object


def test_who_reads_a_list_does_not_wait_for_the_others() -> None:
    """Row by row, with another thread working, 20,000 rows are 20,000 waits of 5 ms."""
    working = True

    def work() -> None:
        n = 0
        while working:
            n += 1

    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE t (n INTEGER)")
        conn.executemany("INSERT INTO t VALUES (?)", ((i,) for i in range(20_000)))
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        try:
            began = time.perf_counter()
            assert len(lines(conn, "json_array(n)", "FROM t")) == 20_000
            took = time.perf_counter() - began
        finally:
            working = False
            thread.join()
    assert took < 2.0
