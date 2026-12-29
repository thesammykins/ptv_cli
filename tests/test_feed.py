"""Fetching the timetable, knowing how old it is, and refusing a broken one."""

import fcntl
import io
import os
import random
import time
import zipfile

import pytest

import world


def asked(ptv, method):
    return sum(m == method and path == "/gtfs.zip" for m, path, _ in ptv.site.asked)


def test_update(bare):
    page = bare("gtfs", "update", "--json").json
    assert page["counts"] == {"feeds": 4, "stops": 33, "routes": 11, "services": 4, "trips": page["trips"], "stop_times": page["stop_times"], "transfers": page["counts"]["transfers"], "pathways": 3,
                              "connections": page["stop_times"] - page["trips"], "trip_links": 19}
    # Worked out from `world.LINES` rather than from ptv.
    assert page["trips"] == sum(len(list(line.trips())) for line in world.LINES)
    assert page["stop_times"] == sum(len(list(line.trips())) * len(line.calls) for line in world.LINES)
    assert page["coverage"] == {"start": "20260901", "end": "20270430"} and page["provenance"]["actual_bytes"] == len(bare.site.feed)
    assert not (bare.data / "gtfs.zip").exists() and not (bare.data / "gtfs.zip.part").exists()
    bare("gtfs", "update", "--keep-zip")
    assert (bare.data / "gtfs.zip").read_bytes() == bare.site.feed


def damage(table, change):
    def edit(mode, files):
        if mode == world.METRO:
            before, files[table] = files[table], change(files[table])
            assert files[table] != before

    return world.timetable(edit)


@pytest.mark.parametrize("feed, why", [
    (lambda: b"", "gtfs.zip"),
    (lambda: b"<html>maintenance</html>", "gtfs.zip"),
    (lambda: world.timetable()[:-4000], "gtfs.zip"),
    (lambda: damage("stops.txt", lambda t: t.replace("-37.824\"", "north\"")), "2/stops.txt line 6"),
    (lambda: damage("stops.txt", lambda t: t.replace('"11213"', '"11212"')), "2/stops.txt line 4"),
    (lambda: damage("stop_times.txt", lambda t: t.replace("08:05:00", "8h05")), "2/stop_times.txt line"),
    (lambda: damage("stop_times.txt", lambda t: t.replace('"11301"', '"99999"')), "2/stop_times.txt line"),
    (lambda: damage("trips.txt", lambda t: t.replace("vic-02-BEG", "vic-02-XYZ")), "2/trips.txt line"),
    (lambda: damage("calendar.txt", lambda t: t.replace("20270430", "20271330")), "2/calendar.txt line 2"),
    (lambda: damage("calendar.txt", lambda t: t.replace("20270430", "21270430")), "calendar.txt"),
    (lambda: damage("routes.txt", lambda t: t.replace("route_id", "line_id")), "2/routes.txt"),
    (lambda: damage("trips.txt", lambda t: ""), "2/trips.txt"),
    (lambda: damage("stops.txt", lambda t: t + '"never closed'), "2/stops.txt"),
])
def test_a_broken_feed_leaves_the_old_timetable(ptv, feed, why):
    before = (ptv.data / "victoria.pack").read_bytes()
    ptv.site.feed = feed()
    r = ptv("gtfs", "update", code=1)
    assert why in r.err and "old timetable stays" in r.err, r.err
    assert (ptv.data / "victoria.pack").read_bytes() == before and not (ptv.data / "gtfs.zip.part").exists()


class Pipe(io.BytesIO):
    """A file that can't go back, so each size has to come after its data."""

    def seekable(self):
        return False

    def seek(self, *_):
        raise io.UnsupportedOperation

    tell = seek


