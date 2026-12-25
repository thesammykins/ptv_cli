"""The lines near a point and what to do when a trip breaks, which only the apps ask for. Expected times are worked out from `world.LINES`."""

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
def ask(tmp_path):
    """Asks one question about the invented timetable, with these live feeds, and gives back the lines of the answer."""

    def ask(kind, question, now, live=None, change=lambda mode, files: None):
        (tmp_path / "feed.zip").write_bytes(world.timetable(change))
        for network in world.NETWORKS if live else ():
            for feed in ("trip-updates", "service-alerts"):
                (tmp_path / f"{network}-{feed}.pb").write_bytes(live.feed(network, feed))
        (tmp_path / "questions").write_text(question.format(now=int(now.timestamp()), folder=tmp_path) + "\n")
        program = pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))
        ran = subprocess.run([program, tmp_path / "feed.zip", tmp_path / "questions"], capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        return ran.stdout.split(f"{kind}\n")[1].splitlines()

    return ask


@pytest.fixture
def near(ask):
    """Each way as its route, direction, closest stop and distance, with what is due as `(trip, minutes, late, state)`."""

    def near(at, metres, now=NOW, **more):
        ways, near.buses, near.notices, near.street, near.misses = [], {}, [], None, {}
        for kind, *rest in (line.split(" ") for line in ask("near", f"near {at[0]} {at[1]} {metres} {{now}} {{folder}}", now, **more)):
            if kind == "way":
                ways.append((rest[0], int(rest[1]), rest[2], int(rest[3]), []))
            elif kind == "bus":
                near.buses[ways[-1][0], ways[-1][1]] = (rest[0], " ".join(rest[1:]))
            elif kind == "street":
                near.street = " ".join(rest)
            elif kind == "misses":
                near.misses.setdefault(ways[-1][4][-1][0], []).append(rest[0])
            elif kind == "notice":
                near.notices.append((rest[0], rest[1] == "true", " ".join(rest[2:])))
            else:
                ways[-1][4].append((rest[0], (int(rest[1]) - now.timestamp()) / 60, None if rest[2] == "-" else int(rest[2]), rest[3]))
        return ways

    return near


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
    ways = near(SWAN_ST, 700, live=live)
    assert ways[3][4] == [("02-GWY--1-D-0740", -17, 1140, "runs"), ("02-GWY--1-D-0800", 3, None, "cancelled"),
                          ("02-GWY--1-D-0820", 23, None, "passes"), ("02-GWY--1-D-0840", 43, None, "runs")]


def test_after_midnight_yesterdays_trains_still_run(near):
    ways = near(SWAN_ST, 700, now=dt.datetime(2026, 12, 25, 0, 21, tzinfo=world.MELBOURNE))
    assert ways[3][4][0][:2] == ("02-GWY--1-D-2420", 4)


def test_nothing_close_by(near):
    assert near((-38.5, 146.5), 700) == []


FAULT = "Buses replacing trains between Glen Waverley and East Malvern due to a fault. Allow extra travel time of up to 30 minutes."


def fault(now=NOW, text=FAULT):
    live = world.Live(int(now.timestamp()))
    live.alert("metro", "Suspended", routes=["vic-02-GWY", "vic-02-GWY-R"], text=text)
    live.alert("metro", "Planned work: East Malvern car park", routes=["vic-02-GWY"], text="Until Friday Some spaces are closed.")
    return live


EAST_MALVERN, GLEN_WAVERLEY = (-37.8770, 145.0694), (-37.8795, 145.1621)


def test_buses_instead_of_trains(near):
    """Trains still run one way from East Malvern, where the buses start, and neither way from Glen Waverley."""
    ways = near(EAST_MALVERN, 100, live=fault())
    assert [(w[1], [d[0] for d in w[4]]) for w in ways] == [(1, ["02-GWY--1-U-0750", "02-GWY--1-U-0810"]), (0, [])]
    assert near.buses == {("2:vic-02-GWY", 0): ("2:vic:rail:GWY", "Buses replacing trains between Glen Waverley and East Malvern")}
    assert near.notices == [("2:vic-02-GWY", False, "Buses replacing trains between Glen Waverley and East Malvern"), ("2:vic-02-GWY", True, "East Malvern car park")]
    ways = near(GLEN_WAVERLEY, 20, live=fault())
    assert [w[:3] + (w[4],) for w in ways] == [("2:vic-02-GWY", 1, "2:vic:rail:GWY", [])] and near.buses["2:vic-02-GWY", 1][0] == "2:vic:rail:EML"
    # The last train before the trouble starts at 08:35 still runs.
    later = fault()
    later.alerts["metro"][0].active_period[0].start = int(NOW.timestamp()) + 33 * 60
    assert [d[0] for d in near(EAST_MALVERN, 100, live=later)[1][4]] == ["02-GWY--1-D-0800"] and near.buses == {}
    # Further in, they all still leave.
    assert len(near(SWAN_ST, 700, live=fault())) == 4 and near.buses == {} and len(near.notices) == 2


def test_only_the_live_feed_knows_which_trains(near):
    """Without the stations, trains run unless the feed says otherwise. One can stop here and nowhere after."""
    live = fault(text="Buses are replacing trains.")
    live.trip("metro", "02-GWY--1-D-0800", NOW, [(3, "11401", 0, 0), (4, "11501", "skip", "skip")])
    ways = near(EAST_MALVERN, 100, live=live)
    assert ways[1][4][:2] == [("02-GWY--1-D-0800", 16, 0, "ends"), ("02-GWY--1-D-0820", 36, None, "runs")] and near.buses == {}
    live.trip("metro", "02-GWY--1-D-0820", NOW, state=3)
    live.trip("metro", "02-GWY--1-D-0840", NOW, state=3)
    assert near(EAST_MALVERN, 100, live=live)[1][4] == [] and near.buses["2:vic-02-GWY", 0][0] == "2:vic:rail:GWY"


def works(trips, parent="", around=()):
    """Buses in place of Glen Waverley's trains, from a street near Richmond Station. A trip is `(ID, leaves, sign, last stop)`."""
    def works(mode, files):
        if mode == world.METRO:
            files["stops.txt"] += f"street,Richmond Rail Replacement Bus Stop,-37.8250,144.9950,,,{parent},1,\r\n"
            files["trips.txt"] += "".join(f"vic-02-GWY-R,daily,{t},,{sign},0,,1\r\n" for t, _, sign, _ in trips)
            files["stop_times.txt"] += "".join(f"{t},{at},{at},street,1,,0,0,\r\n{t},09:30:00,09:30:00,{end},2,,0,0,\r\n" for t, at, _, end in trips)
        if mode == world.BUS:
            files["stops.txt"] += "".join(f"near-{n},{name},{lat},144.9950,,,,1,\r\n" for n, (name, lat) in enumerate(around))
    return works


def test_planned_buses_come_after_their_train(near):
    """Three leave together at 08:10 and two at 08:25, from a street that is closer than any train."""
    ways = near(SWAN_ST, 700, change=works([
        ("a", "08:10:00", "East Malvern", "11401"), ("b", "08:10:00", "Glen Waverley", "11501"), ("c", "08:10:00", "Glen Waverley", "11501"),
        ("d", "08:25:00", "Glen Waverley", "11501"), ("e", "08:25:00", "East Malvern", "11401"), ("f", "08:40:00", "East Malvern", "11401")]))
    assert [w[:2] for w in ways] == [("2:vic-02-BEG", 1), ("2:vic-02-BEG", 0), ("2:vic-02-GWY", 1), ("2:vic-02-GWY", 0), ("2:vic-02-GWY-R", 0)]
    assert sorted(d[:2] for d in ways[-1][4]) == [("a", 8), ("b", 8), ("c", 8), ("d", 23), ("e", 23)]


@pytest.mark.parametrize("around, street", [
    # One stop 11 metres away and one 22, on the same street. The one 44 metres away doesn't count.
    ([("Richmond Station/Swan St ", -37.8251), ("Lennox St/Swan St", -37.8252), ("Swan St/Church St", -37.8254)], "Swan St"),
    ([("Richmond Station/Swan St", -37.8251), ("Swan St/Church St", -37.8252)], "-"),
    ([("Richmond Station", -37.8251)], "-"),
])
def test_where_a_replacement_bus_leaves_and_what_it_misses(near, around, street):
    near(SWAN_ST, 700, change=works([("a", "08:10:00", "East Malvern", "11401"), ("b", "08:10:00", "Glen Waverley", "11501")], "vic:rail:RMD", around))
    assert near.street == street and near.misses == {"b": ["2:vic:rail:EML"]}


@pytest.fixture
def rescue(ask):
    """What is wrong, whether it's the last one, and the other ways as `(arrives, rides)`. A ride is `trip/on/off`, counted from 0."""

    def rescue(now, to, rides, live):
        first, *rest = ask("rescue", f"rescue {{now}} {{folder}} {to}+0 {','.join(rides)}", now, live=live)
        if first == "fine":
            return None
        rescue.buses = [line.split(" ")[1:] for line in rest if line.startswith("bus")]
        ways = [line.split(" ") for line in rest if line.startswith("way")]
        return tuple(first.split(" ")[1:]), [(dt.datetime.fromtimestamp(int(w[1]), world.MELBOURNE).strftime("%H:%M"), [x for x in w[2:] if x != "walk"]) for w in ways]

    return rescue


def at(hour, minute, day=24):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=world.MELBOURNE)


