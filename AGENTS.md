# AGENTS.md

`ptv` is a Go CLI for Victorian public transport. It answers from a local SQLite copy of the Transport Victoria GTFS Schedule feed, and adds live data from GTFS Realtime and the PTV Timetable API v3 when their credentials are present.

`ptv` is moving to Blood. `core/` holds the new feed reader (`feed/`), the calendar (`clock/`), the timetable pack (`pack/`), which is one file that replaces the SQLite database, the lists that commands show (`lookup/`), the Timetable API (`api/`), the GTFS Realtime reader (`realtime/`), the place finder (`place/`), Victoria's suburb boundaries (`suburbs/`) and the trip planner (`plan/`). Raise `FORMAT` in `core/pack/file.blood` whenever the pack's types change. `cli/` holds the Blood commands, one file each, and `cli/main.blood` lists them. Every Go command has a Blood one. The Go code still ships, and it is the reference the Blood code is checked against until it is removed.

## Blood

- A place is a station with everything in it, or the stops on every side of a corner. `core/pack/places.blood` groups them by parent station, shared stop ID and PTV stop number, then by name within 250 m. Its ID is PTV's stop number.
- `core/suburbs/boundaries.blood` is generated. Run `python3 tools/suburbs/main.py` to refresh it from Vicmap instead of editing it.
- When a name fits several places, `cli/choose.blood` asks which one in a terminal. In a script, or with `--json`, it lists them and exits 1. No command picks one by itself.
- `plan` asks the planner again without the services that live news rules out (`Query.without`), and says which trip was lost and why. It shows a PTV notice only when the notice applies while the rider is on board.
- The commands keep the Go commands' names, options and JSON fields (`docs/json-contract.md`). `cli/` reaches the internet only through `cli/fetch.blood`, which runs the system's curl, because Blood's TLS is unaudited. Keys go to curl on stdin, never in its arguments.
- `cli/keyring.blood` keeps credentials with the system's own tools: `security` on a Mac and `secret-tool` on Linux, under the names the Go CLI used. Windows has no keyring support yet.
- `cli/outlets_saved.blood` is generated. Run `python3 tools/outlets/main.py` after the outlet snapshot changes.
- `tools/install-blood.sh` installs the compiler that `workspace.blood` pins. `.agents/setup` runs it in an orb. Blood needs Clang 16 or later and LLD.
- Build the Blood CLI with `blood build ptvcli.main -o /tmp/bptv`, and give it a timetable with `ptv gtfs update`, which takes about 10 seconds and writes `victoria.pack`.
- Run `blood check` and `blood lint` from the repository root. A machine without the locked packages needs `blood pkg fetch` first. `blood guide` documents the language offline, and `blood map --sig 'csv.*'` lists a package's functions.
- `tests/` runs the built program against an invented Victoria; `tests/README.md` says how. Run it after every change. This repo keeps its tests in the repo, and a change to what a command prints needs a line in `CHANGELOG.md`.
- `plan` keeps a walk between rides to 15 minutes, or up to 30 when that saves more than 30. Of trips that arrive together it takes the one with less walking, and an extra ride has to save 5 minutes of it. The numbers are in `core/plan/search.blood` and again in `tests/exhaustive.py`, which checks them by trying every trip.
- Blood has no compatibility promise before 1.0. Changing the pin means changing `workspace.blood`, `tools/install-blood.sh` and `package.lock` together.

## Build and check

- `mise run check` runs gofmt check, `go build ./...`, `go vet ./...` and `go test ./...`. Go is pinned in `mise.toml`; `.agents/setup` installs it in an orb.
- Build a binary for manual runs with `go build -o /tmp/ptv .` and point it at a scratch data directory with `PTV_DATA_DIR`.
- `ptv gtfs update` downloads about 275 MB and takes 8 to 10 minutes to ingest. Run it once per data directory and reuse the directory.
- The generation schema is 3. A data directory built by an older binary must be rebuilt with `ptv gtfs update`.

## Where each command gets its data

- Local GTFS Schedule only: `search`, `stops near`, `stops on`, `lines`, `station`, `next`, `timetable`, `trip`, `plan`. `station` adds facilities and `search`/`outlets` add outlets from the bundled Timetable API snapshot in `internal/v3static/data/snapshot.json`, generated 2026-07-24.
- GTFS Realtime overlay, used only when `PTV_OPENDATA_KEY_ID` is set: `next`, `timetable`, `track`, `disruptions`, `vehicle`, `gtfs realtime`. Without the key these commands fall back to the schedule and say so on stderr.
- Timetable API v3 required: `train`, `tram`, `bus` and `vline` subcommands, `fare`, `vehicle`, `auth check`. `next` and `station` also call it for platform numbers and facilities when credentials exist.
- `plan` and `stops near` look up a name that no stop has with OpenStreetMap Nominatim (`cli/address.blood`). They must say so before sending it, ask at most once a second, keep answers for 30 days, and show the attribution line.
- Every JSON payload has a `data_source` field naming the sources used. Keep it accurate when you change a command's sources.

## Credentials

