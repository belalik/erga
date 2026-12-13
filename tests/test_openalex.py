from __future__ import annotations

import pytest

from conftest import FakeTransport, add_pages, listing, no_sleep
from erga.config import AuthorConfig
from erga.errors import FetchError
from erga.http import Response, Transport, request_with_retry
from erga.openalex import WALK_SORT, OpenAlexClient, strip_openalex_host


def profile(author_id: str, name: str = "Someone", works: int = 10) -> dict[str, object]:
    return {
        "id": f"https://openalex.org/{author_id}",
        "display_name": name,
        "display_name_alternatives": [],
        "works_count": works,
    }


def client_with(transport: Transport) -> OpenAlexClient:
    return OpenAlexClient(transport, mailto="m@example.org", delay=0.0, sleep=no_sleep)


def test_strip_openalex_host() -> None:
    assert strip_openalex_host("https://openalex.org/W123") == "W123"
    assert strip_openalex_host("W123") == "W123"


def test_resolve_author_orcid_may_split() -> None:
    transport = FakeTransport()
    transport.add(
        "/authors",
        {"filter": "orcid:0000-0002-1825-0097"},
        listing([profile("A1"), profile("A2")]),
    )
    resolved = client_with(transport).resolve_author(
        AuthorConfig(name="X", orcid="0000-0002-1825-0097")
    )
    assert resolved.ids == ["A1", "A2"]


def test_resolve_author_walks_every_orcid_page() -> None:
    # Tracking and the declared home cover every profile the iD carries, so
    # a page-one head must not stand in for the listing.
    transport = FakeTransport()
    add_pages(
        transport,
        "/authors",
        {"filter": "orcid:0000-0002-1825-0097"},
        [[profile("A1"), profile("A2")], [profile("A3")]],
    )
    transport.add("/authors/A9", {}, profile("A9"))
    resolved = client_with(transport).resolve_author(
        AuthorConfig(name="X", orcid="0000-0002-1825-0097", openalex_id="A9")
    )
    assert resolved.ids == ["A1", "A2", "A3", "A9"]
    assert [p.id for p in resolved.orcid_profiles] == ["A1", "A2", "A3"]


def test_resolve_author_pinned_id_adds_profile() -> None:
    transport = FakeTransport()
    transport.add("/authors", {"filter": "orcid:0000-0002-1825-0097"}, listing([profile("A1")]))
    transport.add("/authors/A9", {}, profile("A9"))
    resolved = client_with(transport).resolve_author(
        AuthorConfig(name="X", orcid="0000-0002-1825-0097", openalex_id="A9")
    )
    assert resolved.ids == ["A1", "A9"]


def test_resolve_author_missing_pinned_id_aborts() -> None:
    transport = FakeTransport()
    transport.add("/authors/A404", {}, None, status=404)
    with pytest.raises(FetchError, match="A404"):
        client_with(transport).resolve_author(AuthorConfig(name="X", openalex_id="A404"))


def test_fetch_works_paginates_and_dedups() -> None:
    # W2 on both pages, nothing missing: the walk matches its count of
    # three and counts on its first try.
    transport = FakeTransport()
    add_pages(
        transport,
        "/works",
        {},
        [
            [{"id": "https://openalex.org/W1"}, {"id": "https://openalex.org/W2"}],
            [{"id": "https://openalex.org/W2"}, {"id": "https://openalex.org/W3"}],
        ],
    )
    works = client_with(transport).fetch_works(["A1"])
    assert sorted(w["id"] for w in works) == [
        "https://openalex.org/W1",
        "https://openalex.org/W2",
        "https://openalex.org/W3",
    ]
    assert len(transport.calls) == 2


GARBLED_PAGES = [
    {"meta": {"next_cursor": None}},  # no results: read leniently, the walk's end
    {"results": None},
    {"results": {"id": "https://openalex.org/W2"}},
    {"results": [None]},
    {"results": [{"display_name": "no id"}]},
    {"results": [{"id": 2}]},
    {"results": [{"id": ""}]},
]


