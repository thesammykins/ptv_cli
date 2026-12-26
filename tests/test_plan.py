"""Trips from one place to another. Expected times are worked out from `world.LINES`."""

import datetime as dt
import io
import zipfile

import pytest

import world
from conftest import TODAY

GWY, FSS, RMD, BEG = "Glen Waverley Station", "Flinders Street Station", "Richmond Station", "Belgrave Station"
BUSES = ("Glen Waverley Station/Railway Pde", "Belgrave Station/Belgrave-Gembrook Rd")


def told(option):
    """A trip as its rides, such as `08:10 Glen Waverley 08:37`."""
    return [f"{leg['depart'][11:16]} {leg['route_short_name']} {leg['arrive'][11:16]}" for leg in option["legs"] if not leg["walk"]]


def trips(r):
    return [told(o) for o in r.json["options"]]


def others(r):
    return [told(o) for o in r.json.get("other_departures", [])]


def to_richmond(*times):
    """Glen Waverley trains by when they leave. They take 27 minutes."""
    return [[f"{t} Glen Waverley {(dt.datetime.strptime(t, '%H:%M') + dt.timedelta(minutes=27)):%H:%M}"] for t in times]


@pytest.fixture
def plan(ptv):
    return lambda *a, **k: ptv("plan", "--no-disruptions", "--json", *a, **k)


@pytest.fixture
def news(live):
    return lambda *a, **k: live("plan", "--json", *a, **k)


def test_leaving_now(plan):
    page = plan(GWY, RMD).json
    assert told(page) == ["08:10 Glen Waverley 08:37"]
    assert (page["depart"], page["arrive"], page["transfers"]) == ("2026-12-24T08:10:00+11:00", "2026-12-24T08:37:00+11:00", 0)
    assert (page["from"]["name"], page["from"]["place_id"], page["to"]["suburb"]) == (GWY, "1078", "Richmond")
    assert page["legs"][-1]["platform"] == "1" and page["legs"] == page["options"][0]["legs"]


@pytest.mark.parametrize("args, ride", [
    (["--depart", "08:10"], "08:10 Glen Waverley 08:37"),
    (["--depart", "08:11"], "08:30 Glen Waverley 08:57"),
    (["--depart", "8:11pm"], "20:30 Glen Waverley 20:57"),
    (["--depart", "8:11am"], "08:30 Glen Waverley 08:57"),
    (["--depart", "2026-12-25 23:55"], "00:10 Glen Waverley 00:37"),
    (["--depart", "2026-12-24T08:11:00+11:00"], "08:30 Glen Waverley 08:57"),
    (["--depart", "2026-12-24T07:41:00+10:30"], "08:30 Glen Waverley 08:57"),
    (["--arrive-by", "08:57"], "08:30 Glen Waverley 08:57"),
    (["--arrive-by", "08:56"], "08:10 Glen Waverley 08:37"),
    (["--arrive-by", "09:00", "--date", "2026-12-26"], "08:30 Glen Waverley 08:57"),
])
def test_when(plan, args, ride):
    assert told(plan(GWY, RMD, *args).json) == [ride]


@pytest.mark.parametrize("args, why", [
    (["--depart", "08:00", "--arrive-by", "09:00"], "only one of"), (["--date", "2026-12-25"], "needs a time"), (["--depart", "25:00"], "25:00"), (["--depart", "2026-12-24 8.30"], "8.30"),
    (["--depart", "2027-06-01 08:00"], "2026-09-01 to 2027-04-30"), (["--choice", "9"], "from 1 to 6"), (["--choice", "0"], "from 1 to 6"), (["--choice", "2", "--limit", "1"], "one trip"), (["--depart", "2026-12-24T24:00:00+11:00"], "24:00"), (["--depart", ":30"], ":30"), (["--depart", "8:5"], "8:5"),
])
def test_bad_times(plan, args, why):
    r = plan(GWY, RMD, *args, code=1)
    assert why in r.err and r.out == ""


def test_changing(plan):
    # No bus goes there directly in the evening. The trains leave 3 minutes to change at Flinders Street.
    page = plan(*BUSES, "--depart", "18:02").json
    assert told(page) == ["18:10 Glen Waverley 18:42", "18:45 Belgrave 19:42"] and page["transfers"] == 1


def test_walking_between_rides(plan):
    page = plan("Scoresby Rd/Ferntree Gully Rd", RMD).json
    # The bus gets in at 08:43, 65 metres from the station.
    assert told(page) == ["08:14 693 08:43", "09:05 Belgrave 09:55"] and [leg["walk"] for leg in page["legs"]] == [False, True, False]


def test_staying_on_board(plan, ptv):
    # The 08:05 from Belgrave turns into the 09:00 to Glen Waverley.
    page = plan(BEG, GWY).json
    assert told(page) == ["08:05 Belgrave 09:00", "09:00 Glen Waverley 09:32"]
    assert page["transfers"] == 0 and [leg.get("stay_onboard") for leg in page["legs"] if not leg["walk"]] == [None, True]
    # Staying on isn't a change, so only the one after it has to leave enough time: 17 minutes for the 09:49 bus.
    out = ptv("plan", "--no-disruptions", BEG, "Scoresby Rd/Ferntree Gully Rd").out
    assert "Stay on at Flinders Street" in out and "753 bus" in out and "to spare" not in out


