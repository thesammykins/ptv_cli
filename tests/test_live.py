"""Live times, vehicles and disruptions."""

import datetime as dt

import pytest

import world
from conftest import TODAY

GWY_0800, GWY_0820, GWY_0840 = (f"02-GWY--1-D-08{m}" for m in ("00", "20", "40"))
DOWN = ["11212", "11301", "11401", "11501"]


def board(r):
    """Each departure as (planned, expected, line), with times in minutes past eight."""
    minute = lambda t: None if not t else (dt.datetime.fromisoformat(t) - dt.datetime.fromisoformat("2026-12-24T08:00:00+11:00")).total_seconds() / 60
    return [(minute(d["scheduled_departure_utc"]), minute(d.get("estimated_departure_utc")), d["route_label"]) for d in r.json["departures"]]


def test_next_without_a_key(ptv):
    r = ptv("next", "Flinders Street", "--limit", "3", "--json")
    assert board(r) == [(15, None, "Belgrave"), (20, None, "Glen Waverley"), (40, None, "Glen Waverley")]
    assert r.json["data_source"] == "gtfs_static" and "ptv auth opendata login" in r.err


def test_next_follows_the_live_feed(live):
    feed = live.site.live
    feed.trip("metro", GWY_0800, TODAY, [(1, "11212", None, 300)])
    feed.trip("metro", GWY_0820, TODAY, [(1, "11212", None, 240)])
    feed.trip("metro", "02-BEG--1-D-0815", TODAY, state=3)
    r = live("next", "Flinders Street", "--limit", "4", "--json")
    # The 08:00 still hasn't gone, and the 08:15 was cancelled.
    assert board(r) == [(0, 5, "Glen Waverley"), (20, 24, "Glen Waverley"), (40, None, "Glen Waverley"), (45, None, "Belgrave")]
    assert "opendata_realtime" in r.json["data_source"]
    assert "+4 min late" in live("next", "Flinders Street").out


def test_next_drops_a_train_that_left_early(live):
    live.at(8, 19)
    live.site.live.trip("metro", GWY_0820, TODAY, [(1, "11212", None, -120)])
    assert board(live("next", "Flinders Street", "--limit", "1", "--json")) == [(40, None, "Glen Waverley")]


def test_yesterdays_trains_run_past_midnight(live):
    live.at(0, 10, TODAY + dt.timedelta(1))
    live.site.live.trip("metro", "02-GWY--1-D-2420", TODAY, [(1, "11212", None, 60)])
    first = live("next", "Flinders Street", "--limit", "2", "--json").json["departures"]
    assert [(d["service_date"], d["scheduled_departure_utc"], d.get("delay_seconds")) for d in first] == [("20261224", "2026-12-24T13:15:00Z", None), ("20261224", "2026-12-24T13:20:00Z", 60)]


@pytest.mark.parametrize("minute, due", [(9, []), (10, ["2026-12-24T05:10:00+11:00"])])
def test_next_looks_two_hours_ahead(ptv, minute, due):
    # The first train leaves at 05:10.
    page = ptv.at(3, minute)("next", "Glen Waverley Station", "--mode", "train", "--json").json
    assert [d["scheduled_departure"] for d in page["departures"]] == due


def test_next_sees_tomorrows_first_services_before_midnight(ptv):
    # The 05:12 bus leaves at 00:20 instead, which belongs to the next day's timetable.
    def early(mode, files):
        for due, now in (("05:12:00", "00:20:00"), ("05:17:00", "00:25:00")):
            files["stop_times.txt"] = files["stop_times.txt"].replace(f'"26-600--1-S-0512","{due}","{due}"', f'"26-600--1-S-0512","{now}","{now}"')

    ptv.site.feed = world.timetable(early)
    ptv.at(23, 30)("gtfs", "update")
    page = ptv("next", "Church St/Bay St", "--json").json
    assert [(d["scheduled_departure"][8:16], d["service_date"]) for d in page["departures"]] == [("24T23:42", "20261224"), ("25T00:12", "20261224"), ("25T00:20", "20261225"), ("25T00:42", "20261224")]


