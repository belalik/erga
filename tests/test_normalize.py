from __future__ import annotations

from typing import Any

import pytest

from conftest import HOMONYM
from erga.dedup import cluster_by_title, dedup_by_doi
from erga.normalize import (
    book_series_names,
    foreign_orcids,
    is_machine_translation,
    malformed_dois,
    map_type,
    normalize_work,
    open_access_url,
    platform_names,
    reconstruct_abstract,
    unescape_html,
    unmapped_types,
    venue,
)


def test_unescape_html_decodes_until_stable() -> None:
    assert unescape_html("Systems &amp; Multimedia") == "Systems & Multimedia"
    assert unescape_html("Bob&amp;#039;s") == "Bob's"
    assert unescape_html("Plain & simple") == "Plain & simple"
    assert unescape_html("") == ""


def test_reconstruct_abstract() -> None:
    index = {"world": [1], "Hello": [0], "hello": [2]}
    assert reconstruct_abstract(index) == "Hello world hello"
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


def test_reconstruct_abstract_decodes_entities_and_strips_tags() -> None:
    # Single- and double-encoded entities: unescape until stable.
    assert reconstruct_abstract({"Alice&#039;s": [0], "results": [1]}) == "Alice's results"
    assert reconstruct_abstract({"Bob&amp;#039;s": [0], "data": [1]}) == "Bob's data"
    # Literal tags and entity-encoded tags (visible only after unescaping).
    assert reconstruct_abstract({"line<br>break": [0]}) == "linebreak"
    assert reconstruct_abstract({"&lt;p&gt;Intro": [0], "text&lt;/p&gt;": [1]}) == "Intro text"
    # An abstract that is nothing but markup collapses to None, not "".
    assert reconstruct_abstract({"&lt;p&gt;&lt;/p&gt;": [0]}) is None


def test_machine_translations_are_known_by_the_exact_tag() -> None:
    assert is_machine_translation("Leap Motionを用いたアプローチ【Powered by NICT】")
    assert is_machine_translation("骨粗鬆症【JST・京大機械翻訳】 ")
    # The tag mid-title, a damaged tag, or the bare name are not the mark.
    assert not is_machine_translation("【Powered by NICT】 a survey of translation engines")
    assert not is_machine_translation("Leap Motionを用いたアプローチ【Powered by NICT???")
    assert not is_machine_translation("Powered by NICT")
    assert not is_machine_translation("")


def test_map_type_vocabulary() -> None:
    # No source says journal; test_map_type_journal_only_at_a_journal_source.
    assert map_type({"type": "article"}) == "other"
    assert map_type({"type": "review"}) == "other"
    assert map_type({"type": "conference-paper"}) == "conference"
    assert map_type({"type": "dissertation"}) == "thesis"
    assert map_type({"type": "software-paper"}) == "software"
    assert map_type({"type": "reference-entry"}) == "book-chapter"
    assert map_type({"type": "erratum"}) == "other"
    assert map_type({"type": "peer-review"}) == "other"
    assert map_type({"type": "conference-abstract"}) == "other"
    assert map_type({"type": "report"}) == "other"
    # A letter to the editor stays other even in a journal.
    assert map_type(at_source("letter", "journal")) == "other"
    assert map_type({"type": None}) == "other"
    assert map_type({}) == "other"


def test_map_type_reference_entry_ignores_a_journal_typed_source() -> None:
    # Springer's Encyclopedia of Computer Graphics and Games is a source
    # OpenAlex types "journal"; its entries are still chapters.
    raw = {"type": "reference-entry", "primary_location": {"source": {"type": "journal"}}}
    assert map_type(raw) == "book-chapter"


def at_source(raw_type: str, source_type: str | None, source_id: str = "S1") -> dict[str, Any]:
    source = {"id": f"https://openalex.org/{source_id}", "type": source_type}
    return {"type": raw_type, "primary_location": {"source": source}}