@pytest.mark.parametrize("asked, depart, arrive", [
    ("2027-04-03 23:55", "2027-04-04T00:10:00+11:00", "2027-04-04T00:37:00+11:00"),
    ("2027-04-04 02:30", "2027-04-04T05:10:00+10:00", "2027-04-04T05:37:00+10:00"),
    ("2026-10-04 02:30", "2026-10-04T05:10:00+11:00", "2026-10-04T05:37:00+11:00"),
    ("2027-01-31 23:55", "2027-02-01T00:10:00+11:00", "2027-02-01T00:37:00+11:00"),
    ("2027-02-01 09:00", "2027-02-02T05:10:00+11:00", "2027-02-02T05:37:00+11:00"),
])
def test_odd_nights(plan, asked, depart, arrive):
    page = plan(GWY, RMD, "--depart", asked).json
    assert (page["depart"], page["arrive"]) == (depart, arrive)


def test_stops_where_you_phone_ahead(plan):
    ends = (BUSES[0], "Jells Rd/Wellington Rd")
    assert "no trip" in plan(*ends, code=1).err
    r = plan(*ends, "--allow-conditional")
    assert told(r.json) == ["08:30 Telebus 1 08:42"] and "phone ahead" in r.err
    [ride] = [leg for leg in r.json["legs"] if not leg["walk"]]
    assert (ride["conditional"], ride["pickup_policy"]) == (True, 2)


def test_nowhere_to_go(ptv):
    assert "already at" in ptv("plan", GWY, GWY).out
    page = ptv("plan", GWY, GWY, "--json").json
    assert (page["options"], page["legs"], page["transfers"]) == ([], [], 0)
    assert "say where" in ptv("plan", "", GWY, code=1).err


def test_an_ambiguous_name_is_a_question_and_not_a_guess(plan):
    r = plan("Church St", FSS, code=1)
    assert "could be 5 places" in r.err and "Add the suburb" in r.err
    assert plan("Church St Abbotsford", "Church St Cremorne").json["from"]["place_id"] == "2315"


def test_an_address(ptv):
    site = ptv.site
    site.addresses["1 swanston street"] = {"display_name": "1, Swanston Street, Melbourne, City of Melbourne, Victoria, 3000, Australia", "lat": "-37.8176", "lon": "144.9675"}
    asked = lambda: [q["q"] for _, path, q in site.asked if path == "/search"]
    r = ptv("plan", "1 Swanston  Street", GWY, "--json")
    assert r.json["from"] == {"name": "1 Swanston Street, Melbourne", "lat": -37.8176, "lon": 144.9675} and r.json["legs"][0]["walk"]
    assert "asking" in r.err and asked() == [["1 Swanston Street"]]
    # The second time it's already known.
    assert ptv("plan", "1 swanston street", GWY, "--json").json["legs"] == r.json["legs"] and len(asked()) == 1
    assert "no stop or address" in ptv("plan", "1 Nowhere Rd", GWY, code=1).err
    assert "no stop called" in ptv("plan", "2 Nowhere Rd", GWY, "--no-geocode", code=1).err and len(asked()) == 2


def test_a_stop_name_never_leaves_the_computer(ptv):
    ptv("plan", RMD, "Nowhere at all", code=1)
    ptv("plan", RMD, GWY)
    assert [q["q"] for _, path, q in ptv.site.asked if path == "/search"] == [["Nowhere at all"]]


def test_coordinates(plan):
    page = plan("--", "-37.8795,145.1621", "-37.8240,144.9902").json
    assert told(page) == ["08:10 Glen Waverley 08:37"] and "place_id" not in page["from"]
    assert "no stop within 1000 metres" in plan("--", "-36.0,146.0", RMD, code=1).err


def test_the_last_walk_is_one_step(ptv):
    # 330 metres south of the station.
    out = ptv("plan", "--no-disruptions", "--", GWY, "-37.8270,144.9902").out
    assert [line.split()[0] for line in out.splitlines() if "alk" in line] == ["08:37"]


def test_live_delays(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 180), (3, "11302", 240, 240)])
    r = news(GWY, RMD)
    [ride] = [leg for leg in r.json["legs"] if not leg["walk"]]
    assert (ride["delay_seconds"], ride["estimated_depart"][11:16], ride["estimated_arrive"][11:16], ride["depart"][11:16]) == (180, "08:13", "08:41", "08:10")
    assert "3 min late" in live("plan", GWY, RMD).out


def test_a_first_train_that_is_early(live, news):
    """It's no use walking to the station for a train that has gone."""
    walk = ("-37.8815,145.1660", RMD)  # 7 minutes from the platform
    first = lambda r: [(leg["depart"][11:16], leg["arrive"][11:16]) for leg in r.json["options"][0]["legs"][:2]]
    [setting_out, train] = first(news(*walk, "--depart", "08:20"))
    minutes = (dt.datetime.strptime(train[0], "%H:%M") - dt.datetime.strptime(setting_out[0], "%H:%M")).seconds // 60
    assert train == ("08:30", "08:57") and minutes < 10
    live.site.live.trip("metro", "02-GWY--1-U-0830", TODAY, [(1, "11501", None, -120)])
    r = news(*walk, "--depart", "08:20")
    [sooner, train] = first(r)
    assert train == ("08:30", "08:57") and r.json["depart"][11:16] == sooner[0]
    assert dt.datetime.strptime(setting_out[0], "%H:%M") - dt.datetime.strptime(sooner[0], "%H:%M") == dt.timedelta(minutes=2)
    # Leaving any later than that misses it.
    r = news(*walk, "--depart", setting_out[0])
    assert first(r)[1] == ("08:50", "09:17") and "The 08:30 train is leaving early, so you'd miss it." in r.err


