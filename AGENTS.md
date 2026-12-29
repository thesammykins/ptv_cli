# AGENTS.md

`ptv` is a CLI for Victorian public transport, written in Blood. It answers from a local copy of the Transport Victoria GTFS Schedule feed, packed into one file, and adds live data from GTFS Realtime and the PTV Timetable API v3 when their credentials are present.

`core/` is the part that [Connie](https://github.com/thesammykins/ptv_app), the app for Android and iPhone, shares, one folder per feature: the feed reader (`feed/`), the calendar (`clock/`), the timetable pack (`pack/`), the lists that commands show (`lookup/`), the Timetable API (`api/`), the GTFS Realtime reader (`realtime/`), the place finder (`place/`), Victoria's suburb boundaries (`suburbs/`), the trip planner (`plan/`), choosing between trips by live news and notices (`trips/`), QR codes (`qr/`), the lines that stop close by, with the days when buses replace their trains (`nearby/`), and a map of every line and vehicle (`map/`). Only the app uses `nearby/`, `map/`, `ptv.lookup.track` (a ride on a map), `ptv.trips.rescue` (other ways to go when a trip under way breaks), `ptv.trips.alerts`, `Query.aboard`, `Query.measured`, `Query.thrifty`, `Access.whole`, `Walk.by`, `Timetable.stretch_walks`, `ptv.feed.wanted`, `ptv.lookup.trace`, `ptv.pack.decode_part` and `ptv.realtime.line_of_route`; `tests/test_nearby.py`, `tests/test_planner.py` and `tests/test_pieces.py` check them. It prints nothing and never reaches the internet. `cli/` holds the commands, one file each except `cli/server/`, and `cli/main.blood` lists them.

Versions up to 0.7.0 were written in Go. `docs/specs/`, `docs/audits/`, `specs/` and the notes in `docs/releases/` up to 0.7.0 describe that program, and so do parts of `docs/gtfs-opendata-offline-phase0.md`.

## Build and check

- `tools/install-blood.sh` installs the compiler that `workspace.blood` pins, and `.agents/setup` runs it in an orb. Blood needs Clang 16 or later and LLD on Linux, and Xcode 16.4 or later on a Mac: with 16.0 and 16.2 `blood test` refuses every test.
- Build with `blood build ptvcli.main -o build/ptv`. `blood check` and `blood lint` run from the repository root. A machine without the locked packages needs `blood pkg fetch` first. The only lint advice expected is about the `csv`, `http` and `tls` packages.
- `tests/` runs the built program against an invented Victoria, and `tests/README.md` says how. Run it, and `blood test`, after every change. This repo keeps its tests in the repo, and a change to what a command prints needs a line in `CHANGELOG.md`.
- For manual runs, point `PTV_DATA_DIR` at a scratch folder and run `ptv gtfs update` once. It downloads about 275 MB, packs it in about 10 seconds and writes `victoria.pack`.
- `blood guide` documents the language offline, and `blood map --sig 'csv.*'` lists a package's functions.
- Blood has no compatibility promise before 1.0. Changing the pin means changing `workspace.blood`, `tools/install-blood.sh` and `package.lock` together.

## How it behaves

- Raise `FORMAT` in `core/pack/file.blood` whenever the pack's types change.
- `Timetable.tracks` has the line that vehicles follow along each stop pattern, from `shapes.txt`, to within 5 m. Only maps need them, so they stay packed until `ptv.lookup.track` places a ride on one. PTV repeats each line under many names, so the first trip's stands for its pattern. A few published lines belong to another way of going, or miss a stop by kilometres. When one isn't within 300 m of where someone gets on and off, or makes no sense, the ride goes straight from stop to stop.
- `ptv.map` is for a map that shows everything. `network` and `buses` give each line as strokes, where every corner says how many lanes to the right of the street to draw it, so lines that share a street go side by side at any zoom. Trains of one colour share a lane. All the trains and trams take about 0.2 seconds, so an app asks once and keeps them. `moving` puts each vehicle on its trip. PTV goes on listing a vehicle for up to 40 minutes after its last stop and drops it from the times straight away, so the times say which have finished. Those for buses are too big to fetch only for that, so a bus without one goes 5 minutes after its timetabled end.
- Phones fetch about 100 MB of PTV's 292 MB, because two thirds of it is `shapes.txt`. PTV zips each folder's zip again, so nothing in it can be read without unpacking what comes first. `ptv.feed.wanted` (`core/feed/pieces.blood`) finds a deflate block to start from close before the tables, and takes the whole folder when there isn't one. Each table's CRC-32 still has to match. `ptv.pack.build` takes the parts that are there, and `ptv.lookup.trace` then gives patterns their lines from an older pack. From PTV's 17 December 2026 file to its 24 December one, that was right to within 100 m for 99.6% of Metro trips, 90% of coaches and every bus and tram. Replacement buses are nearly all new each week, so they go straight from stop to stop.
- `ptv.pack.Network` (stops, places, suburbs and routes) is the first eighth of the pack. A command that needs no trips opens it with `open_network` (`cli/data.blood`), which checks the whole file and unpacks only that. `unpack` in `core/pack/file.blood` lists the rest in the order `Timetable` declares them.
- iOS stops a widget that uses about 30 MB, and the whole timetable takes 65. `ptv.pack.decode_part` (`core/pack/part.blood`) unpacks three days of only the lines near a point, or one line, in 4 to 6 MB. Planning a trip from what it needs takes 9 to 17 MB, most when PTV's feeds are fullest, on a weekday morning. `Query.thrifty` is for that: a search across the city takes twice as long and 2 MB less. `ptv.nearby.lines` gives the same answers from it, which `tests/test_nearby.py` checks for every question it asks. For a trip it has every train and tram, the buses near either end, and any buses that it's told of. The app tells its widget which ones trips between those places have used, because a bus in the middle, such as the 902, can't be told from the rest. With that, 98% of 160 trips across Melbourne started with the same one as the whole timetable's, and without it 91%. It also leaves out stops that none of its lines use, so nobody walks by way of one, which changed none of 60 trips.
- A place is a station with everything in it, or the stops on every side of a corner. `core/pack/places.blood` groups them by parent station, shared stop ID and PTV stop number, then by name within 250 m. Its ID is PTV's stop number.
- When a name fits several places, `cli/choose.blood` asks which one in a terminal. In a script, or with `--json`, it lists them and exits 1. No command picks one by itself.
- The first command each day that opens the timetable asks PTV for a newer one, and starts `ptv gtfs update --background-worker` when there is one (`cli/data.blood`). A failed update is written to `feed-check.json`, and the next automatic one waits a day.
- `plan` moves the first walk forward when the first service is running early, and rules the trip out when the rider can't be there in time (`Bulletin.about` and `Choice.trouble`).
- `plan` keeps a walk between rides to 15 minutes, or up to 30 when that saves more than 30. Of trips that arrive together it takes the one with less walking, and an extra ride has to save 5 minutes of it. The numbers are in `core/plan/search.blood` and again in `tests/exhaustive.py`, which checks them by trying every trip.
- The timetable knows walks along the street only as straight lines. An app with a map can do better: `Timetable.stretch_walks` lengthens them all by the same amount, and `Query.measured` gives the ones that the map has timed. `Access.whole` is for an address whose every nearby stop is listed with its own walk, so that nobody reaches one stop by the straight line past another. `ptv` itself uses none of these, so its trips still walk in straight lines.
- `plan` puts trips with less than 2 minutes to spare at a change last (`ENOUGH_SPARE` in `core/trips/choose.blood`). When the best trip is one of those, it asks the planner again for the best without (`Query.spare`). With nothing easier, or when the tight trip saves over an hour (`WORTH_THE_RISK`), it stays first.
- `plan` lists six trips in all, because riders want to know when they could go and not only what is best (`core/trips/others.blood`). `ptv.trips.choose` gives those worth choosing between, and `ptv.trips.others` what goes there after them. It asks one `ptv.plan.Again` over and over, which keeps the runs and walks of its first search, so five more trips take one to two times as long as the first.
- `plan` plans by the timetable first, while the live feeds arrive. When they change anything about those trips it plans again, telling the planner which services won't run (`Query.without`) and how late the others are (`Query.live`). It says which trip was lost and why, and keeps a late one on the list. The planner only offers a trip that works both by the timetable and at the times services are really running. Someone who stays on board as one trip becomes another is at least as late as the first, even when the feed says the second is on time. It shows a PTV notice only when the notice applies while the rider is on board.
- PTV puts works into the timetable about three weeks ahead, with their replacement buses and coaches and without the trains that won't run. `plan` marks a train as replaced only when the timetable doesn't have the works yet (`Notified.is_timetabled` in `core/trips/notices.blood`).
- PTV files replacement buses under one line, even when they replace the trains of others that share the track. The Parliament to Camberwell buses of January 2027 are only under Lilydale, and Alamein and Belgrave trains can't run there either. `ptv.nearby.works` counts them for a line when they go between two of its stations and none of its trains go that way in those hours.
- When trains suddenly can't run, PTV sends buses with no times. The live feed only cancels trains or has them skip stops, and knows nothing past the next few hours, so the notice decides: `Notified.section` is the part of the line it names, no trip rides a train across it, and `Chosen.bused` is the way there on the buses. When the notice names no stations, only trains that the live feed rules out count.
- Command names, options and JSON fields are a contract that people's scripts rely on (`docs/json-contract.md`).
- `cli/` reaches the internet only through `cli/fetch.blood`, which runs the system's curl, because Blood's TLS is unaudited. Keys go to curl on stdin, never in its arguments.
- `cli/server/crier.blood` sends phones the trouble that wasn't in PTV's last answer. A phone that asks for alerts starts from the answer that is already there when it's fresh, because starting from the next one would lose whatever is new in it. `post.blood` tries each one again for a while. `ptv.trips.troubles` decides what counts as trouble, for the server and the app alike. `cli/server/seal.blood` encrypts messages with the `tls` package's P-256, which nobody has audited; it's only what keeps a push service from reading public notices.
- `ptv server run` (`cli/server/`) is the only thing here that listens, apart from the relay. It gives the phones that its host invites live times, notices and the timetable, using the host's keys, and the app works without one. It speaks plain HTTP, so a proxy has to add HTTPS. `docs/server.md` is for hosts, and has what phones can ask.
- `ptv server relay` (`cli/server/apple.blood`) passes sealed alerts on to iPhones, because Apple takes them only from whoever has the app's push key. It answers 201 before Apple has said anything, so an iPhone that is gone gets its 410 the next time. A message in base64 is a third longer, and Apple takes 4,096 bytes in all, which is why `MOST_NEWS` is 2,800. The ntfy app on an iPhone can't open sealed messages, so `ntfy.blood` writes those in words.
- One loop answers every phone, so nothing in `Desk.reply` may wait. A web handler in Blood can't touch the disk, the network or random numbers anyway. `Desk.turn` runs after each batch of questions and does all of that: `cli/server/relay.blood` runs curl beside the loop, and a second `ptv gtfs update` makes the timetable.
- The server asks PTV for a feed at most every 30 seconds, and for notices every minute, only while a phone wants them and for 2 minutes after. It keeps asking for the alerts and notices of lines that some phone wants to be alerted about. A phone that asks first gets 202 and asks again. It then asks PTV for everything but vehicles at once, because the app wants one thing after another.
- PTV's bus feeds name the line only inside the trip's ID. `ptv.realtime.only` (`core/realtime/lines.blood`) cuts a feed down to some lines by that, and keeps every trip that doesn't say. On the 276,201 trips in the timetable of 17 December 2026 it never disagreed with the route's ID.
- Phones' keys and invitations are random, and only a key's hash is kept, in `phones.json`. The app relies on the paths under `/v1/`, so add to them and don't change them.
- `cli/keyring.blood` keeps credentials with the system's own tools: `security` on a Mac and `secret-tool` on Linux. The names, and the `go-keyring-base64:` prefix it reads, come from the Go version, so people stay logged in.
- `core/suburbs/boundaries.blood` is generated. Run `python3 tools/suburbs/main.py` to refresh it from Vicmap instead of editing it.
- `cli/outlets_saved.blood` is generated too. Run `ptv outlets --json | python3 tools/outlets/main.py` with Timetable API credentials. `.github/workflows/update-outlets.yml` does it each month and opens a pull request.
- The [`timetable` release](https://github.com/thesammykins/ptv_cli/releases/tag/timetable) has the packed timetables that the Android app up to version 0.7 downloads. Nothing refreshes them any more, and the last runs out on 28 March 2027. Leave them there until then. Later apps make their own from PTV's file with `ptv.feed.wanted` and `ptv.lookup.trace`.
- `cli/lines_saved.blood` is generated by `python3 tools/lines/main.py` with the same credentials. `train`, `tram`, `bus` and `vline` use its numbers only to ask PTV everything about a line at once, so an old number costs time and never changes an answer. Run it before a release when PTV has changed its lines.

## Where each command gets its data

- Local GTFS Schedule first: `search`, `stops near`, `stops on`, `lines`, `station`, `next`, `timetable`, `trip`, `plan`. `search` and `outlets` add myki outlets from `cli/outlets_saved.blood`, a copy of the Timetable API's list from 2026-07-24, when there are no credentials.
- GTFS Realtime, used only when `PTV_OPENDATA_KEY_ID` is set: `plan`, `next`, `timetable`, `track`, `disruptions`, `vehicle`, `gtfs realtime`, `gtfs validate-realtime`. Without the key, commands that have a schedule fall back to it and say so on stderr. `vehicle` with only a number needs nothing else.
- `server run` passes on GTFS Realtime and the Timetable API's notices for whichever keys it has, and the packed timetable without any.
- Timetable API v3 required: `train`, `tram`, `bus` and `vline` subcommands, `fare`, `vehicle` with `--stop`, `--route` or `--scan-routes`, `auth check`. `next`, `station`, `plan`, `disruptions`, `search` and `outlets` also call it when credentials exist, for platforms, facilities, notices and outlets.
- `plan` and `stops near` look up a name that no stop has with OpenStreetMap Nominatim (`cli/address.blood`). They must say so before sending it, ask at most once a second, keep answers for 30 days, and show the attribution line.
- Where a JSON response includes `data_source`, keep it accurate when you change the command's sources.

## Credentials

- Timetable API: `PTV_TIMETABLE_DEV_ID` (developer ID, sent as `devid`) and `PTV_TIMETABLE_API_KEY` (signing key); `PTV_USER_ID`, `PTV_API_USERID`, `PTV_DEV_ID` and `PTV_API_KEY` are accepted aliases, resolved from the environment, then the OS keyring (`ptv auth login`), then an explicit `--env-file`. The CLI never reads `.env` on its own.
- GTFS Realtime: `PTV_OPENDATA_KEY_ID` (`PTV_OPENDATA_KEYID` is accepted), or `ptv auth opendata login`.
- `PTV_DATA_COLLECTIONS_API` in the owner's project holds a Data Platform token that the GTFS-R gateway rejects; the CLI does not use it.
- These are the only names the CLI reads. When a credential is missing, report which name is missing; do not copy a value from a differently named variable into it.
- Never print or log a credential, a signed Timetable URL (it carries `devid` and `signature`), or Open Data response headers: a 401 from the Open Data gateway echoes the presented key in `www-authenticate`.

## Upstream contracts

### PTV Timetable API v3

- The contract is the Swagger document at `https://timetableapi.ptv.vic.gov.au/swagger/docs/v3` (26 GET paths). Check request paths, parameters and response fields against it before changing `core/api`.
- The signature is uppercase hex `HMAC-SHA1(key, path + "?" + query)`, where the query already contains `devid`; `&signature=` is appended last.
- A `/` in a search term breaks the signature, so turn `/` into spaces before searching. Many stop names contain `/`.
- Swagger declares `expand` as integer codes (`cli/next.blood` and `cli/vehicle.blood` use them) and `route_type` 0 train, 1 tram, 2 bus, 3 V/Line, 4 night bus.
- Errors with a valid devid come back as JSON `{"message": ..., "status": {...}}`; a request without `devid` gets an HTML 403 page.

### GTFS Schedule

- `https://data.ptv.vic.gov.au/downloads/gtfs.zip` is a zip of per-mode zips in numbered folders. The folder number is stored as `feed_mode`: 1 V/Line train, 2 Metro train, 3 tram, 4 Metro and regional bus, 5 V/Line coach, 6 regional bus, 10 interstate train (The Overland), 11 SkyBus. Folders 7 and 8 are absent from the December 2026 feed.
- GTFS `route_type` is not reliable for mode: feed 2 publishes rail replacement buses as `route_type` 400 with `route_short_name` "Replacement Bus", and feed 4 mixes 3 and 701. Derive the mode from `feed_mode` and the route itself, and map it to the API `route_type` with `ptv.lookup.route_type`.
- GTFS IDs are stored as `{feed_mode}:{id}`. They are a different namespace from Timetable API IDs. The real PTV stop ID is parsed from `stop_url` (`/stop/1071/`) into `ptv_stop_id`; match disruptions to legs by route name or number, never by ID.
- Feeds 1, 2 and 3 publish stations, entrances, levels and pathways. Entrances and platforms with `stop_access=1` join the street walking graph (`docs/specs/001-gtfs-routing-correctness.md`).
- Trams gained them in the feed dated 10 December 2026: 290 parent stations with numeric IDs such as `302077`, 603 entrances and 892 pathways for platform stops. The 1,140 kerbside stops have no parent. 583 of the 603 tram entrances have an empty `stop_name`, which GTFS forbids; the pack gives them their station's name. Stations are named "6-Swanston St/Bourke St" and their platforms "Swanston St/Bourke St #6"; lists show stations, and a search that matches only platform names returns their station.
- `stops.txt` in feed 2 carries `platform_code` for Metro platforms. The CSV files start with a UTF-8 byte order mark.
- `block_id` is context only. Only a `transfers.txt` type 4 rule allows staying on board between trips; type 5 forbids it.
- Service dates are bounded by the calendars. A query outside them returns a coverage error, not "no journey".

### GTFS Realtime (Transport Victoria Open Data)

- Ten protobuf feeds under `https://api.opendata.transport.vic.gov.au/opendata/public-transport/gtfs/realtime/v1/{metro,tram,bus,vline}/...`: trip updates and vehicle positions for all four, service alerts for metro and tram. `core/realtime/feeds.blood` lists them.
- The gateway reads the key only from a header named `KeyID` (case-insensitive). The OpenAPI files on the portal declare `Ocp-Apim-Subscription-Key` or a `subscription-key` query parameter; the gateway rejects both with `Failed to find key field: KeyId`. Send exactly one `KeyID` header.
- The portal allows 20 to 27 calls per minute per feed and caches for 30 seconds. Fetch each feed at most once per command run.
- GTFS-R trip IDs match static trip IDs without the feed prefix. A Timetable API `run_ref` is a different identifier from both.
- V/Line renames every trip in each timetable (`01-GEL--5-UI-8742` becomes `01-GEL--2-UI-8742`), so a timetable a week old matches none of them. Some bus trips come under a name with the timetable's inside it.
- Trips marked `ADDED` are often whole services that the timetable leaves out. On 26 December 2026 that was 114 buses and 45 Metro trains at once, and 13 of the 18 buses leaving on route 736 that morning. `ptv.realtime.Heard.join` (`core/realtime/join.blood`) gives renamed trips the timetable's name and puts the others into the `Timetable` in memory, so everything after it treats them like any trip. Call it before reading departures.
- `VehicleDescriptor.id` is the number on the vehicle: a bus's plate (`BS11XY`, `9581AO`), a tram's number, one V/Line carriage (`V1274`) or a Metro train's carriages (`9069M-9969M`). Metro sends `train` and a number when it doesn't know. `label` is empty, or a tram's class. A bus that has finished a trip stays listed on it for about 10 minutes, so one can appear on two or three.
- Positions have no speed, stop, status or occupancy, and trams have no bearing. The bus and V/Line service alert feeds answer 403, so their notices come only from the Timetable API.

## Code conventions

- One command per file in `cli/`, listed in `cli/main.blood`.
- Every command honours `--json` through `print_json`. JSON goes to stdout; warnings and notes go to stderr through `note`, so stdout stays parseable.
- Show times in `Australia/Melbourne` (`core/clock`); the Timetable API speaks UTC.
- Text from a feed or website goes through `clean` before it reaches a terminal.
- Negative latitudes on the command line need `--` before them, as in `ptv stops near -- "-37.81,144.96"`.

## Releases

`VERSION` holds the release version. Before tagging, set it, set the `-dev` version in `cli/version.blood`, and rename the changelog's `Unreleased` section to the same version. `gh workflow run release.yml` rehearses a release without publishing. Tagging the merged commit `vX.Y.Z` runs `.github/workflows/release.yml`, which rejects a tag that doesn't match both. If a rehearsal started in the last 24 hours passed on that commit, it publishes the files that rehearsal tested; otherwise it builds and tests each download first. Either way it adds `checksums.txt`.

Each release also publishes `ghcr.io/thesammykins/ptv-server`, which holds the same Linux downloads (`container/Dockerfile`), under its version, its first number and `latest`. A rehearsal builds it, starts it with `container/compose.yaml` and joins it, and publishes nothing. `container/unraid.xml` is the template for Unraid, which runs it as user 99, so nothing in the image can rely on its own user.

`.github/workflows/retry.yml` reruns jobs that GitHub cancelled because no machine was free, up to three times. It leaves a run alone if anything really failed.

Downloads cover Linux x86-64, Linux ARM64 and Apple silicon with macOS 15 or later. Blood 0.0.19 supports neither Intel Macs nor Windows.
