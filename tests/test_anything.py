"""Whatever people type, and whatever the live feeds send, ptv answers or says why not. It never crashes."""

import datetime as dt
import json
import random

import pytest
from hypothesis import given
from hypothesis import strategies as some

import world
from conftest import TODAY

# Programs can't be given a zero byte. Surrogates aren't text.
letters = some.text(some.characters(exclude_categories=["Cs"], exclude_characters="\0"), max_size=40)
names = some.sampled_from([s[1] for all_stops in world.STOPS.values() for s in all_stops if s[1]] + [r[1] for all_routes in world.ROUTES.values() for r in all_routes] + ["Church St", "1071", "0", "-1", "2:11212", "99999999999999999999"])
places = some.one_of(letters, names, some.builds(lambda a, b: f"{a} {b}", names, letters), some.builds(lambda a, b: f"{a},{b}", some.floats(), some.floats()), some.builds(lambda n, k: n[k:], names, some.integers(0, 9)))
days = some.one_of(letters, some.dates(dt.date(2026, 8, 1), dt.date(2027, 6, 1)).map(str), some.dates().map(str))
times = some.one_of(letters, some.times().map(lambda t: t.strftime("%H:%M")), some.builds(lambda d, t: f"{d} {t:%H:%M}", days, some.times()))
numbers = some.one_of(letters, some.integers().map(str), some.floats().map(str))


@given(some.sampled_from([["stops", "near"], ["stops", "on"], ["lines", "show"], ["search"], ["timetable"], ["trip"], ["station"], ["next"], ["outlets"], ["track"], ["vehicle"]]), places)
def test_names(ptv, command, name):
    ptv("--json", *command, "--", name, code=None)


@given(some.sampled_from([["train", "next"], ["tram"], ["vehicle"], ["vehicle", "1M", "--stop"], ["vehicle", "1M", "--route"], ["disruptions", "--route"]]), places)
def test_names_with_an_account(live, command, name):
    *words, last = command
    live("--json", *words, *([f"{last}={name}"] if last.startswith("--") else [last, "--", name]), code=None)


@pytest.mark.parametrize("number", [2**63, 2**64, 2 * 10**19, 10**30])
@pytest.mark.parametrize("command", [["trip"], ["track"], ["next"], ["station"], ["stops", "on"], ["lines", "show"], ["train"], ["train", "next"], ["vehicle", "1M", "--stop"], ["vehicle", "1M", "--route"]])
def test_numbers_too_long_to_hold(live, command, number):
    assert f'"{number}"' in live(*command, number, code=1).err


def test_control_characters_are_escaped(live):
    # The run checks that none is printed.
    page = live("--json", "vehicle", "--", "\x7f\x9b2J\x1b[2J", code=1)
    assert page.json["query"] == "\x7f\x9b2J\x1b[2J" and "\\u007f\\u009b2J" in page.out


@given(places, places, some.sampled_from(["--depart", "--arrive-by"]), times)
def test_plan(ptv, start, end, way, time):
    ptv("--json", "plan", "--no-disruptions", way, time, "--", start, end, code=None)


@given(some.sampled_from([("timetable", "--date", "1071"), ("trip", "--date", "2:02-GWY--1-D-0800"), ("stops near", "--max-distance", "-37.8183,144.9671"), ("next", "--platform", "1071"), ("lines", "--limit", "78"), ("fare", "--max-zone", None), ("plan", "--radius", "1071 1162")]), some.one_of(days, numbers))
def test_options(ptv, command, value):
    words, option, what = command
    ptv("--json", *words.split(), f"{option}={value}", *(["--", *what.split()] if what else []), code=None)


@given(some.data())
def test_live_feeds(live, data):
    """A real feed with bytes changed, cut short or repeated."""
    good = data.draw(some.sampled_from([b"", *samples(live)]))
    body = bytearray(good)
    for _ in range(data.draw(some.integers(0, 4))):
        at = data.draw(some.integers(0, len(body)))
        match data.draw(some.sampled_from(["change", "cut", "add", "repeat"])):
            case "change" if at < len(body):
                body[at] = data.draw(some.integers(0, 255))
            case "cut":
                del body[at:]
            case "add":
                body[at:at] = data.draw(some.binary(max_size=12))
            case "repeat":
                body[at:at] = body[at : at + 40]
    live.site.answer = lambda path: (200, {}, bytes(body)) if path.startswith("/realtime") else None
    command = data.draw(some.sampled_from([["next", "1071"], ["track", "2:02-GWY--1-D-0800"], ["disruptions"], ["timetable", "1071"], ["vehicle", "20M"], ["gtfs", "realtime", "--all"], ["plan", "1078", "1162"]]))
    live("--json", *command, code=None)


def samples(live):
    feed, r = world.Live(int(live.now.timestamp())), random.Random(3)
    for minute in ("00", "20", "40"):
        feed.trip("metro", f"02-GWY--1-D-08{minute}", TODAY, [(n + 1, s, r.randint(-90, 900), r.randint(-90, 900)) for n, s in enumerate(["11212", "11301", "11401", "11501"])])
        feed.vehicle("metro", f"02-GWY--1-D-08{minute}", TODAY, f"{minute}M", -37.82, 144.98)
    feed.extra("metro", "vic:02GWY:_:H:vpt._Glen Waverley_7001_20261224", TODAY, [("11212", 485, 0), ("11301", 489, 60), ("vic:rail:EML", 503, "skip"), ("11501", 517, 60)], route="vic-02-GWY")
    feed.alert("metro", "Belgrave Line: Delays", routes=["vic-02-BEG"], stops=["11213"])
    return [feed.feed("metro", kind) for kind in ("trip-updates", "vehicle-positions", "service-alerts")]


@given(some.recursive(some.none() | some.booleans() | some.integers() | some.floats(allow_nan=False) | letters, lambda x: some.lists(x, max_size=4) | some.dictionaries(some.sampled_from(["disruptions", "departures", "routes", "runs", "stops", "directions", "status", "metro_train", "title", "from_date", "routes", "stop", "message", "route_id", "stop_id"]), x, max_size=5), max_leaves=12))
def test_api_answers(live, body):
    live.site.answer = lambda path: (200, {}, json.dumps(body).encode()) if path.startswith("/v3") else None
    for command in (["next", "1071"], ["disruptions"], ["station", "1071"], ["train", "lines"], ["plan", "--no-disruptions", "1078", "1162"]):
        live("--json", *command, code=None)