- Timetable API: `PTV_TIMETABLE_DEV_ID` (developer ID, sent as `devid`) and `PTV_TIMETABLE_API_KEY` (signing key); `PTV_USER_ID`, `PTV_API_USERID`, `PTV_DEV_ID` and `PTV_API_KEY` are accepted aliases, resolved from the environment, then the OS keyring (`ptv auth login`), then an explicit `--env-file`. The CLI never reads `.env` on its own.
- GTFS Realtime: `PTV_OPENDATA_KEY_ID` (`PTV_OPENDATA_KEYID` is accepted), or `ptv auth opendata login`.
- `PTV_DATA_COLLECTIONS_API` in the owner's project holds a Data Platform token that the GTFS-R gateway rejects; the CLI does not use it.
- These are the only names the CLI reads. When a credential is missing, report which name is missing; do not copy a value from a differently named variable into it.
- Never print or log a credential, a signed Timetable URL (it carries `devid` and `signature`), or Open Data response headers: a 401 from the Open Data gateway echoes the presented key in `www-authenticate`.

## Upstream contracts

### PTV Timetable API v3

- The contract is the Swagger document at `https://timetableapi.ptv.vic.gov.au/swagger/docs/v3` (26 GET paths). Check request paths, parameters and response fields against it before changing `internal/ptvapi`.
- The signature is uppercase hex `HMAC-SHA1(key, path + "?" + query)`, where the query already contains `devid`; `&signature=` is appended last.
- A `/` in a search term breaks the signature, so `ptvapi.Search` turns `/` into spaces. Many stop names contain `/`.
- Swagger declares `expand` as integer codes (`internal/ptvapi/endpoints.go` uses them) and `route_type` 0 train, 1 tram, 2 bus, 3 V/Line, 4 night bus.
- Errors with a valid devid come back as JSON `{"message": ..., "status": {...}}`; a request without `devid` gets an HTML 403 page.

### GTFS Schedule

- `https://data.ptv.vic.gov.au/downloads/gtfs.zip` is a zip of per-mode zips in numbered folders. The folder number is stored as `feed_mode`: 1 V/Line train, 2 Metro train, 3 tram, 4 Metro and regional bus, 5 V/Line coach, 6 regional bus, 10 interstate train (The Overland), 11 SkyBus. Folders 7 and 8 are absent from the December 2026 feed.
- GTFS `route_type` is not reliable for mode: feed 2 publishes rail replacement buses as `route_type` 400 with `route_short_name` "Replacement Bus", and feed 4 mixes 3 and 701. Derive the mode from `feed_mode` and the route itself, and map it to the API `route_type` with `feedToAPIType`.
- GTFS IDs are stored as `{feed_mode}:{id}`. They are a different namespace from Timetable API IDs. The real PTV stop ID is parsed from `stop_url` (`/stop/1071/`) into `ptv_stop_id`; match disruptions to legs by route name or number, never by ID.
- Feeds 1, 2 and 3 publish stations, entrances, levels and pathways. Entrances and platforms with `stop_access=1` join the street walking graph (`docs/specs/001-gtfs-routing-correctness.md`).
- Trams gained them in the feed dated 10 December 2026: 290 parent stations with numeric IDs such as `302077`, 603 entrances and 892 pathways for platform stops. The 1,140 kerbside stops have no parent. 583 of the 603 tram entrances have an empty `stop_name`, which GTFS forbids; the compiler gives them their station's name. Stations are named "6-Swanston St/Bourke St" and their platforms "Swanston St/Bourke St #6"; lists show stations, and a search that matches only platform names returns their station.
- `stops.txt` in feed 2 carries `platform_code` for Metro platforms. The CSV files start with a UTF-8 byte order mark.
- `block_id` is context only. Only a `transfers.txt` type 4 rule allows staying on board between trips; type 5 forbids it.
- Service dates are bounded by the calendars. A query outside them returns a coverage error, not "no journey".

### GTFS Realtime (Transport Victoria Open Data)

- Ten protobuf feeds under `https://api.opendata.transport.vic.gov.au/opendata/public-transport/gtfs/realtime/v1/{metro,tram,bus,vline}/...`: trip updates and vehicle positions for all four, service alerts for metro and tram. The catalogue lives in `internal/gtfsrt`.
- The gateway reads the key only from a header named `KeyID` (case-insensitive). The OpenAPI files on the portal declare `Ocp-Apim-Subscription-Key` or a `subscription-key` query parameter; the gateway rejects both with `Failed to find key field: KeyId`. Send exactly one `KeyID` header.
- The portal allows 20 to 27 calls per minute per feed and caches for 30 seconds. Fetch each feed at most once per command run (`gtfsrt.NewInvocationCache`).
- GTFS-R trip IDs match static trip IDs without the feed prefix (`gtfsrt.StaticTripID`). A Timetable API `run_ref` is a different identifier from both.

## Code conventions

- One cobra command per file in `cmd/`, registered in that file's `init()`.
- Every command honours `--json` through `printJSON`. JSON goes to stdout; warnings and notes go to stderr so stdout stays parseable.
- Show times in `Australia/Melbourne` (`internal/localtime`); the Timetable API speaks UTC.
- Pass `cmd.Context()` into all network, query and routing work.
- Negative latitudes on the command line need `--` before them, as in `ptv stops near -- "-37.81,144.96"`.
- Pure-Go SQLite: keep `CGO_ENABLED=0` builds working.

## Releases

`VERSION` holds the release version. Tagging the merged commit `vX.Y.Z` runs `.github/workflows/release.yml`, which rejects a tag that does not match `VERSION` and publishes GoReleaser archives with `checksums.txt`.
