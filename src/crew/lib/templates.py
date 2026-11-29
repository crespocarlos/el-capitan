"""Model-facing prose kept out of code: a `.md` template under `<package>/prompts/`, shipped as package data.

`fill` renders it with one Jinja2 environment per package (`PackageLoader`, so an installed venv reads the same bytes
as the checkout): fields are `{{ name }}`, an undefined one raises KeyError (`StrictUndefined`), nothing is escaped,
and the file's final newline is not part of the text. Jinja2 loads on the first fill, never at import.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jinja2 import Environment


@cache
def environment(package: str) -> Environment:
    """The Jinja2 environment over `<package>/prompts/`."""
    from jinja2 import Environment, PackageLoader, StrictUndefined

    # No autoescape: the output is Markdown a model reads, never HTML.
    return Environment(
        loader=PackageLoader(package, "prompts"),
        undefined=StrictUndefined,
        autoescape=False,  # noqa: S701
        keep_trailing_newline=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def fill(module: str, name: str, **values: object) -> str:
    """The template `prompts/<name>` beside `module` (the caller's `__name__`) with every `{{ field }}` set from `values`."""
    from jinja2 import UndefinedError

    try:
        return environment(module.rpartition(".")[0]).get_template(name).render(values)
    except UndefinedError as error:
        raise KeyError(str(error)) from error
