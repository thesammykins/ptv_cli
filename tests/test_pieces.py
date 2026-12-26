"""Fetching only some of the published feed, and lines on a map from an older one, which only the apps do."""

import io
import os
import pathlib
import random
import subprocess
import zipfile

import pytest

import world

MEGABYTE = 1_000_000
CHECKED = zipfile.ZIP_DEFLATED


@pytest.fixture
def fetch(tmp_path):
    """Fetches a feed in pieces: how much that took, and what came of the pieces and of the whole."""

    def fetch(feed, stop=1 << 40):
        (tmp_path / "feed.zip").write_bytes(feed)
        (tmp_path / "part").write_bytes(b"")
        program = pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))
        ran = subprocess.run([program, "pieces", tmp_path / "feed.zip", tmp_path / "part", str(stop)], capture_output=True, text=True, timeout=120)
        assert ran.returncode == 0, ran.stderr
        (_, got, whole, rounds), pieces, all_of_it = [line.split(" ") for line in ran.stdout.splitlines()]
        assert int(whole) == len(feed) and int(rounds) < 12 + 2 * len(feed) / stop
        return int(got), " ".join(pieces[1:]), " ".join(all_of_it[1:])

    return fetch


def noise(size, seed):
    """Text that hardly gets smaller when it's zipped."""
    return "".join(random.Random(seed).choices("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_", k=size))


def refrain(times, seed):
    """Text that keeps repeating what came 20 KB before, with a little that's new each time."""
    again = noise(20_000, 9)
    return "".join(again + noise(2_000, seed * 1_000 + n) for n in range(times))


def published(lines=4 * MEGABYTE, times=MEGABYTE, order=sorted, outer=CHECKED, inner=CHECKED, only=(world.METRO, world.BUS), repeats=0, **how):
    """The feed as big as PTV's is in places: its lines on a map, and then notes in the times. PTV lists files by name.

    Every file has the same date, because how a feed is squeezed, and so what to fetch of it, changes with each byte.
    """
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for mode in (world.VLINE, world.METRO, world.TRAM, world.BUS):
            files, folder = world.folder(mode), io.BytesIO()
            if mode in only:
                if lines:
                    files["shapes.txt"] = world.table("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence", [(noise(lines, mode) + refrain(repeats, mode), -37.8, 145.0, 1)])
                head, first, *rest = files["stop_times.txt"].split("\r\n")
                files["stop_times.txt"] = "\r\n".join([head + ",note", f"{first},{refrain(repeats // 4, -mode)}{noise(times, -mode)}", *rest])
            with zipfile.ZipFile(folder, "w") as y:
                for name in order(files):
                    y.writestr(zipfile.ZipInfo(name), files[name], inner)
            z.writestr(zipfile.ZipInfo(f"{mode}/google_transit.zip"), folder.getvalue(), outer, how.get("compresslevel"))
    return out.getvalue()


def a_minute_later(mode, files):
    if mode == world.TRAM:
        files["stop_times.txt"] = files["stop_times.txt"].replace('"08:12:00"', '"08:13:00"')


def test_the_lines_on_a_map_stay_behind(fetch):
    feed = published()
    got, pieces, whole = fetch(feed)
    assert pieces == whole and pieces.isdigit()
    # The lines and notes are all that it has over the invented feed. A sum of anything else would differ.
    assert pieces == fetch(world.timetable())[1] != fetch(world.timetable(a_minute_later))[1]
    # Two folders are 3 MB of lines and 1 MB of the rest, and each piece runs over a little.
    assert got < len(feed) * 0.5


def backwards(names):
    return sorted(names, reverse=True)


@pytest.mark.parametrize("stop", [700_001, 1_500_000])
@pytest.mark.parametrize("how", [{}, {"order": backwards}, {"inner": zipfile.ZIP_STORED, "repeats": 200}], ids=["", "backwards", "repeats"])
def test_a_download_that_stops_carries_on(fetch, how, stop):
    """Where it stopped can change what it asks for next, but only a little, unless there's hardly anywhere to start."""
    feed = published(**how)
    got, pieces, _ = fetch(feed)
    again, same, _ = fetch(feed, stop)
    assert same == pieces and again < (len(feed) + 10_000 if "repeats" in how else got * 1.1)


def lines_first(names):
    return sorted(names, key=lambda n: (n != "shapes.txt", n))


def lines_last(names):
    return sorted(names, key=lambda n: (n == "shapes.txt", n))


@pytest.mark.parametrize("how", [
    {"order": backwards},
    {"order": lines_first},
    {"order": lines_last},
    {"inner": zipfile.ZIP_STORED},
    # Nothing to leave out, or nowhere to start: then it takes everything.
    {"lines": 0, "times": 4 * MEGABYTE},
    {"outer": zipfile.ZIP_STORED},
    {"lines": 1000, "times": 1000},
    # The times repeat what the lines say, so nothing can be read without what came long before it.
    {"inner": zipfile.ZIP_STORED, "repeats": 200},
    {"compresslevel": 1},
    {"compresslevel": 9, "times": 6 * MEGABYTE},
], ids=lambda how: " ".join(f"{k}={str(getattr(v, '__name__', v))[:12]}" for k, v in how.items()))
def test_however_the_feed_is_zipped(fetch, how):
    got, pieces, whole = fetch(published(**how))
    assert pieces == whole and pieces.isdigit()


def test_the_feed_without_long_lines(fetch):
    """The invented feed is small enough to come whole."""
    feed = world.timetable()
    got, pieces, whole = fetch(feed)
    assert pieces == whole and pieces.isdigit() and got >= len(feed)


@pytest.mark.parametrize("seed", range(12))
def test_damage_never_gets_through(fetch, seed):
    """The lines aren't there to be damaged. Anything else that's wrong refuses the feed, as it does with all of it."""
    feed, r = bytearray(published(lines=2 * MEGABYTE, only=(world.METRO,))), random.Random(seed)
    for _ in range(r.choice([1, 1, 3])):
        feed[r.randrange(len(feed))] ^= 1 << r.randrange(8)
    _, whole = fetch(published(lines=2 * MEGABYTE, only=(world.METRO,)))[1:]
    _, pieces, _ = fetch(bytes(feed))
    assert pieces == whole or not pieces.isdigit()


@pytest.mark.parametrize("feed", [b"", b"PK", b"<html>maintenance</html>", published(lines=0, times=100)[:-4000]], ids=["nothing", "two bytes", "a web page", "cut short"])
def test_not_a_feed(fetch, feed):
    _, pieces, _ = fetch(feed)
    assert "gtfs.zip" in pieces
