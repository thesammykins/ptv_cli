# JSON output contract

This document describes the current-major `ptv --json` contract. JSON is a
command-owned normalized representation, not a raw PTV or GTFS Realtime
response.

## Shared rules

- A successful leaf command writes exactly one JSON document followed by a
  newline to stdout. Progress, geocoding disclosure, degradation warnings, and
  errors use stderr. Interactive authentication prompts also move to stderr
  when `--json` is set.
- A failed command does not manufacture an empty success document. It returns
  non-zero and reports a sanitized error on stderr; signed URLs and credentials
  are never included.
- GTFS source provenance exposes only the URL origin. Userinfo, path, query, and
  fragment are treated as potentially signed/secret request material.
- Presentation text has leading/trailing and repeated whitespace normalized
  while identifiers retain their source value (apart from surrounding
  whitespace).
- Collection fields are emitted as arrays or objects rather than `null` when a
  command owns the collection. An optional field with nothing to say is left out,
  or is `null` where the established contract requires a nullable field.
- PTV route-stop `stop_sequence` is preserved. Zero means the upstream response
  did not establish an order; human tables render it as `-` after all positive
  sequence rows.
- Fields named `*_utc` are RFC 3339 UTC timestamps. Journey, departure, and
  disruption display timestamps use RFC 3339 with the Victorian offset and the
  containing document declares `"time_zone":"Australia/Melbourne"`. Staffing
  hours are upstream clock strings, not instants.
- Additive fields may be introduced in the current major. Removing or changing
  the meaning of an established field requires a next-major change.

## Identifier namespaces

Matching strings do not make identifiers interchangeable.

| Explicit field | Namespace |
| --- | --- |
| `ptv_stop_id`, `ptv_route_id`, `ptv_direction_id` | PTV Timetable API numeric identifiers |
| `ptv_run_ref` | PTV Timetable API run reference |
| `ptv_disruption_id` | PTV Timetable API disruption identifier |
| `gtfs_stop_id`, `gtfs_trip_id`, `gtfs_route_id`, `gtfs_block_id` | static GTFS source identifier, with the feed folder in front, as in `2:vic:rail:FSS` |
| `v3_static_snapshot` | reviewed, generated PTV Timetable API v3 enrichment data bundled with the binary |
| `feed_entity_id` | GTFS Realtime `FeedEntity.id` |
| `public_label` | the number on the vehicle: a bus's plate, a tram's number, a V/Line carriage such as `V1274`, or a Metro train's carriages such as `9069M-9969M` |
| `ptv_vehicle_descriptor_id` | public descriptor value exposed by PTV v3 |

Unqualified `stop_id`, `route_id`, `direction_id`, `run_ref`, `trip_id`,
`disruption_id`, and `vehicle_id` fields are retained for current-major
compatibility. Corrected command DTOs also emit the explicit source-qualified
field. In `plan`, the legacy `index` is generation-local and must not be stored
as a durable identifier. `route_gtfs_id` is the value named that way by the PTV
API; it is not proof of a join to a local static generation.

The live feeds put the number on a vehicle in `VehicleDescriptor.id`, and `public_label`
comes from there. Metro's `train` and a number, which it sends when it doesn't know the
carriages, are neither matched nor emitted. A PTV `run_ref`, a
static `trip_id`, and a GTFS-R `feed_entity_id` are never joined by string
equality.

A service that only a live feed has gets a `trip_id` made the same way, from the feed
folder and the name the live feed gives it, as in
`4:vic:19736:_:R:aus._736_21-736--1-Sun1-16356_20261226`. `next`, `timetable`,
`track` and `plan` list it with timetabled ones, and its `schedule_relationship` is
`ADDED`. `trip`, which reads only the timetable, doesn't have it. A service that a
live feed calls by another name keeps the timetable's `trip_id`.

## Command documents

| Command | Top-level JSON |
| --- | --- |
| `version` | `version`, `commit`, `date` |
| `auth status` | `configured`, and when configured `source`, `dev_id` |
| `auth check` | `route_types[]`, `status` |
| `auth login/logout` | credential category plus `verified`/`stored` or `removed` |
| `auth opendata status` | `configured`, `has_api_id`, `api_id_transmitted` |
| `auth opendata check` | `ok`, `feed_id`, `entities`, `authentication_header`, `api_id_transmitted` |
| `auth opendata login/logout` | credential category plus result; login also states `api_id_transmitted:false` |
| `search` | `stops[]`, `routes[]`, `outlets[]`, `status`, additive `data_source`, `source_notice` when bundled v3 outlets are used, `freshness`, `warnings` |
| `lines` | `routes[]`, compatibility `route`, `status` |
| `lines show` or `lines <route>` | `route`, `directions[]`, `stops` keyed by direction |
| `stops near` / `stops on` | `stops[]`, `status`; `stops near` adds `attribution` when geocoding contributed |
| `station` | `stop` (nested location, amenities, accessibility, staffing, routes), `disruptions`, `status`, `data_source`, `freshness`, optional `warnings` |
| `next` and mode-scoped `next` | `departures[]`, expanded `stops`, `routes`, `runs`, `directions`, `disruptions`, `status`, `time_zone` |
| `train/tram/bus/vline <route>` | `route`, `directions[]`, `stops`, `disruptions[]`, `time_zone` |
| `train/tram/bus/vline lines` | `routes[]`, compatibility `route`, `status` |
| `vehicle` | query/match evidence, explicit PTV fields, separate `position` and `gtfs_realtime`, optional next/last stop, `warnings[]` |
| `plan` | `from`, `to`, `legs[]`, `depart`, `arrive`, `transfers`, `options[]`, optional `other_departures[]` and `disruptions[]`, `time_zone`, optional `replacement_bus`, `attribution[]` and `warnings[]`, `data_source`, `freshness` |
| `disruptions` | mode-keyed `disruptions`, `status`, `time_zone` |
| `fare` | endpoint-specific `FareEstimateResultStatus` and `FareEstimateResult`; this endpoint does not return the generic PTV `status` object |
| `outlets` | `outlets[]`, `status`, additive `data_source`, optional `snapshot_generated_at`, `source_notice`, `warnings` |
| `gtfs update` | published generation identity, archive retention, persisted counts, coverage, and provenance |
| `gtfs status` | generation, persisted dataset state/counts, and `freshness`; missing/legacy states return `ingested:false` plus `action` |
| `gtfs check` | source-keyed freshness report; `--force` bypasses success throttling or failure backoff |
| `gtfs realtime` | local `feeds[]` catalog, or fetched `feeds[]` status records with feed timestamp, entity-kind counts, and optional `sample_public_label` / `sample_static_gtfs_trip_id` evidence |
| `gtfs validate-realtime` | how many live trips match the timetable: `total_updates`, `joinable_updates`, `matched_updates`, `match_rate`, `matched_trip_ids[]`, `unmatched_trip_ids[]` |
| `server run` | with no phone yet, the first invitation: `link` and `qr`, the squares of its QR code row by row with `1` for dark; otherwise nothing |
| `server invite` | `link`, `qr`, and `seconds` until it ends |
| `server phones` | `phones[]` with `number`, `name`, and the Melbourne dates `joined` and `last_seen` |
| `server remove` | `removed`, the phone's number |

