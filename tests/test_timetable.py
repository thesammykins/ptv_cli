"""What ptv answers from the timetable alone. Expected times are worked out from `world.LINES`."""

import subprocess

import pytest

import world

ON_THE_HOUR = ["05:00", "05:15", "05:20", "05:40", "05:45"]


def test_lines(ptv):
    lines = ptv("lines", "--json").json["routes"]
    assert len(lines) == 11
    assert ptv("lines", "--mode", "tram", "--json").json["routes"] == [x for x in lines if x["route_gtfs_id"].startswith("3:")]
    assert ptv("lines", "--limit", "3").out.count("\n") == ptv("lines", "--limit", "2").out.count("\n") + 1


def test_a_line_and_its_stops(ptv):
    for asked in (["78"], ["show", "78"], ["show", "3:vic-03-78"]):
        page = ptv("lines", *asked, "--json").json
        assert [s["stop_name"] for s in page["stops"]["0"]] == ["Church St/Victoria St #21", "Bridge Rd/Church St #15", "Swan St/Church St #72"], asked
    assert [d["direction_name"] for d in ptv("lines", "Glen Waverley", "--json").json["directions"]] == ["Glen Waverley", "Flinders Street"]


def test_stops_on_a_line_have_suburbs(ptv):
    assert [(s["stop_name"], s["stop_suburb"]) for s in ptv("stops", "on", "78", "--json").json["stops"]] == [
        ("Church St/Victoria St #21", "Abbotsford"), ("Bridge Rd/Church St #15", "Richmond"), ("Swan St/Church St #72", "Cremorne")]


def test_stops_near(ptv):
    near = lambda *a: [(s["stop_name"], round(s["stop_distance"])) for s in ptv("stops", "near", "--json", *a, "--", "-37.8183,144.9671").json["stops"]]
    assert near() == [("Flinders Street Station", 0), ("6-Swanston St/Bourke St", 520)]
    assert near("--max-distance", "519") == near()[:1]
    assert near("--mode", "tram") == near()[1:]
    assert near("--limit", "1") == near()[:1]


def test_search(ptv):
    found = ptv("search", "church", "st", "--json").json
    assert {s["stop_name"] for s in found["stops"]} >= {"Church St/Bay St", "Bridge Rd/Church St #15"}
    # Only its platforms have this name.
    assert [s["stop_name"] for s in ptv("search", "Swanston St/Bourke St", "--json").json["stops"]] == ["6-Swanston St/Bourke St"]
    assert [r["route_number"] for r in ptv("search", "753", "--json").json["routes"]] == ["753"]
    assert ptv("search", "zzzz", "--json").json["stops"] == []


@pytest.mark.parametrize("name", ["Flinders Street Station", "flinders street", "FLINDERS ST", "1071", "2:vic:rail:FSS", "  flinders   street ",
                                  "Flimders Street", "Flnders Street", "Flinnders Street", "Flidners Street", "Flinders Street Melbourne"])
def test_a_stop_goes_by_many_names(ptv, name):
    times = [d["departure_time"][11:16] for d in ptv("timetable", name, "--limit", "5", "--json").json["departures"]]
    assert times == ON_THE_HOUR


@pytest.mark.parametrize("name", ["Flimdors Street", "Flidnerz Street", "Flinders Street Richmond", "Bridge St"])
def test_names_that_are_too_far_off(ptv, name):
    """Two slips in a word are another word, and `Bridge St` isn't `Bridge Rd/Church St`."""
    assert f'there\'s no stop called "{name}"' in ptv("timetable", name, code=1).err


def test_a_corner_goes_by_both_its_streets(ptv):
    assert "Bridge Rd/Church St" in ptv("timetable", "bridge church st").out


def test_timetable(ptv):
    all_day = ptv("timetable", "Flinders Street Station", "--json").json["departures"]
    # 20 hours from 05:00 to 24:45, with five trains in each. Trains that end here aren't departures.
    assert len(all_day) == 100
    assert [d["departure_time"] for d in all_day[-2:]] == ["2026-12-25T00:40:00+11:00", "2026-12-25T00:45:00+11:00"]
    assert {d["service_date"] for d in all_day} == {"20261224"}
    belgrave = ptv("timetable", "Flinders Street Station", "--route", "Belgrave", "--json").json["departures"]
    assert belgrave == [d for d in all_day if d["route_short_name"] == "Belgrave"] and len(belgrave) == 40


