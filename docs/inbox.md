# Inbox

Routed proposals awaiting triage. See `~/projects/claude-code-config/docs/routing.md`.

(empty)

## A one-time `local/` cleanup pass, once per machine (claude-code-config, 2026-12-15)

**Trigger:** Thomas finds `local/` folders piling up across projects, which makes his own files hard to find. Since 2026-12-15 an item in `local/` stays only with a lasting reason (a script a later session reruns, input data, a machine-specific file, a file of his), and `/wrapup` deletes what a session made once its outcome is in tracked docs (global CLAUDE.md, the `local/` bullet; `/wrapup` step 3c). That stops new clutter but leaves the backlog: here, on minis, 33 top-level entries (663M), 14 of them Codex folders in the layout used before 2026-12-01, out of Codex's reach since. Timmy's copy differs.

**Proposal:** one pass with Thomas on each machine, when convenient. `~/projects/claude-code-config/tools/local-audit.py erga` lists every entry oldest first with its size, last change and the tracked files citing it, and changes nothing. Propose by group; he decides each. Approved items move with `mv -n` into `local/_to-delete-<date>/`, plus a todo line to delete that folder 14 days on (the script flags it once due). A "-" under "cited by" is a lead, not a verdict: a dated family can be cited by pattern, and a script can build a path no grep finds. Codex task folders under `local/codex/` follow the `/codex` skill's After the run, step 6; agy folders stay until its trial verdict. Worked example: the hub's own pass on minis, 123 entries down to 47.

## 2026-12-28, feedback from a consumer site: an index arrives as the venue while `raw_source_name` holds the journal

Seen with erga 0.9.8. Two journal papers without a DOI got a bibliographic index as their `venue`, because the index is the only OpenAlex location that has a source:

- `W7248961303`: venue "zbMATH Open". Source type `repository`, `raw_source_name` "International Journal of Computer Research". zbMATH's own API record (document 5244562) names the same journal, vol. 15, no. 1, pp. 5-22.
- `W1672417215`: venue "ERIC (Education Resources Information Center)", where the previous build had no venue. Source type `repository`, `raw_source_name` "Themes in Science and Technology Education".

Proposal, for you to judge: when the chosen location's source is of type `repository` and its `raw_source_name` is non-empty and differs from the source's name, prefer `raw_source_name` as the venue. Not checked: how often `raw_source_name` on a repository location is junk or a collection name. One counter-case from the same config: `W2154905206` has a university repository location with an empty `raw_source_name`, so the empty case does occur.

Trigger: a venue change or an addition whose venue is an index or an aggregator. Both are pinned with `venue` overrides at the consumer, which can go once a release handles the shape.

## 2026-12-30, feedback from a consumer site: the works without a DOI, all looked up

- **Provenance:** your sample of the same day pointed at the works without a DOI. All 72 were looked up in sources other than OpenAlex. 40 needed a change: 3 were second copies, 37 had a wrong or missing venue, type, year or author name.
- **Repository or index as the venue:** 10 of the 37 (`W1482473282`, `W1554537417`, `W1675538427`, `W2279247432`, `W2343336507`, `W24280466`, `W3029822824`, `W3154144864`, `W40147707`, `W85639693`), more cases for the item you already have queued. In three of them one of OpenAlex's own locations holds the answer in `raw_source_name`: "Cybernetics and Human Knowing, 2012, 19 (4), pp.75-103" (not the primary location), "International Conference on Fracture; ICF10, Honolulu (USA) 2001", and a full citation with "Paper presented at International Conference of Museology, Mytilini". For theses the repository is never the venue; "PhD thesis, <university>" is what we set by hand each time.
- **A duplicate that title matching cannot see:** `W2790040638` and `W83393807` have different titles but the same authors, year, volume, first and last page (3, 65-87). It is one paper. That combination could be a warning, not a merge.
- **A wrong journal:** for the same pair OpenAlex names the Journal of Multimedia; the paper is in the Journal of Mobile Multimedia (ISSN 1550-4646), so other lists may show the wrong one too.
- **Trigger:** when the repository-as-venue item is taken up.

## 2026-12-30, feedback from a consumer site: an edited book OpenAlex holds without any names

- **Provenance:** a member checked a list built with 0.10.0 and found one gap, a book they co-edited: `W4253103187`, type `book`, with an empty `authorships`. Its Crossref record (`10.1016/c2016-0-04188-8`, type `edited-book`) names no editors either, so neither source leads to a person. The rest of the list was confirmed correct.
- **What the consumer did:** a manual entry plus the `edited-volume` tag, the editors taken from the publisher's page. It worked first time: one record added, nothing else changed.
- **For you to judge:** nothing to fix in the fetch. A note in the docs may help, that edited books are a kind of gap to ask members about by name, since no build or `verify` output can show them.
- **Trigger:** when the text on confirming lists with members is next edited.

## 2026-12-31, feedback from a consumer site: a pinned `openalex_id` that OpenAlex merged away builds silently

Seen with erga 0.10.0. A tracked person had an `orcid` and a pinned `openalex_id`, `A5136462918`. OpenAlex has since merged that entity into the one the iD resolves to: `api.openalex.org/authors/A5136462918` now answers with `A5076536574`, and a works filter on the old id returns the merged entity's works.

The build with the pin exits 0 with no warning naming it, and its JSON is byte-identical to a build without the pin. So nothing is wrong in the output, but the pin is dead configuration that nobody is told about. The consumer's own comment expected such a merge to abort the build. `verify` on the same config also exits 0 without naming the old id.

Proposal, for you to judge: when a pinned id comes back from OpenAlex under a different id, name both in a warning, and say the pin is redundant when the new id is the one the iD already gives. The case with more at stake was not seen here: a pin merged into an entity that is not the person's would bring that entity's works in, and the same warning would show it.

Trigger: a pinned `openalex_id` whose author record returns another id.

## 2026-12-31, feedback from a consumer site: an XPAC book whose author has no OpenAlex id is invisible to `verify`

Seen with erga 0.10.0. A 2016 open textbook, `W6898768083` (DOI from DataCite), is `is_xpac: true`, and its one authorship has a name but a null author `id`. Three of its chapters sit on the author's profile (`A5020687746`) as DOI-less articles with no venue; the book itself is on no profile, so neither a fetch with `include_xpac` nor `verify`'s XPAC leads can name it. It was found by searching DataCite for the publisher's prefix and the author's surname.

Proposal, for you to judge: a line in the docs on XPAC leads, that the list covers only works tied to a profile, and that DataCite's search by publisher prefix and surname finds the rest. Whether a search by byline over works with null author ids is worth building is your call; it would raise homonyms.

Trigger: several DOI-less, venue-less works of one year on a profile that read like chapters of one book. One case, not measured further.
