# erga v1 Requirements

Status: adopted 2026-08-03. Maintained as a living spec: current state only,
superseded content is replaced rather than appended. Product identity and
scope were fixed at kickoff; this document records the research-backed design
decisions and the concrete v1 surface. Sources: OpenAlex API documentation and live API
verification (2026-08-03), CSL-JSON schema analysis, GitHub Action delivery
research, and an audit of the origin pipeline (a production Jekyll lab site
that this tool generalizes).

## 1. Purpose

erga keeps a website's academic publications list current while the
maintainer stays in control of the data. One config file lists authors
(ORCID iDs). The tool fetches their works from OpenAlex, normalizes and
deduplicates them, applies curation files that survive every refresh,
backfills missing venues from Crossref, and writes a canonical
`publications.json` into the site repository. The site renders it however it
likes; erga renders nothing.

The fetch is disposable. The curated JSON is the durable, reviewable
artifact.

## 2. Decisions on the kickoff open questions

### 2.1 Canonical schema: own minimal JSON, with emitters later

CSL-JSON was evaluated as a candidate canonical format and rejected:

- Five fields this tool needs most have no first-class CSL-JSON home:
  open-access URL, citation count, ORCID on author names (the name schema
  forbids extra properties), keyword arrays (CSL `keyword` is a single
  string), and curation flags. All would land in the unstructured `custom`
  bag.
- No `preprint` item type exists in CSL 1.0.2.
- CSL dates are `date-parts` nested arrays; Jekyll, Astro, and Hugo
  templates all want plain ISO strings and would each need glue code.
- The Jekyll academic ecosystem (jekyll-scholar, al-folio) consumes BibTeX,
  not CSL-JSON, so canonical CSL-JSON would buy no adoption there anyway.
- OpenAlex offers no native CSL-JSON output and no reusable mapping library
  exists in Python, so the mapping is hand-written under either choice.

Decision: a purpose-built minimal schema (section 4) is canonical.
CSL-JSON and BibTeX emitters come after v0.1 as strategic outputs that turn
the existing theme ecosystem into potential adopters. v1.0 means the
canonical schema is declared stable.

### 2.2 Featured/tags: generalize to tags

The origin pipeline had a `featured` boolean fed by a flat DOI list. v1
generalizes this to a single mechanism: every record carries `tags`
(list of strings), and a curation file maps tag names to DOI/id lists.
Manual entries may declare their own tags inline. Tag names carry no
semantics for erga: sites decide what a tag means and whether it exists at
all. A "featured" highlight list is one pattern a site can implement (the
origin site does); the docs present it as an example, never a default.

### 2.3 Action output mode: compose, do not embed

Research across comparable data-updating Actions shows two viable patterns:
built-in output-mode switches (lowlighter/metrics) and composition with
single-purpose commit/PR actions (the dominant pattern for thin tool
wrappers). Decision: the erga Action only produces the output file and
exits. Delivery is composed in the user's workflow, and the docs ship two
copy-paste recipes:

1. Commit-back inside the site's existing build workflow (default recipe):
   run erga, commit the JSON if changed, then build and deploy in the same
   run. Production-proven by the origin site; sidesteps the GITHUB_TOKEN
   restriction that bot pushes never trigger downstream workflows, because
   the build happens in the same workflow.
2. Pull-request mode (cautious recipe): peter-evans/create-pull-request.
   Repeated runs update one branch and PR; quiet weeks produce no noise;
   merges are normal pushes so separately-triggered deploy workflows fire.
   Right default for maintainers who want a review gate, and the only clean
   path for protected branches.

Workflow guidance the docs must include: declare `permissions` explicitly,
use a concurrency group, schedule cron off the top of the hour, and note
GitHub's 60-day auto-disable of scheduled workflows on inactive repos.

### 2.4 Department scale: batching, cursor pagination, cost budget

For 10 to 100 authors and thousands of works per run:

- Batch authors with the OR-pipe filter (`author.id:A1|A2|...`), at most
  100 values per filter, and deduplicate fetched works by OpenAlex id
  (co-authored works arrive once per matching batch).
- `per-page=100` with cursor pagination (`cursor=*`, then
  `meta.next_cursor`), sorted and checked against `meta.count` (section
  7, step 3). Basic paging caps at 10,000 results; cursor does not.
  The live API still accepts `per-page=200` but the documented maximum is
  100; the spec uses 100.
- Trim payloads with `select=` (root-level fields only).
- Cost: a 100-author department at roughly 10,000 works is on the order of
  100 to 200 list calls per run, about $0.02 against the $1/day allowance of
  a free API key. Cost aside, a key is required past one page: keyless
  cursor continuation answers HTTP 401 (verified live 2026-12-13), so only
  a listing of at most 100 records runs keyless.
  Runtime is bounded by politeness delays, not data volume.

## 3. OpenAlex operational facts (verified 2026-08-03)

The landscape changed materially in 2025-2026; these facts supersede the
founding documents where they conflict.

- **API keys are the access model** (since 2026-02-13). The mailto "polite
  pool" no longer affects OpenAlex rate limits. Free key: $1/day usage
  allowance. Keyless: $0.10/day. List/filter calls cost $0.0001. Verified
  live: keyless requests succeed and return `x-ratelimit-limit-usd: 0.1`
  headers, for a listing's first page only (a keyless cursor continuation
  answers 401, verified live 2026-12-13). Hard throttle 100 req/s. The key is passed as `api_key` query
  parameter; erga reads it from an env var and must never write it to disk.
  Keyless quota can only be tracked per IP, and GitHub-hosted runners share
  IPs, so CI runs must not rely on the keyless allowance; the Action docs
  treat a free key as required setup.
  Crossref, unlike OpenAlex, still operates a mailto polite pool, so the
  config mailto remains first-class for the venue-backfill stage.