def test_a_delay_lasts_until_the_feed_says_otherwise(live):
    live.site.live.trip("metro", GWY_0820, TODAY, [(1, "11212", None, 120), (3, "11401", 300, 360)])
    stops = live("track", f"2:{GWY_0820}", "--json").json["stops"]
    assert [s["delay_seconds"] for s in stops] == [120, 120, 360, 360]
    assert [s["estimated_time"][11:19] for s in stops] == ["08:22:00", "08:27:00", "08:44:00", "08:58:00"]


def test_a_skipped_stop(live):
    live.site.live.trip("metro", GWY_0820, TODAY, [(1, "11212", None, 120), (2, "11301", "skip", "skip")])
    stops = live("track", f"2:{GWY_0820}", "--json").json["stops"]
    assert [(s["service_status"], s.get("delay_seconds")) for s in stops] == [("+2 min late", 120), ("skipped", None), ("+2 min late", 120), ("+2 min late", 120)]
    ptv_next = live("next", "Richmond Station", "--route", "Glen Waverley", "--json").json["departures"]
    assert "skipped" not in [d["service_status"] for d in ptv_next if d.get("estimated_departure_utc")]


def test_vline_can_name_the_station_or_another_platform(live):
    trip = "01-BAT--1-U-0818"
    live.site.live.trip("vline", trip, TODAY, [(1, "vic:rail:WED", None, 180), (3, "26524", 600, None)])
    assert [s.get("delay_seconds") for s in live("track", f"1:{trip}", "--json").json["stops"]] == [180, 180, 600]


@pytest.mark.parametrize("change, delays", [
    # An update says which stop it's about by its place in the trip, its ID or both.
    (lambda call: call.ClearField("stop_id"), [None, 120, 120, 120]),
    (lambda call: call.ClearField("stop_sequence"), [None, 120, 120, 120]),
    (lambda call: (call.ClearField("stop_id"), call.ClearField("stop_sequence")), [None] * 4),
    (lambda call: setattr(call, "stop_id", "11401"), [None] * 4),
    # It can give a time, a delay or both. When those disagree the time counts.
    (lambda call: call.departure.ClearField("time"), [None, 120, 120, 120]),
    (lambda call: call.departure.ClearField("delay"), [None, 120, 120, 120]),
    (lambda call: setattr(call.departure, "delay", 999), [None, 120, 120, 120]),
    # The feed can also say that it doesn't know.
    (lambda call: setattr(call, "schedule_relationship", 2), [None] * 4),
])
def test_what_an_update_can_leave_out(live, change, delays):
    live.site.live.trip("metro", GWY_0820, TODAY, [(2, "11301", None, 120)])
    change(live.site.live.trips["metro"][0].stop_time_update[0])
    assert [s.get("delay_seconds") for s in live("track", f"2:{GWY_0820}", "--json").json["stops"]] == delays


def test_an_update_for_another_day_is_ignored(live):
    live.site.live.trip("metro", GWY_0820, TODAY - dt.timedelta(1), [(1, "11212", None, 900)])
    r = live("track", f"2:{GWY_0820}", "--json")
    assert r.json["realtime"]["state"] == "unknown" and all(s.get("delay_seconds") is None for s in r.json["stops"])


def test_track_shows_the_vehicle(live):
    live.site.live.trip("metro", GWY_0800, TODAY, [(2, "11301", 0, 0)])
    live.site.live.vehicle("metro", GWY_0800, TODAY, "107M-108M", -37.82, 144.98)
    r = live("track", f"2:{GWY_0800}", "--json")
    assert (r.json["vehicle"]["label"], r.json["vehicle"]["latitude"], r.json["vehicle"]["longitude"]) == ("107M-108M", -37.82, 144.98)


