"""DOI-level and title-cluster deduplication.

Both stages share one ranking: manual entries first, then version-of-record
over repository deposits, then has-DOI, citation count, newest, with the
smallest id as the deterministic tiebreak. The winner inherits abstract and
open-access URL from the copies it absorbs, and an unplaced article its type.
"""

from __future__ import annotations

import re
import unicodedata

from erga.model import Work

# DOI prefixes of repository deposits that lose to a version of record:
# arXiv, Zenodo, figshare, Research Square, bioRxiv/medRxiv, SSRN, OSF,
# Fraunhofer publica.
REPOSITORY_DOI_PREFIXES = frozenset(
    {
        "10.48550",
        "10.5281",
        "10.6084",
        "10.21203",
        "10.1101",
        "10.2139",
        "10.17605",
        "10.31219",
        "10.31234",
        "10.31235",
        "10.24406",
    }
)

MIN_CLUSTER_TITLE_LENGTH = 12

_W_ID_RE = re.compile(r"W(\d+)")


def normalize_title(title: str) -> str:
    """Clustering key: NFKD minus accents, casefolded, punctuation and dash
    variants folded to single spaces."""
    decomposed = unicodedata.normalize("NFKD", title)
    chars = [ch if ch.isalnum() else " " for ch in decomposed if unicodedata.category(ch) != "Mn"]
    return " ".join("".join(chars).casefold().split())


def is_repository_deposit(work: Work) -> bool:
    if work.type == "preprint":
        return True
    key = work.doi_key
    return key is not None and key.split("/", 1)[0] in REPOSITORY_DOI_PREFIXES


def _numeric_id(work: Work) -> int:
    match = _W_ID_RE.fullmatch(work.id)
    return int(match.group(1)) if match else 0


def _rank_key(work: Work) -> tuple[bool, bool, bool, int, int]:
    # Final tie: newest OpenAlex record (numeric W-id). Publication dates
    # would be the intuitive key, but within a same-title cluster they mostly
    # differ by deposit-version artifacts, which made date favor exactly the
    # wrong copies. Manual ids rank 0; the first key already puts manual first.
    return (
        work.source == "manual",
        not is_repository_deposit(work),
        work.doi is not None,
        work.cited_by_count,
        _numeric_id(work),
    )


def merge_group(group: list[Work]) -> Work:
    """Pick the group's winner and let it inherit what it lacks.

    No explicit tiebreak needed: the numeric W-id is unique per OpenAlex
    record, and equally-ranked manual entries keep manual.yml order via
    sort stability.

    An unplaced article (`Work.unplaced`) takes the type of the best-ranked
    copy that is a journal or conference one: rank looks at citations and
    ids, so a scraped copy can win over the one the journal holds.
    """
    ordered = sorted(group, key=_rank_key, reverse=True)
    winner = ordered[0]
    for absorbed in ordered[1:]:
        winner.abstract = winner.abstract or absorbed.abstract
        winner.open_access_url = winner.open_access_url or absorbed.open_access_url
        if winner.unplaced and absorbed.type in ("journal", "conference"):
            winner.type, winner.unplaced = absorbed.type, False
    return winner


Members = dict[int, list[Work]]
"""Each winner's merge group by `id(winner)`: every input record folded into
it, the winner included, across as many stages as were handed the dict."""


def _dedup(works: list[Work], key_of: dict[int, object], members: Members | None) -> list[Work]:
    """Collapse works sharing a key; keyless works pass through untouched.
    With `members`, each winner's group absorbs its losers' groups."""
    groups: dict[object, list[Work]] = {}
    for work in works:
        key = key_of.get(id(work))
        if key is not None:
            groups.setdefault(key, []).append(work)
    winners = set()
    for group in groups.values():
        winner = merge_group(group)
        winners.add(id(winner))
        if members is not None:
            folded = [member for work in group for member in members.pop(id(work), [work])]
            members[id(winner)] = folded
    return [w for w in works if id(w) in winners or key_of.get(id(w)) is None]


def dedup_by_doi(works: list[Work], members: Members | None = None) -> list[Work]:
    """Collapse records sharing a DOI, case-insensitively."""
    keys: dict[int, object] = {id(w): w.doi_key for w in works}
    return _dedup(works, keys, members)


def title_key(work: Work) -> tuple[str, bool] | None:
    """What title clustering compares, or None for a record it leaves alone:
    one marked keep_distinct, or a title too short to trust.

    The key drops spaces, so a title scraped with its words run together
    ("DEFENDINGWIRELESSSENSORNETWORKS FROM JAMMINGATTACKS", dpsd-new
    2026-11-24) meets its spaced copy; the length floor still reads the
    spaced form. Datasets never merge with papers, so the key includes
    is-dataset.
    """
    if work.keep_distinct:
        return None
    normalized = normalize_title(work.title)
    if len(normalized) < MIN_CLUSTER_TITLE_LENGTH:
        return None
    return normalized.replace(" ", ""), work.type == "dataset"


def cluster_by_title(works: list[Work], members: Members | None = None) -> list[Work]:
    """Collapse records sharing a title key."""
    keys: dict[int, object] = {id(work): title_key(work) for work in works}
    return _dedup(works, keys, members)