def test_a_cancelled_train(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, state=3)
    r = news(GWY, RMD)
    assert told(r.json) == ["08:30 Glen Waverley 08:57"] and "The 08:10 trip won't make it. Its 08:10 train is cancelled." in r.err
    # Leaving a few hours later, the live feed has nothing to say.
    assert told(news(GWY, RMD, "--depart", "18:02").json) == ["18:10 Glen Waverley 18:37"]


def test_a_train_that_skips_the_stop(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 0), (3, "11302", "skip", "skip")])
    r = news(GWY, RMD)
    # Riding past to Flinders Street and coming back is still quicker than the next train.
    assert trips(r) == [["08:10 Glen Waverley 08:42", "08:45 Belgrave 08:49"], ["08:30 Glen Waverley 08:57"]] and "won't stop where you need it" in r.err


def test_a_missed_connection(live, news):
    late = [(1, "5001", None, 240), (2, "5002", 240, None)]
    live.site.live.trip("bus", "21-753--1-E-0819", TODAY, late)
    r = news(*BUSES)
    assert "The 08:19 trip won't make it. Its bus is 4 min late, so you'd miss the 08:44 bus." in r.err
    assert told(r.json)[-1] != "08:44 693 09:13" and r.json["arrive"] > "2026-12-24T09:13"
    # The next bus is late too, so the rider catches it after all, with 1 minute to spare and then 2.
    quick, direct = ["08:19 753 08:43", "08:44 693 09:13"], ["08:15 688 09:25"]
    live.site.live.trip("bus", "21-693--1-E-0844", TODAY, [(1, "5002", None, 240)])
    assert trips(news(*BUSES)) == [direct, quick]
    live.site.live.trips["bus"].pop()
    live.site.live.trip("bus", "21-693--1-E-0844", TODAY, [(1, "5002", None, 300)])
    assert trips(news(*BUSES)) == [quick, direct]


def test_a_delay_that_makes_a_change_tight(live, news):
    # The bus is due at 08:43, 65 metres from a train at 09:05. It's running 20 minutes late.
    ends = ("Scoresby Rd/Ferntree Gully Rd", RMD)
    live.site.live.trip("bus", "21-693--1-E-0814", TODAY, [(1, "5002", None, 1200), (2, "5003", 1200, None)])
    r = news(*ends)
    assert trips(r) == [["08:14 693 08:43", "10:05 Belgrave 10:55"], ["08:14 693 08:43", "09:05 Belgrave 09:55"]]
    assert "won't make it" not in r.err


@pytest.mark.parametrize("late, tight_first", [(0, False), (1, True)])
def test_a_tight_change_that_saves_over_an_hour_comes_first(live, news, late, tight_first):
    # Everything else that would get there before 10:13 is cancelled, an hour after the two buses do.
    quick, easy, direct = ["08:19 753 08:43", "08:44 693 09:13"], ["08:19 753 08:43", "09:44 693 10:13"], ["09:15 688 10:25"]
    for network, trip in [("bus", "21-688--1-E-0815"), ("bus", "21-693--1-E-0914"), ("metro", "02-BEG--1-D-0845"), ("metro", "02-BEG--1-D-0915")]:
        live.site.live.trip(network, trip, TODAY, state=3)
    live.site.live.trip("bus", "21-693--1-E-0944", TODAY, [(1, "5002", None, late * 60)])
    assert trips(news(*BUSES)) == ([quick, easy, direct] if tight_first else [easy, direct, quick])
    assert "1 min to spare" in live("plan", *BUSES).out


@pytest.mark.parametrize("late, sooner", [(17, False), (18, True)])
def test_a_late_trip_isnt_the_only_easy_one(live, news, late, sooner):
    # The direct bus is due at 09:25. The trains get in at 09:42, 44 seconds' walk away.
    quick, direct, trains = ["08:19 753 08:43", "08:44 693 09:13"], ["08:15 688 09:25"], ["08:10 Glen Waverley 08:42", "08:45 Belgrave 09:42"]
    live.site.live.trip("bus", "21-688--1-E-0815", TODAY, [(1, "5001", None, 0), (2, "5003", late * 60, None)])
    r = news(*BUSES)
    assert trips(r) == ([trains] if sooner else []) + [direct, quick] and "won't make it" not in r.err


