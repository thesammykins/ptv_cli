"""A last check before a release, on the timetable that Transport Victoria publishes today.

The answers are compared with the published files, which this reads for itself. Run it with
`pytest test_real.py --real`, which downloads 275 MB, or `--real=FILE` to use a copy.
"""

import collections
import csv
import datetime as dt
import io
import math
import pathlib
import random
import urllib.request
import zipfile

import pytest

from conftest import Ptv
from exhaustive import MELBOURNE, service_start

pytestmark = pytest.mark.real
VLINE, METRO, TRAM, BUS = 1, 2, 3, 4


class Published:
    def __init__(self, data):
        self.data = data
        whole = zipfile.ZipFile(io.BytesIO(data))
        self.modes = {int(n.split("/")[0]): zipfile.ZipFile(io.BytesIO(whole.read(n))) for n in whole.namelist() if n.endswith(".zip")}

    def lines(self, mode, name):
        with self.modes[mode].open(name) as f:
            yield from f

    def rows(self, mode, name):
        if name in self.modes[mode].namelist():
            yield from csv.DictReader(io.TextIOWrapper(self.modes[mode].open(name), "utf-8-sig", newline=""))


@pytest.fixture(scope="module")
def feed(request):
    where = request.config.getoption("--real")
    if where.startswith("https:"):
        with urllib.request.urlopen(urllib.request.Request(where, headers={"User-Agent": "ptv-tests"}), timeout=600) as r:
            return Published(r.read())
    return Published(pathlib.Path(where).read_bytes())


@pytest.fixture(scope="module")
def ptv(program, fake_clock, site, feed, tmp_path_factory):
    site.feed, site.answer = feed.data, None
    ptv = Ptv(program, fake_clock, site, tmp_path_factory.mktemp("real")).at(8, 0, dt.datetime.now(MELBOURNE).date())
    ptv("gtfs", "update")
    return ptv


def test_nothing_is_lost(ptv, feed):
    count = lambda name: sum(sum(1 for line in feed.lines(m, name) if line.strip()) - 1 for m in feed.modes)
    page = ptv("gtfs", "status", "--no-update-check", "--json").json
    assert set(feed.modes) >= {VLINE, METRO, TRAM, BUS}
    for name, least in (("stops", 25_000), ("routes", 500), ("trips", 300_000), ("stop_times", 10_000_000)):
        assert page["counts"][name] == count(f"{name}.txt") > least, name


def test_every_station_goes_by_its_name(ptv, feed):
    stations = {r["stop_name"] for m in (VLINE, METRO) for r in feed.rows(m, "stops.txt") if r["location_type"] == "1"}
    assert len(stations) > 250
    lost = {name for name in stations if ptv("station", name, "--json", "--no-update-check", code=None).code}
    assert not lost


def test_lines_stops_and_trips(ptv, feed):
    """`check_clean` looks over each answer."""
    pick = random.Random(1)
    for mode in feed.modes:
        lines = [r["route_id"] for r in feed.rows(mode, "routes.txt")]
        for line in pick.sample(lines, min(10, len(lines))):
            page = ptv("lines", "show", f"{mode}:{line}", "--json", "--no-update-check").json
            assert page["route"]["route_gtfs_id"] == f"{mode}:{line}"
        stops = [r["stop_id"] for r in feed.rows(mode, "stops.txt") if r.get("location_type") in ("", "0", None)]
        for stop in pick.sample(stops, min(10, len(stops))):
            for d in ptv("timetable", f"{mode}:{stop}", "--limit", "5", "--json", "--no-update-check").json["departures"]:
                calls = ptv("trip", d["trip_id"], "--json", "--no-update-check").json["trip"]["stops"]
                assert (d["stop_id"], d["stop_sequence"], d["departure_sec"]) in {(c["stop_id"], c["stop_sequence"], c["departure_sec"]) for c in calls}


