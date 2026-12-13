"""OpenAlex API client: author resolution and batched works fetching."""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, TypeGuard
from urllib.parse import quote

from erga.config import AuthorConfig
from erga.errors import FetchError
from erga.http import Pacer, Transport, request_with_retry

OPENALEX_BASE = "https://api.openalex.org"
OR_BATCH_SIZE = 100  # OR-pipe filters accept at most 100 values
PER_PAGE = 100
# Every cursor walk is sorted on the record id. The default orders (a
# citation percentile for works, relevance under a search, works count for
# authors) have ties that can trade places between requests: on 2026-11-30
# three of six unsorted walks of smartmove-site's listing came back short,
# a different work missing each time, some with another work repeated.
# OpenAlex's paging docs recommend a sort on a stored field for an exact
# walk; the id is a tie-free one. Accepted on /works and /authors and
# reported as "in OpenAlex ID order" (verified live 2026-12-13), though the
# docs' list of common sort fields omits it; if an endpoint rejects it,
# every walk there fails.
WALK_SORT = "openalex_id"
# Walks per listing before the fetch fails, and the pause before each
# re-walk (times the attempt number): OpenAlex updates its data nightly, so
# a walk straddling an update is repeated a little later, never trusted.
WALK_ATTEMPTS = 3
WALK_RETRY_DELAY = 10.0
# Longest stretch of a listing's filter an error message quotes.
FILTER_SHOWN = 80
WORKS_SELECT = ",".join(
    [
        "id",
        "title",
        "authorships",
        "publication_year",
        "publication_date",
        "primary_location",
        "type",
        "doi",
        "cited_by_count",
        "abstract_inverted_index",
        "open_access",
        "best_oa_location",
        "is_retracted",
    ]
)
AUTHOR_SELECT = "id,display_name,display_name_alternatives,works_count"
# What a byline search needs to judge, type and rank a work: no abstract.
BYLINE_SELECT = "id,title,authorships,publication_year,primary_location,type,doi,cited_by_count"
# What tracing a removed work needs: where it went and whose it is now.
TRACE_SELECT = "id,authorships"


def strip_openalex_host(value: str) -> str:
    """Bare id (W..., A...) from https://openalex.org/... or bare form."""
    return value.rsplit("/", 1)[-1]


def _byline_words(name: str) -> list[str]:
    """What a byline search sends of a name: its words, so nothing else in
    it reads as filter or search syntax. An apostrophe inside a word stays,
    since the index keeps "O'Brien" whole: split, it reached 9 bylines of
    872 (measured 2026-09-26). Composed first, since `\\w` takes no
    combining accent and would split a decomposed "José" at it."""
    return re.findall(
        r"\w+(?:['\N{RIGHT SINGLE QUOTATION MARK}]\w+)*", unicodedata.normalize("NFC", name)
    )


def _unaccented(word: str) -> str:
    """The word without its diacritics, as erga's own name match reads it."""
    decomposed = unicodedata.normalize("NFKD", word)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def byline_search_key(name: str) -> tuple[str, ...]:
    """Names sharing this key send one byline search: the same words, up to
    case and rotation ("Xanthi Papageorgiou", "Papageorgiou, Xanthi")."""
    words = [word.casefold() for word in _byline_words(name)]
    return min((tuple(words[i:] + words[:i]) for i in range(len(words))), default=())


def _batches(ids: list[str]) -> Iterator[list[str]]:
    """OR-pipe-sized slices of an id list."""
    for start in range(0, len(ids), OR_BATCH_SIZE):
        yield ids[start : start + OR_BATCH_SIZE]


def _is_trace_record(data: Any) -> TypeGuard[dict[str, Any]]:
    """A single-work answer tracing can read: an id, and authorships in the
    shape `identified_authorships` reads (each a mapping whose author, if
    any, is a mapping with a string id or none)."""
    if not (isinstance(data, dict) and isinstance(data.get("id"), str) and data["id"]):
        return False
    authorships = data.get("authorships")
    return isinstance(authorships, list) and all(
        isinstance(entry, dict)
        and isinstance(author := entry.get("author") or {}, dict)
        and isinstance(author.get("id") or "", str)
        for entry in authorships
    )