def _garbled_second_page(transport: FakeTransport, path: str, first: object, body: object) -> None:
    transport.add(path, {"cursor": "*"}, listing([first], 2, "page-2"))
    transport.add(path, {"cursor": "page-2"}, body)


@pytest.mark.parametrize("body", GARBLED_PAGES)
def test_fetch_works_aborts_on_a_garbled_page(body: object) -> None:
    """A garbled page mid-walk must fail the fetch, never end it as a
    smaller corpus the build would then write."""
    transport = FakeTransport()
    _garbled_second_page(transport, "/works", {"id": "https://openalex.org/W1"}, body)
    with pytest.raises(FetchError, match="a listing page without record ids"):
        client_with(transport).fetch_works(["A1"])


@pytest.mark.parametrize("body", GARBLED_PAGES)
def test_resolve_author_aborts_on_a_garbled_page(body: object) -> None:
    """Tracking rests on every profile an iD carries, so a garbled page
    must not shorten the list either."""
    transport = FakeTransport()
    _garbled_second_page(transport, "/authors", profile("A1"), body)
    with pytest.raises(FetchError, match="a listing page without record ids"):
        client_with(transport).resolve_author(AuthorConfig(name="X", orcid="9999-0000-0000-0001"))


def _queued(*bodies: object) -> tuple[Transport, list[dict[str, str]]]:
    """A transport answering each request with the next body, whatever it asks."""
    calls: list[dict[str, str]] = []
    pending = list(bodies)

    def transport(url: str, params: dict[str, str]) -> Response:
        calls.append(dict(params))
        return Response(200, pending.pop(0))

    return transport, calls


def _page(ids: str, count: int, *, more: bool = False) -> dict[str, object]:
    rows = [{"id": f"https://openalex.org/{work_id}"} for work_id in ids.split()]
    return listing(rows, count, "next" if more else None)


def _assert_one_sorted_listing(calls: list[dict[str, str]]) -> None:
    """Every request, re-walks included, asks for the same sorted listing."""
    assert {(p["filter"], p["sort"]) for p in calls} == {("author.id:A1", WALK_SORT)}


def _ids(works: list[dict[str, object]]) -> list[str]:
    return sorted(strip_openalex_host(str(work["id"])) for work in works)


def test_a_walk_short_of_its_count_is_walked_again() -> None:
    """The 2026-11-30 shape: a walk repeats one work and skips another, so
    the id dedup leaves a corpus one short that passes for whole."""
    transport, calls = _queued(
        _page("W1 W2", 3, more=True),
        _page("W2", 3),  # W2 again, W3 never
        _page("W1 W2", 3, more=True),
        _page("W3", 3),
    )
    works = client_with(transport).fetch_works(["A1"])
    assert _ids(works) == ["W1", "W2", "W3"]
    assert [p["cursor"] for p in calls] == ["*", "next", "*", "next"]
    _assert_one_sorted_listing(calls)


@pytest.mark.parametrize(
    "first_walk",
    [
        # The records match neither count.
        (_page("W1", 2, more=True), _page("W2 W3", 3)),
        # The records match the first count, a later page reports another.
        (_page("W1", 2, more=True), _page("W2", 3)),
    ],
)
def test_a_count_that_changes_mid_walk_is_walked_again(
    first_walk: tuple[dict[str, object], ...],
) -> None:
    # Pages that disagree on the count may straddle an update: neither
    # total can be trusted, even when the records match one of them.
    transport, calls = _queued(*first_walk, _page("W1 W2", 2, more=True), _page("", 2))
    works = client_with(transport).fetch_works(["A1"])
    assert _ids(works) == ["W1", "W2"]
    assert [p["cursor"] for p in calls] == ["*", "next", "*", "next"]
    _assert_one_sorted_listing(calls)