@pytest.mark.parametrize("raw_type", ["article", "review", "data-paper"])
def test_map_type_journal_only_at_a_journal_source(raw_type: str) -> None:
    assert map_type(at_source(raw_type, "journal")) == "journal"
    assert map_type(at_source(raw_type, "conference")) == "conference"
    # A thesis PDF, a repository deposit and a workshop paper on a home page
    # all arrive as "article": no journal source, no claim.
    for source_type in ("repository", "ebook platform", "book series", "metadata", None):
        assert map_type(at_source(raw_type, source_type)) == "other"
    assert map_type({"type": raw_type, "primary_location": {"source": None}}) == "other"
    assert map_type({"type": raw_type, "primary_location": None}) == "other"


@pytest.mark.parametrize("raw_type", ["article", "review", "data-paper"])
def test_map_type_a_configured_source_decides_an_articles_type(raw_type: str) -> None:
    # A proceedings series registered as a journal, and a journal OpenAlex
    # knows only through an index.
    configured = {"S5": "conference", "S6": "journal"}
    assert map_type(at_source(raw_type, "journal", "S5"), configured) == "conference"
    assert map_type(at_source(raw_type, "repository", "S6"), configured) == "journal"
    assert map_type(at_source(raw_type, "conference", "S6"), configured) == "journal"
    # Its neighbours keep the source rule, an id it merely begins included.
    assert map_type(at_source(raw_type, "journal", "S55"), configured) == "journal"
    assert map_type({"type": raw_type}, configured) == "other"


def test_map_type_a_configured_source_leaves_other_raw_types_alone() -> None:
    configured = {"S5": "conference"}
    for raw_type, expected in (
        ("erratum", "other"),
        ("editorial", "other"),
        ("letter", "other"),
        ("book-chapter", "book-chapter"),
        ("dataset", "dataset"),
        ("software-paper", "journal"),
    ):
        assert map_type(at_source(raw_type, "journal", "S5"), configured) == expected
    # Set to "journal", since "conference" would hide a changed conference-paper.
    for raw_type in ("conference-paper", "preprint", "software-paper"):
        raw = at_source(raw_type, "repository", "S5")
        assert map_type(raw, {"S5": "journal"}) == map_type(raw) != "journal"


def test_map_type_a_configured_source_may_be_of_any_type_or_none() -> None:
    assert map_type(at_source("article", "journal", "S5"), {"S5": "book-chapter"}) == "book-chapter"
    assert map_type(at_source("article", "journal", "S5"), {"S5": "other"}) == "other"
    assert map_type(at_source("article", None, "S5"), {"S5": "conference"}) == "conference"


def merged_type(*raws: dict[str, Any], source_types: dict[str, str] | None = None) -> str:
    """The type one title's copies are published with, whatever wins."""
    works = [
        normalize_work(
            {"id": f"https://openalex.org/W{n}", "title": "One Paper In Several Copies", **raw},
            {},
            {},
            {},
            source_types=source_types,
        )
        for n, raw in enumerate(raws, 1)
    ]
    (work,) = cluster_by_title(dedup_by_doi(works))
    assert work.id == f"W{len(raws)}"  # the newest copy wins, so the last given
    return work.type


def test_a_merge_types_an_unplaced_article_from_the_copy_that_has_a_source() -> None:
    unplaced: dict[str, Any] = {"type": "article", "primary_location": {"source": None}}
    deposit = at_source("article", "repository")
    for winner in (unplaced, deposit):
        assert merged_type(at_source("article", "journal"), winner) == "journal"
        assert merged_type(at_source("conference-paper", None), winner) == "conference"
        assert merged_type(at_source("book-chapter", None), winner) == "other"
        assert merged_type(unplaced, winner) == "other"
    configured = {"S5": "conference", "S6": "other"}
    in_series = at_source("article", "journal", "S5")
    assert merged_type(in_series, unplaced, source_types=configured) == "conference"
    # The best-ranked copy that knows, across both merge stages.
    doi = "https://doi.org/10.5555/one"
    journal = {**at_source("article", "journal"), "doi": doi}
    assert merged_type(journal, {**unplaced, "doi": doi}) == "journal"
    assert merged_type(at_source("conference-paper", None), journal | unplaced) == "conference"
    # An "other" somebody decided stays: an erratum, a source set to other.
    assert merged_type(at_source("article", "journal"), {"type": "erratum"}) == "other"
    set_to_other = at_source("article", "journal", "S6")
    placed = at_source("article", "journal")
    assert merged_type(placed, set_to_other, source_types=configured) == "other"