- **XPAC subset**: the Nov 2025 backend rewrite added ~190M works (DataCite,
  institutional repositories) that are excluded from queries by default;
  `include_xpac=true` opts in, and works carry an `is_xpac` field (verified
  live). Default off in erga, configurable, because XPAC metadata quality is
  explicitly lower and a publications page wants precision over recall.
  Settled 2026-11-23 on department-scale evidence: off in the build, and
  XPAC-only works surface only as a read-only `verify` listing. A scratch
  build of both consumers with the switch off and on, against that day's
  OpenAlex (`local/xpac-measure/`), took dpsd-new from 856 to 896 works
  and smartmove-site from 198 to 207. Of dpsd-new's 42 additions (40 net), 32 are
  CiteSeerX scrapes with no year, many titled from a PDF's furniture
  ("SUMMARY", "10/01/01"), all from one import of 2025-10-27; two more
  are repository copies that won the merge against a published record
  and replaced it on the page. Every known real XPAC work but one already
  had a manual entry and merged into it; the exception (`W7027632552`)
  differs from its manual twin only by spacing, which the title key
  kept until 2026-11-24 (stage 7 now drops it). A per-author opt-in was rejected: the
  careers that hold real XPAC works hold the scrapes too, so it cannot
  admit one without the other. Default-on was ruled out before measuring
  by both consumers' stance (recall only opt-in and reviewed). The
  `include_xpac` key stays, for a consumer who accepts the noise, and one
  more cost of turning it on: dedup counts a record as a deposit only by
  preprint type or repository DOI prefix, so a repository copy typed
  thesis or conference paper can win the merge and replace its published
  record (two cases on dpsd-new with the switch on, none with it off).
  The boundary is not fixed, and
  the record's `is_xpac` is not the list filter's view (measured
  2026-11-17): Springer and IGI reference entries a consumer had listed
  for weeks stopped returning without `include_xpac=true` while their
  records still read `is_xpac: false` (`W4390708056`), and one author's
  `is_xpac:false` filter counts 209 by default against 218 with it. A
  default-off fetch can therefore drop a work already published; the
  delta's removal reason names that case (stage 12), asking the default
  listing itself rather than the record. The `verify` listing asks it the
  same way. Its candidates are the merge groups of the author's works
  fetched with XPAC, after the build's curation, each judged whole
  (2026-11-25): the list holds a group when any member is listed by id or
  shares a listed DOI or title key, as fetched or as an override patched
  it (a listed record whose fetched copy is `keep_distinct` holds nothing
  by title), and a group is dropped when the default listing returns a
  member the build would keep, since the next build lists it. A build
  curates only a group's winner, so every other member is read as curated
  on its own: one the maintainer excluded, or of an unwanted type, neither
  stands for the default fetch nor gets a line (Codex review, 2026-11-26;
  before that, a default twin the build excludes suppressed its XPAC copy,
  and an override repairing a copy toward the listed paper went unread).
  Judged by the winner alone, as first built, a merge chain, an XPAC copy
  outranking a default twin newer than the list, and a `keep_distinct`
  whose DOI an override changed each gave the wrong answer (Codex review,
  2026-11-24, none seen on either consumer). Known limit, accepted: a
  different paper under a listed record's title is held by it, even where
  a build with XPAC would keep the two apart because the listed record
  merged first by DOI; equal titles are one work by stage 7's rule. A
  second, recorded after `/code-review` the same day: a group the default
  listing returns one member of drops whole, even when a chain brought in
  a member that member does not cover (a default record newer than the
  list shares a DOI with one XPAC copy, which shares a title with another
  under a second DOI), so that last work is neither listed nor reported.
  The second shows no difference on either consumer (live `verify`,
  2026-11-25, identical to the winner-only version but for one line,
  though a group both versions drop is visible in neither report); the
  first was not measured, since both versions suppress alike. Two more
  from Codex's review of 2026-11-26, both in 0.9.7 as well: `verify` reads
  each author's profiles alone while the build merges every author's
  works, so a twin on a colleague's profile goes unseen and a work the
  build folds can be listed; and a listed record's `keep_distinct`
  exemption is rebuilt from the works fetched, so it lapses when that
  record's upstream copy sits on another profile or has gone. And one from
  `/code-review` that day: each member is curated alone, while a default
  build merges the default copies first and curates only their winner, so
  where an excluded default copy outranks a kept one (an erratum with more
  citations than the article), the build lists nothing and `verify` still
  drops the group. The
  CiteSeerX scrapes were first to be counted, not listed; reversed
  2026-11-24 when a member confirmed one (`W7095382982`, a 2011 paper) and
  all 33 of dpsd-new's carried their source PDF's URL in the primary
  location's `raw_source_name`, while the CiteSeerX landing pages
  redirect to the Wayback Machine, mostly to no snapshot. They are listed
  apart, uncapped, each linked to that PDF. A page-text title merges
  different PDFs ("signatures for": `W7096736994` and `W7099791549`), and
  at otherwise equal rank a CiteSeerX copy's newer id outranks an older
  record without a DOI, so a group a CiteSeerX copy won shows every member
  as curated, one per link (by id where a member has none), each in its
  own list.
- **Type vocabulary drifts**: a July 2026 reclassification changed `type` on
  ~10% of the catalog and added first-class `conference-paper`, `software`
  and `software-paper`; the classifier re-runs daily. `type_crossref` and
  `raw_type` are absent from live responses (verified). Consequence: rely
  on `type` alone, expect drift, and make drift visible — a raw type that
  is neither mapped nor deliberately "other" raises a build warning
  (a silent catch-all misfiled sixty conference papers on the origin site
  for months). `software-paper` at a journal source is classified `journal`:
  it is a peer-reviewed article about software (SoftwareX, JOSS), not a
  software artifact. Four types consumers met unmapped were settled
  2026-09-30: `reference-entry` (encyclopedia and handbook entries) is a
  `book-chapter`; `peer-review` (referee reports, author responses),
  `conference-abstract` and `report` are deliberately `other`. An abstract
  mapped to `conference` would over-claim on a CV, while a full paper
  misfiled as an abstract under-claims visibly and one override fixes it;
  whether reports earn a canonical type is decided before v1.0 freezes the
  vocabulary. `journal` is claimed only at a journal source (2026-12-30):
  OpenAlex's `article` is also what it calls a scraped PDF, a repository
  deposit or a chapter on a home page, so `article`, `review` and
  `data-paper` are `journal` at a journal source, `conference` at a
  conference one, `other` anywhere else. An understated type shows and one
  override fixes it. When such an unplaced copy wins a merge, on citations
  or a newer id, the record takes the type of the best-ranked copy that is
  a journal or conference one, so a scraped twin does not hide it. On both consumers' saved responses 66 fetched works
  lost `journal` (48 with no source, 18 at a repository), 33 of them in the
  published lists and 7 more there under a `type` override already. Two of
  the 66 had a journal among their other locations; the other 64 had none,
  and no Crossref type (59 have no DOI, five a DOI registered elsewhere),
  so real journal papers among them are possible and need an override.
  Consequence: `exclude_types: [other]` drops such works too. `data-paper`
  (*Scientific Data* descriptors) and `letter` (replies and comments,
  deliberately `other`) were the last two types consumers met unmapped. Of
  the 25 types OpenAlex listed that day, five are in neither table, and
  neither consumer has met one: `book-review`, `retraction`, `standard`,
  `study-registration`, `supplementary-materials`. Gotcha, should stats ever use it: `group_by=type`
  returns full URI keys (`https://openalex.org/types/...`) while `type` on
  works is the bare string.
- **OpenAlex already merges many cross-registrar copies**: a single work can
  carry multiple `locations[]` (publisher, DOAJ, Zenodo deposits) with the
  top-level DOI pointing at the published version (verified live on a work
  with 5 locations). erga's own dedup remains necessary for what OpenAlex
  misses, for manual entries, and as a guard, but it is a second line of
  defense rather than the only one.
- **Abstracts** still arrive as `abstract_inverted_index`; standard
  positional reconstruction is unchanged. Coverage is uneven and skews
  recent.
- **Authorships** carry `author.id`, `display_name`, `orcid`, plus
  `raw_author_name`; only ~30% of recent works have publisher-asserted
  ORCID data, so ORCID cannot be the only identity signal. `is_retracted`
  is available and reliable (Retraction Watch data).
- **Authorships also carry affiliation** (verified live 2026-08-16, and
  absent from this doc until a consumer needed it): each entry has
  `institutions[]` (`id`, `display_name`, `ror`, `country_code`, `type`,
  `lineage`), a flattened `countries[]`, `affiliations[]`,
  `raw_affiliation_strings[]`, `author_position`, `is_corresponding` and
  `raw_orcid`. All of it arrives under the existing `select=authorships`,
  so affiliation-based checks cost no extra request and no wider response.
  Coverage is partial and is the binding constraint: ~62% of a tracked
  author's own entries carry at least one institution (~52% across a random
  slice of 2024 works), and raw strings add only ~3 points where the parsed
  institution is missing. Consequence for any check built on this: absent
  affiliation must never read as anomalous, since roughly a third of works
  have none.

### ORCID public API (verified 2026-09-26)

Read only by the reconciliation check that section 12 allows, never as a
record source. Sources, read 2026-09-26: ORCID's API limits FAQ, its
December 2024 traffic-management notice (in force since February 2025),
and the Public APIs Terms of Service (updated 2024-10-23).

- **Free for non-commercial use.** The licence bars charging re-use fees
  and using the API "in connection with any revenue-generating product or
  service". A university or lab publications page qualifies; a consumer
  running erga inside a paid service needs ORCID membership instead, which
  is theirs to arrange.
- **Two free tiers at one rate.** Anonymous reads of `pub.orcid.org` need
  no registration: 12 requests/s (burst 40, a 503 beyond it) and 25,000
  reads a day per IP address. Registered public credentials: the same
  rate, 100,000 reads a day per client. Verified live: an anonymous
  `GET /v3.0/<iD>/works` returns a whole record's work summaries in one
  response, no paging (113 groups on the largest record probed), so a
  build costs about one read per tracked author.
