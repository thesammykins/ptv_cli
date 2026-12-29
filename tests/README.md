# Tests

`pytest` runs the built program the way a person or a script would, and checks
what it prints. Nothing reaches the internet: a local server stands in for every
website, `stand_ins/` replaces `curl` and `secret-tool`, and `faketime` sets the
clock to Thursday 24 December 2026.

```sh
mkdir -p build
blood build ptvcli.main -o build/ptv
blood build plancheck.main -o build/plancheck
cd tests && uv run --locked pytest -n auto --maxschedchunk 1
```

You need Blood (`tools/install-blood.sh`), `faketime` and `uv`. The run takes
about 90 seconds, most of it in `test_planner.py`.

| File | What it covers |
| --- | --- |
| `test_documents.py` | The text and JSON of every command, word for word |
| `test_timetable.py` | Lines, stops, search, timetables and trips |
| `test_plan.py` | Trips, live delays, cancellations, notices and choices |
| `test_live.py` | Live feeds, and what happens when they're late, wrong or down |
| `test_api.py` | The Timetable API, credentials and the keyring |
| `test_feed.py` | Downloading, damaged feeds, freshness and updates |
| `test_picker.py` | Choosing a place in a real terminal |
| `test_anything.py` | Random names, options, feeds and API answers |
| `test_planner.py` | The planner against a search that tries every trip |
| `test_nearby.py` | The lines near a point, a ride on a map, every line and vehicle on a map, and other ways to go when a trip under way breaks, for the apps |
| `test_pieces.py` | Fetching only the parts of the published feed that a phone needs, for the Android app |
| `test_server.py` | `ptv server`: who may join, what phones get, and how often PTV is asked |
| `test_real.py` | The timetable published today, only with `--real` |

`world.py` holds the invented timetable, live feeds and API. Its services are
simple enough to work out the right answer by hand, so write the expected answer
from the timetable and not from what `ptv` printed.

`core/*/*_tests.blood` tests the feed reader, the calendar and the live feed
decoder on their own. Run those with `blood test`, and `blood test --seeds 0:64`
for more damaged feeds.

## Every run checks

- `ptv` doesn't crash, and says `error:` when it fails.
- No key or signed address is printed or passed as an argument.
- No control character reaches the terminal.
- JSON has no stray spaces, and its times are UTC or Melbourne time as
  [the contract](../docs/json-contract.md) says.

## When the output changes on purpose

`pytest --snapshot-update` accepts it. Read the difference in `__snapshots__`
first, and add a line to `CHANGELOG.md`: people's scripts read this JSON.

## Before a release

```sh
uv run --locked pytest test_real.py --real
uv run --locked pytest -n auto --maxschedchunk 1 --feeds 1000 --hypothesis-profile long
```

The first downloads today's timetable, 275 MB, and looks up every planned ride in
the published files. The second asks many more random questions. `--maxschedchunk 1`
keeps every core busy: without it, one core gets several of the slow tests.

The release workflow runs both before it publishes anything, with `--feeds 160` on
the Mac, which is the slowest. To release quickly, run `gh workflow run release.yml`
first, and tag the same commit within a day of starting it, once it passes: the tag
publishes the files that run tested. Any other tag builds and tests everything
itself. `-f reuse=true` rehearses the tag as well.

Linux downloads are static programs, and `faketime` can't set the clock of one.
The workflow runs only the first command on those, and the second on a build of
the same code that isn't static. `PTV=path` chooses the program to test.
