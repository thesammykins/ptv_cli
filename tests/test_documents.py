"""What every command prints, word for word, as text and as JSON.

Scripts depend on the JSON, so a change here needs a line in the changelog. Accept one with
`pytest --snapshot-update`, and read the difference before you commit it.
"""

import json

import pytest

from conftest import TODAY

FSS, GWY, RMD = "Flinders Street Station", "Glen Waverley Station", "Richmond Station"
COMMANDS = {
    "lines": ["lines"],
    "lines show": ["lines", "show", "78"],
    "stops near": ["stops", "near", "--", "-37.8183,144.9671"],
    "stops on": ["stops", "on", "78"],
    "search": ["search", "richmond"],
    "outlets": ["outlets", "richmond"],
    "station": ["station", FSS],
    "timetable": ["timetable", FSS, "--limit", "30"],
    "trip": ["trip", "2:02-GWY--1-D-0800"],
    "next": ["next", FSS],
    "track": ["track", "2:02-GWY--1-D-0800"],
    "vehicle": ["vehicle", "100M", "--stop", FSS],
    "disruptions": ["disruptions"],
    "fare": ["fare", "--min-zone", "1", "--max-zone", "2"],
    "train": ["train", "Glen Waverley"],
    "train lines": ["train", "lines"],
    "train next": ["train", "next", FSS],
    "train disruptions": ["train", "disruptions"],
    "vline": ["vline", "Ballarat"],
    "gtfs check": ["gtfs", "check"],
    "gtfs realtime": ["gtfs", "realtime"],
    "gtfs realtime all": ["gtfs", "realtime", "--all"],
    "gtfs validate-realtime": ["gtfs", "validate-realtime"],
    "auth status": ["auth", "status"],
    "auth check": ["auth", "check"],
    "auth opendata status": ["auth", "opendata", "status"],
    "auth opendata check": ["auth", "opendata", "check"],
    "plan": ["plan", GWY, RMD],
    "plan choices": ["plan", "Glen Waverley Station/Railway Pde", "Belgrave Station/Belgrave-Gembrook Rd", "--stops"],
    "plan second choice": ["plan", "Glen Waverley Station/Railway Pde", "Belgrave Station/Belgrave-Gembrook Rd", "--choice", "2"],
    "plan walk": ["plan", "Scoresby Rd/Ferntree Gully Rd", RMD],
    "plan stay on": ["plan", "Belgrave Station", GWY],
    "plan arrive by": ["plan", GWY, RMD, "--arrive-by", "09:30"],
}


@pytest.fixture
def morning(live):
    """An ordinary bad morning."""
    feed, api = live.site.live, live.site.api
    feed.trip("metro", "02-GWY--1-D-0800", TODAY, [(1, "11212", None, 180), (3, "11401", "skip", "skip"), (4, "11501", 60, None)])
    feed.trip("metro", "02-GWY--1-D-0820", TODAY, state=3)
    feed.trip("metro", "02-GWY--1-U-0810", TODAY, [(1, "11501", None, 120)])
    feed.trip("bus", "21-753--1-E-0819", TODAY, [(1, "5001", None, -30)])
    feed.vehicle("metro", "02-GWY--1-D-0800", TODAY, "100M-200M", -37.8221, 144.9753)
    feed.alert("metro", "Belgrave Line:  Delays", routes=["vic-02-BEG"], stops=["11213"])
    api.board = [(2, "Belgrave", 13, 1, "9", [501]), (7, "Glen Waverley", 38, None, "1", []), (7, "City", 50, None, None, [])]
    api.notice(501, "metro_train", "Belgrave Line:  Buses replace trains", "Planned Works", [2])
    api.notice(502, "metro_train", "Glen Waverley Line: Late trains", "Minor Delays", [7])
    api.notice(503, "metro_bus", "Route 753: Detour", "Planned Diversion", [13270], start=-86400 * 3, end=None, status="Planned")
    api.notice(504, "general", "Fares are changing", "Service Information", [])
    return live


@pytest.mark.parametrize("name", COMMANDS)
def test_text(morning, same_text, name):
    r = morning(*COMMANDS[name])
    assert r.out + (f"\n--- on standard error\n{r.err}" if r.err else "") == same_text


@pytest.mark.parametrize("name", COMMANDS)
def test_json(morning, same_json, name):
    text = morning("--json", *COMMANDS[name]).out.replace(morning.site.url, "http://site").replace(str(morning.data), "/data")
    assert text == json.dumps(json.loads(text), indent=2, ensure_ascii=False) + "\n", "isn't laid out the usual way"
    assert text == same_json


HELP = ["", "lines", "stops near", "stops on", "search", "outlets", "station", "timetable", "trip", "next", "track", "vehicle", "disruptions", "fare", "train", "train next",
        "gtfs", "gtfs update", "gtfs check", "gtfs realtime", "auth", "auth opendata", "plan", "server", "server run"]


def test_help(bare, same_text):
    """Nobody's script should break because an option quietly went away."""
    assert "\n".join(f"$ ptv {c} --help\n\n{bare(*c.split(), '--help').out}" for c in HELP) == same_text


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_completion(bare, shell):
    assert "timetable" in bare("completion", shell).out


def test_version(bare):
    page = bare("version", "--json").json
    assert bare("--version").out == bare("-v").out == f"ptv {page['version']}\n" and page["version"].count(".") == 2


@pytest.mark.parametrize("group", ["", "stops", "gtfs", "auth", "auth opendata"])
def test_a_group_on_its_own_shows_its_help(bare, group):
    assert bare(*group.split()).out == bare("help", *group.split()).out == bare(*group.split(), "--help").out
