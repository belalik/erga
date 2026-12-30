"""Canonical work record and identifier helpers."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from erga.errors import ConfigError

WORK_TYPES = frozenset(
    {
        "journal",
        "conference",
        "book",
        "book-chapter",
        "thesis",
        "preprint",
        "dataset",
        "software",
        "other",
    }
)


def validate_work_type(value: Any, where: str) -> str:
    """The value as a validated work type; anything else is a ConfigError."""
    if not isinstance(value, str) or value not in WORK_TYPES:
        allowed = ", ".join(sorted(WORK_TYPES))
        raise ConfigError(f"{where}: type {value!r} is not one of: {allowed}")
    return value


_DOI_HOST = re.compile(r"^https?://(dx\.)?doi\.org/", re.IGNORECASE)
# A DOI inside whatever surrounds it: OpenAlex has served one with an HTML
# anchor's tail glued on (`…94883">https://dx.doi.org/…</a`). The suffix
# stops at a quote, whitespace or a closing tag (`</`), and at nothing
# less: old SICI DOIs contain < and >, never `</`.
_DOI_BODY = re.compile(r'10\.[0-9.]+/(?:(?!</)[^\s"])+')
_ORCID_HOST = re.compile(r"^https?://orcid\.org/", re.IGNORECASE)


def normalize_orcid(value: str) -> str:
    """Bare ORCID iD from bare or URL form, uppercased checksum digit."""
    return _ORCID_HOST.sub("", value.strip()).upper()


def bare_ror(value: str) -> str:
    """Bare ROR id from bare or URL form, lowercased.

    Shape only, no validation: the config path checks the host and the
    format, while the corpus path takes whatever OpenAlex carries. Both need
    the same last-segment rule, and having it twice is how they would drift.
    """
    return value.strip().rstrip("/").rsplit("/", 1)[-1].lower()


def doi_key(value: str) -> str:
    """Comparison key for a DOI: bare form, lowercase."""
    return _DOI_HOST.sub("", value.strip()).lower()


def clean_doi(value: str) -> str | None:
    """The first DOI in a raw value, as a doi.org URL; None if there is none."""
    match = _DOI_BODY.search(value)
    return "https://doi.org/" + match.group() if match else None


def doi_url(value: str) -> str:
    """Full https://doi.org/ URL for a DOI given in bare or URL form."""
    return "https://doi.org/" + doi_key(value)


def slugify(text: str) -> str:
    """ASCII slug for manual-entry ids."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug[:60].rstrip("-") or "untitled"


@dataclass
class WorkAuthor:
    name: str
    orcid: str | None = None
    tracked: bool = False
    # Canonical configured-author name this authorship matched (None when
    # untracked). erga holds the alias table and does the matching; without
    # this, every consumer re-implements alias logic to build per-author
    # filters against display-name variants.
    tracked_as: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "orcid": self.orcid,
            "tracked": self.tracked,
            "tracked_as": self.tracked_as,
        }


@dataclass
class Work:
    id: str
    title: str
    authors: list[WorkAuthor] = field(default_factory=list)
    year: int | None = None
    date: str | None = None
    venue: str | None = None
    type: str = "other"
    doi: str | None = None
    cited_by_count: int = 0
    abstract: str | None = None
    open_access_url: str | None = None
    tags: list[str] = field(default_factory=list)
    is_retracted: bool = False
    source: str = "openalex"
    # Internal only: the series a fetched venue named, held back while
    # `venue` stays None so the backfill can find the book or proceedings
    # volume; the venue only when it cannot. A `venue` override with a name
    # is final, since the backfill fills nothing already set; `venue: null`
    # means unknown, which the backfill fills, this fallback included.
    series: str | None = None
    # Internal only: an article at no journal, conference or configured
    # source, so its "other" says nothing was known, not that something was;
    # a merge lets a copy that knows better supply the type.
    unplaced: bool = False
    # Internal only, set from overrides; never serialized.
    keep_distinct: bool = False
    # Internal only: exempts the record from the exclude_types filter. Set
    # at construction for manual entries and by an explicit `exclude: false`
    # override for fetched records.
    keep: bool = False

    @property
    def doi_key(self) -> str | None:
        return doi_key(self.doi) if self.doi else None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "authors": [a.to_json() for a in self.authors],
            "year": self.year,
            "date": self.date,
            "venue": self.venue,
            "type": self.type,
            "doi": self.doi,
            "cited_by_count": self.cited_by_count,
            "abstract": self.abstract,
            "open_access": {"url": self.open_access_url} if self.open_access_url else None,
            "tags": self.tags,
            "is_retracted": self.is_retracted,
            "source": self.source,
        }