def test_a_vehicle_that_is_nowhere(live):
    live.site.live.trip("metro", GWY_0800, TODAY)
    live.site.live.vehicle("metro", GWY_0800, TODAY, "107M-108M", float("nan"), float("inf"))
    vehicle = live("track", f"2:{GWY_0800}", "--json").json["vehicle"]
    assert vehicle["label"] == "107M-108M" and "latitude" not in vehicle and "longitude" not in vehicle


def test_timetable_overlay(live):
    live.site.live.trip("metro", GWY_0820, TODAY, [(1, "11212", None, 240)])
    live.site.live.trip("metro", GWY_0840, TODAY, state=3)
    rows = {d["trip_id"]: d for d in live("timetable", "Flinders Street", "--json").json["departures"]}
    late, gone = rows[f"2:{GWY_0820}"], rows[f"2:{GWY_0840}"]
    assert (late["delay_seconds"], late["estimated_departure_time"]) == (240, "2026-12-24T08:24:00+11:00")
    assert gone["schedule_relationship"] == "CANCELED" and "estimated_departure_time" not in gone


@pytest.mark.parametrize("age, state", [(5, "current"), (90, "current"), (91, "stale"), (-31, "future")])
def test_how_old_the_feed_is(live, age, state):
    live.site.live.age = age
    r = live("next", "Flinders Street", "--json")
    assert r.json["freshness"]["opendata_realtime"]["state"] == state


def test_one_feed_down_leaves_the_timetable(live):
    live.site.live.down = {"metro"}
    r = live("next", "Flinders Street", "--limit", "1", "--json")
    assert board(r) == [(15, None, "Belgrave")] and "isn't working (error 503)" in r.err and r.json["warnings"]


def test_a_refused_key_is_never_repeated(live):
    live.env["PTV_OPENDATA_KEY_ID"] = "wrong-key-7d793037a0760186"
    r = live("next", "Flinders Street", "--json")
    assert "didn't accept the Open Data key" in r.err and "7d793037" not in r.err + r.out


@pytest.mark.parametrize("body", [b"", b"<html>down</html>", b"\x0a\xff\xff\xff\xff\x0f", b"\x0a\x04\x0a\x022"])
def test_a_damaged_feed_leaves_the_timetable(live, body):
    live.site.answer = lambda path: (200, {}, body) if "trip-updates" in path else None
    r = live("next", "Flinders Street", "--limit", "1", "--json")
    assert board(r) == [(15, None, "Belgrave")] and "didn't make sense" in r.err


def test_each_feed_is_asked_once(live):
    live("track", f"2:{GWY_0800}")
    live("next", "Flinders Street")
    asked = [path for _, path, _ in live.site.asked if path.startswith("/realtime")]
    assert sorted(asked) == ["/realtime/v1/metro/trip-updates"] * 2 + ["/realtime/v1/metro/vehicle-positions"]


def test_the_api_adds_platforms_and_disruptions(live):
    api = live.site.api
    api.notice(501, "metro_train", "Belgrave Line: Works", "Planned Works", [2])
    # Platform 7 is a change: the timetable says 2.
    api.board = [(2, "Belgrave", 13, 0, "7", [501])]
    r = live("next", "Flinders Street", "--limit", "2", "--json")
    first, second = r.json["departures"]
    assert (first["platform_number"], first["ptv_route_id"], first["disruption_ids"]) == ("7", 2, [501])
    assert (second["platform_number"], second["disruption_ids"]) == ("1", [])
    assert r.json["disruptions"]["501"]["title"] == "Belgrave Line: Works"
    assert [d["route_label"] for d in live("next", "Flinders Street", "--platform", "7", "--json").json["departures"]] == ["Belgrave"]