def test_map_type_conference_from_source() -> None:
    raw = {"type": "article", "primary_location": {"source": {"type": "conference"}}}
    assert map_type(raw) == "conference"
    # Only journal-mapped types get the conference refinement.
    raw = {"type": "dataset", "primary_location": {"source": {"type": "conference"}}}
    assert map_type(raw) == "dataset"


def test_map_type_software_paper_at_journal_source_is_journal() -> None:
    # A peer-reviewed article about software (SoftwareX, JOSS), not an artifact.
    raw = {"type": "software-paper", "primary_location": {"source": {"type": "journal"}}}
    assert map_type(raw) == "journal"
    raw = {"type": "software-paper", "primary_location": {"source": {"type": "repository"}}}
    assert map_type(raw) == "software"
    assert map_type({"type": "software-paper"}) == "software"
    # An actual software record never becomes an article.
    raw = {"type": "software", "primary_location": {"source": {"type": "journal"}}}
    assert map_type(raw) == "software"


def test_unmapped_types_flags_only_undecided_vocabulary() -> None:
    raw_works: list[dict[str, Any]] = [
        {"type": "article"},  # mapped
        {"type": "data-paper"},  # mapped since 2026-12-30
        {"type": "erratum"},  # deliberately other
        {"type": "letter"},
        {"type": "peer-review"},
        {"type": "conference-abstract"},
        {"type": "report"},
        {"type": "reference-entry"},  # mapped since 2026-09-30
        {"type": "other"},  # upstream said other; the fallback is an identity
        {"type": "expression-of-concern"},
        {"type": "expression-of-concern"},
        {"type": None},
        {},
    ]
    assert unmapped_types(raw_works) == {"expression-of-concern": 2}


WRAPPED_DOI = 'https://doi.org/10.5555/xyz123">https://dx.doi.org/10.5555/xyz123</a'


def test_malformed_dois_lists_only_fields_holding_more_than_a_doi() -> None:
    raw_works: list[dict[str, Any]] = [
        raw_work(),
        raw_work(id="https://openalex.org/W1002", doi=WRAPPED_DOI),
        raw_work(id="https://openalex.org/W1003", doi=None),
    ]
    assert malformed_dois(raw_works) == ["W1002"]


def test_repository_copy_with_a_wrapped_doi_merges_with_its_version_of_record() -> None:
    # The harm the cleaning prevents: a copy whose DOI never matches stays a
    # separate record, and every DOI-keyed override or tag misses it.
    record = normalize_work(raw_work(), {}, {}, {})
    copy = normalize_work(
        raw_work(id="https://openalex.org/W1002", doi=WRAPPED_DOI, title="A Repository Copy"),
        {},
        {},
        {},
    )
    assert copy.doi == "https://doi.org/10.5555/xyz123"
    assert len(dedup_by_doi([record, copy])) == 1


def test_open_access_url_preference_order() -> None:
    assert (
        open_access_url(
            {
                "open_access": {"oa_url": "https://a.example/oa"},
                "best_oa_location": {"pdf_url": "https://a.example/pdf"},
            }
        )
        == "https://a.example/oa"
    )
    assert (
        open_access_url(
            {
                "open_access": {"oa_url": None},
                "best_oa_location": {
                    "pdf_url": "https://a.example/pdf",
                    "landing_page_url": "https://a.example/landing",
                },
            }
        )
        == "https://a.example/pdf"
    )
    assert (
        open_access_url({"best_oa_location": {"landing_page_url": "https://a.example/landing"}})
        == "https://a.example/landing"
    )
    assert open_access_url({"open_access": {"oa_url": None}, "best_oa_location": None}) is None


def raw_work(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "https://openalex.org/W1001",
        "title": "Toward a Unified Theory",
        "publication_year": 2024,
        "publication_date": "2024-03-01",
        "type": "article",
        "doi": "https://doi.org/10.5555/xyz123",
        "cited_by_count": 42,
        "is_retracted": False,
        "primary_location": {"source": {"display_name": "Journal of Psychoceramics"}},
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5000000001",
                    "display_name": "Josiah Carberry",
                    "orcid": "https://orcid.org/0000-0002-1825-0097",
                }
            },
            {"author": {"id": "https://openalex.org/A5999999999", "display_name": "Someone Else"}},
            {"author": {}, "raw_author_name": "Anonymous Collaborator"},
        ],
    }
    base.update(extra)
    return base


