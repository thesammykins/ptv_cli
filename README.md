# ptv — Victorian public transport from your terminal

`ptv` is an independent project and is not affiliated with or endorsed by
Public Transport Victoria.

`ptv` plans trips and answers questions about trains, trams, buses and V/Line
services in Victoria. It keeps the whole published timetable on your computer, so
planning works offline, and adds live delays and disruptions when you give it
keys for PTV's free APIs.

If my PTV CLI is useful to you, you can support its development.

<a href="https://ko-fi.com/sammykins/tip"><img src="https://cdn.prod.website-files.com/5c14e387dab576fe667689cf/670f5a01c01ea9191809398c_support_me_on_kofi_blue.avif" alt="Support PTV CLI on Ko-fi" height="32"></a>

```console
$ ptv plan "Flinders Street" "Box Hill"
Flinders Street Station to Box Hill Station
Thursday 24 December, leaving from 10:22

1  10:24 – 10:46   22 min   no changes
   10:24  Walk 2 min to platform 3
   10:26  Belgrave train from platform 3
          3 stops on the way, 20 min, on time
   10:46  Box Hill Station

Delays up to 10 minutes after an equipment fault in the Flinders Street area.
  http://ptv.vic.gov.au/live-travel-updates/

3 other notices on these lines (--notices)
```

## Install