TWO_BUSES = ("ride/4:21-753--1-E-0819/20261224/0/1", "ride/4:21-693--1-E-0844/20261224/0/1")


def test_a_missed_connection(rescue):
    """The bus is due at 08:43, for the 08:44."""
    now = at(8, 30)
    live = world.Live(int(now.timestamp()))
    assert rescue(now, "4:5003", TWO_BUSES, live) is None
    live.trip("bus", "21-753--1-E-0819", now, [(1, "5001", None, 240)])
    why, ways = rescue(now, "4:5003", TWO_BUSES, live)
    assert why == ("missed", "false") and ways == [("09:43", ["21-753--1-E-0819/0/1", "21-693--1-E-0914/0/1"])]
    # The bus is so late that by the timetable it's already there.
    now = at(8, 48)
    live = world.Live(int(now.timestamp()))
    live.trip("bus", "21-753--1-E-0819", now, [(1, "5001", None, 600)])
    assert rescue(now, "4:5003", TWO_BUSES, live)[1] == [("09:43", ["21-753--1-E-0819/0/1", "21-693--1-E-0914/0/1"])]
    # Off the first bus and too late, the rider starts from the stop. The 08:44 is late enough to catch after all.
    live = world.Live(int(now.timestamp()))
    live.trip("bus", "21-753--1-E-0819", now, [(1, "5001", None, 240)])
    assert rescue(now, "4:5003", TWO_BUSES, live)[1] == [("09:43", ["21-693--1-E-0914/0/1"])]
    live.trip("bus", "21-693--1-E-0844", now, [(1, "5002", None, 600)])
    assert rescue(now, "4:5003", TWO_BUSES, live) is None


