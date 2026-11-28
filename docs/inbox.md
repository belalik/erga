# Inbox

Routed proposals awaiting triage. See `~/projects/claude-code-config/docs/routing.md`.

(empty)

- Routed from dpsd-new (2026-11-28), feedback from a consumer site: **the build's same-name-stranger warning keeps firing after the works it names are excluded by DOI.** On profile A5076536574 (reached via the configured ORCID), erga 0.9.7 warned that 3 works tie to one institution sharing no institution and no collaborator with the rest of the profile. The site excluded all three by DOI in its overrides file; a rebuild under 0.9.7 dropped exactly those three (864 to 861 works, nothing else changed), and the warning still read "3 work(s)", with the same example title. Trigger: a maintainer who acts on the warning gets the same text every week, so a new stranger's work arriving on that profile cannot be told from the handled ones. Proposal: count the works after curation, or say how many of the named works the curation already excludes (for example "3 work(s), 3 excluded").
