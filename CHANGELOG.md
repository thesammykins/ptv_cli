# Changelog

## Unreleased

### Added

- The page behind a server's invitation opens the app on an iPhone or iPad too, and
  the help says that `ptv server` is for both apps.
- A server can alert iPhones to trouble on the lines that their riders follow, sealed
  through a relay or as plain messages in the ntfy app. It can wait until they travel.
- `ptv server relay` passes those alerts on to Apple. Only whoever publishes the iPhone
  app can run one, because it needs their push key.

### Changed

- Connie can plan around stairs and vehicles with steps. The timetable now stores
  vehicle access in format 8. Run `ptv gtfs update` to replace an older pack.
- The app is now called Connie, so the page behind an invitation says "Open in Connie".
- An alert's text is cut to about 2,800 bytes instead of 3,900, so that Apple takes it.

## 1.2.0

### Added

- `ptv server run` shares live times, notices and the timetable with the phones you
  invite, using your PTV keys. It's for people who host things at home and want the
  Android app to work for the household without a key on each phone. `ptv server
  invite`, `phones` and `remove` say who can use it. [How to set it up](docs/server.md).
  There's a container for it too, `ghcr.io/thesammykins/ptv-server`, for Intel and ARM.
  A phone that has a push app such as ntfy can hear about trouble on its rider's lines
  within about a minute, in messages that only it can read.

### Fixed

- A notice about one town's bus no longer shows up on another town's bus with the same
  number. Shepparton's 5 had Bendigo's holiday timetable on it, for example. This was
  in `plan`, `next`, `station` and `disruptions --route`.

## 1.1.1

### Fixed

- When an update failed while another command was asking PTV about a newer timetable,
  `ptv` forgot the failure and downloaded the same broken file again. It now waits a
  day, as it does after any other failed update.

## 1.1.0

The timetable file has a new format, so run `ptv gtfs update` once after
upgrading. It now holds the lines that vehicles follow, for the map in the
Android app. That makes the file 7% bigger and adds about 2 seconds to an update.

### Added

- `plan` lists when else you could go. It used to give only the trips worth choosing
  between, so on a direct line the next train hid every one after it. Now there are
  six trips in all, or as many as `--limit` says, and `--choice` opens any of them.
  A slower train is listed even when a faster one overtakes it. With `--arrive-by`
  the list goes back in time. In JSON the extra trips are in `other_departures`, and
  `options` hasn't changed.
- `next`, `timetable`, `track` and `plan` show services that only the live feeds
  have. On some days PTV's timetable leaves out most of a line's buses: on Boxing
  Day morning `next` said that the next 736 at Mitcham was 88 minutes away, and
  there was one in 4. Their `trip_id` works in `track`, and their
  `schedule_relationship` is `ADDED` in `next` and `timetable`.
- `vehicle` finds any train, tram, bus or V/Line train by the number on it, from
  the live feeds, and says its line, where it's going and its next stop. It needs
  only an Open Data key, and no `--stop` or `--route`. A bus's number is its
  plate, and any carriage of a V/Line train will do.

### Fixed

- V/Line renames its trips in every timetable, so anyone whose timetable was a
  week old got no live V/Line times. `ptv` now recognises a renamed trip by its
  line, its start and its stops, which also brings live times to more buses.
- `plan` tells you to set out sooner when the first service is running early, and
  drops the trip when you couldn't get there in time. It used to time the walk
  for when the service was due.
- `plan` puts a service that is running ahead of its timetable first when it gets
  you there soonest. It could miss one when nothing else was late.
- `plan --arrive-by` drops trips that have already left. When none is left to
  catch, it says that it's too late and exits 1. It used to put a train that had
  gone first.
- `vehicle` and `track` give a vehicle's number as `public_label` and `label`,
  where trams used to have only their class, such as `Z3`, and everything else
  was blank. A bearing is always from 0 to 360.

## 1.0.3

- `plan` says when buses suddenly replace trains, and how to get there on them.
  It used to say only that a train was cancelled or wouldn't stop, and could
  offer a later train that won't run either. PTV gives these buses no times, so
  they come before the numbered trips, and in `replacement_bus` in the JSON.

## 1.0.2

The timetable file has a new format, so run `ptv gtfs update` once after
upgrading. It now holds the colour PTV draws each line in, for the Android app.
No command prints anything different.

## 1.0.1

Most of what 1.0.0 made slower is quick again, and the answers are the same.
Your timetable carries over, so there is nothing to run after upgrading.
`trip` and `gtfs status` still take about 0.07 seconds, where 0.7.0 took 0.03
and less than 0.01.

### Faster