- **Anonymous is not dependable on CI,** for the reason keyless OpenAlex is
  not: the quota counts per IP and GitHub-hosted runners share IPs. A
  registered token takes the check off the shared quota. Registration: sign
  in at orcid.org with a verified email, name menu → Developer Tools,
  register an application (name, URL, description; redirect URIs must be
  HTTPS), which yields a client ID and secret. One
  `POST https://orcid.org/oauth/token` with `grant_type=client_credentials`
  and `scope=/read-public` exchanges them for a `/read-public` token valid
  about 20 years. erga reads that token from an env var, as it does the
  OpenAlex key, and reads anonymously without it.
- **Credentials are personal.** "Only an individual with an ORCID iD may
  obtain Public API Credentials"; they may not be shared or transferred,
  and the client secret must not appear in public code. A site's token
  belongs to its maintainer and lives in the repo's secrets; a successor
  registers their own.

## 4. Canonical output schema

Top-level object, not a bare array, so the schema version has a home:

```json
{
  "schema_version": 1,
  "works": [ ... ]
}
```

Per work, all keys always present:

| field | type | notes |
|---|---|---|
| `id` | string | OpenAlex work id without host (`"W4406028178"`), or `"manual-<slug>"` |
| `title` | string | plain text, HTML entities decoded |
| `authors` | array | `{ "name": str, "orcid": str\|null, "tracked": bool, "tracked_as": str\|null }`; `tracked` = matches a configured author by resolved OpenAlex id, ORCID, or name/alias; `tracked_as` = that author's canonical configured name (null when untracked), so consumers can filter per author without re-implementing alias matching; `orcid` = the profile's iD, except on a name-only match, which carries null (a homonym's profile would otherwise publish a stranger's iD; 0.9.4); an `authors` override gives each listed author its configured iD, or else the upstream iD of the author it unambiguously matches, and the build names any upstream iD the patched record no longer carries |
| `year` | int \| null | |
| `date` | string \| null | ISO publication date `"2026-01-15"` |
| `venue` | string \| null | null when unknown (origin pipeline used `""`); plain text, HTML entities decoded |
| `type` | string | `journal`, `conference`, `book`, `book-chapter`, `thesis`, `preprint`, `dataset`, `software`, `other`; a fetched work is `journal` only at a journal source, or where `openalex.source_types` or an override says so |
| `doi` | string \| null | full `https://doi.org/...` URL |
| `cited_by_count` | int | |
| `abstract` | string \| null | reconstructed plaintext |
| `open_access` | object \| null | `{ "url": str }`; object form leaves room for license/version later |
| `tags` | array of string | from the tags curation file and manual entries |
| `is_retracted` | bool | |
| `source` | string | `"openalex"` or `"manual"` |

Output is deterministic: sorted by year descending then id, UTF-8,
2-space indent, `ensure_ascii=False`, trailing newline. Unchanged inputs
produce a byte-identical file, so "did anything change" is exactly
`git diff`.

Schema changes vs the origin pipeline (its consumer migrates with a
template tweak during the parallel run): `featured` boolean replaced by
`tags`, `is_lab_member` renamed `tracked`, empty-string venue becomes null,
`date` and `is_retracted` added, `dissertation` renamed `thesis`, `software`
type added, top-level wrapper added. `authors[].tracked_as` added in 0.2.0
from first-consumer feedback.

A top-level `authors` roster was considered and declined at the second
consumer: that site joined its staff pages to publications entirely on
`tracked_as`, so the roster would have been a convenience for enumerating
tracked authors, not a capability anything needed. Reopen it only if a
consumer is blocked, not because it would be tidy.

## 5. Configuration

One YAML file, default `erga.yml`. All examples use placeholder contacts.
The iD below is deliberately unassignable: ORCID's own fictitious researcher
(0000-0002-1825-0097) is carried by 69 real OpenAlex profiles, because people
paste it into submissions, so a sample using it fetches over a thousand
strangers' works instead of failing.

```yaml
mailto: you@example.org          # identifies requests to Crossref/OpenAlex
home: https://ror.org/0aegean12  # optional: where these careers belong (ROR id or list)
authors:
  - name: Josiah Carberry
    orcid: 9999-9999-9999-9999   # placeholder: no real iD starts 9999
    aliases: ["J. S. Carberry"]  # optional, for matching manual entries
  - name: Another Person
    openalex_id: A5000000000     # alternative when ORCID is missing/wrong
    home: https://ror.org/0packy456   # this person's own, overriding above
  - name: A Recent Arrival
    orcid: 9999-9999-9999-9998
    home: [0aegean12, 0sztdsg34]     # here, and the post they came from
  - name: Third Person           # no ids at all: tracked by name only
    home: null                   # opts out of the department-wide default

openalex:
  api_key_env: OPENALEX_API_KEY  # optional; env var name, never the key itself
  include_xpac: false
  source_types:                  # optional: canonical type of a source's articles
    S5000000000: conference      # a proceedings series registered as a journal

output:
  path: publications.json
  exclude_types: [other]         # optional: types dropped from the output

curation:                        # optional; defaults shown, relative to config
  manual: manual.yml
  overrides: overrides.yml
  tags: tags.yml
```

`source_types` maps an OpenAlex source id (bare, `S` and digits) to a
canonical type, for the raw types `article`, `review` and `data-paper` at
that source as the primary one. It decides before the source's own type and
before dedup; everything else there (an erratum, an editorial) keeps its
type, and a `type` override on one work still wins, being applied after the
merge. It exists for proceedings series their publishers register as
journals, which nothing upstream tells from a journal. erga ships no list:
which series counts as which is the consumer's judgement. An id or type of
the wrong form fails the load; a well-formed id no fetched work carries is
silent, so a series can be listed before its first paper arrives. `verify`
types its finds through the same map. Merging types for display is the
site's (declined here, 2026-11-26).