@pytest.mark.parametrize("late, order", [
    # Due at 08:37, 08:57 and 09:17.
    ({}, ["08:10"]), ({"0810": 20}, ["08:10"]), ({"0810": 21}, ["08:30", "08:10"]),
    # The next train is late too: by less, by more, and by so much that the one after it wins.
    ({"0810": 25, "0830": 4}, ["08:30", "08:10"]), ({"0810": 25, "0830": 6}, ["08:10"]), ({"0810": 45, "0830": 30}, ["08:50", "08:10"]),
    ({"0810": 45, "0830": 22}, ["08:50", "08:10"]),
    # A few minutes late is enough when the next one is early.
    ({"0810": 3, "0830": -18}, ["08:30", "08:10"]),
])
def test_when_a_late_train_is_overtaken(live, news, late, order):
    for trip, minutes in late.items():
        live.site.live.trip("metro", f"02-GWY--1-U-{trip}", TODAY, [(1, "11501", None, minutes * 60)])
    r = news(GWY, RMD)
    assert [o["legs"][-1]["depart"][11:16] for o in r.json["options"]] == order and "won't make it" not in r.err
    second = next(line for line in live("plan", GWY, RMD).out.splitlines() if line.startswith("2  "))
    assert len(order) == 1 or f"{late['0810']} min late" in second and "08:10 – 08:37" in second


def test_a_run_of_cancelled_trains(live, news):
    # More of them than the times `plan` looks again.
    for trip in ("0810", "0830", "0850", "0910", "0930", "0950", "1010"):
        live.site.live.trip("metro", f"02-GWY--1-U-{trip}", TODAY, state=3)
    r = news(GWY, RMD)
    assert trips(r) == [["08:15 688 09:25", "10:05 Belgrave 10:55"], ["10:30 Glen Waverley 10:57"]] and "08:10 train is cancelled" in r.err


def test_two_updates_about_one_train(live, news):
    # The first one counts, for what `plan` offers and for the times it shows.
    for minutes in (25, 0):
        live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, minutes * 60)])
    options = news(GWY, RMD).json["options"]
    assert [o["legs"][-1]["depart"][11:16] for o in options] == ["08:30", "08:10"] and options[1]["legs"][-1]["delay_seconds"] == 1500


@pytest.mark.parametrize("second, off", [
    # The feed has nothing about the train it becomes, then says it's on time, early, and later still.
    (None, 10), (0, 10), (-3, 10), (12, 12),
])
def test_staying_on_a_late_train(live, news, second, off):
    # The 08:05 from Belgrave gets in 10 minutes late, and turns into the 09:00 to Glen Waverley.
    live.site.live.trip("metro", "02-BEG--1-U-0805", TODAY, [(1, "11601", None, 600)])
    if second is not None:
        live.site.live.trip("metro", "02-GWY--1-D-0900", TODAY, [(1, "11212", None, second * 60)])
    r = news(BEG, GWY)
    rides = [leg for leg in r.json["legs"] if not leg["walk"]]
    assert told(r.json) == ["08:05 Belgrave 09:00", "09:00 Glen Waverley 09:32"] and rides[1]["stay_onboard"]
    assert [x["estimated_arrive"][11:16] for x in rides] == ["09:10", f"09:{32 + off}"]
    assert rides[1]["estimated_depart"][11:16] == f"09:{off}"
    # So it's too late for anyone who has to be there by 09:40, though the second train alone would do.
    r = news(BEG, GWY, "--arrive-by", "09:40", code=1)
    assert "too late" in r.err and "left at 07:05" in r.err and "you'd arrive at" in r.err


def test_staying_on_past_a_stop_that_is_skipped(live, news):
    # The 08:05 doesn't stop at Flinders Street as it turns into the 09:00, which only matters to someone getting off.
    live.site.live.trip("metro", "02-BEG--1-U-0805", TODAY, [(1, "11601", None, 600), (3, "11212", "skip", "skip")])
    r = news(BEG, GWY)
    assert told(r.json) == ["08:05 Belgrave 09:00", "09:00 Glen Waverley 09:32"] and "won't" not in r.err
    assert r.json["legs"][-1 if not r.json["legs"][-1]["walk"] else -2]["estimated_arrive"][11:16] == "09:42"
    assert "won't stop where you need it" in news(BEG, "Flinders Street Station").err


@pytest.mark.parametrize("seconds", [2**31 - 1, -(2**31), 10**14, -(10**14)])
def test_a_delay_that_makes_no_sense(live, news, seconds):
    # A damaged feed can hold any number. A delay of more than a day is ignored.
    event = {"time": seconds} if abs(seconds) > 2**31 else {"delay": seconds}
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 0)])
    call = live.site.live.trips["metro"][-1].stop_time_update[0].departure
    call.Clear()
    for name, value in event.items():
        setattr(call, name, value)
    for args in ([], ["--arrive-by", "09:20"]):
        r = news(GWY, RMD, *args)
        assert trips(r) == [["08:50 Glen Waverley 09:17" if args else "08:10 Glen Waverley 08:37"]] and "estimated_depart" not in r.out


def test_a_connection_in_reach_another_way(live, news):
    # Without the 07:50 train, buses are the only way. The 08:19 runs 4 minutes late and misses the 08:44,
    # which is still there for whoever takes the 07:49.
    live.at(7, 40)
    live.site.live.trip("metro", "02-GWY--1-U-0750", TODAY, state=3)
    live.site.live.trip("bus", "21-753--1-E-0819", TODAY, [(1, "5001", None, 240)])
    r = news(*BUSES, "--arrive-by", "09:20")
    assert trips(r) == [["07:49 753 08:13", "08:44 693 09:13"]] and "you'd miss the 08:44 bus" in r.err