- Looking up stops and lines takes a third of the time and a fifth of the
  memory, because these commands no longer load every trip: `search richmond`
  went from 0.094 to 0.035 seconds and from 69 to 15 MB. The same goes for
  `lines`, `stops near`, `disruptions`, `gtfs check`, and stop names in
  `train next` and `vehicle --stop`.
- Every other command that uses the timetable opens it about 0.013 seconds
  sooner.
- `gtfs update` needs 174 MB of memory at its peak instead of 1.5 GB, in the
  same time. It now reads PTV's timetable from disk a piece at a time.
- `train belgrave`, and any other line in `train`, `tram`, `bus` and `vline`,
  takes one round trip to PTV instead of three. From a server in the United
  States that is 0.54 seconds instead of 1.53. Closer to PTV both are shorter.
- The slowest `plan` searches take a third of the time. Of 3,995 random trips,
  1.0.0 needed more than 0.8 seconds for 53 and up to 2.1 for one. None needs
  more than 0.8 now, and the trips `plan` offers are the same.

## 1.0.0

`ptv` is rewritten in [Blood](https://github.com/anomalyco/blood), and the Go
version is gone. The commands, options and JSON fields keep their names. The
timetable takes seconds to prepare instead of ten minutes, `plan` offers a choice
of trips and follows live delays, and a name that fits several places gets a
question instead of a guess.

[![Every command timed with 0.7.0 and with 1.0.0](https://github.com/thesammykins/ptv_cli/releases/download/v1.0.0/before-after.gif)](https://github.com/thesammykins/ptv_cli/releases/download/v1.0.0/before-after.mp4)

[Every command, 0.7.0 against 1.0.0](https://github.com/thesammykins/ptv_cli/blob/v1.0.0/docs/releases/v1.0.0.md)
lists all 100 runs, what changed in each answer, and what is slower.

### Upgrade

- Run `ptv gtfs update` once. The timetable is now one file, `victoria.pack`,
  and a database from 0.7.0 or earlier isn't read.
- You can delete `generations`, `staging` and `current.json` from the data
  folder afterwards. `ptv` no longer uses them, and each old database takes
  3 to 4 GB. `ptv gtfs status` shows where the folder is.
- You don't have to log in again on a Mac or Linux. Credentials stay in the
  same keyring entries. Linux needs `secret-tool`, from `libsecret-tools`.
- `ptv` downloads with the system's `curl`, which has to be installed. Keys are
  passed to it privately and never appear in its arguments.

### Not carried over

- There are no downloads for Intel Macs or Windows, because Blood doesn't
  support either yet. The Mac download needs Apple silicon and macOS 15 or later.
- PowerShell has no completion script. bash, zsh and fish do.
- `station` needs a Timetable API account to show facilities. The copy saved in
  0.7.0 covered only Flinders Street.

### Speed and size

Measured on one Linux machine with PTV's timetable from 24 December 2026.

| | 0.7.0 | 1.0.0 |
| --- | ---: | ---: |
| Download and prepare the timetable | 9 min 6 s | 12 s |
| Memory while preparing it | 164 MB | 1.5 GB |
| Space on disk | 3.4 GB | 26 MB |
| Plan a trip | 1.6 s | 0.3 s |
| List the stops on tram 96 | 9.2 s | 0.1 s |
| Look something up, such as `search richmond` | 0.04 s | 0.1 s |
| Show a line from PTV's API, such as `train belgrave` | 1.1 s | 1.5 s |

### Added

- `plan` opens the best trip and lists the others worth taking. `--choice 2`
  opens the second one, and `--stops` lists the stops on the way.
- `plan` follows live delays for trips within 3 hours of now. It drops a trip
  that is cancelled, skips your stop or misses a connection, and says why. When
  a trip is running late, it adds any that now get there sooner, and the list
  shows how late the first one is.
- `plan` warns first when buses or coaches replace trains on your way, and says
  whether its times allow for them. PTV adds works to the timetable about three
  weeks ahead.
- A terminal shows a list to pick from when a name fits several places, by
  suburb and then by corner. A script gets an error with the matches in it.
- Every stop in Victoria has a suburb, and a suburb narrows a search:
  `ptv next "Church St Richmond"`.
- `station` finds facilities from a station's name or stop ID. It often needed
  PTV's number, which left out the timetable's lines, platforms and walkways.
- `timetable` takes PTV's stop number, such as `ptv timetable 1071 --mode train`.
- `next` names the platform from the timetable when the Timetable API doesn't
  give one.

### Changed

- A name or number that fits several stops or lines is never resolved by
  guessing. `ptv bus 903` lists both routes numbered 903, and `plan "Church St"`
  no longer starts from all 31 stops with that name at once.
- `plan` keeps walks between rides under 15 minutes. A longer walk is offered
  only when nothing else works, or when a walk of up to 30 minutes saves more
  than 30 minutes.
- Of trips that arrive together, `plan` prefers the one with less walking. An
  extra ride that arrives no sooner has to save 5 minutes on foot.
- `plan` puts a trip with less than 2 minutes to spare at a change after the
  others, even when it's sooner, and says how long you'd have. It comes first
  only when it saves more than an hour or there's no easier trip. Live delays
  count.
- `plan` hides a trip with fewer changes when it costs more than 30 minutes for
  each change it saves.
- `plan` counts the walk from a station's entrance to its platform, and shows
  only notices that apply while you're on board.
- `plan --date` needs `--depart` or `--arrive-by` with it. It used to be ignored
  on its own.
- `next` keeps a late service until it leaves and drops an early one once it
  has gone. It went by the timetabled time for both.
- Stops on both sides of a corner are one place, named with its suburb.
- `lines show` and `stops on` list each station once, in the order the line
  reaches it, and name a direction after what most of its vehicles show. They
  listed every platform, out of order.
- `station` leaves out straight-line walking times where PTV has mapped the
  walkway.
- `disruptions` dates are in Melbourne time, like every other display date.
- `ptv -V` is the short form of `--version`. `-v` still works.

### Fixed

- A delay carries on to the later stops of a trip until the live feed gives
  another, as the GTFS Realtime rules say. Later stops used to show no live
  time.
- A timetable that has run out is replaced in the background, like any other old
  one. It used to stay until you ran `ptv gtfs update`.
- When a newer timetable can't be downloaded or read, `ptv` says why and waits a
  day before it tries again by itself. Every command used to start another
  download of about 275 MB and never said that it failed.
- A live delay of more than a day is ignored, because only a damaged feed has one.
- A stop that a service will skip has no expected time. It was marked as
  skipped and could still get one.
- V/Line updates that name a whole station or an unexpected platform now count,
  as at Wendouree and Southern Cross. About 3 in 100 V/Line updates were lost.
- `disruptions` lists PTV's planned works for trains and trams as well as the
  live alerts. With both keys set, it showed only the alerts.
- `disruptions --route` matches a line by its number or name, because the
  timetable and the Timetable API give lines different IDs.
- `station "Richmond Station"` shows Richmond's facilities. It could show those of
  another station with a similar name, such as East Richmond's car park.
- `vehicle --route` finds a train by any carriage's number, and works together
  with `--stop` for trams. It no longer answers with a run on another line that
  has the same number.
- `vehicle` finds the next stop of a service that began before midnight.
- `timetable --json` gives each stop's own `arrival_time`, `arrival_sec` and
  `drop_off_type`. It gave the next stop's.
- `plan` finds trips on the night after the timetable's last day, and past the
  end of the 36 hours it used to load.
- `plan` applies the strictest of several clashing transfer rules. It used to
  refuse to answer.
- When PTV refuses an account, the error no longer shows your developer ID.
- Live positions are printed as the feed wrote them: `-37.8221`, not
  `-37.82210159301758`.

### JSON

Every field from 0.7.0 is still there, apart from an unknown
`remote_content_length`, which is left out instead of `-1`. These are new or
different:

- `plan` adds `from`, `to` and `options[]`, `data_source` and `freshness`. The
  top-level trip is the best one, or the one `--choice` names. A leg adds
  `estimated_depart`, `estimated_arrive`, `delay_seconds` and `replaced`.
- The stops in `lines show` and `stops on` are stations where they have one, so
  `gtfs_stop_id` can be a station's ID.
- `stop_suburb` is filled in. It was always empty from the timetable.
- `gtfs status` and `gtfs check` add `update_error` to their freshness for a day after
  an update fails. `update_available` can now be true for a timetable that has run out.
- `disruption_ids` is `[]` when there are none. `next` used to give `null`.
- `service_status` says `2 min early`. It said `-2 min early`.
- `platform_number` in `next` can come from the timetable. It was `null`
  without the Timetable API.
- `disruptions` gives `from_date` and `to_date` with the Victorian offset.
- Text has single spaces, whichever source it came from.
- Times have whole seconds.
- Control characters are written as escapes such as `\u007f`, so printing the JSON
  can't affect a terminal.

### Tests

The tests run the program itself against an invented timetable, a local stand-in
for every website, and a set clock. They cover the text and JSON of every
command, live feeds and the ways they fail, the picker in a real terminal, and
random input. The planner is compared with a search that tries every trip. See
`tests/README.md`.

## Earlier releases

- [0.7.0](docs/releases/v0.7.0.md)
- [0.6.0](docs/releases/v0.6.0.md)
- [0.5.1](docs/releases/v0.5.1.md)
- [0.5.0](docs/releases/v0.5.0.md)