def test_disruptions(live):
    api, feed = live.site.api, live.site.live
    api.notice(501, "metro_train", "Belgrave Line:  Buses replace trains", "Planned Works", [2])
    api.notice(502, "metro_bus", "Route 753: Detour", "Planned Diversion", [13270])
    feed.alert("tram", "Route 78: Delays", routes=["vic-03-78"])
    page = live("disruptions", "--json").json["disruptions"]
    titles = {mode: [d["title"] for d in all] for mode, all in page.items() if all}
    assert titles == {"Train": ["Belgrave Line: Buses replace trains"], "Bus": ["Route 753: Detour"], "Tram": ["Route 78: Delays"]}
    only = live("disruptions", "--route", "753", "--json").json["disruptions"]
    assert [d["disruption_id"] for all in only.values() for d in all] == [502]
    assert "Route 78" not in live("disruptions", "--mode", "train").out


def test_vehicle(live):
    live.site.live.vehicle("metro", GWY_0800, TODAY, "100M-200M", -37.82, 144.98)
    r = live("vehicle", "100M", "--stop", "Flinders Street", "--json")
    assert (r.json["matched_by"], r.json["ptv_vehicle_descriptor_id"], r.json["destination"]) == ("stop_departure.vehicle_descriptor.id", "100M-200M", "City")
    assert r.json["gtfs_realtime"]["public_label"] == "100M-200M"
    assert "not found" in live("vehicle", "999Z", "--stop", "Flinders Street", "--json", code=1).err
    # A number can be a stop of any mode, and PTV has no page for the modes that it isn't.
    assert live("vehicle", "100M", "--stop", "1071", "--json").json["ptv_vehicle_descriptor_id"] == "100M-200M"
    live.site.api.board = [(940, "Balaclava", 3, None, None, [])]
    assert live("vehicle", "100M", "--stop", "1071", "--json").json["mode"] == "Tram"


def test_a_vehicle_on_a_line(live):
    """A number can be a carriage of a train on the line, or a run. A run of another line isn't what was seen."""
    found = lambda *args, code=0: (lambda j: (j["matched_by"], j.get("run_ref")))(live("vehicle", *args, "--json", code=code).json)
    belgrave = live("train", "lines", "--json").json["routes"]
    [number] = [r["route_id"] for r in belgrave if r["route_name"] == "Belgrave"]
    assert found("200M", "--route", "Belgrave") == ("vehicle_descriptor.id", f"{number}00")
    assert found(f"{number}07") == ("run_ref", f"{number}07")
    assert found(f"{number}07", "--route", "Belgrave") == ("run_ref", f"{number}07")
    assert found(f"{number}07", "--route", "Glen Waverley", code=1) == ("none", None)


@pytest.mark.parametrize("network, trip, number, asked, mode, route, towards, stop", [
    ("metro", GWY_0800, "9069M-9969M", "9969m", (0, "Train"), "Glen Waverley", "Glen Waverley", "Richmond Station"),
    ("tram", "03-78--1-S-0753", "169", "169", (1, "Tram"), "78 North Richmond - Balaclava", "Balaclava", None),
    ("bus", "21-753--1-E-0749", "BS11XY", "bs11xy", (2, "Bus"), "753 Glen Waverley - Bayswater", "Bayswater Station", "Scoresby Rd/Ferntree Gully Rd"),
    ("vline", "01-BAT--1-D-0716", "V1274", "V1274", (3, "V/Line"), "Ballarat - Melbourne", "Wendouree", "Ballarat Railway Station"),
])
def test_a_vehicle_by_its_number(live, network, trip, number, asked, mode, route, towards, stop):
    """The live feeds know every number, so nobody has to say where the vehicle is."""
    live.site.live.vehicle(network, trip, TODAY, number, -37.82, 144.98)
    r = live("vehicle", asked, "--json").json
    assert ((r["route_type"], r["mode"]), r["public_label"], r["route"], r["destination"]) == (mode, number, route, towards)
    assert (r["matched_by"], r["gtfs_realtime"]["position"]["latitude"]) == ("gtfs_realtime.public_label", -37.82)
    assert r.get("next_stop", {}).get("stop_name") == stop
    assert not [path for _, path, _ in live.site.asked if path.startswith("/v3")]


