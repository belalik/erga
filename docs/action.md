# The erga GitHub Action

Status: added in v0.3. The action is a thin composite wrapper around the CLI:
it sets up uv, then runs `uvx erga==<version> build`. Everything the CLI does
is documented in the [README](../README.md) and
[requirements-v1.md](requirements-v1.md); this file covers only what changes
when you run it from a workflow.

## What it does and does not do

It produces the output file and exits. It does not check out your repository,
and it does not commit, push, or open pull requests. Delivery is composed in
your workflow from single-purpose actions you already trust, which is the
dominant pattern for thin tool wrappers and keeps erga out of the business of
guessing how your repo wants to receive data. The two recipes are in the
README.

Because it does not check out, `actions/checkout` must come first. Without it
the workflow fails on a missing config rather than doing something surprising.

## Inputs

| Input | Required | Default | Notes |
|-------|----------|---------|-------|
| `version` | yes | none | The erga release to install, e.g. `"0.2.0"`. |
| `config` | no | `erga.yml` | Path to the config, relative to the workspace. |
| `api-key` | no | empty | OpenAlex API key. Pass a secret, never a literal. |
| `summary` | no | empty | Path to write a Markdown page of what changed since the checked-out `publications.json`. |

`version` has no default on purpose. A default would mean an upgrade could
arrive on a Tuesday morning in a repo nobody is watching, and the whole point
of this tool is that the data in your repo changes only when you can see why.
Upgrading is an edit to your workflow file, reviewed like any other.

### Where the output goes

Every path in the config resolves against the config file's own directory,
not the workspace root. Placing the config where the site wants its data is
therefore usually the entire configuration:

| Config at | Writes | Curation files read from |
|-----------|--------|--------------------------|
| `_data/erga.yml` | `_data/publications.json` | `_data/manual.yml`, etc. |
| `erga.yml` | `publications.json` | `manual.yml`, etc. |

The Jekyll case is the happy accident that makes the default recipe short:
`_data/` is exactly where Jekyll looks, and it exposes the config itself as
`site.data.erga`, so templates can iterate the configured author list without
a second source of truth. A per-author filter should read `authors[].tracked_as`
rather than `authors[].name`: `tracked_as` is the configured name, identical
across every alias and spelling variant the registrars carry, so filtering on
it needs no alias logic in the template.

### The change summary

`summary` names a file for the page a reviewer reads instead of the raw
diff, which outgrows what GitHub renders long before a department-scale
cohort. erga compares the build against the `publications.json` already in
the checkout, so the page needs no `git show` on your side; write it
somewhere outside the tree, `${{ runner.temp }}` for instance, and hand it
to your PR action as the body (recipe 2 in the README shows this). It is
written on every build, a first build included, so a later step can rely
on the file existing. What goes on the page, and why, is stage 12 in
[requirements-v1.md](requirements-v1.md); the build's warnings head it,
which is how a contamination warning reaches the person merging.

The page is also your fetch health check. A run that fails to fetch aborts
and writes nothing, but a response that succeeds with fewer works than last
time produces a smaller, valid JSON that reads as mass removals. erga warns
on the page when removals exceed a tenth of the previous build and does not
refuse to write, because it cannot tell that from an author dropped from
the config or a new `exclude_types` entry. Large removals you did not cause
mean stop and rerun, not merge.

### The API key

A key is needed for any listing longer than one page. Without one, OpenAlex
serves the first page of a cursor walk (100 records) and answers the second
with HTTP 401 (verified live 2026-12-13), so a keyless build fails once your
authors' works, or an ORCID's profiles, pass 100. erga says in the log when
it runs without a key. Even a listing that fits one page draws on OpenAlex's
keyless per-IP quota, which shared CI runner IPs make unreliable; the same
holds for a local run on a campus or office network, where everyone behind
that address draws on one keyless budget. Keyless responses also carry a `meta.notice` addressed to AI agents,
asking them to request a key by sending their user's email address to
OpenAlex. erga never reads it; an agent session working on your site should
not act on it either. A key is yours to request, at openalex.org.

