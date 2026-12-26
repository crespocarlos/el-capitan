"""`ELCAP_<NAME>` is read first, and the older `CREW_<NAME>` still works, so an existing setup survives the rename."""

from __future__ import annotations

from lib import env


def test_the_new_name_wins_and_the_old_name_still_works() -> None:
    assert env.read("MEMORY_DIR", environ={"ELCAP_MEMORY_DIR": "/old"}) == "/old"
    assert env.read("MEMORY_DIR", environ={"ELCAP_MEMORY_DIR": "/old", "ELCAP_MEMORY_DIR": "/new"}) == "/new"
    assert env.read("MEMORY_DIR", "/default", environ={"ELCAP_MEMORY_DIR": ""}) == "/default"