@pytest.mark.parametrize("minute, first", [
    # Off at Richmond at 08:04, for the 08:20 to Belgrave.
    (3, ("09:12", ["02-GWY--1-D-0800/0/1", "02-BEG--1-D-0815/1/2"])),
    # After Richmond, off at East Malvern at 08:18, back at 08:24. The 08:45 leaves from the platform that gets to.
    (6, ("09:42", ["02-GWY--1-D-0800/0/2", "02-GWY--1-U-0810/1/3", "02-BEG--1-D-0845/0/2"])),
])
def test_getting_off_sooner(rescue, minute, first):
    """The bus after the train is cancelled. Staying on is the other way: two buses at 10:19, or a train back at 10:12."""
    now = at(8, minute)
    live = world.Live(int(now.timestamp()))
    live.trip("bus", "21-753--1-E-0849", now, state=3)
    why, ways = rescue(now, "4:5003", ("ride/2:02-GWY--1-D-0800/20261224/0/3", "ride/4:21-753--1-E-0849/20261224/0/1", "ride/4:21-693--1-E-0914/20261224/0/1"), live)
    assert why == ("cancelled", "false") and ways[0] == first
    assert ("10:12", ["02-GWY--1-D-0800/0/3", "02-GWY--1-U-0850/0/2", "02-BEG--1-D-0915/1/2"]) in ways