@pytest.mark.parametrize("asked", ["V1274", "1274", "1174", "V1374", "v1574"])
def test_any_carriage_of_a_vline_train(live, asked):
    live.site.live.vehicle("vline", "01-BAT--1-D-0716", TODAY, "V1274", -37.7, 144.2)
    assert live("vehicle", asked, "--json").json["public_label"] == "V1274"


@pytest.mark.parametrize("asked", ["1275", "2274", "1474", "V"])
def test_a_carriage_of_another_vline_train(live, asked):
    live.site.live.vehicle("vline", "01-BAT--1-D-0716", TODAY, "V1274", -37.7, 144.2)
    assert live("vehicle", asked, "--json", code=1).json["matched_by"] == "none"


def test_a_tram_and_a_train_with_one_number(live):
    live.site.live.vehicle("vline", "01-BAT--1-D-0716", TODAY, "V2111", -37.7, 144.2)
    live.site.live.vehicle("tram", "03-78--1-S-0753", TODAY, "2111", -37.82, 144.99)
    r = live("vehicle", "2111", "--json")
    assert r.json["mode"] == "Tram" and "V2111 on V/Line train fits that number too" in r.err
    assert live("vehicle", "V2111", "--json").json["mode"] == "V/Line"


def test_a_vehicle_with_only_the_open_data_key(live):
    for name in [n for n in live.env if n.startswith("PTV_TIMETABLE")]:
        del live.env[name]
    live.site.live.vehicle("bus", "21-753--1-E-0749", TODAY, "BS11XY", -37.88, 145.2)
    assert live("vehicle", "BS11XY", "--json").json["mode"] == "Bus"
    assert "no live feed has a vehicle with this number now" in live("vehicle", "BS99ZZ", code=1).err


def test_a_vehicle_whose_trip_the_timetable_doesnt_have(live):
    live.site.live.vehicle("bus", "some-trip", TODAY, "BS11XY", -37.88, 145.2)
    r = live("vehicle", "BS11XY", "--json")
    assert r.json["gtfs_realtime"]["trip_id"] == "some-trip" and "route" not in r.json and "the timetable doesn't have its trip" in r.err


@pytest.mark.parametrize("next_trip", ["21-753--1-E-0819", "21-753--1-E-0749"])
def test_a_bus_listed_on_two_trips(live, next_trip):
    """It's still there on the trip before, and sometimes already on the next."""
    live.at(8, 2)
    for trip, start in (("21-753--1-E-0719", "07:19:00"), ("21-753--1-E-0749", "07:49:00"), ("21-753--1-E-0819", "08:19:00")):
        if trip != next_trip or trip == "21-753--1-E-0819":
            live.site.live.vehicle("bus", trip, TODAY, "BS11XY", -37.88, 145.2, start)
    on = live("vehicle", "BS11XY", "--json").json["gtfs_realtime"]["trip_id"]
    assert on == ("21-753--1-E-0749" if next_trip.endswith("0819") else "21-753--1-E-0719")


EXTRA = "vic:21753:_:H:aus._753_21-753--1-Sun1-7_20261224"


def test_a_bus_that_only_the_live_feed_has(live):
    """On some days PTV's timetable leaves out most of a line's buses, and the feed says they were added."""
    live.site.live.extra("bus", EXTRA, TODAY, [("5001", 8 * 60 + 9, 120), ("5002", 8 * 60 + 33, 120)])
    [first, second, *_] = live("next", "Glen Waverley Station/Railway Pde", "--route", "753", "--json").json["departures"]
    assert (first["trip_id"], first["towards"], first["schedule_relationship"], first["delay_seconds"]) == (f"4:{EXTRA}", "Bayswater Station", "ADDED", 120)
    assert first["scheduled_departure"] == "2026-12-24T08:09:00+11:00" and second["trip_id"] == "4:21-753--1-E-0819"
    assert f"4:{EXTRA}" in [d["trip_id"] for d in live("timetable", "Glen Waverley Station/Railway Pde", "--json").json["departures"]]
    assert [s["stop_name"] for s in live("track", f"4:{EXTRA}", "--json").json["stops"]] == ["Glen Waverley Station/Railway Pde", "Scoresby Rd/Ferntree Gully Rd"]
    live.site.live.vehicle("bus", EXTRA, TODAY, "BS11XY", -37.88, 145.2)
    assert live("vehicle", "BS11XY", "--json").json["next_stop"]["estimated_departure_utc"] == "2026-12-23T21:11:00Z"