def zipped_again(feed, zip64=False, comment=b"", **how):
    """The same files, zipped the way another program might."""
    out = io.BytesIO() if zip64 else Pipe()
    with zipfile.ZipFile(io.BytesIO(feed)) as before, zipfile.ZipFile(out, "w", **how) as after:
        for name in before.namelist():
            data = before.read(name)
            with after.open(name, "w", force_zip64=zip64) as f:
                f.write(zipped_again(data, zip64, comment, **how) if name.endswith(".zip") else data)
        after.comment = comment
    return out.getvalue()


@pytest.mark.parametrize("how", [{"compression": zipfile.ZIP_STORED}, {"compression": zipfile.ZIP_DEFLATED, "zip64": True, "comment": b"PK\5\6 isn't the end"}])
def test_other_ways_to_zip(bare, how):
    counts = bare("gtfs", "update", "--json").json["counts"]
    bare.site.feed = zipped_again(bare.site.feed, **how)
    assert bare("gtfs", "update", "--json").json["counts"] == counts


def test_a_long_table(bare):
    """PTV's longest table is 860 MB, so it is read in pieces, and rows and line breaks fall across them."""
    counts, r = bare("gtfs", "update", "--json").json["counts"], random.Random(8)

    def note(row):
        # The first half barely compresses, and the second half shrinks to almost nothing.
        parts, k = ["\r\n", '""', ",", "é", "note"], r.randrange(9000)
        return "".join(r.choices(parts, k=k)) if row < len(rows) / 2 else r.choice(parts) * k

    head, *rows = world.folder(world.METRO)["stop_times.txt"].removesuffix("\r\n").split("\r\n")
    long = "\r\n".join([head + ",note"] + [f'{row},"{note(i)}"' for i, row in enumerate(rows)]) + "\r\n"
    assert len(long) > 4_000_000
    bare.site.feed = damage("stop_times.txt", lambda t: long)
    assert bare("gtfs", "update", "--json").json["counts"] == counts
    bare.site.feed = damage("stop_times.txt", lambda t: long + "nowhere\r\n")
    assert f"2/stop_times.txt line {long.count(chr(10)) + 1} " in bare("gtfs", "update", code=1).err