def test_rides_are_in_the_published_files(ptv, feed):
    pick = random.Random(2)
    spots = {m: [(float(r["stop_lat"]), float(r["stop_lon"])) for r in feed.rows(m, "stops.txt")] for m in (VLINE, METRO, TRAM, BUS)}
    spot = lambda modes: "{:.5f},{:.5f}".format(*pick.choice(spots[pick.choice(modes)]))
    rides, found, asked = collections.defaultdict(list), 0, 120
    for n in range(asked):
        modes = (METRO, TRAM, BUS) if n % 4 else (VLINE, METRO)
        # The Linux download can't be given a fake clock, and won't plan to arrive by a time once the trips for it
        # have left. So none of these are for today, or for tomorrow in case this runs past midnight.
        when = (ptv.now + dt.timedelta(days=pick.randrange(2, 16))).strftime("%Y-%m-%d ") + f"{pick.randrange(5, 24):02}:{pick.randrange(60):02}"
        r = ptv("plan", "--no-disruptions", "--no-update-check", "--json", pick.choice(["--depart", "--arrive-by"]), when, "--", spot(modes), spot(modes), code=None)
        if r.code:
            assert "no trip" in r.err, r.err
            continue
        found += 1
        for trip in r.json["options"] + r.json.get("other_departures", []):
            at = None
            for leg in trip["legs"]:
                leaves, arrives = (dt.datetime.fromisoformat(leg[k]) for k in ("depart", "arrive"))
                assert leaves <= arrives and (at is None or leaves >= at), r.args
                at = arrives
                if leg["walk"]:
                    assert metres(leg["from"], leg["to"]) <= 60 + 2 * (arrives - leaves).total_seconds(), (r.args, leg)
                else:
                    mode, _, trip_id = leg["gtfs_trip_id"].partition(":")
                    rides[int(mode)].append((trip_id, leg["from"]["gtfs_stop_id"].partition(":")[2], leg["to"]["gtfs_stop_id"].partition(":")[2], int(leaves.timestamp()), int(arrives.timestamp())))
    assert found > asked * 0.7 and len(rides) >= 3 and sum(map(len, rides.values())) > 200
    wrong = [ride for mode, some in rides.items() for ride in not_published(feed, mode, some)]
    assert not wrong


def metres(a, b):
    east = math.radians(b["lon"] - a["lon"]) * math.cos(math.radians(a["lat"]))
    return 6_371_000 * math.hypot(east, math.radians(b["lat"] - a["lat"]))


def not_published(feed, mode, rides):
    """The rides that no trip in the files makes on a day it runs."""
    wanted = {ride[0] for ride in rides}
    service = {r["trip_id"]: r["service_id"] for r in feed.rows(mode, "trips.txt") if r["trip_id"] in wanted}
    weeks = {r["service_id"]: r for r in feed.rows(mode, "calendar.txt")}
    changes = {(r["service_id"], r["date"]): r["exception_type"] for r in feed.rows(mode, "calendar_dates.txt")}
    lines = feed.lines(mode, "stop_times.txt")
    names = next(csv.reader([next(lines).decode("utf-8-sig")]))
    calls = collections.defaultdict(list)
    for line in lines:
        if line.split(b",", 1)[0].strip(b'"').decode() in wanted:
            r = dict(zip(names, next(csv.reader([line.decode()]))))
            calls[r["trip_id"]].append((int(r["stop_sequence"]), r))

    def runs(trip, day):
        date, week = day.strftime("%Y%m%d"), weeks.get(service[trip])
        if change := changes.get((service[trip], date)):
            return change == "1"
        return bool(week) and week["start_date"] <= date <= week["end_date"] and week[day.strftime("%A").lower()] == "1"

    def made(trip, start, end, leaves, arrives):
        for back in (0, 1):
            day = dt.datetime.fromtimestamp(leaves, MELBOURNE).date() - dt.timedelta(days=back)
            at = lambda text: service_start(day) + sum(int(x) * y for x, y in zip(text.split(":"), (3600, 60, 1)))
            on = [n for n, r in calls[trip] if r["stop_id"] == start and at(r["departure_time"]) == leaves and r.get("pickup_type") != "1"]
            off = [n for n, r in calls[trip] if r["stop_id"] == end and at(r["arrival_time"]) == arrives and r.get("drop_off_type") != "1"]
            if on and off and min(on) < max(off) and runs(trip, day):
                return True
        return False

    return [ride for ride in rides if not made(*ride)]