def test_an_extra_bus_beside_a_timetabled_one(live):
    """Two buses can leave together. The feed names the one in the timetable as well."""
    live.site.live.trip("bus", "21-753--1-E-0819", TODAY, [(1, "5001", None, 60)])
    live.site.live.extra("bus", EXTRA, TODAY, [("5001", 8 * 60 + 19, 180), ("5002", 8 * 60 + 43, 180)])
    page = live("next", "Glen Waverley Station/Railway Pde", "--route", "753", "--json").json["departures"]
    assert [(d["trip_id"], d["delay_seconds"]) for d in page[:2]] == [("4:21-753--1-E-0819", 60), (f"4:{EXTRA}", 180)]


def test_a_stop_that_an_extra_train_skips(live):
    extra = "vic:02GWY:_:H:vpt._Glen Waverley_7001_20261224"
    live.site.live.extra("metro", extra, TODAY, [("11212", 8 * 60 + 5, 0), ("11301", 8 * 60 + 9, "skip"), ("vic:rail:EML", 8 * 60 + 23, 60), ("11501", 8 * 60 + 37, 60)], route="vic-02-GWY")
    r = live("track", f"2:{extra}", "--json").json
    # The feed named the station, and riders wait on a platform.
    assert [(s["stop_id"], s["delay_seconds"]) for s in r["stops"]] == [("2:11212", 0), ("2:11401", 60), ("2:11501", 60)]


@pytest.mark.parametrize("change", [
    lambda u: setattr(u.trip, "schedule_relationship", 0),
    lambda u: setattr(u.trip, "schedule_relationship", 3),
    lambda u: setattr(u.trip, "start_date", "20280101"),
    lambda u: setattr(u.trip, "start_date", "today"),
    lambda u: setattr(u.trip, "trip_id", "vic:21999:_:H:aus._999_21-999--1-Sun1-7_20261224"),
    lambda u: setattr(u.stop_time_update[1], "stop_id", "nowhere"),
    lambda u: setattr(u.stop_time_update[0], "stop_sequence", 4),
    lambda u: u.stop_time_update[1].ClearField("departure") or u.stop_time_update[1].ClearField("arrival"),
    lambda u: u.stop_time_update.pop(),
    lambda u: setattr(u.stop_time_update[1].departure, "time", 2**40),
])
def test_an_extra_bus_that_makes_no_sense(live, change):
    live.site.live.extra("bus", EXTRA, TODAY, [("5001", 8 * 60 + 9, 120), ("5002", 8 * 60 + 33, 120)])
    change(live.site.live.trips["bus"][0])
    page = live("next", "Glen Waverley Station/Railway Pde", "--route", "753", "--json").json["departures"]
    assert page[0]["trip_id"] == "4:21-753--1-E-0819"


def renamed(live, network, trip, name, start):
    for u in [x.trip for x in live.site.live.trips[network] + live.site.live.vehicles[network] if x.trip.trip_id == trip]:
        u.trip_id, u.start_time = name, start