def test_a_late_train_that_still_meets_the_deadline(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 900)])
    assert trips(news(GWY, RMD, "--arrive-by", "08:56")) == [["08:10 Glen Waverley 08:37"]]


def test_a_train_that_overtakes_one_running_on_time(live, news):
    # The 08:30 leaves at 08:12 and gets in at 08:32, and the 08:10 is due at 08:37.
    live.site.live.trip("metro", "02-GWY--1-U-0830", TODAY, [(1, "11501", None, -18 * 60), (3, "11302", -25 * 60, -25 * 60)])
    r = news(GWY, RMD)
    assert trips(r) == to_richmond("08:30") and to_richmond("08:10")[0] in others(r)


def test_an_earlier_bus_makes_the_same_change_easy(live, news):
    # Without the trains, the 07:49 bus is the last that leaves time to change to the 08:44.
    live.at(7, 40)
    live.site.live.trip("metro", "02-GWY--1-U-0750", TODAY, state=3)
    r = news(*BUSES, "--arrive-by", "09:20")
    assert trips(r) == [["07:49 753 08:13", "08:44 693 09:13"], ["08:19 753 08:43", "08:44 693 09:13"]]
    # Nobody needs to hear about a train that was only looked at to find an easier trip.
    assert "won't make it" not in r.err


def test_too_late_for_the_deadline(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0830", TODAY, [(1, "11501", None, 300)])
    r = news(GWY, RMD, "--arrive-by", "09:00")
    assert told(r.json) == ["08:10 Glen Waverley 08:37"] and "you'd arrive at 09:02" in r.err


def test_buses_replacing_trains(live, news):
    api = live.site.api
    api.notice(601, "metro_train", "Glen Waverley Line: Buses replace trains", "Planned Works", [7])
    api.notice(602, "metro_train", "Belgrave Line: Buses replace trains", "Planned Works", [2])
    api.notice(603, "metro_train", "Glen Waverley Line: Works", "Planned Works", [7], start=7200)
    r = news(GWY, RMD)
    [ride] = [leg for leg in r.json["legs"] if not leg["walk"]]
    assert (ride["replaced"], ride["disruption_ids"]) == (True, [601])
    assert [d["id"] for d in r.json["disruptions"]] == [601]
    out = live("plan", GWY, RMD).out
    assert out.index("Buses replace trains on the Glen Waverley line") < out.index("08:10")


def rows(*all):
    return "".join(",".join(f'"{v}"' for v in r) + "\r\n" for r in all)


def test_works_that_the_timetable_already_has(live, news):
    # Today the timetable has a replacement bus, so its trains are ones that run. Tomorrow it has no bus yet.
    def one_bus(mode, files):
        if mode == world.METRO:
            files["calendar_dates.txt"] += rows(("works", "20261224", 1))
            files["trips.txt"] += rows(("vic-02-GWY-R", "works", "02-GWY--R-0811", "", "Richmond", 1, "", 1))
            files["stop_times.txt"] += rows(("02-GWY--R-0811", "08:11:00", "08:11:00", "11501", 1, "", 0, 0, ""), ("02-GWY--R-0811", "08:50:00", "08:50:00", "11302", 2, "", 0, 0, ""))

    live.site.feed = world.timetable(one_bus)
    live("gtfs", "update")
    live.site.api.notice(601, "metro_train", "Glen Waverley Line: Buses replace trains", "Planned Works", [7], end=3 * 86400)
    for leave, ride in (("08:05", "08:10 Glen Waverley 08:37"), ("08:11", "08:11 Replacement Bus 08:50")):
        r = news(GWY, RMD, "--depart", leave)
        [leg] = [leg for leg in r.json["legs"] if not leg["walk"]]
        assert (told(r.json), leg.get("replaced"), leg["disruption_ids"]) == ([ride], None, [601])
        out = live("plan", GWY, RMD, "--depart", leave).out
        assert "Buses replace some trains on the Glen Waverley line.\nThese times allow for that.\n" in out and "replace this train" not in out
    assert news(GWY, RMD, "--depart", "2026-12-25 08:05").json["legs"][-1]["replaced"] is True
    out = live("plan", GWY, RMD, "--depart", "2026-12-25 08:05").out
    assert "Buses replace trains on the Glen Waverley line.\nThe timetable still lists the trains" in out and "Buses replace this train" in out


@pytest.mark.parametrize("extra, timetabled", [(1, False), (2, True)])
def test_coaches_that_run_all_year_dont_mean_works(live, extra, timetabled):
    # One coach goes to Ballarat every day. Works add more of them, on the day of the works.
    name = "Ballarat/Wendouree - Melbourne via Melton"
    inner, feed = io.BytesIO(), io.BytesIO(world.timetable(lambda mode, files: files.update({"routes.txt": files["routes.txt"].replace("Ballarat - Melbourne", name)})))
    coaches = [("c0", "daily")] + [(f"c{n}", "works") for n in range(1, extra + 1)]
    with zipfile.ZipFile(inner, "w") as z:
        for file, text in world.folder(world.VLINE).items():
            if file == "routes.txt":
                text = text.split("\r\n")[0] + "\r\n" + rows(("vic-05-BAT", "", "Ballarat", name, 3, "", ""))
            if file == "calendar_dates.txt":
                text += rows(("works", "20261224", 1))
            if file == "trips.txt":
                text = text.split("\r\n")[0] + "\r\n" + rows(*[("vic-05-BAT", service, trip, "", "Ballarat", 0, "", 1) for trip, service in coaches])
            if file == "stop_times.txt":
                text = text.split("\r\n")[0] + "\r\n" + rows(*[(trip, at, at, stop, n, "", 0, 0, "") for trip, _ in coaches for n, at, stop in ((1, "10:00:00", "20043"), (2, "13:00:00", "20293"))])
            z.writestr(file, text)
    with zipfile.ZipFile(feed, "a") as z:
        z.writestr("5/google_transit.zip", inner.getvalue())
    live.site.feed = feed.getvalue()
    live("gtfs", "update")
    live.site.api.notice(606, "regional_train", "Ballarat Line: Coaches replace trains", "Planned Works", [1728])
    out = live("plan", "Southern Cross Station", "Ballarat Station", "--depart", "09:05").out
    assert ("Coaches replace this train" not in out, "Coaches replace some trains on the Ballarat line." in out) == (timetabled, timetabled)


def stop_trains(live, text="Due to a fault, buses are replacing trains between Glen Waverley and East Malvern Stations.", day="Thursday 24 December 2026"):
    """PTV gives sudden trouble no end but the day in its title."""
    live.site.api.notice(607, "metro_train", f"Glen Waverley Line: Buses replacing trains on {day}", "Part Suspended", [7], end=None, text=text)


def bused(r):
    """The trip on the buses: the rides before it, its two stops, and what comes after it."""
    b = r.json["replacement_bus"]
    return told({"legs": b.get("legs", [])}), b["from"]["name"], b["to"]["name"], [x["route_short_name"] for x in b.get("then", []) if not x["walk"]]


@pytest.mark.parametrize("ends, before, on, off, after, options", [
    # From inside the part without trains, which starts and ends at the stations PTV names.
    ((GWY, RMD), [], GWY, "East Malvern Station", ["Glen Waverley"], [["08:15 688 09:25", "10:05 Belgrave 10:55"]]),
    # Trains still run as far as East Malvern. Nothing else goes to Glen Waverley until the next morning.
    ((RMD, GWY), ["08:05 Glen Waverley 08:18"], "East Malvern Station", GWY, [], [["05:05 Glen Waverley 05:32"]]),
    # This train turns into the one to Glen Waverley, which now ends early. Waiting all night at Flinders Street is the next best.
    ((BEG, GWY), ["08:05 Belgrave 09:00", "09:00 Glen Waverley 09:18"], "East Malvern Station", GWY, [], [["08:05 Belgrave 09:00", "05:00 Glen Waverley 05:32"]]),
])
@pytest.mark.parametrize("feed", [False, True])
def test_trains_that_suddenly_cant_run(live, news, ends, before, on, off, after, options, feed):
    stop_trains(live)
    if feed:
        # The feed cancels some trains and has others pass every stop on that part. It's silent about the rest.
        live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, state=3)
        live.site.live.trip("metro", "02-GWY--1-D-0800", TODAY, [(2, "11301", 0, 0), (3, "11401", 0, 0), (4, "11501", "skip", "skip")])
    r = news(*ends)
    assert bused(r) == (before, on, off, after) and trips(r) == options
    assert r.json["replacement_bus"]["disruption_id"] == 607 and 607 in [d["id"] for d in r.json["disruptions"]]
    assert "won't make it" not in r.err
    out = live("plan", *ends).out
    assert "Buses replace trains between Glen Waverley and East Malvern.\nThey have no set times.\n" in out and out.count("Replacement bus ") == 1