def test_a_timed_out_page_is_walked_again() -> None:
    """OpenAlex cuts a search off at five seconds and marks the page
    `timed_out`, its rows and count both partial, so they can agree."""
    cut_off = listing([{"id": "https://openalex.org/W1"}], 1)
    cut_off["meta"]["timed_out"] = True
    transport, calls = _queued(cut_off, _page("W1 W2", 2))
    works = client_with(transport).fetch_works(["A1"])
    assert _ids(works) == ["W1", "W2"]
    assert len(calls) == 2


@pytest.mark.parametrize(("ids", "count"), [("W1", 2), ("W1 W2 W3", 2)])
def test_a_walk_never_whole_fails_the_fetch(ids: str, count: int) -> None:
    """No partial corpus, nor one with records the count does not name:
    the build aborts and the output in place stays."""
    transport, calls = _queued(*[_page(ids, count)] * 3)
    sleeps: list[float] = []
    client = OpenAlexClient(transport, mailto="m@example.org", delay=0.0, sleep=sleeps.append)
    with pytest.raises(
        FetchError,
        match=rf"\(filter author.id:A1\): 3 cursor walks never returned the listing whole,"
        rf" the last with {len(ids.split())} distinct records against a count of {count}",
    ):
        client.fetch_works(["A1"])
    assert len(calls) == 3
    _assert_one_sorted_listing(calls)
    # A pause before each re-walk, longer each time, so an update can finish.
    assert [s for s in sleeps if s] == [10.0, 20.0]


@pytest.mark.parametrize(
    "meta",
    [None, [], {}, {"count": None}, {"count": "3"}, {"count": True}, {"count": -1}],
)
@pytest.mark.parametrize("on_page", [1, 2])
def test_a_listing_page_without_a_count_fails_the_fetch(meta: object, on_page: int) -> None:
    body: dict[str, object] = {"results": [{"id": "https://openalex.org/W2"}]}
    if meta is not None:
        body["meta"] = meta
    pages = [body] if on_page == 1 else [_page("W1", 2, more=True), body]
    transport, _ = _queued(*pages)
    client = client_with(transport)
    with pytest.raises(FetchError, match="a listing page without a record count"):
        client.fetch_works(["A1"])


def test_a_profile_repeated_across_pages_resolves_once() -> None:
    transport = FakeTransport()
    add_pages(
        transport,
        "/authors",
        {"filter": "orcid:0000-0002-1825-0097"},
        [[profile("A1"), profile("A2")], [profile("A2"), profile("A3")]],
    )
    resolved = client_with(transport).resolve_author(
        AuthorConfig(name="X", orcid="0000-0002-1825-0097")
    )
    assert resolved.ids == ["A1", "A2", "A3"]


def test_every_cursor_walk_is_sorted_on_the_id() -> None:
    """Without a sort, ties in OpenAlex's default order trade places
    between requests; every walk erga makes must carry one."""
    transport = FakeTransport()
    transport.add("/authors", {}, listing([profile("A1")]))
    transport.add("/works", {}, listing([{"id": "https://openalex.org/W1"}]))
    client = client_with(transport)
    client.resolve_author(AuthorConfig(name="X", orcid="0000-0002-1825-0097"))
    client.fetch_works(["A1"])
    client.in_listing(["W1"], include_xpac=False)
    client.works_by_byline("Nair", exclude_ids=[], limit=10)
    assert len(transport.calls) == 4
    # Literal wire values: the constant could drift to a value the API rejects.
    assert {(p["sort"], p["per-page"]) for _, p in transport.calls} == {("openalex_id", "100")}


def test_fetch_works_batches_authors_with_or_pipe() -> None:
    transport = FakeTransport()
    ids = [f"A{i}" for i in range(150)]
    transport.add("/works", {"filter": "author.id:" + "|".join(ids[:100])}, listing([]))
    transport.add("/works", {"filter": "author.id:" + "|".join(ids[100:])}, listing([]))
    assert client_with(transport).fetch_works(ids) == []
    assert len(transport.calls) == 2