`home` is a ROR id, bare or as a ror.org URL, or a list of them, and it is
read by nothing but the contamination check. It says where these people's
records belong, so the check can stop inferring that from the counts. A
list is for a career that moved: a recent arrival has most of their record
at a previous employer, and against the new institution alone that reads
as a wrong profile, so their entry names both. Every listed place is home,
each with its whole country, as a single declaration always was; an empty
list is refused, since `null` already says "no declaration". Three states:
the key absent on an author inherits the top-level declaration, a value
replaces it (a list included, so an arrival's list repeats the department),
and an explicit `null` opts that author out: a department default has to
be able to carry a visitor without anyone inventing a false ROR. Opting out
returns that author to the inferred rule, not to no check at all. A
declaration follows the configured person, so it covers every OpenAlex
profile their entry resolves to, including split identities.

It is never identity evidence. Like the ORCID, it is trusted as given: erga
does not check that the declared institution is really where the author
works, and a wrong declaration produces a wrong verdict rather than a
correction. Resolution is from the corpus first, since every authorship
carries both the ROR and the OpenAlex id, and costs one
`/institutions/ror:` lookup only for a ROR the corpus never names. An
unresolvable declaration aborts the build rather than falling back to the
inferred rule: the same config and corpus would otherwise print different
advice depending on whether the API answered.

Author resolution: ORCID resolves via the OpenAlex authors endpoint
(singleton lookups are free). An author entry may pin `openalex_id`
explicitly, and both may coexist for two different reasons: some profiles
are split across multiple OpenAlex author IDs, and a correct iD may
resolve to nothing at all when OpenAlex never linked it to the profile
holding the works. In the second case the pin supplies the works while
the iD still earns the author their byline tagging, so keep both rather
than dropping the iD. An entry with neither id is a tracking-only author:
it contributes its name and aliases to the `tracked` flag and to manual-
entry matching but resolves and fetches nothing (for authors without any
registrar identity, or whose works OpenAlex misassigns to a conflated
homonym profile that must not be fetched).

## 6. Curation files

All three survive every refresh; a missing file means "none".

**Who decides about a single work** (Thomas, 2026-12-30). Never the
maintainer of erga. Where a record names its journal or conference, the
session decides and sends the correction to the site; where nothing does,
the understated answer (`other`) stands and nobody is asked. Authors see
their lists and report mistakes, which the site fixes with an override;
small inaccuracies until then are accepted. Whose work it is outranks how
it is labelled: a stranger's work on a member's page is the serious error,
and a doubt the evidence cannot settle goes to that member through the
site.

- **`manual.yml`**: list of records the APIs miss. Fields mirror the output
  schema loosely: `title`, `authors` (string or list), `venue`, `year`,
  `date`, `doi`, `type`, `abstract`, `tags`. Authors are matched to
  configured authors by name/alias for the `tracked` flag. A string is one
  author, so a list written as one comma-joined string warns: two or more
  commas "may be" a list (a suffix reads the same), and a comma-separated
  piece that is a configured name or alias on an author who tracks nobody
  is either a list or a misspelling, so it is named. `date` is `YYYY`,
  `YYYY-MM` or `YYYY-MM-DD` (a calendar date); it supplies `year` when
  that is absent, and a `year` it contradicts is an error.
- **`overrides.yml`**: list of patches keyed by `id`, or by `doi`
  (case-insensitive) on an entry without one. Any other key overwrites
  that field on the merged record, `doi` included on an entry keyed by
  `id`: that gives a DOI-less copy its DOI (the repair `verify` reports as
  a better record) and keeps it refreshing, where a manual entry would
  freeze it. Overrides run after DOI dedup, so a patched DOI another kept
  record carries leaves both listed with a warning; merging them instead
  would drop a real work on a mistyped DOI. Special
  keys: `exclude: true` drops the record; an explicit `exclude: false`
  exempts it from the `output.exclude_types` filter; `keep_distinct: true`
  exempts it from title clustering. `date` and `authors` patches follow
  the manual rules above; a patched date carries its year onto the
  record, and a patched year must agree with the date the record keeps
  (patch `date` too, or `date: null` when only the year is known). Every
  field is checked when the file loads, so a typo fails the build even on
  an entry whose id no longer matches anything. A field patch that no
  longer changes anything
  (upstream caught up) raises a build warning, measured against the
  pre-patch record — measuring against the output would be circular. The
  warning is information, not an instruction to delete: a redundant
  override may stay as insurance against upstream regressing.
- **`tags.yml`**: mapping of tag name to list of DOIs/ids:

  ```yaml
  featured:
    - https://doi.org/10.5555/12345678
  ```

  Tag names are arbitrary; "featured" above is only an example.

## 7. Pipeline stages

Ported from the production origin pipeline with generalization deltas noted.

1. Load config and curation files.
2. Resolve authors to OpenAlex author IDs (section 5).
3. Fetch works: OR-pipe author batches, `select=` trimmed fields,
   `per-page=100`, cursor pagination, retry with backoff on 429/5xx,
   politeness delay between calls. Deduplicate by work id. Any fetch
   failure aborts the run without touching existing output; a transient
   API failure must never shrink a published list. A 200 whose page is
   not a list of records with ids is such a failure (2026-11-21), for
   the works and the author listings alike: read leniently, it ended the
   walk early, and the shorter list passed for the whole one. So is a
   listing no walk returns whole in three tries (2026-12-13): a walk
   counts only when every page reports the same `meta.count`, none is
   marked `timed_out` (OpenAlex cuts a list request off at five seconds,
   its rows and count both partial), and the distinct records match the
   count; a failed walk is repeated after a pause (10 s, then 20 s),
   since OpenAlex updates nightly. Unsorted, OpenAlex's default order
   has ties that can trade places between requests: on 2026-11-30 three
   of six walks of consumer #1's listing came back short, a different
   work missing each time, some with another repeated, and the id dedup
   hid the gap under the shrink warning's threshold. Every walk
   therefore sorts on `openalex_id`, a tie-free key; OpenAlex's paging
   docs recommend a sort on a stored field for an exact walk, and its
   list of common sort fields omits this one, which the API accepted on
   works and authors alike (verified live 2026-12-13). The check is on
   cardinality: a record swapped for another between two pages, the
   count unchanged, would pass. Sorted walks observed live ended on a
   non-empty page with a null `next_cursor`, so an early end shows
   against the count. In `verify`, a byline search that fails prints a
   "not checked" line for its name, as the XPAC listing does.
4. Normalize to the canonical schema: type mapping, abstract
   reconstruction, OA URL from `best_oa_location`/`open_access.oa_url`,
   author `tracked` flags, and the venue from the primary location's
   source. A source typed `ebook platform` ("Springer eBooks"; OpenAlex
   moved 40 of consumer #2's chapters onto such sources in one week,
   2026-10) names where the work is hosted, so there the venue is the
   location's `raw_source_name`, the book's own title (v0.9.1). The type
   decides, never the name, and a source-less location gets no venue
   from its raw name: on consumer #2 that string was a PDF URL nine times
   in eleven. A source typed `book series`, and a platform whose raw name
   is a book-series source elsewhere in the fetch (LNCS papers filed under
   "Springer eBooks"), name the series, never the volume a work appeared
   in: there the venue is provisional until stage 9 finds the book or
   proceedings title (v0.9.5). This holds for every work type, since
   OpenAlex types one series' volumes as chapters and another's as
   conference papers. Titles and venues are plain text, their HTML entities
   decoded until stable as in abstracts, and so are the venues the
   backfill supplies from Crossref and the previous output (v0.9.2):
   OpenAlex and Crossref both serve some names escaped, and a site that
   escapes on render printed `&amp;`. Curated values are left as
   written. The raw works are also read for contamination
   (a homonym's works sitting inside a correctly-named profile, which
   `verify` cannot see because the names match): a work is a candidate
   only when it has affiliation data, falls outside the author's home
   country, shares no institution with it, is not solo-authored, and its
   co-author team appears nowhere in the rest of that career; candidates
   are then reported only in groups of two or more sharing an institution.
   Home is the majority country of the author's affiliated works, or the
   declared `home:` where the config carries one, which also lets the
   check say a profile looks wrong instead of listing its majority.
   Output is warnings only: erga names the cluster, the maintainer decides
   and excludes. The check reads the raw fetch, ahead of dedup and
   overrides, but since v0.9.8 the warning counts only the cluster's
   works the curated list still holds, a copy folded into a published
   record included: a cluster excluded whole goes quiet, and one partly
   excluded says how many more already are. Before that it counted the
   raw fetch, so a consumer who excluded all three works it named got the
   same warning every week, and a stranger's next work would have read
   like the handled ones (consumer #2, 2026-11-28). A preprint folding
   into its excluded published version counts as handled with it, so the
   cluster of five that consumer #2 once met with four excluded DOIs
   would be quiet (gone from its fetch by 2026-11-30, so reasoned from
   the code, not observed). The unmapped-type warning still counts the raw
   fetch: reconcile it against the built JSON, never against the
   override file.

   **The rule is settled (2026-08-17); the code was independently
   reviewed on 2026-09-02 and released in v0.4.0 the same day. The
   declared home ships in v0.5.0 and is described below.** Two variants were measured against 40 live careers,
   but only for false positives. Counting collaborators across the whole
   fetched corpus keeps noise at ~0.1 clusters per author; counting them
   across the career only, holding outliers out of the network, raises
   noise to ~0.38 clusters per author in sizes up to nine, because a
   genuine research stay abroad is structurally identical to a homonym.
   Recall separated them, and it could only be measured where the one
   known contamination lives: consumer #2 measured that career on
   2026-08-17. The stray works share 15 co-authors with each other and
   **zero** with the real corpus, so the corpus-wide variant lets the lab
   alibi itself and reports nothing, while the career-scoped variant
   reports the cluster whole. The career-scoped variant is therefore the
   rule, and ~0.38 clusters per author is the accepted price of seeing the
   shape the check exists for. `tests/test_contamination.py` carries that
   career as a synthetic fixture; it fails under the corpus-wide variant.

   Field was expected to be the deciding third signal and is not.
   `primary_topic` is present on 100% of works, and on the measured career
   the stray field set and the real one are disjoint — but that career
   spans six fields over eleven works, so "differs from the author's modal
   field" would also flag its genuine Neuroscience and Demography papers.
   The discriminator is field *distance*, which needs a hierarchy metric
   erga does not have and which n=1 does not justify building. No field
   leg ships, and `primary_topic` stays out of `WORKS_SELECT`.

   Review on 2026-08-17 found two defects in that code, both now fixed
   and both invisible to the 40-career measurement. Home was the plurality
   country, so on a thin record a large enough stranger cluster won the
   count and the check reported the genuine career as the intruder — at
   the author's own institution, advising exclusion by DOI. Home now
   requires a strict majority and at least `MIN_HOME_WORKS` works, and is
   silent otherwise. Separately, every institution co-listed on a
   home-country work counted as home, so one dual-affiliation paper
   whitelisted a foreign institution for the whole career and later
   clusters there went unreported; only institutions whose own country is
   home now count. That match reads a country recorded per institution, so
   a record arriving without one no longer erases a country another record
   carried: before the whitelist change that was cosmetic, affecting only
   the warning text, and afterwards it could push the author's own
   institution out of home.

   An independent review of those fixes on 2026-09-02 found a third
   defect, in the majority rule itself, now fixed. The test's denominator
   admitted a work on institution alone while only a work's own countries
   could vote, so an entry naming the institution but carrying no country
   counted against home without ever counting for it; enough of them and a
   genuine career failed its own majority, and the check fell silent on a
   real cluster. A work's countries now include the country the label pass
   resolved for each of its institutions. A work whose institutions carry
   no country anywhere in the corpus still dilutes the count, and is left
   that way deliberately: the check prefers silence to a guess.

   **Re-measured on 2026-09-02 with all three fixes in:** 10 clusters
   across 7 of the same 40 authors, sizes two to six, 0.25 per author,
   with 37 of 40 clearing the majority gate. The net moved down from
   ~0.38. The whitelist and denominator bugs were suppressing clusters, so
   removing them could only add warnings, while the majority rule is a
   new silence gate that can only remove them, and the gate won. The same
   day a `works_count:20-80` band, closer to a department member, gave 9
   clusters across 7 of 40 authors, 0.23 per author, 33 of 40 clearing
   the gate, but sizes up to eleven inside careers of under eighty works.
   Both figures are upper bounds on false positives: the samples carry no
   labelled positives, and a cluster of eleven in a forty-work profile is
   what a homonym looks like. `local/contamination-probes/` is the
   harness; re-run it after any rule change.

   Three caveats stand. Recall is n=1: one career, one homonym. The
   per-author rate is measured at department scale now, but on unlabelled
   samples, so it bounds the noise without separating it from any
   contamination the samples genuinely contain. And the majority rule bounds the inversion without closing it: where a
   stranger's works both outnumber the genuine ones and clear
   `MIN_HOME_WORKS`, the two sides are structurally symmetric and the
   check will still pick the wrong one. That profile is mostly not its
   author's, which is `verify`'s question.

   **The declared home (v0.5.0) answers the third caveat where it is
   declared.** With `home:` set (section 5), the check stops inferring
   where home is and is told, which changes four things. The majority test
   that chose home is gone: nothing a stranger cluster can do wins the
   baseline now. `MIN_HOME_WORKS` stays, because a declaration supplies
   where home is and not how much career is on file — the maintainer did
   not assert that three works characterize anyone. The denominator
   narrows to works whose affiliation positively places them somewhere, so
   a work naming an institution the corpus never gave a country to no
   longer dilutes the count; that dilution is deliberate when home is a
   guess and pointless when it is declared, and it is the silence the
   field was asked for. And a profile whose placed works are mostly *not*
   at home is reported as a wrong profile, with no exclusion advice,
   instead of having its majority listed as strangers — excluding those
   works one at a time would dismantle the evidence that the iD or the
   declaration is what is wrong.

   Three thresholds, stated so they are arguable: the wrong-profile
   verdict needs a strict majority of placed works away from home, cluster
   detection needs a strict majority at home, and anything between —
   a tie, or evidence split three ways — stays silent, as it does
   undeclared. Away is counted positively and is never the complement of
   home, so an unplaced work votes for neither side. The declared
   institution is home even on a work the corpus never placed; every other
   institution still has to earn it on its own country evidence, because
   co-listing beside a home institution is the whitelist defect fixed
   above and a declaration must not reintroduce it pointed the other way.

   **The numbers above are snapshots of cohorts no one recorded, and
   nothing measured after them can be compared with them.** They were
   taken on 2026-09-02 against that day's OpenAlex index. Three runs of
   the *unchanged* module on 2026-09-21 gave 0.15 per author with 34 of 40
   clearing the gate, then the same again, then 0.17 with 35 of 40 — and
   the third differed because `sample=40&seed=17` had returned a different
   cohort: 32 of the 40 author ids matched the set drawn ninety minutes
   earlier, eight were new. Two calls minutes apart do return an identical
   list, so the seed looks stable until the window widens. Sampling, not
   the rule, was the dominant term in any difference between two runs.

   **The cohort is pinned since 2026-09-21.** The harness draws once per
   band, stores the forty authors with their fetched works in
   `local/contamination-probes/cohort-<band>.json`, and every later run
   reads that file with no network call, so a moved number is now the rule
   and nothing else. The pinned baselines, same unchanged module: band
   `80-400`, 17 clusters across 8 of 40 authors, sizes two to nine, 0.42
   per author, 33 of 40 clearing the gate; band `20-80`, 7 clusters across
   5 of 40, sizes two to eight, 0.17 per author, 33 of 40. The 80-400 draw
   is the highest the module has ever scored, on code that had scored 0.15
   two hours earlier: that spread is the sampling term at full size, and
   the upper-bound caveat above applies to it unchanged. A live
   before/after claim is possible against these two files and against no
   earlier figure; deleting a cohort file redraws it and resets the
   baseline.

   **The declared path, measured 2026-09-21 on the pinned cohorts**
   (`local/contamination-probes/validate_declared.py`, offline). Each
   author was declared at their modal institution, the one on most of
   their own authorships, and checked both ways. Band `80-400`: 35 of 40
   authors declarable, 34 verdicts unchanged (26 silent, 8 carrying the
   same 17 clusters), and one silent career reported as a wrong profile
   because its modal institution (13 works) sits outside its modal
   country (53 works) — the proxy declared a minority-country institution
   and got the verdict a wrong declaration is meant to get. Band `20-80`:
   38 of 40 declarable, 38 unchanged. No cluster was added in either band.

   No silence lifted, because none was the majority rule's. Of the seven
   silent authors per band, 80-400 has five with no institution carrying a
   country on any of their authorships, one with a single placed work and
   one exact 35/35 tie; 20-80 has two with no such institution and five
   with one to three placed works. The evidence floor and the tie rule
   hold under a declaration by design, and the dilution case the narrowed
   denominator was written for — a majority hidden by works that name an
   institution without a country — occurred zero times in eighty careers.
   The field's measurable value on a random cohort is therefore the
   wrong-profile verdict, and that one fires: declaring each author's most
   frequent institution in a *second* country produced a mismatch on 53 of
   56 eligible careers, and the three silences were the flipped career
   above, whose "wrong" country is its real home, plus two records of one
   and three placed works. The lifted silence is unobserved rather than
   refuted on a random cohort.

   **The first department cohort with a real declaration, 2026-09-22**
   (consumer #2, nine authors, `home:` set once at the department's ROR,
   `erga==0.5.0` built with and without it minutes apart plus an
   `erga==0.3.0` control the same hour; their record is dpsd-new
   `docs/publications.md`). All three builds wrote byte-identical JSON
   (626 works), so v0.4 and v0.5 changed the log and nothing else for
   this consumer. The known homonym is reported whole in both runs: the
   career recall was settled on above shows its five Palacký works as one
   cluster, declared or not, so the declaration costs no recall on the
   one case that can measure it. Two clusters of own early career
   (Essex 1999-2003, two works; Toronto 1994-99, seven, a doctorate) are
   identical in both runs, the accepted price. No silence lifted here
   either. Exactly one line changed, and it changed for the worse: an
   author with SUTD on 16 of 27 placed works (2016-22), the Aegean on 6
   (since) and Lisbon before that. Undeclared, the majority rule put
   home in Singapore and listed his two Aegean works, his employer's, as
   a stranger cluster. Declared, 21 of 27 placed works sit outside Greece
   and the verdict is a wrong profile. One person, one profile, a correct
   declaration, and the rule produces this by construction for anyone
   whose recorded career sits mostly at a previous employer; a department
   always has some. The one opt-out, `home: null`, did not remove the
   check, as both this record and the consumer's first said: it returns
   the author to the inferred rule, and so to the undeclared verdict
   above, his employer's two works listed as strangers to exclude. So the
   declared home's measured value on real data is the reverse of the
   random cohorts' finding: there it changed nothing and the wrong-profile
   verdict was the field's demonstrable use; here it changed one verdict
   and that verdict was wrong.

   **Resolved 2026-09-23 by the list form (section 5).** A declaration
   orients one career; it is not a check on where the author works now,
   so a mover's entry names every post. On his record re-fetched that day
   (27 placed works), the department alone still gives the wrong-profile
   verdict, the department plus SUTD gives silence, and all three posts
   give silence. Inferring the move from the data was measured first and
   rejected: a gate withholding the verdict when the away works share
   co-authors with the at-home ones cleared him, and an independent
   review (Codex) then built profiles where that gate is wrong and the
   shipped rule right: a stale declaration, a mostly-stranger profile
   bridged by one consortium co-author, one linked paper outvoting five
   solo ones. A variant vouching by shared institution instead also hid a
   stranger cluster inside a mover. Shared collaborators prove one career,
   not a right declaration. With one place declared the check reaches the
   same verdicts as v0.5.0 on both pinned cohorts (the probe output is
   byte-identical); only the wrong-profile warning's wording changed, to
   name the incomplete reading first, since a department always has an
   arrival.

   All of the above argue for the output staying advisory, which it is.
5. Merge manual entries; their DOIs seed the dedup set so manual always
   wins. Fetched machine translations of other papers are dropped here,
   one build line each (v0.9.3): a title ending in a tag JST appends
   itself (`【Powered by NICT】`, `【JST・京大機械翻訳】`), matched exactly,
   never by wording. Beside its original such a record is a duplicate
   dedup cannot see; without it the remedy is a manual entry for the
   original. Before dedup because a few carry the original's DOI and
   could win that merge, so neither an override nor `exclude: false`
   reaches them. Manual entries stay.
6. DOI-level dedup, case-insensitive.
7. Title-cluster dedup. Normalize (NFKD with nonspacing marks removed,
   casefold, every non-alphanumeric character a space, whitespace
   collapsed); group by
   (normalized title without its spaces, is-dataset) so datasets never
   merge with papers; titles under 12 normalized characters (counted with
   their spaces) and `keep_distinct` records bypass clustering. The spaces
   go since 2026-11-24, when a scrape that ran its words together
   ("DEFENDINGWIRELESSSENSORNETWORKS FROM JAMMINGATTACKS", `W2186810378`)
   was found listed beside its DOI record on dpsd-new; it was the only
   such pair on either consumer. Rank within a cluster: manual first, then version-of-record
   over repository deposits (known repository DOI prefixes: arXiv, Zenodo,
   figshare, Research Square, bio/medRxiv, SSRN, OSF, Fraunhofer publica,
   and `preprint` type), then has-DOI, then citation count, then newest
   OpenAlex record (numeric W-id; publication dates deliberately play no
   part — within a same-title cluster they differ by deposit-version
   artifacts and favor the wrong copies). The winner inherits `abstract`
   and `open_access` from absorbed copies when it lacks them.
8. Apply overrides (patch or exclude), then drop `output.exclude_types`
   records. Manual entries are explicit curation and never type-filtered;
   an `exclude: false` override rescues an individual fetched record. A
   DOI two kept records share afterwards, which only a `doi` patch can
   cause, is a warning (section 6).
9. Crossref venue backfill with the last-known-good ratchet: reuse venues
   from the previous output first, then query Crossref (polite mailto
   User-Agent) only for records still lacking one; DataCite DOIs 404 there
   and are skipped silently. A previous venue naming a platform source this
   fetch carries ("Springer eBooks", written by an erga before 0.9.1) is
   not last-known-good and is treated as absent; a platform that has since
   vanished from the corpus leaves no such signal, so its name can ride
   along (one record on consumer #2, 2026-10-16, an override's job).
   The same stage replaces a provisional series venue (stage 4) with the
   volume (v0.9.5): the previous output's venue unless that is itself a
   book series of this fetch, else Crossref's second container title when
   the record is a chapter with exactly two, which read [series, volume]
   on 104 of 104 such records across both consumers (2026-11-07).
   Position decides, never the name: OpenAlex appends "book series" to
   some names Crossref prints without it, so a name match picks the series
   again. A record lacking a venue takes the volume from such a Crossref
   record too, and a series an earlier erga wrote still fills a gap, as
   provisional. A series with no volume known stays the venue and is
   asked about again on the next build, since the output keeps no record
   of the attempt (none such on either consumer, 2026-11-07); an override
   on `venue` is final, even one naming the series. Measured on
   both consumers the same day: 95 and 13 venues changed, nothing else,
   and a second build changed none. Unseen by design, each an override's
   job: a platform series with no book-series twin in the fetch (three
   IFIP volumes on consumer #2; asking Crossref about every platform
   chapter on every build was the alternative), and a series OpenAlex
   types as a journal (ICST's Lecture Notes, seven works across both).
10. Apply tags.
11. Sort deterministically and write.
12. Build delta (after v0.5.0; decided 2026-09-21 on consumer #2's
    proposal, whose weekly PR diff had outgrown what GitHub renders).
    The records about to be written are compared, by work id, against
    the output file found in place: the same single read that feeds the
    venue ratchet, taken before the file is replaced, so the build knows
    "before" without the consumer reconstructing it from git. Identity
    is the work id: a manual entry retitled, or a title cluster whose
    winner switched because a DOI arrived, lists as removed and added
    rather than as a field change, which is also what the site sees. A
    first build lists nothing, since there is nothing to compare
    against; its review is `verify` and the file itself, and the run's
    warnings still head the page. A file in place that erga cannot read
    counts as a first build, with a warning saying so. Three
    classes of change. *Listed one by one*: added and removed works, a
    retraction flag turning on, and a change in the set of tracked
    people on a work, since these alter who is credited or whether the
    work belongs on the site at all; each entry carries the audit tell
    (tracked person, co-authors, venue, DOI, a manual-entry mark),
    because a same-name researcher's works arrive as additions and
    `verify` cannot see them. A listed removal also says why it left,
    when that is known, report only, never a re-add. Read from the two files (`compute_delta`,
    so `erga diff` gives it too): its DOI now on another listed record.
    Looked up by a build that writes the page (`trace_removals` in
    `pipeline.py`): still in this fetch, so the build's own merge or
    exclusion; otherwise, fetched from OpenAlex by id and then DOI,
    merged upstream (found by DOI only, "its DOI is now on", since that
    shows no merge), on no configured profile now, missing from the
    listing the fetch walks and returned by the XPAC one (asked, never
    inferred from the absence), missing from both, or on a configured
    profile and listed yet missed by the fetch. Manual entries get no
    lookup. Only a 404 counts as "gone": a malformed answer is a failure
    with a warning, never a reason. A failed lookup stops the rest with a
    warning; a failed listing drops only the reasons that needed it; every
    reason already established is kept. The lookups run after the output
    is written, and `build` turns any error in them into a warning, so
    they never cost the output or fail the build. They are not batched,
    deliberately (2026-11-17): a removal costs one or two single lookups,
    which OpenAlex does not charge (a list costs one credit; its "Get
    single entities" page, checked 2026-11-17), so 150 removals add about a minute of
    pacing to that week's run, a case the shrink warning below already
    flags; a batch would still need single lookups for merged and deleted
    ids.
    *Counted per field*: every other change
    OpenAlex makes (citations, abstract, open access, venue, dates,
    title, DOI, type, byline names and iDs), one table labelled as drift
    with nothing to action; drift is large, since consumer #2 saw
    OpenAlex expand author initials on 303 of 626 works between two
    days' builds (2026-09-21 to 22, reproduced by a v0.3.0 control), so
    the byline row can name half the corpus in one week. *Curation, counted and labelled as the
    maintainer's own*: tag changes, with manual entries marked in the
    lists. Listed sections cap at 150 entries and state how many more
    there are, sized against GitHub's 65,536-character PR body. The
    run's warnings head the page, contamination included, so they reach
    a reviewer rather than dying in a CI log. Shrink guard: a warning,
    never a refusal, when removals exceed a tenth of the previous build.
    erga cannot tell a degraded fetch from a dropped author or a new
    `exclude_types` entry, so the consumer's review gate is the stop; the
    hazard is a successful response carrying fewer works, since a failed
    fetch aborts before writing. The page is prose for a reviewer, not
    part of the schema contract: nothing should parse it. A byte-exact
    golden test freezes it alongside the JSON.

## 8. CLI

`erga` console entry point, three subcommands:

- `erga build [--config PATH] [--dry-run] [--summary PATH]`: run the
  pipeline. `--dry-run` prints a summary (fetched, merged, deduplicated,
  excluded, backfilled) without writing the JSON. Every build prints a
  one-line headline of what changed since the output it found in place;
  `--summary` also writes the full Markdown page (stage 12), under
  `--dry-run` too, since the flag asks for that one file explicitly and
  the delta is what a dry run exists to show. Exit 0 on success (changed
  or not; change detection is git's job), nonzero on any failure.
- `erga diff OLD NEW`: the same page for any two output files, on
  stdout, with no config or network. A missing OLD is a first build; an
  OLD that exists but cannot be read is an error, as an unreadable NEW
  is, because the user named it. `build` meets the same file in place
  with a warning and goes on as a first build, since a build never
  aborts over its previous output.
- `erga verify [--config PATH]`: the author-disambiguation report, a
  first-class feature because OpenAlex author IDs split and conflate
  people. Per configured author: resolved ID(s), works count, name
  variants, most recent titles, and a name search listing same-name
  profiles the config does not cover (homonyms, and conflated profiles
  holding misassigned works — surfaced for tracking-only authors too).
  The configured name and each alias of two full words or more are
  searched, one request per distinct query, each line naming the alias
  that found it (2026-11-21: a Greek-script and a nickname profile the
  name alone missed); an initial alias or a surname alone would list
  every namesake, so neither is searched.
  Warnings separate the ORCID failure modes by comparing profile names
  to the configured name/aliases: a split profile (several ids, names
  all match; all are fetched, so pin `openalex_id` only if one holds works
  that are not theirs) versus an iD carried by apparently
  different people (strangers' works would be fetched; remove the
  `orcid` and pin `openalex_id` — judged only against the profiles the
  ORCID itself resolved to), plus any resolved profile whose name does
  not look like the configured author (mistyped id). A profile named
  wholly in a script the configured names lack can share no word with
  them, so its advice names `aliases:` first: pinning would drop a real
  split's works (a Greek-named copy of a Latin-named career holding the
  thesis, dpsd-new, 2026-09-29). It also flags zero-work authors
  and implausible works counts. Last per author, unlinked bylines: works
  whose byline carries a configured name or alias on an authorship with
  no author id, which no profile fetch sees. The search is
  `raw_author_name.search` with every rotation of the name as a quoted
  phrase, two words of slop each, so a phrase matches within one byline;
  unquoted words can match across a work's different authors, and
  inflated counts up to tenfold on both consumers' names (measured
  2026-09-26, no accepted work lost). An apostrophe inside a word
  stays, since the index holds "O'Brien" as one word (split, the query
  reached 9 bylines of 872), and a name carrying diacritics is searched
  without them too, since the index keeps them where erga's match does
  not ("Jurgen Muller": 45 bylines, beside 1,815 for "Jürgen Müller",
  both measured 2026-09-26); the reverse cannot be guessed, so a name
  is configured as bylines print it. erga's own match then decides:
  every full word of the name in any order, each initial fitting a
  remaining word, so an initial alias opts into initial-only bylines.
  The finds are compared with the published list, not a fresh fetch,
  since that list already holds the manual entries, patches and type
  exclusions. What the list cannot show, an override's `exclude` or
  `keep_distinct`, comes from the overrides file: the finds go through
  the build's own curation step (versions collapse, overrides apply,
  `exclude_types` drops), then anything the list holds by id, DOI or
  title drops out (a title key needs 12 normalized characters, as in
  clustering, so a shorter title never matches). A dropped work that carries a DOI its listed twin
  lacks is reported as a better record, a repair rather than a gap, which
  an override on the listed id patching `doi` makes. One
  whose listed record credits no authorship to the author (`tracked_as`)
  is reported as listed without crediting them: the build tracks an
  authorship with no id by exact name only, so a byline printed another
  way ("Nair, Priya") leaves the work off a page that filters on
  `tracked_as`; an alias spelling that byline, or an override patching
  the record's authors, credits it. `verify` loads the overrides first,
  as a build does, so a typo in them aborts it before any request. Informational lines: only a human can tell a namesake, and the
  remedy is a manual entry. The search leaves out works on the author's
  own resolved profiles (`author.id:!A|B`, which negates the whole list),
  and a name with more than 1,000 matches beyond them is skipped with its
  count; without a readable published list the section says it did not
  run. Measured 2026-09-26: dpsd-new's list rebuilt without its
  manual stopgaps gave exactly the three known no-entity records across
  nine members (two gaps, one repair) and nothing else; smartmove-site's
  benchmark author reproduced 38 byline matches, 8 unlinked.

Python >= 3.10. Runtime dependencies: `requests` and `PyYAML` only.

## 9. GitHub Action

A composite action in this repo (`action.yml`): pinned `setup-uv`, then
`uvx erga==<version> build`. Inputs: `config` (path), `version`, and
`summary` (a path; passes through as `--summary`, so the change page is a
second produced file, not delivery). No commit or PR logic inside the
action (section 2.3). Full semver tags plus a moving
`v1` major tag, actions/checkout convention. The README pitch stays "one
workflow file plus one config file", with the two delivery recipes.

Landed in v0.3. Operational detail (inputs, path resolution, permissions,
scheduling, the `v1` tag policy, how CI exercises it) lives in
[action.md](action.md); this section stays the design decision only.

## 10. Testing and fixtures

- Two-tier fixtures, per the scaffold decisions: small handcrafted records
  exercising dedup/curation logic (they double as documentation of the
  ranking rules), plus a few recorded OpenAlex responses for the fetch
  layer. Synthetic or clearly-public CC0 data only; never the origin
  site's curated real-people data.
- The fetch layer takes an injectable transport so recorded fixtures need
  no HTTP mocking library.
- One end-to-end golden test: fixture config plus recorded responses in,
  byte-exact `publications.json` out.
- CI: ruff, ruff format, mypy strict, pytest across Python 3.10-3.13
  (already in place).

## 11. Milestones

- **v0.1** (released 2026-08-05 as v0.1.0): CLI end-to-end (config in,
  correct curated JSON out), tested, documented. No Action, no emitters.
- **v0.2** (done 2026-08-05): consumer #1, the origin Jekyll lab site
  (7 authors), ran erga in parallel with its embedded pipeline to full
  convergence (187/187 records), then switched its CI to erga 0.1.0.
  The v0.2.0 package release followed on 2026-08-08 with the first
  changes driven by that adoption (abstract cleanup, tracked_as).
- **v0.3** (released 2026-08-09 as v0.3.0): GitHub Action packaging,
  built and exercised by CI. Consumer #2, an Astro 5 department site
  (tens of authors) stress-testing scale and disambiguation, is handed
  off (2026-08-11) and pilots on its own side; its findings drive the
  next changes.
- **v0.4** (released 2026-09-02 as v0.4.0): the department-scale intake
  hardening from the consumer #2 pilot (verify separating split profiles
  from contaminated iDs, the same-name search, `output.exclude_types`) and
  the work-level contamination check, advisory, with its rule settled on
  the one career that could measure recall.
- **v0.5** (released 2026-09-21 as v0.5.0): the declared home (`home:`,
  a ROR id) for the contamination check, measured on pinned cohorts
  before shipping (section 7): safe on every random career, the
  wrong-profile verdict working, the lifted silence unobserved there and
  again on the first department cohort with a real declaration
  (2026-09-22), where the declaration's one changed verdict was a recent
  mover reported as a wrong profile.
- **v0.6** (released 2026-09-22 as v0.6.0): the build delta (stage 12): a
  headline on every build, `--summary`, `erga diff`, the Action's
  `summary` input and the shrink warning; and the previous output's
  reader reporting a file in place it cannot read instead of calling it
  a first build.
- **v0.7** (released 2026-09-23 as v0.7.0): `home:` as a list, so a
  recent mover's entry names every post and the check stops reading
  their career as someone else's (sections 5 and 7); the wrong-profile
  warning names the incomplete declaration first.
- **v0.8** (released 2026-09-26 as v0.8.0): `verify`'s unlinked bylines
  (section 8), works naming a member on an authorship with no author id,
  checked against the published list; and curated fields checked when
  the files load, manual entries and overrides through one coercer.
- **v0.9** (released 2026-09-30 as v0.9.0): the four OpenAlex types
  consumers met unmapped, settled (section 3); an override matching on
  `id` may patch `doi`, repairing a DOI-less copy without freezing it
  (section 6); and `verify`'s ORCID advice across scripts, aliases first
  and no pinning suggested for a split profile (section 8).
- **v0.9.1** (released 2026-10-16): a chapter's venue is the book, not the
  e-book platform OpenAlex files it under (stage 4), and the ratchet stops
  carrying a platform name forward (stage 9).
- **v0.9.2** (released 2026-10-17): titles and venues are plain text,
  HTML entities decoded on every route a venue arrives by, OpenAlex,
  Crossref and the ratchet (stage 4).
- **v0.9.3** (released 2026-10-17): fetched machine translations of
  other papers, known by the tag JST appends to their titles, are dropped
  before dedup, one build line each (stage 5).
- **v0.9.4** (released 2026-11-07): an author matched by name only
  publishes no iD, since a homonym's profile would otherwise show a
  stranger's beside a member, and an `authors` override keeps the
  upstream iDs of the authors it lists (section 4, the `authors` field).
- **v0.9.5** (released 2026-11-08): a book series is no longer printed as
  a work's venue: the backfill takes the book or proceedings volume from
  the previous output or from Crossref's [series, volume] container
  titles, and the series stays only when no volume is known (stages 4
  and 9).
- **v0.9.6** (released 2026-11-21): the reviewer's page says why each
  removed work left: folded or excluded by the build, merged or
  re-attributed upstream, off every configured profile, returned only
  with `include_xpac`, or gone from OpenAlex. A build with `--summary`
  looks these up, and a failed lookup is a warning (stage 12).
- **v0.9.7** (released 2026-11-25): `verify` lists each member's
  XPAC-only works that the published list lacks, CiteSeerX copies apart
  and linked to their source PDF (section 3, the XPAC paragraph), and
  searches full-name aliases, so a profile filed under one surfaces
  (section 8); dedup's title key drops spaces, folding a scrape whose
  words ran together into its DOI twin (stage 7); and a listing page
  without record ids fails the fetch instead of ending the walk short
  (stage 3).
- **v0.9.8** (released 2026-11-30): `verify` judges each XPAC merge group
  whole, reading every member as the maintainer curated it, so a merge
  chain, a twin newer than the list, an excluded copy or a patched one no
  longer misleads it (section 3, the XPAC paragraph); and `build`'s
  stranger-cluster warning counts only the works the curated list still
  holds, so excluding them quiets it (stage 4).
- **v0.9.9** (released 2026-12-30): every cursor walk sorts on the
  record id and must return exactly the records OpenAlex counts; one that
  comes back short is walked again, and after three tries the fetch fails
  and the output in place stays (stage 3). The docs say a key is needed
  past one page.
- **v0.10.0** (released 2026-12-30): `journal` only at a journal source,
  `data-paper` under the same rule, `letter` knowingly `other`, and
  `openalex.source_types`, a canonical type per source id (sections 3
  and 5).
- **CSL-JSON and BibTeX emitters** slot in after v0.1 as demand warrants,
  before the v1.0 promotion push.
- **v1.0**: strong README (before/after dedup story, head-on "why not
  BibBase" answer), schema declared stable, promotion in the channels
  where the demand already sits. Repo visibility and PyPI Trusted
  Publishing moved up to v0.1.

## 12. Non-goals (v1)

No rendering or UI components, no Google Scholar (scraping is the failure
mode this tool exists to replace), no database, no hosted service, no
record sources beyond OpenAlex plus manual entries (other sources only
fill fields or check, below). Multi-source merging (PubMed, ADS, DBLP)
stays a documented architectural possibility only. One carve-out
(2026-09-26): a tracked author's ORCID works list may be read as a check
that reports works the build lacks, never as a record source; nothing read
from ORCID enters the JSON. Access terms and limits: section 3.

Source roles (2026-11-08). A build with OpenAlex alone is complete; every
other source is an optional layer whose absence changes nothing in it.
Each source takes one of four roles: the record source (OpenAlex, the CC0
base); enrichment, filling fields on records the base supplied (Crossref,
venues); a check, which reports and supplies nothing (ORCID, the carve-out
above); and the human authority over all three (the curation files). A new
source enters as enrichment or a check. A second record source is the
multi-source merging above, reopened only on consumer demand: two record
sources make two products, each with its own dedup, contamination and
`verify` rules. Scopus set this rule: a subscription index that a
subscriber reaches from its own network, though CI needs a per-institution
token and Elsevier's terms would govern whatever it supplies. Its place is
a check whose output is proposed curation (Scopus decides which works
belong, OpenAlex still supplies them), with enrichment optional and last;
reasons, terms, stages and the 2026-11-08 access test: `docs/scopus.md`.


## 13. Measured accuracy of the published lists (2026-12-30)

A seeded random sample of both consumers' lists, built by 0.10.0 with
their curation: 100 of 947 works and 50 of 202, each checked against
sources other than OpenAlex (the DOI registry's deposit, the publisher's
or proceedings' page, the member's ORCID record or CV), by rules fixed
before the evidence was read.

- Wrong person: none in either sample. With 95% confidence that is at
  most 32 of the 947 works and 12 of the 202.
- Wrong type: 3 and 2. Wrong details that mislead (a venue missing, or a
  university's record system in its place): 2 and 0. Listed twice: 1 and
  0. Works with any of these: 5 and 2.
- The errors sit in the works without a DOI: 4 of the 5 sampled were
  wrong, against none of the 95 with one on the same site (one of those
  has a second copy listed, itself without a DOI). A consumer who wants a
  better list checks its works without a DOI and leaves the rest.
- The figures describe curated lists, not a raw build, and say nothing of
  works missing. OpenAlex copies from the DOI registry, so an error in a
  publisher's own deposit would pass unseen. DBLP's API and Springer's
  article pages answered scripts with a bot check that day (status 202
  and 200, no content), so neither served as a source.