def test_the_rest_of_a_line_that_suddenly_cant_run(live, news):
    stop_trains(live)
    r = news("East Malvern Station", RMD)
    assert "replacement_bus" not in r.json and told(r.json) == ["08:04 Glen Waverley 08:17"] and [d["id"] for d in r.json["disruptions"]] == [607]
    # It ends with the last service of the day in its title.
    assert told(news(GWY, RMD, "--depart", "2026-12-25 08:05").json) == ["08:10 Glen Waverley 08:37"]
    late = news(GWY, RMD, "--depart", "2026-12-24 23:55")
    assert bused(late)[1:3] == (GWY, "East Malvern Station")


def test_only_the_buses_go_there(live, news):
    # The timetable ends today, so there's no train tomorrow either.
    live.at(8, 2, dt.date(2027, 4, 30))
    stop_trains(live, day="Friday 30 April 2027")
    r = news(RMD, GWY)
    assert (r.json["options"], r.json["legs"], bused(r)[0], r.json["to"]["name"]) == ([], [], ["08:05 Glen Waverley 08:18"], GWY)
    out = live("plan", RMD, GWY).out
    assert out.rstrip().endswith("Replacement bus to Glen Waverley Station") and "\n1  " not in out
    assert "no trip with set times" in news(RMD, GWY, "--choice", "1", code=1).err


def test_being_there_by_a_time_when_trains_cant_run(live, news):
    stop_trains(live)
    # The 08:20 would get there at 08:52. It leaves East Malvern, where the bus takes over, at 08:38.
    assert bused(news(RMD, GWY, "--arrive-by", "09:00")) == (["08:25 Glen Waverley 08:38"], "East Malvern Station", GWY, [])


