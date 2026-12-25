"""Commands that ask PTV's Timetable API, and the credentials they use."""

import json
import pathlib
import threading

import pytest

from server import DEV_ID, DEV_KEY, LIVE_KEY


@pytest.mark.parametrize("args, number", [(["train", "Glen Waverley"], 7), (["train", "7"], 7), (["tram", "78"], 940), (["bus", "753"], 13270), (["vline", "Ballarat"], 1728)])
def test_a_line(live, args, number):
    live.site.api.notice(501, "metro_train", "Glen Waverley Line: Works", "Planned Works", [number])
    page = live(*args, "--json").json
    assert (page["route"]["ptv_route_id"], [d["disruption_id"] for d in page["disruptions"]]) == (number, [501])
    # PTV gives its stops in no order, and numbers them.
    assert [s["stop_sequence"] for s in list(page["stops"].values())[0]] == [1, 2]


def test_a_line_takes_one_round_trip(live):
    """ptv saves PTV's numbers for each line, so it can ask for the stops before it hears about the line."""
    stops = threading.Event()

    def answer(path):
        if path.startswith("/v3/stops/"):
            stops.set()
        elif path == "/v3/routes" and not stops.wait(10):
            return 500, {}, b"{}"

    live.site.answer = answer
    assert live("train", "Glen Waverley", "--json").json["route"]["ptv_route_id"] == 7
    asked = [(path, *query.get("direction_id", [])) for _, path, query in live.site.asked if path.startswith("/v3/")]
    assert len(asked) == len(set(asked)) == 5


def test_a_line_that_ptv_has_renumbered(live):
    # The saved number for tram 78 is 976, and nothing of it reaches the answer.
    out = live("tram", "78").out
    assert "Route ID: 940" in out and "9   Balaclava" in out and "976" not in out


def test_two_lines_with_one_number(live):
    r = live("bus", "903", code=1)
    assert "903" in r.err and "15928" in r.err and "Altona - Mordialloc" in r.err and r.out == ""
    assert live("bus", "15928", "--json").json["route"]["route_name"] == "Albury - East Albury"


def test_every_line_of_a_mode(live):
    assert [r["route_number"] for r in live("tram", "lines", "--json").json["routes"]] == ["1", "78"]


def test_departures_from_the_api(live):
    live.site.api.board = [(7, "City", 12, 2, "1", []), (2, "City", 20, None, "3", [])]
    rows = live("train", "next", "Flinders Street Station", "--json").json["departures"]
    assert [(d["ptv_route_id"], d["scheduled_departure_utc"], d.get("estimated_departure_utc"), d["platform_number"]) for d in rows] == [
        (7, "2026-12-23T21:14:00Z", "2026-12-23T21:16:00Z", "1"), (2, "2026-12-23T21:22:00Z", None, "3")]
    assert [d["ptv_route_id"] for d in live("train", "next", "Flinders Street Station", "--platform", "3", "--json").json["departures"]] == [2]


def test_mode_disruptions(live):
    live.site.api.notice(501, "metro_train", "Trains: Works", "Planned Works", [7])
    live.site.api.notice(502, "metro_bus", "Buses: Detour", "Planned Diversion", [13270])
    assert "Trains: Works" in (out := live("train", "disruptions").out) and "Buses" not in out


def test_fare(live):
    page = live("fare", "--min-zone", "1", "--max-zone", "2", "--json").json
    assert page["FareEstimateResult"]["ZoneInfo"]["MaxZone"] == 2
    assert "$5.70" in live("fare", "--min-zone", "1", "--max-zone", "2").out
    assert "no fares for zones 16 to 17" in live("fare", "--min-zone", "16", "--max-zone", "17", code=1).err
    for zones in (["--min-zone", "3", "--max-zone", "1"], ["--min-zone", "1"], ["--max-zone", "2"], []):
        assert "--min-zone" in (r := live("fare", *zones, code=1)).err and r.out == ""


def test_station_facilities(live):
    live.site.api.notice(501, "metro_train", "Lift out of order", "Service Information", [7], stops=[1071])
    stop = live("station", "Flinders Street Station", "--json").json["stop"]
    assert stop["stop_amenities"] == {"toilet": True, "taxi_rank": False, "car_parking": "0", "cctv": True}
    assert stop["stop_staffing"] == {"monday_am_from": "First Train", "monday_pm_to": "Last Train"}
    assert (stop["stop_accessibility"]["lift"], stop["stop_accessibility"]["wheelchair"]["accessible_ramp"]) == (True, False)
    assert stop["stop_name"] == "Flinders Street Station" and len(stop["pathways"]) == 3


def test_outlets(live):
    found = live("outlets", "richmond", "--json").json
    assert [o["outlet_business"] for o in found["outlets"]] == ["7-Eleven Richmond"] and "source_notice" not in found


@pytest.mark.parametrize("status, why", [(403, "credentials"), (429, "too many questions"), (500, "isn't working"), (503, "isn't working")])
def test_when_the_api_says_no(live, status, why):
    live.site.api.fail = status
    assert why in live("train", "lines", code=1).err
    # Commands that only add to their answer with it still answer.
    assert live("search", "richmond", "--json").json["stops"]