def test_normalize_work_tracked_by_id() -> None:
    work = normalize_work(
        raw_work(), tracked_ids={"A5000000001": "J. Carberry"}, tracked_orcids={}, tracked_names={}
    )
    assert work.id == "W1001"
    assert work.venue == "Journal of Psychoceramics"
    assert work.doi == "https://doi.org/10.5555/xyz123"
    assert [a.tracked for a in work.authors] == [True, False, False]
    assert [a.tracked_as for a in work.authors] == ["J. Carberry", None, None]
    assert work.authors[2].name == "Anonymous Collaborator"
    assert work.source == "openalex"


def test_normalize_work_tracked_by_orcid_despite_unknown_id() -> None:
    # Split profiles: the id is not among the resolved ones, the ORCID still matches.
    work = normalize_work(
        raw_work(),
        tracked_ids={},
        tracked_orcids={"0000-0002-1825-0097": "J. Carberry"},
        tracked_names={},
    )
    assert [a.tracked for a in work.authors] == [True, False, False]
    assert work.authors[0].tracked_as == "J. Carberry"


def test_normalize_work_tracked_by_name_despite_unknown_id_and_orcid() -> None:
    # Conflated homonym profiles: neither id nor ORCID can match, the
    # configured name (casefolded) still does.
    work = normalize_work(
        raw_work(),
        tracked_ids={},
        tracked_orcids={},
        tracked_names={"josiah carberry": "J. Carberry"},
    )
    assert [a.tracked for a in work.authors] == [True, False, False]
    assert work.authors[0].tracked_as == "J. Carberry"


NAMES = {"josiah carberry": "J. Carberry"}


def test_a_name_only_match_carries_no_orcid() -> None:
    # The member's name on a homonym's profile (smartmove-site, 2026-10-30):
    # its iD would publish a stranger beside tracked_as.
    co_author = {"display_name": "Ann Colleague", "orcid": "https://orcid.org/9999-0000-0000-0002"}
    bare = {"id": "https://openalex.org/A5000000078", "display_name": "Josiah Carberry"}
    raw = raw_work(authorships=[{"author": HOMONYM}, {"author": co_author}, {"author": bare}])
    configured = {"9999-0000-0000-0001": "J. Carberry"}
    for tracked_orcids in ({}, configured):
        work = normalize_work(raw, {}, tracked_orcids, NAMES)
        assert [a.tracked_as for a in work.authors] == ["J. Carberry", None, "J. Carberry"]
        # Neither the profile's iD nor the configured one: the configured iD
        # beside a homonym's byline would make the guess look verified.
        assert work.authors[0].orcid is None
        assert work.authors[2].orcid is None
        # An untracked co-author's iD is upstream's to give.
        assert work.authors[1].orcid == "https://orcid.org/9999-0000-0000-0002"


def test_id_and_orcid_matches_keep_the_profiles_orcid() -> None:
    # The name matches too; the id path wins and the profile is the member's.
    own = {**HOMONYM, "id": "https://openalex.org/A5000000001"}
    raw = raw_work(authorships=[{"author": own}])
    by_id = normalize_work(raw, {"A5000000001": "J. Carberry"}, {}, NAMES)
    by_orcid = normalize_work(raw, {}, {"9999-0000-0000-0077": "J. Carberry"}, NAMES)
    expected = "https://orcid.org/9999-0000-0000-0077"
    assert by_id.authors[0].orcid == by_orcid.authors[0].orcid == expected
    # When the id and the ORCID point at different members, the id decides.
    both = normalize_work(
        raw, {"A5000000001": "J. Carberry"}, {"9999-0000-0000-0077": "A. Other"}, NAMES
    )
    assert both.authors[0].tracked_as == "J. Carberry"