def test_fetch_works_passes_xpac_and_credentials() -> None:
    transport = FakeTransport()
    transport.add("/works", {}, listing([]))
    client = OpenAlexClient(
        transport, mailto="m@example.org", api_key="secret", delay=0.0, sleep=no_sleep
    )
    client.fetch_works(["A1"], include_xpac=True)
    _, params = transport.calls[0]
    assert params["include_xpac"] == "true"
    assert params["api_key"] == "secret"
    assert params["mailto"] == "m@example.org"


@pytest.mark.parametrize(
    ("name", "phrases"),
    [
        # Every rotation, so a byline printed surname-first still matches.
        ("Priya K. Nair", '"Priya K Nair"~2 OR "K Nair Priya"~2 OR "Nair Priya K"~2'),
        # Filter and search syntax in a name reduces to its words.
        ('Wei* "Zhang",|(x)\'', '"Wei Zhang x"~2 OR "Zhang x Wei"~2 OR "x Wei Zhang"~2'),
        # An apostrophe inside a word stays: the index keeps "O'Brien" whole.
        ("Sean O'Brien", '"Sean O\'Brien"~2 OR "O\'Brien Sean"~2'),
        (
            "Sean O\N{RIGHT SINGLE QUOTATION MARK}Brien",
            '"Sean O\N{RIGHT SINGLE QUOTATION MARK}Brien"~2 OR '
            '"O\N{RIGHT SINGLE QUOTATION MARK}Brien Sean"~2',
        ),
        # Diacritics: as written, then without, since bylines print both.
        (
            "José García",
            '"José García"~2 OR "García José"~2 OR "Jose Garcia"~2 OR "Garcia Jose"~2',
        ),
        # Typed decomposed, the same name composes before it splits.
        (
            "Jose\N{COMBINING ACUTE ACCENT} Garci\N{COMBINING ACUTE ACCENT}a",
            '"José García"~2 OR "García José"~2 OR "Jose Garcia"~2 OR "Garcia Jose"~2',
        ),
    ],
)
def test_works_by_byline_quotes_each_rotation(name: str, phrases: str) -> None:
    transport = FakeTransport()
    add_pages(transport, "/works", {"filter": f"raw_author_name.search:{phrases}"}, [[]])
    assert client_with(transport).works_by_byline(name, exclude_ids=[], limit=10) == ([], 0)


def test_works_by_byline_batches_excluded_ids() -> None:
    # A contaminated iD can carry more profiles than one filter takes; a
    # single list past the cap is a 400 that would abort verify.
    ids = [f"A{i}" for i in range(150)]
    exclusion = f"author.id:!{'|'.join(ids[:100])},author.id:!{'|'.join(ids[100:])}"
    transport = FakeTransport()
    add_pages(
        transport,
        "/works",
        {"filter": f'raw_author_name.search:"Nair"~2,{exclusion}'},
        [[]],
    )
    assert client_with(transport).works_by_byline("Nair", exclude_ids=ids, limit=10) == ([], 0)


def test_politeness_delay_between_requests() -> None:
    sleeps: list[float] = []
    transport = FakeTransport()
    transport.add("/works", {}, listing([]))
    client = OpenAlexClient(transport, mailto="m@example.org", delay=0.25, sleep=sleeps.append)
    client.fetch_works(["A1"])
    client.fetch_works(["A1"])
    assert sleeps == [0.25]  # between the two calls, not before the first


def test_request_with_retry_backs_off_then_succeeds() -> None:
    sleeps: list[float] = []
    responses = [Response(429, None), Response(503, None), Response(200, {"ok": True})]

    def transport(url: str, params: dict[str, str]) -> Response:
        return responses.pop(0)

    response = request_with_retry(transport, "https://x", {}, sleep=sleeps.append)
    assert response.data == {"ok": True}
    assert sleeps == [1.0, 2.0]


def test_request_with_retry_gives_up() -> None:
    def transport(url: str, params: dict[str, str]) -> Response:
        return Response(500, None)

    with pytest.raises(FetchError, match="HTTP 500"):
        request_with_retry(transport, "https://x", {}, sleep=no_sleep)