Map keys inherited from a PTV expansion are lookup keys only; consumers should
use the explicit identifier inside each mapped value as identity.

## Enums and warning evidence

- Static-feed freshness is one of `current`, `changed`, `stale`, or `unknown`.
  A failed check or missing comparable validator cannot be `current`. `update_available`
  is true whenever the published feed isn't the one the timetable was built from, even when
  it is `stale`. `update_error` says why an update failed in the last day.
- GTFS-R observation/feed freshness is `current`, `stale`, `future`, or
  `unknown`. `current` requires an observation no more than 90 seconds old and
  no more than 30 seconds ahead of this computer's clock, which `future` means.
  Combined state is conservative across entity and feed evidence.
- `plan.options[]` holds every trip worth choosing between, best first, each with `legs[]`,
  `depart`, `arrive` and `transfers`. The top-level fields repeat the first option, or the
  one that `--choice` names. A trip with less than 2 minutes to spare at a change, after any
  walk and going by live times, comes after all the others, so the first option isn't always
  the soonest. When the best trip is that tight and every easier one arrives over an hour
  later, or leaves over an hour earlier with `--arrive-by`, all of them stay in order of time.
  Order goes by live times, so a late trip can come after one that is due later. `from` and
  `to` say which place was used: `name`, `suburb`, `lat`, `lon`, and `place_id`, which is
  PTV's stop number and is absent for an address.
- `plan.other_departures[]` holds what goes there after the trips in `options`, soonest first, in
  the same form. With `--arrive-by` it holds the ones before them, latest first. Together they
  make six trips, or as many as `--limit` says, and `--choice` counts on from `options` into
  this list. Trips that have left already aren't in either, unless the time to be there by has
  passed too. Every change in it leaves at least 2 minutes to spare. A service that goes all the
  way is listed even when a faster one overtakes it. It is absent when nothing else goes there
  and when there is a `replacement_bus`.
- `plan` leg times are the timetable's. The exception is the walk to a first service that is
  running early: it and the trip's `depart` are that much sooner. `estimated_depart`,
  `estimated_arrive` and `delay_seconds` appear when a live feed has the trip, or when you stay
  on board from one that is late. `replaced:true` means PTV says that buses or coaches run instead of the
  train and the timetable doesn't have them yet, so the leg's times are the train's.
- `plan.replacement_bus` appears when buses suddenly replace trains and nothing in `options` gets
  there as soon as those trains would have. PTV gives the buses no times. The rider takes them from
  `from` to `to`, `legs[]` is the way to `from`, and `then[]` is what to take afterwards, without
  times. `disruption_id` is the notice, which is in `disruptions` too, and `extra_minutes` is how
  much longer PTV says to allow. When nothing else goes there, `options` and the top-level `legs`
  are empty, and `depart` and `arrive` repeat the time asked about.
- `plan.disruptions` and a leg's `disruption_ids` hold only notices that apply while the
  rider is on board.
- `plan` pickup/drop-off policies use GTFS values: `0` regular, `1` forbidden,
  `2` phone agency, and `3` coordinate with driver. Values 2/3 are considered
  only with `--allow-conditional`, and affected legs set `conditional:true`.
- `stay_onboard:true` is emitted only for a resolved GTFS type-4 linked-trip
  continuation. Equal `block_id` values alone never set it; type 5 prohibits it.
- `plan.warnings` records optional disruption/freshness degradation and
  conditional-service notices. Those warnings are also sent to stderr so a
  human notices them without parsing JSON. `vehicle.warnings` explains lookup
  limits and enrichment failures without changing a not-found or stale result
  into an API success claim.

The documents in `tests/__snapshots__` hold the JSON of every command, and
`tests/test_documents.py` compares them word for word. Every test also checks
that warnings can't corrupt JSON on stdout, that text and times follow the rules
above, and that keys are absent.