def test_foreign_orcids_counts_published_works_per_author_and_id() -> None:
    own = {**HOMONYM, "id": "https://openalex.org/A5000000001"}
    unlinked = {"display_name": "Josiah Carberry", "orcid": HOMONYM["orcid"]}
    second_id = {
        "id": "https://openalex.org/A5000000078",
        "display_name": "Josiah Carberry",
        "orcid": "https://orcid.org/9999-0000-0000-0088",
    }
    other_member = {**HOMONYM, "id": "https://openalex.org/A5000000079", "display_name": "A. Other"}
    names = {**NAMES, "a. other": "A. Other"}
    raws = [
        raw_work(id="https://openalex.org/W1", authorships=[{"author": HOMONYM}]),
        # Twice on one work still counts the work once.
        raw_work(id="https://openalex.org/W2", authorships=[{"author": HOMONYM}] * 2),
        # Tracked by id: the profile is configured, its iD is not foreign.
        raw_work(id="https://openalex.org/W3", authorships=[{"author": own}]),
        # A name-only match without an iD withholds nothing.
        raw_work(
            id="https://openalex.org/W4",
            authorships=[{"author": {"display_name": "Josiah Carberry"}}],
        ),
        # The same iD on a byline with no profile is counted, not listed as one.
        raw_work(id="https://openalex.org/W5", authorships=[{"author": unlinked}]),
        # Excluded or merged away: not in the output, not counted.
        raw_work(id="https://openalex.org/W6", authorships=[{"author": HOMONYM}]),
        # A split profile: the same iD is published beside the member on
        # their resolved authorship, so this work is not one it was withheld on.
        raw_work(id="https://openalex.org/W7", authorships=[{"author": HOMONYM}, {"author": own}]),
        # Grouped per member and iD, and sorted, whatever the fetch order.
        raw_work(id="https://openalex.org/W8", authorships=[{"author": second_id}]),
        raw_work(id="https://openalex.org/W9", authorships=[{"author": other_member}]),
    ]
    ids = {"A5000000001": "J. Carberry"}
    published = [normalize_work(raw, ids, {}, names) for raw in raws if raw is not raws[5]]
    assert foreign_orcids(raws, ids, {}, names, published) == [
        "A. Other: ORCID 9999-0000-0000-0077 on A5000000079, matched by name only, not "
        "published on 1 work(s): a homonym's, or theirs on a profile the config does not resolve",
        "J. Carberry: ORCID 9999-0000-0000-0077 on A5000000077, 1 byline(s) with no profile, "
        "matched by name only, not published on 3 work(s): a homonym's, or theirs on a "
        "profile the config does not resolve",
        "J. Carberry: ORCID 9999-0000-0000-0088 on A5000000078, matched by name only, not "
        "published on 1 work(s): a homonym's, or theirs on a profile the config does not resolve",
    ]
    assert foreign_orcids(raws, ids, {}, names, published[2:4]) == []


def test_normalize_work_null_venue_and_defaults() -> None:
    work = normalize_work(
        raw_work(primary_location=None, doi=None, title=None, cited_by_count=None),
        tracked_ids={},
        tracked_orcids={},
        tracked_names={},
    )
    assert work.venue is None
    assert work.doi is None
    assert work.title == ""
    assert work.cited_by_count == 0


def platform_location(
    raw_source_name: str | None = "Problems of Fracture Mechanics",
) -> dict[str, Any]:
    location: dict[str, Any] = {
        "source": {"display_name": "Springer eBooks", "type": "ebook platform"}
    }
    if raw_source_name is not None:
        location["raw_source_name"] = raw_source_name
    return location


def test_venue_is_the_book_not_the_platform() -> None:
    # OpenAlex files a chapter under the publisher's platform; the book's
    # title survives only as the location's raw source name.
    assert venue({"primary_location": platform_location()}) == "Problems of Fracture Mechanics"
    work = normalize_work(
        raw_work(type="book-chapter", primary_location=platform_location()),
        tracked_ids={},
        tracked_orcids={},
        tracked_names={},
    )
    assert work.venue == "Problems of Fracture Mechanics"
    assert work.type == "book-chapter"


def test_venue_falls_back_to_the_platform_without_a_raw_name() -> None:
    assert venue({"primary_location": platform_location(raw_source_name=None)}) == "Springer eBooks"
    assert venue({"primary_location": platform_location(raw_source_name="")}) == "Springer eBooks"


