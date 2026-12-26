"""`ELCAP_<NAME>` is the only name read; an empty value falls back to the default."""

from __future__ import annotations

from lib import env


def test_only_the_elcap_name_is_read() -> None:
    assert env.read("MEMORY_DIR", "/default", environ={"ELCAP_MEMORY_DIR": "/new"}) == "/new"
    assert env.read("MEMORY_DIR", "/default", environ={"ELCAP_MEMORY_DIR": ""}) == "/default"
