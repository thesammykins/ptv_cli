"""The lines near a point, which the Android app shows first. Expected times are worked out from `world.LINES`."""

import datetime as dt
import os
import pathlib
import subprocess

import pytest

import world

NOW = dt.datetime(2026, 12, 24, 8, 2, tzinfo=world.MELBOURNE)
# 40 metres from where the trams end, and 570 from Richmond Station.
SWAN_ST = (-37.8254, 144.9964)


@pytest.fixture
def near(tmp_path):
    """Each way as its route, direction, closest stop and distance, with what is due as `(trip, minutes, late, state)`."""

    def ask(at, metres, now=NOW, live=None):
        (tmp_path / "feed.zip").write_bytes(world.timetable())
        for network in live or ():
            (tmp_path / f"{network}.pb").write_bytes(live[network])
        (tmp_path / "questions").write_text(f"near {at[0]} {at[1]} {metres} {int(now.timestamp())} {tmp_path}\n")
        program = pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))
        ran = subprocess.run([program, tmp_path / "feed.zip", tmp_path / "questions"], capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        ways = []
        for kind, *rest in (line.split(" ") for line in ran.stdout.split("near\n")[1].splitlines()):
            if kind == "way":
                ways.append((rest[0], int(rest[1]), rest[2], int(rest[3]), []))
            else:
                ways[-1][4].append((rest[0], (int(rest[1]) - now.timestamp()) / 60, None if rest[2] == "-" else int(rest[2]), rest[3]))
        return ways

    return ask


def test_trains_come_first_then_the_closest(near):
    """Both trams are closer than the station, but they end here, so nobody can catch one."""
    ways = near(SWAN_ST, 700)
    assert [w[:3] for w in ways] == [
        ("2:vic-02-BEG", 1, "2:vic:rail:RMD"), ("2:vic-02-BEG", 0, "2:vic:rail:RMD"),
        ("2:vic-02-GWY", 1, "2:vic:rail:RMD"), ("2:vic-02-GWY", 0, "2:vic:rail:RMD")]
    assert [d[:2] for d in ways[3][4]] == [("02-GWY--1-D-0800", 3), ("02-GWY--1-D-0820", 23)]


def test_only_the_closest_stop_counts(near):
    """The 78 stops at both corners. The second one is closer from here."""
    ways = near((-37.8180, 144.9977), 900)
    assert [w[:3] for w in ways if w[0] == "3:vic-03-78"] == [("3:vic-03-78", 0, "3:2321")]
    assert [d[1] for d in ways[-1][4]] == [10, 25]


def test_live_times(near):
    """A late one is still to come, a cancelled one keeps its place, and one that passes the stop says so."""
    live = world.Live(int(NOW.timestamp()))
    live.trip("metro", "02-GWY--1-D-0740", NOW, [(2, "11301", 1140, 1140)])
    live.trip("metro", "02-GWY--1-D-0800", NOW, state=3)
    live.trip("metro", "02-GWY--1-D-0820", NOW, [(2, "11301", "skip", "skip")])
    ways = near(SWAN_ST, 700, live={"metro": live.feed("metro", "trip-updates")})
    assert ways[3][4] == [("02-GWY--1-D-0740", -17, 1140, "runs"), ("02-GWY--1-D-0800", 3, None, "cancelled"),
                          ("02-GWY--1-D-0820", 23, None, "passes"), ("02-GWY--1-D-0840", 43, None, "runs")]


def test_after_midnight_yesterdays_trains_still_run(near):
    ways = near(SWAN_ST, 700, now=dt.datetime(2026, 12, 25, 0, 21, tzinfo=world.MELBOURNE))
    assert ways[3][4][0][:2] == ("02-GWY--1-D-2420", 4)


def test_nothing_close_by(near):
    assert near((-38.5, 146.5), 700) == []