Each [GitHub release](https://github.com/thesammykins/ptv_cli/releases) has a
download for Linux (x86-64 and ARM64) and for Macs with Apple silicon and
macOS 15 or later. Versions up to 0.7.0 were written in Go and also ran on Intel
Macs and Windows. Blood doesn't support those two yet.

```sh
tar -xzf ptv_*_Darwin_arm64.tar.gz
sudo mv ptv /usr/local/bin/
ptv gtfs update     # downloads the timetable, about 275 MB
```

`ptv` needs `curl`, which macOS and most Linux systems already have. To store
keys in the keyring on Linux it also needs `secret-tool`, from the
`libsecret-tools` package.

The Mac download isn't signed with an Apple Developer ID yet. If Gatekeeper
blocks it, check the file against `checksums.txt` and then run:

```sh
xattr -d com.apple.quarantine /usr/local/bin/ptv
```

To build it yourself, see [Development](#development).

## Keys

`ptv` works without any keys. Two free ones from two different services add live
information, and neither replaces the other.

| | No keys | Open Data key | Timetable API key |
| --- | --- | --- | --- |
| `plan` | The timetable | Live delays and cancellations | Disruption notices |
| `next` | The timetable | Live delays and skipped stops | Platforms and disruptions |
| `timetable`, `track` | The timetable | Live delays and skipped stops | |
| `search`, `outlets` | Stops, lines and a saved list of outlets | | PTV's current outlets |
| `station` | Lines and platforms | | Facilities, accessibility and staffing |
| `lines`, `stops`, `trip` | The timetable | | |
| `disruptions` | | Trains and trams | Every mode |
| `gtfs realtime` | The list of feeds | What is in each feed | |
| `vehicle` | | Finds it by its number | Needed for `--stop` and `--route` |
| `train`, `tram`, `bus`, `vline`, `fare` | | | Needed |

**Timetable API.** Ask PTV for a developer ID and key: see the
[PTV API access page](https://www.ptv.vic.gov.au/footer/data-and-reporting/datasets/ptv-timetable-api/).

```sh
ptv auth login      # asks for both, tests them, and stores them in the keyring
ptv auth status     # shows where they are being read from
ptv auth check
ptv auth logout
```

**Open Data.** Create an account at
<https://opendata.transport.vic.gov.au/> and subscribe to the public transport
data.

```sh
ptv auth opendata login
ptv auth opendata status
ptv auth opendata check
ptv auth opendata logout
```

`ptv` looks for keys in the environment, then in the keyring, then in a file you
name with `--env-file`. It never reads `.env` by itself.

| Setting | Also accepted |
| --- | --- |
| `PTV_TIMETABLE_DEV_ID` | `PTV_USER_ID`, `PTV_API_USERID`, `PTV_DEV_ID` |
| `PTV_TIMETABLE_API_KEY` | `PTV_API_KEY` |
| `PTV_OPENDATA_KEY_ID` | `PTV_OPENDATA_KEYID` |

## Commands

```text
ptv plan         Plan a trip between two places
ptv next         Show how soon the next services leave a stop
ptv timetable    Show scheduled departures for a stop
ptv trip         Show where a scheduled trip stops
ptv track        Follow a scheduled trip live
ptv search       Search stops, lines and outlets
ptv lines        List lines, or show one (lines show 109)
ptv stops        Find stops near a place (stops near) or on a line (stops on)
ptv station      Show facilities and platforms
ptv disruptions  Show current and planned disruptions
ptv vehicle      Find a train, tram or bus by its number
ptv train        Lines, stops, departures and disruptions for trains
ptv tram         The same for trams
ptv bus          The same for buses
ptv vline        The same for V/Line
ptv fare         Estimate a myki fare by zone
ptv outlets      List places that sell myki
ptv gtfs         Download the timetable and check how old it is
ptv auth         Store and test keys
ptv server       Host live times and the timetable for the apps
ptv completion   Print completions for bash, zsh or fish
ptv version      Print the version
```

`--json`, `--limit`, `--env-file` and `--no-update-check` work on every command.
`ptv <command> --help` lists the rest.

### Naming a place

Every command that takes a stop also takes part of its name, its suburb, or
PTV's stop number. `plan` and `stops near` also take an address or `lat,lng`.

```sh
ptv next "Box Hill Station"
ptv next 1071
ptv next "Church St Richmond"                 # asks which corner
ptv plan "121 Exhibition St, Melbourne" "Box Hill"
ptv plan -- "-37.8183,144.9671" Camberwell    # -- because of the minus sign
```

When a name fits several places, `ptv` asks which one you mean instead of
guessing. A script gets an error that lists the matches and their stop numbers.

Only an address that isn't a stop goes to OpenStreetMap's Nominatim search, and
`ptv` tells you when it does. `--no-geocode` stops that.

### Planning a trip

```sh
ptv plan "Flinders Street" "Southern Cross" --depart 17:30
ptv plan Camberwell "Bendigo Station" --arrive-by 09:00 --date 2027-01-05
ptv plan "Flinders Street" "Box Hill" --choice 2 --stops
```

`plan` opens the best trip and gives one line to each of the others.
`--choice 2` opens the second. The best trip gets there first with at least 2
minutes to spare at every change. A sooner one with a tighter change is listed
after it, with the time you'd have. The tight one opens first when it saves more
than an hour, such as the last bus of the night.

Below those come the next departures, or the ones before with `--arrive-by`, until
there are six trips. `--limit 12` lists twelve.

When you're leaving within 3 hours and have an Open Data key, `plan` follows live
delays and drops trips that are cancelled or would miss a connection. When a trip
is running late, it looks for one that now gets there sooner. When buses replace a
train on the way, it says so first.

It keeps walks between services under 15 minutes. A longer walk is offered only
when nothing else works, or when a walk of up to 30 minutes saves more than 30.

### Finding a vehicle

```sh
ptv vehicle 9069M      # any carriage of a Metro train
ptv vehicle 6059       # a tram
ptv vehicle BS11XY     # a bus, by its plate
ptv vehicle V1274      # any carriage of a V/Line train
```

With an Open Data key, `ptv` looks through the live positions of everything that is
running, and says what line it's on, where it's going and its next stop. When a tram
and a V/Line train share a number, put the V in front to get the train.

With Timetable API credentials you can also say where you saw it, which finds
vehicles that were there earlier:

```sh
ptv vehicle 243M --route Frankston --stop Mordialloc
ptv vehicle 243M --scan-routes 20    # slower: looks through 20 lines
```

`last_spotted` means the vehicle was in earlier departures from that stop and isn't
in the coming ones. These credentials let you give PTV's `run_ref` too.

## The timetable

PTV publishes a new timetable about once a week, and each one covers a few
months. `ptv gtfs update` downloads it and packs it into one file of about 27 MB.
You only need to run it once.

After that `ptv` keeps itself up to date. Once a day, the first command that uses
the timetable asks PTV whether there's a newer one. If there is, `ptv` answers from
the one you have and fetches the new one in the background, which is about 275 MB.
If that fails, `ptv` says why and tries again a day later. `--no-update-check` stops
a command from asking or fetching.

```sh
ptv gtfs update
ptv gtfs status     # how old it is, and the dates it covers
ptv gtfs check      # asks PTV whether there is a newer one
```

A download that is damaged or incomplete is refused, and your current timetable
stays. A date outside the timetable gets an error that says so.

`PTV_DATA_DIR` changes the folder, and `PTV_GTFS_STALE_DAYS` changes how many
days pass before `ptv` calls the timetable old (7).

## Hosting a server

`ptv server run` lets one computer at home ask PTV for every phone in the household that
has [Connie](https://github.com/thesammykins/ptv_app), the app for Android and iPhone, so
nobody else needs a key. Connie works without one. [How to set it up](docs/server.md).

## JSON

Every command takes `--json` and writes one JSON document to stdout. Warnings go
to stderr. Field names don't change within a major version, and
[the JSON contract](docs/json-contract.md) describes them.

```sh
ptv plan "Federation Square" "Box Hill" --json | jq '.options[] | {depart, arrive, transfers}'
ptv next "Box Hill Station" --json | jq '.departures[] | {scheduled_departure, route_label, towards}'
```

## Development

`ptv` is written in [Blood](https://github.com/anomalyco/blood). `core/` holds
the timetable, planner, place finder and API readers, which don't print anything
and can be used by other programs. `cli/` holds the commands, one file each.

On Linux you need Clang 16 or later and LLD. On a Mac you need Xcode 16.4 or later.

```sh
tools/install-blood.sh                 # the compiler version pinned in workspace.blood
export PATH="$HOME/.blood/bin:$PATH"
blood pkg fetch
mkdir -p build
blood build ptvcli.main -o build/ptv
```

[`CONTRIBUTING.md`](CONTRIBUTING.md) has the checks to run before a pull request,
and [`tests/README.md`](tests/README.md) explains the tests. They run the
program against an invented timetable and a local stand-in for every website, so
they need no keys.

The planner is a RAPTOR search. PTV's API has no trip planning, so `plan` works
only from the published timetable and the live feeds.

[`CHANGELOG.md`](CHANGELOG.md) lists what changed in each version.