def test_damage_is_not_blamed_on_a_row(ptv):
    """A table's rows are read before its CRC-32 is known, but that says more than the row the damage hit."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zipped_again(ptv.site.feed, compression=zipfile.ZIP_STORED))) as before, zipfile.ZipFile(out, "w") as after:
        for name in before.namelist():
            after.writestr(name, before.read(name).replace(b"08:05:00", b"8h05:000", 1))
    ptv.site.feed = out.getvalue()
    assert "/stop_times.txt is not a readable zip entry" in ptv("gtfs", "update", code=1).err


def test_the_server_fails(ptv):
    before = (ptv.data / "victoria.pack").read_bytes()
    for status in (404, 500, 503):
        ptv.site.answer = lambda path: (status, {}, b"no")
        assert str(status) in ptv("gtfs", "update", code=1).err
    # It says how long the file is, and stops early.
    ptv.site.answer = lambda path: (200, {"Content-Length": str(len(ptv.site.feed)), "Connection": "close"}, ptv.site.feed[:5000])
    ptv.site.server.protocol_version = "HTTP/1.0"
    assert "broke" in (r := ptv("gtfs", "update", code=1)).err or "stopped early" in r.err
    ptv.env["PTV_GTFS_URL"] = "http://127.0.0.1:9/gtfs.zip"
    assert "couldn't connect" in ptv("gtfs", "update", code=1).err
    assert (ptv.data / "victoria.pack").read_bytes() == before


def test_a_damaged_timetable_is_never_used(ptv):
    """Every kind of damage is caught, so an answer never comes from one."""
    pack, good, r = ptv.data / "victoria.pack", (ptv.data / "victoria.pack").read_bytes(), random.Random(5)
    for n in range(40):
        bad = bytearray(good)
        if n % 4 == 0:
            bad = bad[: r.randrange(len(bad))]
        elif n % 4 == 1:
            bad += b"x"
        else:
            bad[r.randrange(9, len(bad))] ^= 1 << r.randrange(8)
        pack.write_bytes(bad)
        # One reads only the front of the file, and the other all of it.
        for command in (["lines"], ["gtfs", "status"]):
            assert "run 'ptv gtfs update'" in ptv(*command, code=1).err
    pack.write_bytes(good[:8] + bytes([good[8] - 1]) + good[9:])
    assert "another version of ptv" in ptv("lines", code=1).err
    assert ptv("gtfs", "update") and ptv("lines")


def test_status_without_a_timetable(bare):
    assert "not ingested" in bare("gtfs", "status").out
    page = bare("gtfs", "status", "--json").json
    assert page["ingested"] is False and "gtfs update" in page["action"]


def test_how_fresh_it_is(ptv):
    state = lambda *a: (r := ptv("gtfs", "check", "--json", *a).json, (r["state"], r["check_performed"], r.get("check_skipped")))[1]
    assert state() == ("current", True, None)
    # Once a day is enough.
    assert state() == ("current", False, "success_throttle") and asked(ptv, "HEAD") == 1
    assert state("--force") == ("current", True, None) and asked(ptv, "HEAD") == 2
    ptv.at(8, 3, world.dt.date(2026, 12, 25))
    ptv.site.published = {"ETag": '"feed-2"', "Last-Modified": "Fri, 25 Dec 2026 04:00:00 GMT"}
    assert state() == ("changed", True, None)
    assert "newer PTV GTFS feed is available" in ptv("gtfs", "check").out
    ptv("gtfs", "update")
    assert state() [0] == "current"


@pytest.mark.parametrize("tag, date, state", [
    ('"feed-1"', "Fri, 18 Dec 2026 04:00:00 GMT", "current"),
    ('"feed-2"', "Thu, 17 Dec 2026 04:22:45 GMT", "changed"),
    (None, "Fri, 18 Dec 2026 04:00:00 GMT", "changed"),
    (None, "Thu, 17 Dec 2026 04:22:45 GMT", "current"),
    (None, None, "unknown"),
])
def test_what_shows_a_newer_feed(ptv, tag, date, state):
    """The tag names the file exactly, so its date only counts when the server gives no tag."""
    ptv.site.published = {k: v for k, v in (("ETag", tag), ("Last-Modified", date)) if v}
    assert ptv("gtfs", "check", "--json").json["state"] == state


@pytest.mark.parametrize("day, state", [((2026, 12, 24), "current"), ((2026, 12, 25), "stale"), ((2027, 5, 1), "stale")])
def test_an_old_timetable_is_stale(ptv, day, state):
    # It was published on 17 December at 15:22, and a week is the most.
    ptv.at(8, 2, world.dt.date(*day))
    assert ptv("gtfs", "check", "--json").json["state"] == state


def test_failed_checks_back_off(ptv):
    ptv.site.answer = lambda path: (503, {}, b"")
    r = ptv("gtfs", "check", "--json", code=1)
    assert (r.json["state"], r.json["failure_count"]) == ("unknown", 1) and "503" in r.err
    ptv("lines")
    assert asked(ptv, "HEAD") == 1
    ptv.at(8, 8)("lines")
    assert asked(ptv, "HEAD") == 2


def publish(ptv, tag, feed):
    ptv.site.published = {"ETag": f'"{tag}"', "Last-Modified": "Wed, 23 Dec 2026 04:00:00 GMT"}
    ptv.site.feed = feed


def wait_until(ptv, done):
    end = time.monotonic() + 20
    while not done():
        assert time.monotonic() < end, f"nothing happened in the background: {ptv.site.asked}, {(ptv.data / 'feed-check.json').read_text()}"
        time.sleep(.05)
    # An update writes down how it went shortly before it lets the next one start.
    with open(ptv.data / ".update.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)


def test_a_newer_timetable_arrives_in_the_background(ptv):
    publish(ptv, "feed-2", world.timetable(lambda mode, files: files.update({k: v.replace("Bayswater Station", "Boronia Station") for k, v in files.items()})))
    pack = ptv.data / "victoria.pack"
    before = pack.stat().st_ino
    r = ptv("timetable", BUS_STOP, "--route", "753", "--limit", "1", "--json")
    assert "fetching it in the background" in r.err and r.json["departures"][0]["headsign"] == "Bayswater Station"
    wait_until(ptv, lambda: pack.stat().st_ino != before)
    assert ptv("timetable", BUS_STOP, "--route", "753", "--limit", "1", "--json").json["departures"][0]["headsign"] == "Boronia Station"


def test_a_timetable_that_has_run_out_is_replaced(ptv):
    publish(ptv, "feed-2", world.timetable(lambda mode, files: files.update({"calendar.txt": files["calendar.txt"].replace("20270430", "20271030")})))
    ptv.at(8, 2, world.dt.date(2027, 5, 3))
    before = (ptv.data / "victoria.pack").stat().st_ino
    r = ptv("timetable", BUS_STOP, code=1)
    assert "covers 2026-09-01 to 2027-04-30, not 2027-05-03" in r.err and "fetching it in the background" in r.err
    wait_until(ptv, lambda: (ptv.data / "victoria.pack").stat().st_ino != before)
    assert ptv("timetable", BUS_STOP, "--json").json["departures"]


def test_a_newer_timetable_that_cannot_be_used_is_fetched_once_a_day(ptv):
    good = ptv.site.feed
    publish(ptv, "feed-2", b"<html>maintenance</html>")
    downloads = asked(ptv, "GET")
    failure = lambda: ptv("gtfs", "check", "--json").json.get("update_error")
    assert "fetching it in the background" in ptv("lines").err
    wait_until(ptv, failure)
    for _ in range(3):
        r = ptv("lines", "--json")
        assert "the update failed" in r.err and "gtfs.zip" in r.err and "run 'ptv gtfs update'" in r.err
    assert asked(ptv, "GET") == downloads + 1 and "feed is broken" in failure()
    assert "Last update: failed (the published feed is broken" in ptv("gtfs", "status").out
    # The next day it tries again by itself.
    ptv.at(8, 3, world.dt.date(2026, 12, 25))
    assert "fetching it in the background" in ptv("lines").err
    wait_until(ptv, lambda: asked(ptv, "GET") == downloads + 2 and failure())
    # Nobody has to wait for that, and once an update works the failure is forgotten.
    ptv.site.feed = good
    ptv("gtfs", "update")
    assert failure() is None and ptv("lines").err == ""


def test_an_update_that_fails_during_a_check_is_remembered(ptv):
    publish(ptv, "feed-2", b"<html>maintenance</html>")

    def answer(path):
        ptv.site.answer = None
        ptv("gtfs", "update", code=1)

    # The check has read its notes and is waiting for the server when the update writes to them.
    ptv.site.answer = answer
    assert "feed is broken" in ptv("gtfs", "check", "--json").json.get("update_error", "")
    downloads = asked(ptv, "GET")
    assert "the update failed" in ptv("lines").err and asked(ptv, "GET") == downloads


BUS_STOP = "Glen Waverley Station/Railway Pde"


def test_no_update_check_stays_home(ptv):
    ptv("lines", "--no-update-check")
    ptv("gtfs", "status", "--no-update-check")
    assert ptv.site.asked == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_folder_that_cannot_be_written(ptv):
    ptv.data.chmod(0o500)
    try:
        assert "couldn't write" in ptv("gtfs", "update", code=1).err
        assert ptv("lines", "--no-update-check").out
    finally:
        ptv.data.chmod(0o700)


def test_two_updates_at_once(ptv):
    with open(ptv.data / ".update.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert "already running" in ptv("gtfs", "update", code=1).err
    ptv("gtfs", "update")