def test_trains_that_cant_run_somewhere_ptv_doesnt_name(live, news):
    # Without the stations, only the live feed can say which trains don't run.
    stop_trains(live, "Buses are replacing trains. Allow extra travel time of up to 30 minutes.")
    assert "replacement_bus" not in news(GWY, RMD).json
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, state=3)
    r = news(GWY, RMD)
    assert bused(r) == ([], GWY, RMD, []) and r.json["replacement_bus"]["extra_minutes"] == 30 and told(r.json) == ["08:30 Glen Waverley 08:57"]
    out = live("plan", GWY, RMD).out
    assert "Buses replace trains on the Glen Waverley line.\nThey have no set times. Allow up to 30 min extra.\n" in out


def test_station_notices_are_counted_unless_asked_for(live):
    live.site.api.notice(604, "metro_train", "Richmond Station: Car park closure", "Station Works", [7])
    assert "1 other notice" in (out := live("plan", GWY, RMD).out) and "Car park" not in out
    assert "Car park" in live("plan", GWY, RMD, "--notices").out
    # Without a lift some riders can't make the trip.
    live.site.api.notice(605, "metro_train", "Richmond Station: No lift access", "Station Works", [7])
    assert "No lift access" in (out := live("plan", GWY, RMD).out) and "1 other notice" in out


@pytest.mark.parametrize("broken", ["feeds", "api", "both"])
def test_without_the_live_services_there_is_still_a_trip(live, news, broken):
    if broken != "api":
        live.site.live.down = {"metro", "bus"}
    if broken != "feeds":
        live.site.api.fail = 500
    r = news(GWY, RMD)
    assert told(r.json) == ["08:10 Glen Waverley 08:37"] and r.json["warnings"]


def test_a_bus_that_only_the_live_feed_has(live, news):
    """Without it, the quick way there leaves 1 minute to change."""
    assert trips(news(*BUSES)) == [["08:15 688 09:25"], ["08:19 753 08:43", "08:44 693 09:13"]]
    live.site.live.extra("bus", "vic:21753:_:H:aus._753_21-753--1-Sun1-7_20261224", TODAY, [("5001", 8 * 60 + 9, 0), ("5002", 8 * 60 + 33, 0)])
    # The direct bus is still worth showing, because it has no changes and gets in 12 minutes later.
    assert trips(news(*BUSES)) == [["08:09 753 08:33", "08:44 693 09:13"], ["08:15 688 09:25"]]


def test_a_network_that_the_trip_doesnt_use(live, news):
    """The buses outside the station matter only if one is worth taking."""
    live.site.live.down = {"bus"}
    assert not [w for w in news("-37.8793,145.1626", RMD).json.get("warnings", []) if "bus" in w]


def test_no_notice_is_no_news(ptv, plan):
    r = ptv("plan", GWY, RMD, "--json")
    assert "live times need an Open Data key" in r.err and "disruptions weren't checked" in r.err
    assert plan(GWY, RMD).err == "" and "warnings" not in plan(GWY, RMD).json


def test_choices(plan, ptv):
    # Two buses are sooner, but only 1 minute apart.
    quick, direct = ["08:19 753 08:43", "08:44 693 09:13"], ["08:15 688 09:25"]
    assert trips(plan(*BUSES)) == [direct, quick]
    assert trips(plan(*BUSES, "--limit", "1")) == [direct]
    r = plan(*BUSES, "--choice", "2")
    assert told(r.json) == quick and trips(r) == [direct, quick] and r.json["transfers"] == 1
    out = ptv("plan", *BUSES, "--no-disruptions").out
    assert out.index("no changes") < out.index("1 change") < out.index("1 min to spare")


def test_the_next_departures(plan, ptv):
    """The first train beats every later one, and riders still want to know when those leave."""
    r = plan(GWY, RMD)
    assert (trips(r), others(r)) == (to_richmond("08:10"), to_richmond("08:30", "08:50", "09:10", "09:30", "09:50"))
    r = plan(GWY, RMD, "--arrive-by", "10:17")
    assert (trips(r), others(r)) == (to_richmond("09:50"), to_richmond("09:30", "09:10", "08:50", "08:30", "08:10"))
    assert others(plan(GWY, RMD, "--limit", "3")) == to_richmond("08:30", "08:50") and "other_departures" not in plan(GWY, RMD, "--limit", "1").json
    assert len(others(plan(GWY, RMD, "--limit", "12"))) == 11
    r = plan(GWY, RMD, "--choice", "4")
    assert told(r.json) == to_richmond("09:10")[0] and r.json["depart"] == r.json["other_departures"][2]["depart"]
    lines = ptv("plan", GWY, RMD, "--no-disruptions").out.splitlines()
    assert [line[:16] for line in lines if line[:1].isdigit()] == ["1  08:10 – 08:37", "2  08:30 – 08:57", "3  08:50 – 09:17", "4  09:10 – 09:37", "5  09:30 – 09:57", "6  09:50 – 10:17"]