def test_an_answer_that_makes_no_sense(live):
    for body in (b"", b"<html>", b'{"routes": "none"}', b'{"routes": [{"route_id": "seven"}]}', b"[" * 100_000):
        live.site.answer = lambda path: (200, {}, body)
        assert "didn't make sense" in live("train", "lines", code=1).err


def test_the_wrong_key_stays_private(live):
    live.env["PTV_TIMETABLE_API_KEY"] = "0b6c14b2-2c5a-4f0e-9c56-1d0b4e4d7a11"
    r = live("auth", "check", code=1)
    # PTV's own message repeats the developer ID.
    assert "403" in r.err and "0b6c14b2" not in r.err and DEV_ID not in r.err


def test_a_disabled_account_stays_private(live):
    body = json.dumps({"message": f"Forbidden (403): Account for devid {DEV_ID} has been disabled.", "status": {"version": "3.0", "health": 0}}).encode()
    live.site.answer = lambda path: (403, {}, body) if path.startswith("/v3") else None
    r = live("auth", "check", code=1)
    assert "Account for your developer ID has been disabled" in r.err and DEV_ID not in r.err


def test_commands_that_need_an_account_say_how_to_get_one(ptv):
    for args in (["fare", "--min-zone", "1", "--max-zone", "2"], ["train", "lines"], ["auth", "check"], ["vehicle", "1", "--stop", "1071"]):
        assert "ptv auth login" in ptv(*args, code=1).err
    assert "ptv auth opendata login" in ptv("gtfs", "realtime", "--all", code=1).err
    assert ptv.site.asked == [] or all(path == "/gtfs.zip" for _, path, _ in ptv.site.asked)


def test_status(ptv):
    assert ptv("auth", "status", "--json").json == {"configured": False}
    assert ptv.sign_in()("auth", "status", "--json").json == {"configured": True, "source": "environment", "dev_id": "*****34"}


def test_older_names_for_credentials_still_work(ptv):
    ptv.env |= {"PTV_USER_ID": DEV_ID, "PTV_API_KEY": DEV_KEY, "PTV_OPENDATA_KEYID": LIVE_KEY}
    assert ptv("auth", "check", "--json").json["status"]["health"] == 1
    assert ptv("auth", "opendata", "check", "--json").json["ok"]


def test_half_an_account_is_no_account(ptv):
    ptv.env["PTV_TIMETABLE_DEV_ID"] = DEV_ID
    assert ptv("auth", "status", "--json").json == {"configured": False}


def test_a_settings_file_is_only_read_when_asked_for(ptv):
    file = ptv.home / ".env"
    file.write_text(f"# mine\nPTV_TIMETABLE_DEV_ID='{DEV_ID}'\n\nPTV_TIMETABLE_API_KEY = \"{DEV_KEY}\"\n")
    assert ptv("auth", "status", "--json").json == {"configured": False}
    assert ptv("auth", "status", "--env-file", str(file), "--json").json["source"] == "explicit env file"
    file.write_text("nonsense\n")
    assert "line 1" in ptv("lines", "--env-file", str(file), code=1).err


keyring = pytest.mark.skipif(not pathlib.Path("/proc").exists(), reason="a Mac's keyring can't be stood in for")


@keyring
def test_the_keyring(ptv):
    r = ptv("auth", "login", "--json", typed=f"{DEV_ID}\n{DEV_KEY}\n")
    assert r.json == {"credential": "ptv_timetable", "verified": True, "stored": True} and "API Key" in r.err
    r = ptv("auth", "opendata", "login", "--json", typed=f"{LIVE_KEY}\n")
    assert r.json == {"credential": "transport_victoria_open_data", "verified": True, "stored": True, "api_id_transmitted": False}
    assert ptv("auth", "status", "--json").json["source"] == "OS keyring"
    assert ptv("auth", "check", "--json").json["status"]["health"] == 1
    ptv("auth", "logout")
    ptv("auth", "opendata", "logout")
    assert not ptv("auth", "status", "--json").json["configured"] and not ptv("auth", "opendata", "status", "--json").json["configured"]


@keyring
def test_a_wrong_key_is_never_stored(ptv):
    assert "403" in ptv("auth", "login", typed=f"{DEV_ID}\nwrong\n", code=1).err
    assert "required" in ptv("auth", "login", typed="\n\n", code=1).err
    assert not ptv("auth", "status", "--json").json["configured"]


@pytest.mark.parametrize("name", ["PTV_GTFS_URL", "PTV_BASE_URL", "PTV_GEOCODER_URL"])
@pytest.mark.parametrize("url", ["http://example.com/x", "ftp://example.com/x", "http://localhost.example.com/x", "file:///etc/passwd"])
def test_other_computers_need_encryption(live, name, url):
    live.env[name] = url
    args = {"PTV_GTFS_URL": ["gtfs", "update"], "PTV_BASE_URL": ["train", "lines"], "PTV_GEOCODER_URL": ["plan", "Nowhere", "Richmond Station"]}[name]
    assert "https" in live(*args, code=1).err