@pytest.mark.parametrize("network, stop, trip, name, start", [
    # V/Line changes its names with every timetable, so last week's timetable has none of today's.
    ("vline", "Southern Cross Railway Station", "01-BAT--1-D-0816", "01-BAT--2-D-0816", "08:16:00"),
    ("bus", "Glen Waverley Station/Railway Pde", "21-753--1-E-0819", "vic:21753:_:H:aus._753_21-753--1-E-000819_20261224", "08:19:00"),
])
def test_a_trip_with_a_name_the_timetable_doesnt_have(live, network, stop, trip, name, start):
    live.site.live.trip(network, trip, TODAY, [(1, {"vline": "20043", "bus": "5001"}[network], None, 300)])
    live.site.live.vehicle(network, trip, TODAY, "V1274", -37.7, 144.2)
    route = live.site.live.trips[network][0].trip.route_id = {"vline": "vic-01-BAT", "bus": ""}[network]
    live.site.live.vehicles[network][0].trip.route_id = route
    renamed(live, network, trip, name, start)
    page = live("next", stop, "--json").json["departures"]
    assert [d["delay_seconds"] for d in page if d["trip_id"].endswith(trip)] == [300]
    assert live("track", f"{1 if network == 'vline' else 4}:{trip}", "--json").json["vehicle"]["label"] == "V1274"
    assert live("vehicle", "V1274", "--json").json["next_stop"]["departure_sequence"] == 1


def test_a_name_that_could_be_two_trips(live):
    """Without knowing which trip a feed means, the timetable's own times are the best there are."""
    live.site.live.trip("bus", "21-753--1-E-0819", TODAY, [(1, "5001", None, 300)])
    renamed(live, "bus", "21-753--1-E-0819", "other", "08:19:00")
    live.site.live.trips["bus"][0].trip.route_id = "vic-04-693"
    assert "delay_seconds" not in live("next", "Glen Waverley Station/Railway Pde", "--route", "753", "--json").json["departures"][0]


@pytest.mark.parametrize("name", ["931M", "932m", "931M-932M"])
def test_a_carriage_of_a_train(live, name):
    live.site.live.vehicle("metro", GWY_0800, TODAY, "931M-932M", -37.82, 144.98)
    r = live("vehicle", name, "--json").json
    assert (r["matched_by"], r["public_label"], r["gtfs_realtime"]["trip_id"]) == ("gtfs_realtime.public_label", "931M-932M", GWY_0800)
    assert live("vehicle", "31M", "--json", code=1).json["matched_by"] == "none"


def test_the_newest_position_wins(live):
    feed = live.site.live
    for seconds_ago in (30, 60, 5):
        feed.vehicle("metro", f"trip-{seconds_ago}", TODAY, "931M-932M", -37.82, 144.98)
        feed.vehicles["metro"][-1].timestamp = feed.now - seconds_ago
    assert live("vehicle", "931M", "--json").json["gtfs_realtime"]["trip_id"] == "trip-5"


def test_gtfs_realtime(live):
    live.site.live.trip("metro", GWY_0800, TODAY)
    [row] = live("gtfs", "realtime", "metro-trip-updates", "--json").json["feeds"]
    assert (row["ok"], row["entity_count"], row["trip_update_count"], row["incrementality"]) == (True, 1, 1, "full_dataset")
    assert len(live("gtfs", "realtime", "--all", "--json").json["feeds"]) == 10
    assert "metro-nope" in live("gtfs", "realtime", "metro-nope", code=1).err


def test_validate_realtime(live):
    live.site.live.trip("metro", GWY_0800, TODAY)
    live.site.live.trip("tram", "03-78--1-S-0808", TODAY)
    assert live("gtfs", "validate-realtime", "--json").json["match_rate"] == 1
    # The timetable has no such trip, and nothing runs on 1 February.
    live.site.live.trips["metro"][0].trip.trip_id = "02-GWY--99-D-0800"
    live.site.live.trip("metro", GWY_0820, dt.date(2027, 2, 1))
    r = live("gtfs", "validate-realtime", "--json")
    assert (r.json["matched_updates"], len(r.json["unmatched_trip_ids"])) == (0, 2) and "95%" in r.err
