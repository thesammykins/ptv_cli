# Contributing

Thanks for improving `ptv`. This repo is a CLI for Victorian public transport,
written in [Blood](https://github.com/anomalyco/blood), so every change must
preserve scriptability, reliable terminal output, and safe handling of PTV/Open
Data credentials.

## Merge Requirements

A PR is mergeable only when all of these are true:

- The change has a clear user-facing purpose or fixes a documented bug.
- The PR description explains what changed, why it changed, and how it was tested.
- `blood check`, `blood lint`, `blood test` and the tests in `tests/` pass locally or in CI.
- A change to what a command prints, including its JSON, has a line in `CHANGELOG.md`.
- New or changed behavior has regression coverage unless it is explicitly not testable.
- JSON output remains parseable: machine-readable output goes to stdout, warnings and notes go to stderr.
- No secrets, `.env` files, API keys, keyring dumps, private tokens, or credentials are committed or pasted into tests/docs.

## Required PR Contents

Each PR should include:

- Summary: 1-3 bullets describing the functional change.
- Validation: exact commands run, for example `blood check`, `blood test`, `uv run --locked pytest`.
- User impact: commands or workflows affected, including any changed flags or JSON fields.
- Screenshots or terminal output only when it helps review a CLI formatting change.
- Follow-ups: known limitations or intentionally deferred work.

If the PR changes live API behavior, include the exact command used for dogfooding,
but do not include credential values or raw signed URLs.

## Local Checks

`workspace.blood` pins the compiler, and `tools/install-blood.sh` installs it.
You also need Clang 16 or later and LLD (on a Mac, Xcode 16.4 or later), `faketime` and
[`uv`](https://docs.astral.sh/uv/). Run these before opening or updating a PR:

```sh
tools/install-blood.sh
export PATH="$HOME/.blood/bin:$PATH"
blood pkg fetch
blood check && blood lint && blood test
mkdir -p build
blood build ptvcli.main -o build/ptv
blood build plancheck.main -o build/plancheck
cd tests && uv run --locked pytest -n auto
```

[`tests/README.md`](tests/README.md) says what each test covers and what to run
before a release.

Use `ptv auth login` for PTV Timetable API credentials and `ptv auth opendata
login` for optional Transport Victoria Open Data credentials. Do not rely on an
implicit `.env`; the CLI only reads dotenv files via explicit `--env-file`.

## Code Standards

- Keep changes minimal and idiomatic. Prefer small functions with clear control flow.
- Follow the existing layout: `core/` holds what the app and server will share, one folder per feature, and `cli/` holds one file per command.
- Every command that returns data should honor global `--json` via `print_json`.
- Keep human output stable and readable with `Table` where tabular output makes sense.
- Use `Australia/Melbourne` for user-facing times unless handling API UTC fields directly.
- Handle errors explicitly. Do not swallow API, file, or keyring errors unless the behavior is intentionally best-effort and the user still gets a useful result.
- Reach the internet only through `cli/fetch.blood`.
- Do not add compatibility shims, broad abstractions, or new dependencies without a concrete need.

## Tests

- Test through the program: run a command against the invented timetable in `tests/world.py` and check what it prints.
- Work the expected answer out from the timetable, not from what `ptv` printed.
- Do not write tests that depend on real credentials, keyring state, the real clock, or network availability.
- When a bug is fixed, add a regression test that would have failed before the fix.

## CLI Behavior Rules

- JSON output must stay valid JSON on stdout. Send freshness warnings, disruption warnings, and other human notes to stderr.
- Trim or normalize obvious PTV API presentation artifacts before JSON serialization when it improves machine-readability without changing meaning.
- Preserve global flags such as `--json`, `--limit`, and `--env-file` across new commands.
- Negative Melbourne coordinates need the documented `--` separator, for example:

```sh
ptv plan --arrive-by 09:00 -- "-37.8183,144.9671" "Camberwell"
```

## Data And API Gotchas

- PTV Timetable API `route_id` and GTFS static `route_id` are different namespaces.
- Match disruptions to GTFS journey legs by normalized route name/number, not raw IDs.
- GTFS `feed_mode` is the reliable mode indicator for local journey planning.
- Search terms containing `/` must be normalized before signing PTV API search paths.
- GTFS data is a rolling window. Staleness should warn users, not block planning unless the data is absent.
- GTFS Realtime is separate from the Timetable API and uses separate Open Data credentials.

## Releases

Tags `vX.Y.Z` trigger the release workflow, which publishes the matching section
of `CHANGELOG.md` as the release notes. Before tagging, set `VERSION`, set the
`-dev` version in `cli/version.blood`, and rename the changelog's `Unreleased`
section to that version. The workflow rejects a tag that doesn't match `VERSION`
and the changelog. `gh workflow run release.yml` rehearses a release: it builds
and tests every download, and publishes nothing.

The release notes should call out:

- New commands or flags.
- Changed JSON fields or output shapes.
- Credential or configuration changes.
- Known live API limitations, especially when PTV returns incomplete data.