def _listing_rows(data: dict[str, Any], path: str) -> list[dict[str, Any]]:
    """A listing page's rows, every one a record with an id.

    Anything else raises FetchError. Read leniently, a garbled 200 in the
    middle of a walk would end it early, and the shorter list (a corpus, a
    member's profiles) would pass for the whole one.
    """
    rows = data.get("results")
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"] for row in rows
    ):
        raise FetchError(f"{OPENALEX_BASE}{path}: a listing page without record ids")
    return rows


def _listing_count(data: dict[str, Any], path: str) -> int:
    """A listing page's `meta.count`, which the walk is checked against.

    Anything but a non-negative integer raises FetchError: without the
    count, a walk that came back short could not be told from a whole one.
    """
    meta = data.get("meta")
    count = meta.get("count") if isinstance(meta, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise FetchError(f"{OPENALEX_BASE}{path}: a listing page without a record count")
    return count


def _works_params(filters: str, select: str, include_xpac: bool) -> dict[str, str]:
    params = {"filter": filters, "select": select}
    if include_xpac:
        params["include_xpac"] = "true"
    return params


@dataclass
class AuthorProfile:
    id: str
    display_name: str
    alternatives: list[str]
    works_count: int


@dataclass
class ResolvedAuthor:
    config: AuthorConfig
    profiles: list[AuthorProfile]
    # How many head entries of `profiles` the ORCID query produced; a pinned
    # openalex_id contributes at most one entry after these. Warnings about
    # the ORCID must judge only its own profiles, not the pinned one.
    orcid_profile_count: int = 0

    @property
    def ids(self) -> list[str]:
        return [p.id for p in self.profiles]

    @property
    def orcid_profiles(self) -> list[AuthorProfile]:
        """The profiles the ORCID itself resolved to."""
        return self.profiles[: self.orcid_profile_count]


def _meta_total(data: Any, rows: list[Any]) -> int:
    """API-reported total match count, falling back to the fetched page."""
    return int((data.get("meta") or {}).get("count") or len(rows))


def _profile_from(data: dict[str, Any]) -> AuthorProfile:
    return AuthorProfile(
        id=strip_openalex_host(data["id"]),
        display_name=data.get("display_name") or "",
        alternatives=data.get("display_name_alternatives") or [],
        works_count=data.get("works_count") or 0,
    )


class OpenAlexClient:
    def __init__(
        self,
        transport: Transport,
        *,
        mailto: str,
        api_key: str | None = None,
        delay: float = 0.2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._transport = transport
        self._mailto = mailto
        self._api_key = api_key
        self._sleep = sleep
        self._pacer = Pacer(delay, sleep)

    def _get(self, path: str, params: dict[str, str], *, ok_missing: bool = False) -> Any:
        self._pacer.wait()
        params = {**params, "mailto": self._mailto}
        if self._api_key:
            params["api_key"] = self._api_key
        url = OPENALEX_BASE + path
        response = request_with_retry(self._transport, url, params, sleep=self._sleep)
        if response.status_code == 404 and ok_missing:
            return None
        if response.status_code != 200:
            raise FetchError(f"{url}: HTTP {response.status_code}")
        if not isinstance(response.data, dict):
            # Every OpenAlex answer is a JSON object. Only a 404 says a thing
            # is missing; a 200 that is not one says nothing.
            raise FetchError(f"{url}: HTTP 200 without a JSON object")
        return response.data

    def _walk(
        self, path: str, params: dict[str, str], *, stop_over: int | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        """Every record of a listing, once each, and the listing's count.

        Walked by cursor, since basic paging caps at 10,000 results, and
        sorted on the id (`WALK_SORT`). A walk counts only when every page
        reports the same `meta.count`, none says `timed_out` (OpenAlex's
        mark of a search cut off with partial rows and a partial count), and
        the distinct records, by stripped id, match that count. Otherwise it
        is walked again after a pause, and after `WALK_ATTEMPTS` the fetch
        fails, so the build aborts and the output in place stays rather
        than a corpus short by one work, which no warning would catch. The
        check is on cardinality: a record swapped for another between two
        pages, the count unchanged, would pass. Sorted walks observed live
        (2026-12-13) ended on a non-empty page whose `next_cursor` was null,
        so an early end shows against the count, not the cursor.

        Past `stop_over`, only the count comes back, with no records: the
        first page decides, sparing a walk through thousands of records.
        """
        params = {**params, "sort": WALK_SORT, "per-page": str(PER_PAGE)}
        reason = ""
        for attempt in range(WALK_ATTEMPTS):
            if attempt:
                self._sleep(WALK_RETRY_DELAY * attempt)
            records: dict[str, dict[str, Any]] = {}
            counts: list[int] = []
            cursor: str | None = "*"
            while cursor:
                data = self._get(path, {**params, "cursor": cursor})
                rows = _listing_rows(data, path)
                counts.append(_listing_count(data, path))
                if data["meta"].get("timed_out"):
                    reason = "a page timed out upstream, its rows and count partial"
                    break
                if counts[-1] != counts[0]:
                    reason = f"the count moved from {counts[0]} to {counts[-1]} mid-walk"
                    break
                if stop_over is not None and counts[0] > stop_over:
                    return [], counts[0]
                for row in rows:
                    records.setdefault(strip_openalex_host(row["id"]), row)
                next_cursor = data["meta"].get("next_cursor")
                cursor = next_cursor if rows and isinstance(next_cursor, str) else None
            else:  # the walk reached its end without a page breaking it off
                if len(records) == counts[0]:
                    return list(records.values()), len(records)
                reason = f"{len(records)} distinct records against a count of {counts[0]}"
        shown = params.get("filter", "")
        if len(shown) > FILTER_SHOWN:
            shown = shown[:FILTER_SHOWN] + "…"
        raise FetchError(
            f"{OPENALEX_BASE}{path} (filter {shown}): {WALK_ATTEMPTS} cursor walks never"
            f" returned the listing whole, the last with {reason}; the listing may be"
            " updating, try again later"
        )

    def resolve_author(self, author: AuthorConfig) -> ResolvedAuthor:
        """All OpenAlex author profiles for a configured author.

        An ORCID may resolve to several profiles (split identities); a pinned
        openalex_id that does not exist is a config error and aborts. An ORCID
        matching nothing yields an empty list for the caller to judge.

        The ORCID listing is walked to its end: a heavily contaminated iD
        (copied into strangers' submissions) is verify's to report, not the
        resolver's to hide by stopping early.
        """
        profiles: list[AuthorProfile] = []
        if author.orcid:
            params = {"filter": f"orcid:{author.orcid}", "select": AUTHOR_SELECT}
            rows, _ = self._walk("/authors", params)
            profiles.extend(_profile_from(row) for row in rows)
        orcid_count = len(profiles)
        if author.openalex_id and author.openalex_id not in {p.id for p in profiles}:
            data = self._get(
                f"/authors/{author.openalex_id}", {"select": AUTHOR_SELECT}, ok_missing=True
            )
            if data is None:
                raise FetchError(
                    f"configured openalex_id {author.openalex_id} for {author.name!r} not found"
                )
            profiles.append(_profile_from(data))
        return ResolvedAuthor(config=author, profiles=profiles, orcid_profile_count=orcid_count)

    def resolve_institution(self, ror: str) -> tuple[str, str | None] | None:
        """(OpenAlex id, country) for a bare ROR id, or None if it names nothing.

        A transport failure raises, like every other fetch: a declaration
        that quietly stopped governing the contamination check because the
        API blinked would change the advice erga prints, with nothing in the
        output to tell the two runs apart.
        """
        data = self._get(f"/institutions/ror:{ror}", {"select": "id,country_code"}, ok_missing=True)
        if data is None:
            return None
        return strip_openalex_host(data["id"]), data.get("country_code")

    def search_authors(self, name: str, count: int = 10) -> tuple[list[AuthorProfile], int]:
        """Author profiles matching a name search, plus the total match count.

        Search covers display names and their alternatives, so this surfaces
        homonym and conflated profiles a configured id never resolves to.
        """
        data = self._get(
            "/authors",
            {"search": name, "select": AUTHOR_SELECT, "per-page": str(count)},
        )
        rows = data.get("results", [])
        return [_profile_from(row) for row in rows], _meta_total(data, rows)

    def fetch_works(
        self, author_ids: list[str], *, include_xpac: bool = False
    ) -> list[dict[str, Any]]:
        """All works by the given authors, deduplicated by work id.

        Authors are batched with the OR-pipe filter; each batch is walked
        whole. Co-authored works arrive once per matching batch; the id
        dedup here collapses them. A page that is not a list of works with
        ids, or a listing no walk returns whole, raises FetchError, so the build
        aborts and the output in place stays, rather than a shorter corpus
        that only the shrink warning would flag.
        """
        works: dict[str, dict[str, Any]] = {}
        for raw in self._works_listing("author.id", author_ids, WORKS_SELECT, include_xpac):
            works.setdefault(strip_openalex_host(raw["id"]), raw)
        return list(works.values())

    def _works_listing(
        self, key: str, ids: list[str], select: str, include_xpac: bool
    ) -> Iterator[dict[str, Any]]:
        """Every work the works listing holds for any of the ids under one
        filter key: batched with the OR-pipe filter, each batch walked whole."""
        for batch in _batches(ids):
            rows, _ = self._walk(
                "/works", _works_params(f"{key}:" + "|".join(batch), select, include_xpac)
            )
            yield from rows

    def work(self, work_id: str) -> dict[str, Any] | None:
        """One work by OpenAlex id, or None if OpenAlex answers 404.

        A merged id answers with the surviving record, and an XPAC record
        answers like any other (both verified live 2026-11-17), so this sees
        what the default listing hides. Any other answer than a record with
        an id and readable authorships raises FetchError: a malformed reply
        is no evidence that a work is gone or changed hands.
        """
        data = self._get(f"/works/{work_id}", {"select": TRACE_SELECT}, ok_missing=True)
        if data is None:
            return None
        if not _is_trace_record(data):
            raise FetchError(f"{OPENALEX_BASE}/works/{work_id}: not a work record")
        return data

    def work_by_doi(self, doi: str) -> dict[str, Any] | None:
        """One work by bare DOI, as `work` answers by id."""
        return self.work("doi:" + quote(doi, safe="/"))

    def in_listing(self, work_ids: list[str], *, include_xpac: bool) -> set[str]:
        """Which of these works the works listing returns, with or without
        `include_xpac`.

        Asked of the listing rather than read from each record's `is_xpac`,
        because the two disagree: a reference entry whose record read
        `is_xpac: false` was listed only with `include_xpac` (2026-11-17).
        A page that is not a list of ids raises FetchError, since an empty
        answer here reads as "not listed".
        """
        return {
            strip_openalex_host(row["id"])
            for row in self._works_listing("openalex_id", work_ids, "id", include_xpac)
        }

    def works_by_byline(
        self, name: str, *, exclude_ids: list[str], limit: int, include_xpac: bool = False
    ) -> tuple[list[dict[str, Any]], int]:
        """Works whose raw byline matches a name, off the given profiles, and their count.

        The filter is a full-text phrase match on `raw_author_name`, looser
        than erga's own name match, so the caller judges each authorship
        itself. Works on `exclude_ids` (the author's own profiles, already
        fetched) are dropped server-side, so `limit` counts only the rest.
        Past it only the count comes back, since a common name would page
        through thousands of strangers' works to find a handful.
        """
        # Quoted, so a phrase matches within one byline: unquoted words may
        # come from different authors on the work, which inflated the count
        # `limit` judges up to tenfold on the consumers' names (measured
        # 2026-09-26). Bylines keep the printed order ("Troupiotis-Kapeliaris,
        # Alexandros"), so every rotation is searched, each with room for two
        # middle words. The index keeps diacritics, which erga's own match
        # drops, so a name carrying any is searched without them too
        # ("Jurgen Muller" bylines: 45, against 1,815 for "Jürgen Müller",
        # 2026-09-26); the reverse cannot be guessed, so a name is configured
        # as bylines print it.
        words = _byline_words(name)
        forms = [words]
        unaccented = [_unaccented(word) for word in words]
        if unaccented != words:
            forms.append(unaccented)
        rotations = [form[i:] + form[:i] for form in forms for i in range(len(form))]
        query = " OR ".join(f'"{" ".join(rotation)}"~2' for rotation in rotations)
        filters = f"raw_author_name.search:{query}"
        # `!A|B` negates the whole list, and repeated negations all apply, so
        # a contaminated iD's hundred-plus profiles go in batches under the
        # value cap, which a longer list fails with HTTP 400 (all verified
        # live 2026-09-26).
        for batch in _batches(exclude_ids):
            filters += ",author.id:!" + "|".join(batch)
        return self._walk(
            "/works", _works_params(filters, BYLINE_SELECT, include_xpac), stop_over=limit
        )

    def recent_works(self, author_id: str, count: int = 3) -> list[dict[str, Any]]:
        """Most recent works for one author profile (verify report)."""
        data = self._get(
            "/works",
            {
                "filter": f"author.id:{author_id}",
                "select": "title,publication_year",
                "sort": "publication_date:desc",
                "per-page": str(count),
            },
        )
        rows: list[dict[str, Any]] = data.get("results", [])
        return rows