@pytest.mark.parametrize("day, first", [("2026-10-04", "2026-10-04T05:00:00+11:00"), ("2027-04-04", "2027-04-04T05:00:00+10:00"), ("2027-04-03", "2027-04-03T05:00:00+11:00")])
def test_the_clocks_change(ptv, day, first):
    assert ptv("timetable", "Flinders Street", "--date", day, "--limit", "1", "--json").json["departures"][0]["departure_time"] == first


def test_days_without_services(ptv):
    assert ptv("timetable", "Flinders Street", "--date", "2027-02-01", "--json").json["departures"] == []
    for day in ("2026-08-31", "2027-05-01"):
        assert f"covers 2026-09-01 to 2027-04-30, not {day}" in ptv("timetable", "Flinders Street", "--date", day, code=1).err
    assert ptv("timetable", "Flinders Street", "--date", "2026-02-30", code=1).out == ""


def test_trip(ptv):
    page = ptv("trip", "2:02-GWY--1-D-0800", "--json").json
    assert [(s["stop_name"], s["departure_sec"]) for s in page["trip"]["stops"]] == [
        ("Flinders Street Station", 28800), ("Richmond Station", 29100), ("East Malvern Station", 29880), ("Glen Waverley Station", 30720)]
    assert "isn't a trip" in (r := ptv("trip", "2:nope", code=1)).err or "no trip" in r.err


def test_station_from_the_timetable(ptv):
    stop = ptv("station", "Richmond Station", "--json").json["stop"]
    assert (stop["stop_name"], stop["ptv_stop_id"], [r["route_number"] for r in stop["routes"]]) == ("Richmond Station", 1162, ["Belgrave", "Glen Waverley"])
    assert ptv("station", "Richmond Station").out.startswith("Richmond Station, Richmond\n")


def test_outlets_without_an_account(ptv):
    page = ptv("outlets", "Richmond", "--json").json
    assert page["outlets"] and page["data_source"] == "v3_static_snapshot" and page["snapshot_generated_at"]


@pytest.mark.parametrize("args, why", [
    (["timetable", "Nowhere"], "Nowhere"),
    (["stops", "on", "999"], "999"),
    (["lines", "999"], "999"),
    (["timetable", "Flinders Street", "--route", "999"], "999"),
    (["stops", "near", "--", "95,200"], "95,200"),
    (["lines", "--mode", "submarine"], "submarine"),
    (["station", "Nowhere"], "Nowhere"),
])
def test_mistakes_are_named(ptv, args, why):
    r = ptv(*args, code=1)
    assert why in r.err and r.out == ""


def test_a_name_that_fits_several_places(ptv):
    r = ptv("timetable", "Church St", code=1)
    assert "could be 5 places" in r.err and "Brighton" in r.err and "Cremorne" in r.err
    assert ptv("timetable", "Church St Richmond", "--limit", "1", "--json").json["departures"][0]["stop_id"] == "3:2321"


def test_a_list_of_places_says_what_stops_there(ptv):
    rows = ptv("timetable", "station", code=1).err.splitlines()
    # Only V/Line stops in Ballarat, and riders call that a train too.
    assert "  Ballarat Central  train" in rows and "  Belgrave          2 stops, train, bus" in rows


@pytest.mark.parametrize("count, last", [(10, "  Mill Rd/Side St 9  16009"), (11, "  and 1 more")])
def test_a_long_list_of_places_says_how_many_are_left(ptv, count, last):
    def add(mode, files):
        if mode == world.BUS:
            files["stops.txt"] += "".join(f'"6{n:03}","Mill Rd/Side St {n}","{-37.905 - n / 5000:.4f}","144.9990","https://transport.vic.gov.au/stop/{16000 + n}/","","","1",""\r\n' for n in range(count))

    ptv.site.feed = world.timetable(add)
    ptv("gtfs", "update")
    err = ptv("timetable", "Mill Rd", code=1).err
    assert f"could be {count} places. Use a stop number." in err and err.rstrip("\n").splitlines()[-1] == last


def test_no_timetable_yet(bare):
    for args in (["lines"], ["plan", "a", "b"], ["next", "a"]):
        assert "run 'ptv gtfs update'" in bare(*args, code=1).err


def test_the_computer_can_be_anywhere(ptv):
    here = ptv("next", "Flinders Street", "--json").out
    ptv.env["TZ"] = "America/New_York"
    assert ptv("next", "Flinders Street", "--json").out == here


def test_a_reader_that_stops_early_is_fine(ptv):
    """As in `ptv timetable ... | head -1`."""
    ran = subprocess.Popen([ptv.program, "timetable", "Flinders Street"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ptv.environment())
    assert ran.stdout.readline().startswith("Scheduled departures")
    ran.stdout.close()
    assert (ran.stderr.read(), ran.wait(30)) == ("", 0)