def test_trips_that_have_left_are_no_use(plan, ptv):
    """At 08:02, someone who has to be there by 08:57 can only take the 08:30 or the 08:10."""
    r = plan(GWY, RMD, "--arrive-by", "08:57")
    assert (trips(r), others(r)) == (to_richmond("08:30"), to_richmond("08:10"))
    assert "from 1 to 2" in plan(GWY, RMD, "--arrive-by", "08:57", "--choice", "3", code=1).err
    # The easy trip left at 07:50, so the one with a tight change is all there is.
    r = plan(*BUSES, "--arrive-by", "09:20")
    assert trips(r) == [["08:19 753 08:43", "08:44 693 09:13"]] and told(r.json) == trips(r)[0] and others(r) == []
    err = plan(GWY, RMD, "--arrive-by", "08:36", code=1).err
    assert "too late" in err and "by 08:36" in err and "left at 07:50" in err
    # Someone who asks about this morning wants to know what there was.
    assert trips(plan(GWY, RMD, "--arrive-by", "07:57")) == to_richmond("07:30")
    ptv.at(8, 11)
    assert "left at 08:10" in plan(GWY, RMD, "--arrive-by", "08:50", code=1).err


def test_a_late_train_hasnt_left_yet(live, news):
    live.at(8, 11)
    live.site.live.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 180)])
    assert trips(news(GWY, RMD, "--arrive-by", "08:50")) == to_richmond("08:10")


def test_the_next_departures_with_a_change(plan):
    train = lambda leaves, off, on, gets_in: [f"{leaves} Glen Waverley {off}", f"{on} Belgrave {gets_in}"]
    r = plan(*BUSES, "--depart", "18:02")
    assert trips(r) == [train("18:10", "18:42", "18:45", "19:42"), ["18:19 753 18:43", "18:44 693 19:13"]]
    # The 18:30 train meets the same Belgrave train as the 18:50, which changes at Richmond. Buses that meet with 1 minute to spare aren't listed.
    assert others(r) == [["18:19 753 18:43", "19:14 693 19:43"], train("18:50", "19:17", "19:20", "20:12"), train("19:10", "19:42", "19:45", "20:42"), ["19:19 753 19:43", "20:14 693 20:43"]]


def test_a_train_that_others_overtake_still_goes_there(live, news):
    live.site.live.trip("metro", "02-GWY--1-U-0830", TODAY, [(1, "11501", None, 25 * 60)])
    live.site.live.trip("metro", "02-GWY--1-U-0910", TODAY, state=3)
    r = news(GWY, RMD)
    assert (trips(r), others(r)) == (to_richmond("08:10"), to_richmond("08:30", "08:50", "09:30", "09:50", "10:10"))
    assert r.json["other_departures"][0]["legs"][-1]["delay_seconds"] == 1500


def test_no_other_departures_when_trains_cant_run(live, news):
    stop_trains(live)
    assert "other_departures" not in news(GWY, RMD).json


def test_what_runs_when_walking_is_quicker(plan):
    # It's 640 metres, and the next tram leaves in 10 minutes.
    r = plan("-37.8200,144.9975", "Swan St/Church St")
    assert trips(r) == [[]]
    assert others(r) == [["08:12 78 08:16"], ["08:27 78 08:31"], ["08:42 78 08:46"], ["08:57 78 09:01"], ["09:12 78 09:16"]]


@pytest.mark.parametrize("args, all_trips", [
    # An easy change is sooner than the direct bus too.
    (["--depart", "09:02"], [["09:19 753 09:43", "09:50 693 10:19"], ["09:15 688 10:25"], ["09:19 753 09:43", "09:44 693 10:13"]]),
    # In the afternoon the direct bus takes much longer than the trains, but not by enough to hide it.
    (["--depart", "14:02"], [["14:10 Glen Waverley 14:42", "14:45 Belgrave 15:42"], ["14:15 688 16:05"], ["14:19 753 14:43", "14:44 693 15:13"]]),
    # The direct bus sets out later than the trains.
    (["--arrive-by", "09:30"], [["08:15 688 09:25"], ["08:19 753 08:43", "08:44 693 09:13"]]),
    # It gets in too late for this. The trains leave 3 minutes to change platforms at Richmond.
    (["--arrive-by", "2027-01-05 09:20"], [["07:50 Glen Waverley 08:17", "08:20 Belgrave 09:12"], ["08:19 753 08:43", "08:44 693 09:13"]]),
    # The last 693 of the night leaves 1 minute to change. The next is the first of the morning.
    (["--depart", "2026-12-25 00:12"], [["00:19 753 00:43", "00:44 693 01:13"], ["00:19 753 00:43", "05:14 693 05:43"]]),
    # The only easier way to be there by then is to leave in the night and wait at Flinders Street.
    (["--arrive-by", "2026-09-02 06:20"], [["05:19 753 05:43", "05:44 693 06:13"], ["00:50 Glen Waverley 01:22", "05:15 Belgrave 06:12"]]),
    # These are the first buses in the timetable, so there's nothing easier.
    (["--arrive-by", "2026-09-01 06:20"], [["05:19 753 05:43", "05:44 693 06:13"]]),
])
def test_where_tight_changes_come(plan, args, all_trips):
    assert trips(plan(*BUSES, *args)) == all_trips


def test_the_stops_on_the_way(ptv):
    assert "08:24  East Malvern Station" in ptv("plan", GWY, RMD, "--stops", "--no-disruptions").out
    assert "East Malvern" not in ptv("plan", GWY, RMD, "--no-disruptions").out