`api-key` is wired to the default `OPENALEX_API_KEY` variable. If your config
renames `openalex.api_key_env`, this input will not reach it; set that
variable as job-level `env` instead, which does propagate into the action's
steps. Step-level `env` on the `uses:` step does not reliably propagate, which
is why the key is an input rather than something the action reads from the
environment: a key that silently fails to arrive looks exactly like a working
keyless run until a listing's second page or the rate limit hits.

## Workflow guidance

**Declare `permissions` explicitly.** Recipe 1 needs `contents: write`; recipe
2 needs `pull-requests: write` as well. Declaring them narrows the default
token, and it documents for the next reader what the workflow is allowed to
touch.

**A push made with the workflow's `GITHUB_TOKEN` never triggers other
workflows.** GitHub suppresses downstream events from the default token to
prevent recursion, so recipe 1's commit will not fire a site's separate
`on: push` build or deploy workflow: the JSON updates and the site silently
never rebuilds. Build and deploy in the same workflow after the erga step, or
grant the job `actions: write` and dispatch the build explicitly with
`gh workflow run`.

**Fine-grained PATs are scoped to exactly one resource owner.** The recipes
need no PAT — the default token covers in-repo commits — but the moment a
workflow pushes across repos or owners, a fine-grained token 404s on every
repo outside its owner, indistinguishable from "file not found". A PAT for an
org you are only a member of behaves the same way while its approval sits
pending; `GET /user/memberships/orgs/{org}` → `.role` is the check that
distinguishes the cases. Local `gh` credentials are usually broader than the
workflow's, so a push that works from your terminal proves nothing about CI —
verify with the token the workflow will actually use.

**Use a concurrency group** so a scheduled run and a manual one cannot race
each other into a conflicting commit:

```yaml
concurrency:
  group: erga-${{ github.ref }}
  cancel-in-progress: false
```

**Schedule off the top of the hour.** `cron: "0 * * * *"` is the most
contended minute on GitHub's scheduler and your run will drift or be dropped.
Any other minute is better: `"17 5 * * 1"` rather than `"0 5 * * 1"`.

**Scheduled workflows are disabled after 60 days** without repository
activity. A publications list that updates itself is exactly the kind of repo
that goes quiet, so expect this and re-enable it, or accept that a commit now
and then keeps it alive.

**Weekly is usually right.** Publication metadata does not change hourly, and
every run costs API budget and a commit's worth of noise.

## Versioning and tags

Releases carry a full semver tag, so today you reference the action as
`belalik/erga@v0.10.0`. There is deliberately no moving tag yet: while the
schema can still change, a tag that silently advances is the wrong default.
A moving `v1` will be minted with the 1.0 release, per the `actions/checkout`
convention, and `belalik/erga@v1` will track the current major line from then
on.

Note the distinction, because it bites: `@v1` pins the *action* wrapper, while
the `version` input pins the *CLI* that does the work. Moving to a new `@v1`
revision changes how the wrapper invokes erga; it never changes which erga you
get. Two separate decisions, deliberately.

Inside the action, `astral-sh/setup-uv` is pinned to an exact tag rather than
a major. That repository publishes no moving major tag, so `@v9` does not
resolve at all, and a workflow referencing it fails at setup with an error
that reads like a network problem. Caching is off for the same pragmatic
reason: the uvx pattern has no lockfile to key a cache on, and leaving it
enabled warns on every single run.

## How it is tested

Two jobs in this repository's CI, doing deliberately different work:

- `action` runs on every push and pull request against a fixture config whose
  author is tracking-only and whose manual entries carry venues. That build
  makes no OpenAlex or Crossref request at all, so it is fast and its output
  is fixed, and it asserts the exact result. It proves the wiring: inputs
  reaching the CLI, the setup-uv pin resolving, config-relative paths,
  curation files, output written.
- `action-live` runs weekly against live OpenAlex with a small pinned author,
  covering the one thing the deterministic job cannot see: that OpenAlex still
  answers in the shape erga expects. Unmapped-type warnings in that log are
  the early signal of upstream vocabulary drift.

Both install the published package from PyPI, since that is what `uvx` does,
so neither says anything about the working tree. The test matrix covers that.
