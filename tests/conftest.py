"""Shared test helpers: fixture loading and the fake transport.

The fetch layer takes an injectable transport, so recorded responses need no
HTTP mocking library (requirements section 10).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from erga.http import Response

FIXTURES = Path(__file__).parent / "fixtures"

# A configured member's name on a stranger's profile, the stranger's iD
# attached: the shape that must never publish the iD beside the member.
HOMONYM = {
    "id": "https://openalex.org/A5000000077",
    "display_name": "Josiah Carberry",
    "orcid": "https://orcid.org/9999-0000-0000-0077",
}


def load_fixture(*parts: str) -> Any:
    return json.loads(FIXTURES.joinpath(*parts).read_text(encoding="utf-8"))


def no_sleep(_seconds: float) -> None:
    return None


def add_pages(
    transport: FakeTransport,
    path: str,
    subset: dict[str, str],
    pages: list[list[object]],
    count: int | None = None,
) -> None:
    """Route one cursor-walked listing: page one at `*`, then `page-2`, `page-3`...

    Every page carries the listing's count, by default its distinct ids, as
    OpenAlex's complete pages do.
    """
    if count is None:
        count = len(_distinct_ids(row for rows in pages for row in rows))
    cursors = ["*", *(f"page-{n}" for n in range(2, len(pages) + 1))]
    following: list[str | None] = [*cursors[1:], None]
    for rows, cursor, next_cursor in zip(pages, cursors, following, strict=True):
        transport.add(path, {**subset, "cursor": cursor}, listing(rows, count, next_cursor))


def listing(
    rows: list[Any], count: int | None = None, next_cursor: str | None = None
) -> dict[str, Any]:
    """A listing page: the rows, the listing's count (by default the rows'
    distinct ids) and the cursor to the next page (by default none)."""
    total = len(_distinct_ids(rows)) if count is None else count
    return {"results": rows, "meta": {"next_cursor": next_cursor, "count": total}}


def _distinct_ids(rows: Any) -> set[object]:
    return {row["id"] for row in rows if isinstance(row, dict) and "id" in row}


class FakeTransport:
    """Routes requests to canned responses; unexpected requests fail the test."""

    def __init__(self) -> None:
        self.routes: list[tuple[str, dict[str, str], Response]] = []
        self.calls: list[tuple[str, dict[str, str]]] = []

    def add(
        self, url_part: str, params_subset: dict[str, str], data: Any, status: int = 200
    ) -> None:
        self.routes.append((url_part, params_subset, Response(status, data)))

    def __call__(self, url: str, params: dict[str, str]) -> Response:
        self.calls.append((url, dict(params)))
        for url_part, subset, response in self.routes:
            if url_part in url and all(params.get(k) == v for k, v in subset.items()):
                return response
        raise AssertionError(f"unexpected request: {url} {params}")
