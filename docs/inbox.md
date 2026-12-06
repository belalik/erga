# Inbox

Routed proposals awaiting triage. See `~/projects/claude-code-config/docs/routing.md`.

(empty)

## 2026-11-30, smartmove-site (minis): OpenAlex's cursor walk drops or repeats works, so a build silently loses a random tracked work

- **Provenance and trigger:** smartmove-site session on minis, 2026-11-30, acting on erga's 0.9.8 entry (three homonym DOIs excluded, pin moved to 0.9.8, commit `c244c7a`). A scratch build under 0.9.8 at 17:35 UTC wrote 201 works; CI's build of the same inputs at 17:39 (`18c9635`) wrote 200, missing `W4293167247` ("Processing Big Data in Motion", Springer 2021, Zissis on his tracked profile `A5076536574`, record unchanged since 2026-11-21). A second local rebuild from the same pre-push inputs also wrote 200, missing a different work, `W2881545218` ("Composite Event Patterns for Maritime Monitoring"). Each build drops one work, a different one each time, with no warning.
- **Cause, reproduced outside erga:** the same listing erga walks (`/works?filter=author.id:<the six configured ids, OR-piped>`, `per-page=100`, `cursor=*`, keyed, `select=id`), walked six times in a row: `meta.count` was 220 every time, but three walks returned 219 unique ids (one work missing, sometimes another one returned twice) and one returned 221 rows with a duplicate. Which work goes missing and which repeats changes from walk to walk. Without a sort, OpenAlex's cursor order is not stable across pages. `_walk` in `openalex.py` stops on an empty page and trusts what it collected; `fetch_works` dedups by id, which hides the repeats and leaves the gap.
- **Not seen before today here:** the last 15 commits touching `_data/publications.json` (from 1 Nov on) show no removal that curation does not explain, so this is new or newly frequent.
- **Cost here:** a real lab paper disappears from the live Research page on any build, and comes back on a later build at random. Under the shrink warning's threshold, so nothing reports it.
- **Proposal:** after each walk, compare unique ids with `meta.count` and re-walk on a mismatch, aborting (output in place kept) if a few walks never agree; or page with a stable `sort`, if OpenAlex offers one that has no ties. Test either against the live listing above, which reproduced the gap in half of the walks.

## 2026-12-06, feedback from a consumer site (minis): two OpenAlex types erga does not map, `data-paper` and `letter`

- **Provenance and trigger:** a consumer site's scratch build on erga 0.9.8, adding a new member whose profile is `A5083976870`. The build warned `unmapped OpenAlex type 'data-paper' on 2 work(s) falls back to "other" (upstream vocabulary drift?)` and the same for `'letter'` on 1 work. The other 17 tracked profiles (862 works) raise neither, so this corpus shape had not reached erga before.
- **The works, raw `type` read live from the API the same day:** `W2093555463` and `W7118849716`, `data-paper`, both *Scientific Data* data descriptors (`10.1038/sdata.2015.6`, `10.1038/s41597-025-06476-6`); `W2023847757`, `letter`, a published reply in *Trends in Ecology & Evolution* (`10.1016/j.tree.2014.03.004`). `type_crossref` is null on all three.
- **Cost here:** small. All three show under the site's «Άλλα» bucket, which is defensible for the letter. A *Scientific Data* descriptor is a peer-reviewed journal article, so `other` undersells the two data papers, and the site has not patched them by override.
- **Proposal:** decide a mapping for each (perhaps `data-paper` to journal, `letter` to other or a type of its own) and add a fixture, or record that `other` is the intended fallback and drop the drift warning for these two. Check OpenAlex's current type vocabulary for other values the map lacks.