def test_venue_keeps_the_source_name_off_platforms() -> None:
    # The rule is gated on the source type, not on a raw name differing:
    # a journal's curated name beats whatever the publisher deposited.
    location = {
        "source": {"display_name": "Journal of Psychoceramics", "type": "journal"},
        "raw_source_name": "J. Psychoceram.",
    }
    assert venue({"primary_location": location}) == "Journal of Psychoceramics"
    assert venue({"primary_location": None}) is None
    assert venue({"primary_location": {"source": None}}) is None


def test_venue_and_title_arrive_decoded() -> None:
    # OpenAlex serves some source names escaped (W4319978610's IEEE joint
    # conference), and a site that escapes on render printed `&amp;`.
    location = {
        "source": {"display_name": "ICE/ITMC &amp; IAMOT Joint Conference", "type": "conference"}
    }
    assert venue({"primary_location": location}) == "ICE/ITMC & IAMOT Joint Conference"
    escaped_book = platform_location(raw_source_name="Theory &amp; Practice")
    assert venue({"primary_location": escaped_book}) == "Theory & Practice"
    work = normalize_work(
        raw_work(title="Cups &amp;amp; Saucers", primary_location=location),
        tracked_ids={},
        tracked_orcids={},
        tracked_names={},
    )
    assert work.title == "Cups & Saucers"
    assert work.venue == "ICE/ITMC & IAMOT Joint Conference"


def test_venue_without_a_source_stays_unknown() -> None:
    # The raw name of a source-less location is the depositor's text, a PDF
    # URL as often as not; unknown goes on to the ratchet and Crossref.
    location = {"source": None, "raw_source_name": "http://example.org/papers/2009.pdf"}
    assert venue({"primary_location": location}) is None
    assert venue({"primary_location": {"raw_source_name": "EDULEARN15 Proceedings"}}) is None


SERIES_LOCATION = {
    "source": {"display_name": "Lecture notes in computer science", "type": "book series"},
    "raw_source_name": "Lecture Notes in Computer Science",
}


def test_book_series_names_collects_casefolded_series_sources() -> None:
    raw_works: list[dict[str, Any]] = [
        {"primary_location": SERIES_LOCATION},
        {"primary_location": platform_location()},
        {
            "primary_location": {
                "source": {"display_name": "Series &amp; Co", "type": "book series"}
            }
        },
        {"primary_location": None},
    ]
    assert book_series_names(raw_works) == frozenset(
        {"lecture notes in computer science", "series & co"}
    )


def test_a_series_venue_waits_for_the_backfill() -> None:
    series = book_series_names([{"primary_location": SERIES_LOCATION}])

    def fetched(location: dict[str, Any], names: frozenset[str] = series) -> tuple[Any, Any]:
        work = normalize_work(raw_work(primary_location=location), {}, {}, {}, names)
        return work.venue, work.series

    # No venue yet, the series held back as the fallback.
    assert fetched(SERIES_LOCATION) == (None, "Lecture notes in computer science")
    # LNCS filed under a platform: the raw name is a series source elsewhere in the fetch.
    lncs = platform_location(raw_source_name="Lecture Notes in Computer Science")
    assert fetched(lncs) == (None, "Lecture Notes in Computer Science")
    # Without that twin nothing tells a platform's series from its book.
    assert fetched(lncs, frozenset()) == ("Lecture Notes in Computer Science", None)
    assert fetched(platform_location()) == ("Problems of Fracture Mechanics", None)
    journal = {"source": {"display_name": "Lecture notes in computer science", "type": "journal"}}
    assert fetched(journal) == ("Lecture notes in computer science", None)
    assert fetched({"source": None}) == (None, None)


def test_platform_names_collects_only_platform_sources() -> None:
    raw_works: list[dict[str, Any]] = [
        {"primary_location": platform_location()},
        {
            "primary_location": {
                "source": {"display_name": "Routledge eBooks", "type": "ebook platform"}
            }
        },
        {"primary_location": {"source": {"display_name": "Springer Journals", "type": "journal"}}},
        {"primary_location": None},
    ]
    assert platform_names(raw_works) == frozenset({"Springer eBooks", "Routledge eBooks"})
    assert platform_names([]) == frozenset()
    escaped = {"source": {"display_name": "Taylor &amp; Francis eBooks", "type": "ebook platform"}}
    assert platform_names([{"primary_location": escaped}]) == frozenset({"Taylor & Francis eBooks"})