def test_the_same_train_from_the_stop_they_meant(rescue):
    """The 08:45 from Flinders Street calls at Richmond too, where the rider meant to change."""
    now = at(8, 0)
    live = world.Live(int(now.timestamp()))
    live.trip("metro", "02-GWY--1-U-0750", now, [(1, "11501", None, 300)])
    why, ways = rescue(now, "2:11601", ("ride/2:02-GWY--1-U-0750/20261224/0/2", "ride/2:02-BEG--1-D-0815/20261224/1/2"), live)
    assert why == ("missed", "false") and ways == [("09:42", ["02-GWY--1-U-0750/0/2", "02-BEG--1-D-0845/1/2"])]


@pytest.mark.parametrize("late, first", [
    (60, ("10:20", ["21-753--1-E-0919/0/1", "21-693--2-E-0950/0/1"])),
    (120, ("10:25", ["21-688--1-E-0915/0/1"])),
])
def test_another_change_has_to_save_5_minutes(rescue, late, first):
    """The buses are the only way in time. A train gets there at 10:12, so that one is cancelled."""
    now = at(8, 40)
    live = world.Live(int(now.timestamp()))
    live.trip("bus", "21-753--1-E-0849", now, state=3)
    live.trip("metro", "02-BEG--1-D-0915", now, state=3)
    live.trip("bus", "21-693--2-E-0950", now, [(1, "5002", None, late)])
    _, ways = rescue(now, "4:5003", ("ride/4:21-753--1-E-0849/20261224/0/1", "ride/4:21-693--1-E-0914/20261224/0/1"), live)
    assert ways[0] == first and {arrives for arrives, _ in ways} >= {"10:20" if late == 60 else "10:21", "10:25"}


def test_the_last_one(rescue):
    now = at(0, 30, day=25)
    live = world.Live(int(now.timestamp()))
    live.trip("bus", "21-753--1-E-2419", at(8, 0), [(1, "5001", None, 240)])
    why, ways = rescue(now, "4:5003", ("ride/4:21-753--1-E-2419/20261224/0/1", "ride/4:21-693--1-E-2444/20261224/0/1"), live)
    assert why == ("missed", "true") and ways == [("05:43", ["21-753--1-E-2419/0/1", "21-693--1-E-0514/0/1"])]


def test_trains_stop_running_ahead(rescue):
    """On a train to Glen Waverley, and then on the buses from East Malvern."""
    why, _ = rescue(at(8, 3), "2:11501", ("ride/2:02-GWY--1-D-0800/20261224/0/3",), fault())
    assert why[0] == "suspended" and rescue.buses == [["2", "3", "02-GWY--1-D-0800/0/2"]]
    # It's no trouble to someone who gets off before that.
    assert rescue(at(8, 3), "2:11401", ("ride/2:02-GWY--1-D-0800/20261224/0/2",), fault()) is None
    # Nor to someone whose train has left that part behind.
    assert rescue(at(8, 30), "2:11213", ("ride/2:02-GWY--1-U-0810/20261224/0/3",), fault()) is None
