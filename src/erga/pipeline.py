"""The build pipeline (requirements section 7)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from erga.config import Config
from erga.contamination import (
    DeclaredHome,
    contamination_warnings,
    find_contamination,
    identified_authorships,
    institution_index,
)
from erga.crossref import CrossrefClient
from erga.curation import (
    Override,
    apply_overrides,
    apply_tags,
    byline_warnings,
    load_manual,
    load_overrides,
    load_tags,
    mark_keep_distinct,
    orcid_drops,
    redundant_overrides,
    shared_dois,
    unmatched_overrides,
)
from erga.dedup import Members, cluster_by_title, dedup_by_doi
from erga.delta import Delta, compute_delta, listed
from erga.errors import ConfigError, FetchError
from erga.model import Work, doi_key
from erga.normalize import (
    book_series_names,
    foreign_orcids,
    is_machine_translation,
    malformed_dois,
    normalize_work,
    platform_names,
    series_key,
    unescape_html,
    unmapped_types,
)
from erga.openalex import OpenAlexClient, strip_openalex_host
from erga.output import document, dump, previous_venues, read_output, write_atomic


def _declared_homes(
    declarations: dict[str, tuple[str, ...] | None],
    raw_works: list[dict[str, object]],
    openalex: OpenAlexClient,
) -> dict[str, tuple[DeclaredHome, ...]]:
    """Resolve each declared ROR once, then attach it to every profile it covers.

    The corpus answers most declarations for free, since every authorship
    carries both identifiers; only a ROR it never names, or names without a
    country, costs a lookup. Resolution runs after the works fetch for that
    reason, which is safe because nothing is written until the build ends.

    An unresolvable declaration aborts. Falling back to the inferred rule
    would leave two runs with the same config and the same corpus printing
    different advice — cluster warnings that say to exclude works by DOI,
    instead of the verdict that the profile itself is wrong — with nothing
    in the output to say which rule ran.
    """
    declared = {openalex_id: rors for openalex_id, rors in declarations.items() if rors}
    if not declared:
        return {}

    corpus = institution_index(raw_works)
    resolved: dict[str, DeclaredHome] = {}
    for ror in sorted({ror for rors in declared.values() for ror in rors}):
        found = corpus.get(ror)
        if found is None or found[1] is None:
            found = openalex.resolve_institution(ror)
        if found is None:
            raise ConfigError(f"home: ROR {ror} names no OpenAlex institution")
        institution_id, country = found
        if country is None:
            raise ConfigError(f"home: ROR {ror} has no country in OpenAlex; it cannot be a home")
        resolved[ror] = DeclaredHome(institution_id=institution_id, country=country)

    return {
        openalex_id: tuple(resolved[ror] for ror in rors) for openalex_id, rors in declared.items()
    }


@dataclass
class BuildStats:
    fetched: int = 0
    manual: int = 0
    deduplicated: int = 0
    excluded: int = 0
    excluded_types: int = 0
    backfilled_previous: int = 0
    backfilled_crossref: int = 0
    # Where this build's venues came from, like the two above: a series the
    # previous output already resolved counts again on every build.
    series_resolved: int = 0
    total: int = 0
    written: bool = False
    warnings: list[str] = field(default_factory=list)
    # What changed against the output file the build found in place.
    delta: Delta = field(default_factory=lambda: Delta(total=0))

    def summary(self) -> str:
        return (
            f"fetched {self.fetched}, manual {self.manual}, "
            f"deduplicated {self.deduplicated}, excluded {self.excluded}, "
            f"excluded by type {self.excluded_types}, "
            f"backfilled {self.backfilled_previous + self.backfilled_crossref} "
            f"({self.backfilled_previous} from previous output, "
            f"{self.backfilled_crossref} from Crossref), "
            f"series resolved to their volume {self.series_resolved}, "
            f"total {self.total}"
        )


def exclude_by_type(works: list[Work], types: frozenset[str]) -> tuple[list[Work], int]:
    """Drop fetched records of unwanted types (editorial front matter, errata).

    `keep` records are exempt: manual entries carry it from construction, and
    an explicit `exclude: false` override rescues an individual fetched
    record. Runs after overrides so a patched type is judged in its corrected
    form.
    """
    if not types:
        return works, 0
    kept = [w for w in works if w.type not in types or w.keep]
    return kept, len(works) - len(kept)


def exclude_machine_translations(works: list[Work], stats: BuildStats) -> list[Work]:
    """Drop fetched machine translations of other papers, naming each.

    No consumer wants one listed: beside its original it is a duplicate
    dedup cannot see (another language, usually no DOI), and without it the
    remedy is a manual entry for the original. Runs before dedup because a
    few carry their original's DOI and could win that merge. Manual entries
    are the maintainer's word and stay.
    """
    kept = []
    for work in works:
        if work.source == "openalex" and is_machine_translation(work.title):
            stats.warnings.append(
                f"machine translation excluded: {work.id} {work.title!r} "
                "(list the original; a manual entry if the fetch lacks it)"
            )
        else:
            kept.append(work)
    return kept


def curate(
    works: list[Work],
    overrides: list[Override],
    types: frozenset[str],
    stats: BuildStats,
    members: Members | None = None,
) -> list[Work]:
    """Drop machine translations, merge versions, apply overrides, drop
    unwanted types, in the build's order.

    `verify` runs its byline finds through this too, so they meet the
    published list as a build would have kept them. With `members`, dedup
    reports there the merge group of each survivor that absorbed others.
    """
    mark_keep_distinct(works, overrides)
    works = exclude_machine_translations(works, stats)
    merged = cluster_by_title(dedup_by_doi(works, members), members)
    stats.deduplicated = len(works) - len(merged)
    return curate_merged(merged, overrides, types, stats)


def curate_merged(
    works: list[Work], overrides: list[Override], types: frozenset[str], stats: BuildStats
) -> list[Work]:
    """Apply overrides, then drop unwanted types: curation after the merge.

    A build runs it on each merge group's winner; `verify` also runs it on
    the members a winner absorbed, to read each one as the maintainer
    curated it.
    """
    kept, stats.excluded = apply_overrides(works, overrides)
    kept, stats.excluded_types = exclude_by_type(kept, types)
    return kept


def backfill_venues(
    works: list[Work],
    previous: dict[str, str],
    crossref: CrossrefClient,
    stats: BuildStats,
    series_names: frozenset[str] = frozenset(),
) -> None:
    """Fill missing venues: previous output first, then Crossref, then the
    series a work's fetched venue named (`Work.series`), the fallback when
    neither knows the volume, so the build never prints less than before.

    A work with a series takes only a Crossref container that names the
    series beside the volume: a lone title may be the series spelled
    another way. `series_names` are the fetch's book-series names, by
    series_key; a previous venue among them is a series an earlier erga
    wrote, so it becomes a fallback, never the venue outright. One written
    from Crossref's first container title is caught only where OpenAlex
    spells the series alike; otherwise it rides along as the venue (none
    on either consumer, 2026-11-07). A persistent Crossref
    failure stops the lookups with a warning instead of aborting the run;
    the ratchet means already-known venues survived, and the next run
    retries the rest.
    """
    series_from_previous: set[int] = set()
    for work in works:
        if work.venue is not None:
            continue
        key = work.doi_key
        known = (key and previous.get(key)) or previous.get(work.id)
        if not known:
            continue
        if series_key(known) in series_names:
            if work.series is None:
                work.series = known
                series_from_previous.add(id(work))
            continue
        work.venue = known
        if work.series is not None:
            stats.series_resolved += 1
        else:
            stats.backfilled_previous += 1
    for work in works:
        if work.venue is not None or not work.doi_key:
            continue
        try:
            container = crossref.container_for_doi(work.doi_key)
        except FetchError as exc:
            stats.warnings.append(f"Crossref backfill stopped: {exc}")
            break
        if container is None or (work.series is not None and not container.in_series):
            continue
        work.venue = unescape_html(container.title)
        if work.series is not None:
            stats.series_resolved += 1
        else:
            stats.backfilled_crossref += 1
    for work in works:
        if work.venue is None and work.series is not None:
            work.venue = work.series
            if id(work) in series_from_previous:
                stats.backfilled_previous += 1


def ratchet_venues(
    previous: list[dict[str, Any]] | None, raw_works: list[dict[str, Any]]
) -> dict[str, str]:
    """The previous output's venues worth carrying forward.

    An erga before 0.9.1 wrote a platform's name ("Springer eBooks") as the
    venue of every chapter OpenAlex filed under it. That is the one value
    worse than none, since a missing venue goes on to Crossref, so a
    previous venue naming a platform this fetch carries is treated as
    absent. An erga before 0.9.2 also wrote venues with their HTML
    entities; decoded here, they ride along clean and compare with the
    fetch's names in one form. A series an earlier erga wrote stays: it
    beats no venue, and the backfill treats it as replaceable.
    """
    platforms = platform_names(raw_works)
    venues = {key: unescape_html(venue) for key, venue in previous_venues(previous).items()}
    return {key: venue for key, venue in venues.items() if venue not in platforms}


def trace_removals(
    delta: Delta,
    raw_works: list[dict[str, Any]],
    tracked_ids: Collection[str],
    openalex: OpenAlexClient,
    include_xpac: bool,
) -> list[str]:
    """Why each listed removal left the list, into the delta's notes, and
    any warning.

    `compute_delta` has already named the removals whose DOI a listed
    record carries. A work this fetch still returned was folded or dropped
    by the build itself. The rest are looked up one by one, by id and then
    DOI, which follows upstream merges and answers for XPAC records too.
    The ids found are then asked of the listing the fetch walks, and those
    it misses of the XPAC listing as well: neither a record's own `is_xpac`
    nor an absence alone says why the fetch missed it. Report only, never a
    re-add: a survivor's byline can match a namesake's name too. Manual
    entries are the maintainer's file and get no lookup.

    Advisory: a failed lookup stops the rest with a warning, and a failed
    listing leaves out only the reasons that needed it; every note already
    established is kept. A malformed answer counts as a failure, never as
    evidence. `build` catches anything else.
    """
    notes = delta.removal_notes
    fetched_ids = {strip_openalex_host(raw["id"]) for raw in raw_works}
    pending: list[tuple[str, str | None]] = []
    for record in listed(delta.removed):
        work_id = str(record.get("id"))
        if record.get("source") == "manual" or work_id in notes:
            continue
        if work_id in fetched_ids:
            notes[work_id] = (
                "still fetched; this build merged it into another record or excluded it"
            )
        else:
            pending.append((work_id, doi_key(record["doi"]) if record.get("doi") else None))

    # Per work: what OpenAlex answered (None: a 404 by id and by DOI) and
    # whether only the DOI found it, which shows no merge. A failure stops
    # the lookups and keeps what they had found.
    found: dict[str, tuple[dict[str, Any], bool] | None] = {}
    warnings: list[str] = []
    try:
        for work_id, doi in pending:
            hit, by_doi = openalex.work(work_id), False
            if hit is None and doi:
                hit, by_doi = openalex.work_by_doi(doi), True
            found[work_id] = None if hit is None else (hit, by_doi)
    except FetchError as exc:
        warnings.append(f"removed works not all traced in OpenAlex: {exc}")
    survivors = {w: strip_openalex_host(entry[0]["id"]) for w, entry in found.items() if entry}
    unfetched = sorted(set(survivors.values()) - fetched_ids)
    # `walked`: those the fetch's own listing returns; `xpac_only`: those it
    # misses that the XPAC listing returns. None where a listing could not
    # be asked, so only the reasons resting on that one are left out.
    unlisted = "removed works not checked against the OpenAlex listing"
    walked: set[str] | None = None
    xpac_only: set[str] | None = set()
    try:
        walked = openalex.in_listing(unfetched, include_xpac=include_xpac)
    except FetchError as exc:
        warnings.append(f"{unlisted}: {exc}")
    missed = [w for w in unfetched if walked is not None and w not in walked]
    if missed and not include_xpac:
        try:
            xpac_only = openalex.in_listing(missed, include_xpac=True)
        except FetchError as exc:
            xpac_only = None
            warnings.append(f"{unlisted} with `include_xpac`: {exc}")

    for work_id, entry in found.items():
        if entry is None:
            notes[work_id] = "gone from OpenAlex: neither its id nor its DOI finds a work"
            continue
        hit, by_doi = entry
        survivor = survivors[work_id]
        if survivor == work_id:
            where = "still in OpenAlex"
        elif by_doi:
            where = f"its DOI is now on {survivor}"
        else:
            where = f"merged upstream into {survivor}"
        if survivor in fetched_ids:
            notes[work_id] = f"{where}, which this build fetched"
            continue
        reasons = []
        if not any(author_id in tracked_ids for author_id, _ in identified_authorships(hit)):
            reasons.append("on no configured profile now")
        # With a listing's answer unknown, no reason may rest on it.
        if walked is not None and survivor in walked:
            if not reasons:
                reasons.append("on a configured profile and listed, yet not fetched: rerun first")
        elif walked is not None and xpac_only is not None:
            reasons.append(
                "listed only with `include_xpac`, which the config leaves off"
                if survivor in xpac_only
                else "not in the works listing, even with `include_xpac`"
            )
        if reasons:
            notes[work_id] = f"{where}, {'; '.join(reasons)}"
    return warnings


def build(
    config: Config,
    openalex: OpenAlexClient,
    crossref: CrossrefClient,
    *,
    dry_run: bool = False,
    explain_removals: bool = False,
) -> BuildStats:
    """Run the pipeline; `explain_removals` looks up why each listed
    removal left, which only the reviewer's page prints."""
    stats = BuildStats()

    # Curation loads first: a typo in a curation file must abort before any
    # network traffic.
    manual = load_manual(config.manual_path, config.authors)
    overrides = load_overrides(config.overrides_path, config.authors)
    tags = load_tags(config.tags_path)
    stats.warnings.extend(byline_warnings(manual, overrides, config.authors))

    # Each mapping resolves a match key to the configured author's canonical
    # name, which the output carries as authors[].tracked_as.
    tracked_ids: dict[str, str] = {}
    # A declaration is made about a person, and one person can resolve to
    # several profiles; spreading it over all of them is what stops a split
    # identity from being half-declared.
    declarations: dict[str, tuple[str, ...] | None] = {}
    for author in config.authors:
        # Tracking-only entries resolve to nothing by construction, no
        # network involved; that is not the failure this error guards.
        resolved = openalex.resolve_author(author)
        if not author.tracking_only and not resolved.ids:
            raise FetchError(
                f"author {author.name!r}: ORCID {author.orcid} resolved to no "
                f"OpenAlex author; check it or pin openalex_id (see `erga verify`)"
            )
        tracked_ids.update((openalex_id, author.name) for openalex_id in resolved.ids)
        # Recorded for every id including the opt-outs, not only the declared
        # ones. Two configured entries can resolve to one profile, and the
        # name above already lets the later win; a `home: null` that could
        # not clear an earlier entry's declaration would leave the person who
        # opted out being checked against someone else's institution.
        declarations.update((openalex_id, author.home) for openalex_id in resolved.ids)
    tracked_orcids = {a.orcid: a.name for a in config.authors if a.orcid}
    tracked_names = {name: a.name for a in config.authors for name in a.match_names()}

    raw_works = openalex.fetch_works(sorted(tracked_ids), include_xpac=config.include_xpac)
    stats.fetched = len(raw_works)

    series_names = book_series_names(raw_works)
    works = manual + [
        normalize_work(
            raw, tracked_ids, tracked_orcids, tracked_names, series_names, config.source_types
        )
        for raw in raw_works
    ]
    stats.manual = len(manual)
    stats.warnings.extend(
        f'unmapped OpenAlex type {raw_type!r} on {count} work(s) falls back to "other" '
        f"(upstream vocabulary drift?)"
        for raw_type, count in unmapped_types(raw_works).items()
    )
    if malformed := malformed_dois(raw_works):
        stats.warnings.append(
            f"OpenAlex's DOI field held more than a DOI on {len(malformed)} work(s) "
            f"(e.g. {', '.join(malformed[:3])}); only the DOI is kept"
        )
    # Reads the raw works, not the canonical ones: affiliation is what the
    # check reasons about and the canonical record deliberately drops it.
    homes = _declared_homes(declarations, raw_works, openalex)
    findings = find_contamination(raw_works, tracked_ids, homes)

    members: Members = {}
    works = curate(works, overrides, config.exclude_types, stats, members)
    # Every fetched id the list still holds, a survivor's absorbed copies
    # included: what a stranger cluster's warning counts as unhandled.
    published = {m.id for w in works for m in members.get(id(w), [w])}
    stats.warnings.extend(contamination_warnings(findings, published))
    stats.warnings.extend(
        foreign_orcids(raw_works, tracked_ids, tracked_orcids, tracked_names, works)
    )
    stats.warnings.extend(f"override matched nothing: {w}" for w in unmatched_overrides(overrides))
    stats.warnings.extend(f"override drops upstream ORCIDs: {w}" for w in orcid_drops(overrides))
    stats.warnings.extend(
        f"override redundant (upstream now agrees; kept as-is): {w}"
        for w in redundant_overrides(overrides)
    )
    stats.warnings.extend(shared_dois(works))

    # Read once: the previous output feeds the venue ratchet here and the
    # delta below, and it must be the file as found, before it is replaced.
    previous = read_output(config.output_path)
    if previous is None and config.output_path.exists():
        # Never abort a build over the previous file, but a file that is in
        # place and unreadable is a mistake to report, not a first build.
        stats.warnings.append(
            f"{config.output_path}: not a publications.json erga can read; "
            "treated as a first build, so nothing was compared or ratcheted"
        )
    backfill_venues(works, ratchet_venues(previous, raw_works), crossref, stats, series_names)

    stats.warnings.extend(f"tag matched nothing: {w}" for w in apply_tags(works, tags))

    stats.total = len(works)
    doc = document(works)
    stats.delta = compute_delta(previous, doc["works"])
    stats.warnings.extend(stats.delta.warnings())
    if not dry_run:
        write_atomic(config.output_path, dump(doc))
        stats.written = True
    # Last, after the write: an advisory lookup must never cost the output,
    # nor fail the build. The client turns a failed or malformed answer into
    # a FetchError the trace handles; this catches whatever that missed.
    if explain_removals:
        try:
            stats.warnings.extend(
                trace_removals(stats.delta, raw_works, tracked_ids, openalex, config.include_xpac)
            )
        except Exception as exc:
            stats.warnings.append(f"removed works not traced: {type(exc).__name__}: {exc}")
    return stats
