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
    """Asks one question about the invented timetable, with these live feeds, and gives back the lines of the answer. An `old` one lends its lines on a map."""

    def ask(kind, question, now, live=None, change=lambda mode, files: None, old=None):
        (tmp_path / "feed.zip").write_bytes(world.timetable(change))
        if old:
            (tmp_path / "old.zip").write_bytes(world.timetable(old))
        for network in world.NETWORKS if live else ():
            for feed in ("trip-updates", "vehicle-positions", "service-alerts"):
                (tmp_path / f"{network}-{feed}.pb").write_bytes(live.feed(network, feed))
        (tmp_path / "questions").write_text(question.format(now=int(now.timestamp()), folder=tmp_path) + "\n")
        program = pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))
        ran = subprocess.run([program, tmp_path / "feed.zip", tmp_path / "questions", *([tmp_path / "old.zip"] if old else [])], capture_output=True, text=True, timeout=60)
        assert ran.returncode == 0, ran.stderr
        walks, *answer = ran.stdout.split(f"{kind}\n")
        # Part of a timetable has none of the other stops on a street.
        said = [[line for line in a.splitlines() if not line.startswith("street ")] for a in answer]
        assert all(a == said[0] for a in said)
        ask.walks = {(a, b): int(seconds) for _, a, b, seconds in (line.split(" ") for line in walks.splitlines())}
        return answer[0].splitlines()

    return ask


@pytest.fixture
def near(ask):
    """Each way as its route, direction, closest stop and distance, with what is due as `(trip, minutes, late, state)`. The part of the timetable that a widget opens has to say the same."""

    def near(at, metres, now=NOW, only="", **more):
        ways, near.buses, near.notices, near.street, near.misses, near.entities, near.lifts = [], {}, [], None, {}, set(), []
        question = f"{at[0]} {at[1]} {metres} {{now}} {{folder}} {only}".strip()
        for kind, *rest in (line.split(" ") for line in ask("near", f"near {question}\npart {question}", now, **more)):
            if kind == "way":
                ways.append((rest[0], int(rest[1]), rest[2], int(rest[3]), []))
            elif kind == "bus":
                near.buses[ways[-1][0], ways[-1][1]] = (rest[0], " ".join(rest[1:]))
            elif kind == "street":
                near.street = " ".join(rest)
            elif kind == "misses":
                near.misses.setdefault(ways[-1][4][-1][0], []).append(rest[0])
            elif kind == "notice":
                near.notices.append((rest[0], rest[1] == "true", " ".join(rest[4:])))
                near.entities.add(rest[2])
                near.lifts += [near.notices[-1][2]] if rest[3] == "true" else []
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


def test_streets_are_longer_than_straight_lines(ask):
    """The bus stops 57 metres from the platform at Glen Waverley. PTV times the walk between two stops on Church St, and nobody goes out to the street to change platforms."""
    def timed(mode, files):
        if mode == world.BUS:
            files["transfers.txt"] = world.table("from_stop_id,to_stop_id,transfer_type,min_transfer_time", [("5004", "5005", 2, 600)])

    def walks(first):
        ask("near", first + "near 0 0 10 {now} {folder}", NOW, change=timed)
        return [ask.walks[a, b] for a, b in (("4:5001", "2:11501"), ("2:11501", "4:5001"), ("4:5004", "4:5005"), ("2:11301", "2:11302"), ("2:FSS-door", "2:11212"))]

    straight = walks("")
    assert straight[:3] == [44, 44, 600] and straight[4] == 120
    assert walks("stretch 1.5\n") == [66, 66, *straight[2:]]


def test_nothing_close_by(near):
    assert near((-38.5, 146.5), 700) == []


def test_one_line_from_anywhere(near):
    """Someone in Brighton follows the 78. Its closest stop is 9 km away, and the 600 at their corner doesn't count."""
    assert [w[:3] + (w[4][0][1],) for w in near((-37.9050, 144.9990), 20_000, only="3:vic-03-78")] == [("3:vic-03-78", 0, "3:2321", 10)]


def test_a_line_with_several_routes(near):
    """Two operators share the 753. Another town has a 753 of its own."""
    def more(mode, files):
        if mode == world.BUS:
            files["routes.txt"] += "shares,,753,Glen Waverley - Bayswater,701,,\r\nelsewhere,,753,Showgrounds,701,,\r\n"
            files["trips.txt"] += "shares,daily,s,,Bayswater Station,0,,1\r\nelsewhere,daily,e,,Showgrounds,0,,1\r\n"
            files["stop_times.txt"] += "".join(f"{t},{at},{at},{stop},{n},,0,0,\r\n" for t, stops in (("s", ("5001", "5002")), ("e", ("5004", "5005"))) for n, (stop, at) in enumerate(zip(stops, ("08:05:00", "08:20:00")), 1))

    for route in ("4:vic-04-753", "4:shares"):
        assert [d[:2] for w in near((-37.9050, 144.9990), 99_000, only=route, change=more) for d in w[4]] == [("s", 3), ("21-753--1-E-0819", 17)]
    assert [d[:2] for w in near((-37.8793, 145.1626), 99_000, only="4:elsewhere", change=more) for d in w[4]] == [("e", 3)]


def test_a_widgets_trip_on_a_bus_in_the_middle(ask):
    """The 753 stops at neither end, so a widget only has it when the app says that this trip can need it."""
    trip = "leave {now} 0 0 0 4:5001+0 4:5002+0"
    whole = ask("question", f"{trip}\npart with 753 {trip}", NOW)
    assert [line.split(" ")[-1].split(",")[0] for line in whole] == ["21-753--1-E-0819"]
    assert ask("question", f"part with 600 {trip}", NOW) == ask("question", f"part {trip}", NOW) == ["not served"]


def test_an_added_service_is_on_the_route_that_it_follows(near):
    """A bus that only the feed has goes from Glen Waverley through Brighton, where another operator's 753 stops later today."""
    def more(mode, files):
        if mode == world.BUS:
            files["routes.txt"] += "shares,,753,Brighton - Southland,701,,\r\n"
            files["trips.txt"] += "shares,daily,s,,Southland,0,,1\r\n"
            files["stop_times.txt"] += "s,11:00:00,11:00:00,5004,1,,0,0,\r\ns,11:10:00,11:10:00,5005,2,,0,0,\r\n"

    live = world.Live(int(NOW.timestamp()))
    live.extra("bus", "added", NOW, [("5001", 8 * 60, 0), ("5002", 8 * 60 + 10, 0), ("5004", 8 * 60 + 20, 0), ("5005", 8 * 60 + 40, 0)], "753")
    assert [(w[0], w[2], [d[:2] for d in w[4]]) for w in near((-37.9050, 144.9990), 100, change=more, live=live)][1:] == [("4:vic-04-753", "4:5004", [("added", 18)])]


def test_notices_keep_their_names(near):
    """PTV changes what a notice says, and its entity stays the same. A lift matters only to some riders."""
    live = world.Live(int(NOW.timestamp()))
    live.alert("metro", "Travel Alert", routes=["vic-02-BEG"], text="Lifts are out of order at Belgrave Station.")
    live.alert("metro", "Diversion", routes=["vic-02-BEG"], text="Trains aren't using the ramp at Belgrave Station.")
    near(SWAN_ST, 700, live=live)
    assert near.entities == {"metro-0", "metro-1"} and near.lifts == ["Lifts are out of order at Belgrave Station"]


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


def test_one_line_with_the_buses_that_replace_it(near):
    buses = works([("b", "08:10:00", "Glen Waverley", "11501")])
    assert [w[:2] for w in near(SWAN_ST, 9_000, only="2:vic-02-GWY", change=buses)] == [("2:vic-02-GWY", 1), ("2:vic-02-GWY", 0), ("2:vic-02-GWY-R", 0)]


@pytest.fixture
def when(ask):
    """The days when buses replace a line's trains, as `(day, from, until, ends)`."""

    def when(line, change, first="20261224"):
        clock = lambda s: dt.datetime.fromtimestamp(int(s), world.MELBOURNE).strftime("%d %H:%M")
        return [(f[1], clock(f[2]), clock(f[3]), " ".join(x.split(":")[-1] for x in f[4:])) for f in (line.split(" ") for line in ask("works", f"works 2:vic-02-{line} {first}", NOW, change=change))]

    return when


def closed(days, trips, trains=()):
    """Buses filed under Glen Waverley's line on some days, as `(leaves, arrives, first stop, last stop)`, without the `trains` with these IDs."""
    def closed(mode, files):
        if mode == world.METRO:
            files["calendar_dates.txt"] += "".join(f"works,{day},1\r\n" for day in days)
            files["trips.txt"] = "".join(row for row in files["trips.txt"].splitlines(True) if not any(t in row for t in trains))
            files["trips.txt"] += "".join(f"vic-02-GWY-R,works,w{n},,Bus,0,,1\r\n" for n, _ in enumerate(trips))
            files["stop_times.txt"] = "".join(row for row in files["stop_times.txt"].splitlines(True) if not any(t in row for t in trains))
            files["stop_times.txt"] += "".join(f"w{n},{a},{a},{on},1,,0,0,\r\nw{n},{b},{b},{off},2,,0,0,\r\n" for n, (a, b, on, off) in enumerate(trips))
            files.pop("transfers.txt")
    return closed


def test_when_buses_replace_trains(when):
    """The last bus of a day gets in the next morning. Between them the buses cover the line from Richmond out, whichever way they go."""
    works = closed(["20270104", "20270106"], [("20:50:00", "21:20:00", "11501", "11401"), ("25:10:00", "25:40:00", "11301", "11401")])
    assert when("GWY", works) == [("20270104", "04 20:50", "05 01:40", "RMD GWY"), ("20270106", "06 20:50", "07 01:40", "RMD GWY")]
    assert when("GWY", works, "20270105") == [("20270106", "06 20:50", "07 01:40", "RMD GWY")]
    # Belgrave's trains don't go that way, and a bus to Belgrave's end of the line says nothing about where on this one.
    assert when("BEG", works) == [] and when("GWY", closed(["20270104"], [("20:50:00", "21:20:00", "11601", "11401")])) == [("20270104", "04 20:50", "04 21:20", "-")]
    assert when("GWY", lambda mode, files: None) == [] and when("GWY", works, "20280101") == []


def test_buses_that_replace_another_lines_trains_too(when):
    """Both lines share the track from Flinders Street to Richmond, and PTV files the buses under one of them."""
    there, back = ("08:00:00", "08:20:00", "11212", "11301"), ("09:00:00", "09:20:00", "11301", "11212")
    for trains, days in {
        # Belgrave's 08:15 still leaves Flinders Street. None of its trains comes back between 09:00 and 09:20.
        (): [("20270104", "04 09:00", "04 09:20", "FSS RMD")],
        # Without the 08:15, the 07:45 is there by 07:49 and the 08:45 leaves after the last bus gets in.
        ("02-BEG--1-D-0815",): [("20270104", "04 08:00", "04 09:20", "FSS RMD")],
    }.items():
        assert when("BEG", closed(["20270104"], [there, back], trains)) == days
        assert when("GWY", closed(["20270104"], [there, back], trains)) == [("20270104", "04 08:00", "04 09:20", "FSS RMD")]
    assert when("BEG", closed(["20270104"], [there])) == []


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


# The 78 runs down Church St: three stops, each a little to the side of the line.
CHURCH_ST = {"2315": (-37.8101, 144.9986), "2321": (-37.8183, 144.9977), "2325": (-37.8257, 144.9966)}


@pytest.fixture
def track(ask):
    """A ride on the 78 on a map: the whole line, and the part between two stops."""

    def track(points, on, off, trip="03-78--1-S-0808", live=None, now=None):
        """With a change for `now`, the line is only in an older timetable."""
        def draw(mode, files):
            if mode == world.TRAM:
                files["trips.txt"] = files["trips.txt"].replace('"03-78--1-S-0508",""', '"03-78--1-S-0508","78.R"')
                files["shapes.txt"] = world.table("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence", [("other", -37.9, 145.1, 1), ("other", -37.8, 145.1, 2), *(("78.R", *p, n) for n, p in points)])

        lines = ask("track", f"track 3:{trip} {on} {off} {{folder}}", NOW, live, *((now, draw) if now else (draw,)))
        return [[tuple(float(x) for x in p.split(",")) for p in line.split(" ")[1:]] for line in lines[:2]]

    return track


def close(a, b, metres):
    return abs(a[0] - b[0]) * 111_195 < metres and abs(a[1] - b[1]) * 87_800 < metres


# Down the street, with a bend 40 m to the west between the last two stops, and a point that a straight line passes 2 m from.
STREET = [(1, (-37.8090, 144.9988)), (2, (-37.8101, 144.99872)), (3, (-37.8142, 144.99827)), (4, (-37.8183, 144.9978)), (5, (-37.8220, 144.9968)), (6, (-37.8257, 144.9967)), (7, (-37.8270, 144.9966))]


def test_the_line_on_a_map(track):
    """The part someone rides starts and ends beside their stops, and keeps the bend between them."""
    whole, ride = track(STREET, 1, 2)
    assert close(whole[0], STREET[0][1], 2) and close(whole[-1], STREET[-1][1], 2) and len(whole) < len(STREET)
    assert close(ride[0], CHURCH_ST["2321"], 12) and close(ride[-1], CHURCH_ST["2325"], 12)
    assert any(close(p, (-37.8220, 144.9968), 2) for p in ride) and all(-37.8262 < lat < -37.8178 for lat, _ in ride)


def test_the_feed_can_list_a_line_in_any_order(track):
    assert track(STREET[::-1], 0, 2) == track(STREET, 0, 2)


def test_a_line_that_comes_back_the_same_way(track):
    """The tram runs past the last stop, turns and comes back to it, so the end of the line is closer to the first stop than its start."""
    there = [(-37.8120, 144.99855), (-37.8183, 144.9977), (-37.8257, 144.9966)]
    back = [(-37.8183, 144.9977), (-37.8101, 144.9986)]
    _, ride = track(list(enumerate([(-37.8103, 144.9986), *there, *back], 1)), 0, 2)
    # Only down the street once.
    assert close(ride[0], CHURCH_ST["2315"], 40) and close(ride[-1], CHURCH_ST["2325"], 12) and all(a[0] >= b[0] for a, b in zip(ride, ride[1:]))


def test_a_line_that_turns_back_at_a_stop(track):
    """It goes the wrong way first: to Swan St, then up to Bridge Rd and back, all on one straight street."""
    north, south = (-37.8183, 144.9977), (-37.8257, 144.9966)
    _, ride = track(list(enumerate([(-37.8101, 144.9986), south, north, south], 1)), 1, 2)
    assert close(ride[0], CHURCH_ST["2321"], 12) and close(ride[-1], CHURCH_ST["2325"], 12)
    _, first = track(list(enumerate([(-37.8101, 144.9986), north, (-37.8142, 144.9982), north, south], 1)), 0, 1)
    assert close(first[-1], CHURCH_ST["2321"], 12)


@pytest.mark.parametrize("points", [
    [],
    [(1, (-37.8101, 144.9986))],
    [(1, (-37.8101, 144.9986)), (2, (-37.8101, 144.9986))],
    # In another suburb, and with places that aren't numbers or on Earth.
    [(1, (-37.7000, 144.9986)), (2, (-37.7100, 144.9966))],
    [(1, ("north", 144.9986)), (2, (-37.8257, 144.9966))],
    [(1, (-37.8101, 444.9)), (2, (-37.8257, 144.9966))],
])
def test_no_line_that_makes_sense(track, points):
    """It goes straight from stop to stop, and the timetable is as good as ever."""
    whole, ride = track(points, 1, 2)
    assert whole == list(CHURCH_ST.values()) and ride == list(CHURCH_ST.values())[1:]


def test_a_line_that_misses_one_stop(track):
    """It turns off 900 m before the last stop. Only someone who gets off there can't use it."""
    street = [*STREET[:4], (5, (-37.8183, 144.9900))]
    whole, ride = track(street, 0, 1)
    assert close(whole[-1], street[-1][1], 2) and close(ride[-1], CHURCH_ST["2321"], 12)
    assert track(street, 0, 2) == [list(CHURCH_ST.values())] * 2


def test_a_tram_that_only_the_live_feed_has(track):
    """It starts at the second stop, and follows the line of the trams that the timetable has."""
    live, extra = world.Live(int(NOW.timestamp())), "vic:03078:_:R:aus._78_7001_20261224"
    live.extra("tram", extra, NOW, [("2321", 8 * 60 + 15, 0), ("2325", 8 * 60 + 19, 0)])
    assert track(STREET, 0, 1, extra, live) == track(STREET, 1, 2)


def leave_out(*unwanted):
    """Takes the calls at these stops out of the 78."""
    def change(mode, files):
        if mode == world.TRAM:
            files["stop_times.txt"] = "".join(row for row in files["stop_times.txt"].splitlines(True) if not (row.startswith('"03-78-') and any(f'"{s}"' in row for s in unwanted)))

    return change


def test_a_line_from_an_older_timetable(track):
    """Phones fetch the timetable without its lines, and keep the ones they had."""
    assert track(STREET, 0, 2, now=leave_out()) == track(STREET, 0, 2)


def test_a_new_way_of_going_takes_its_part_of_an_older_line(track):
    """The 78 now ends at the second stop, or starts there, or runs express past it."""
    whole, ride = track(STREET, 0, 1, now=leave_out("2325"))
    assert close(whole[0], ride[0], 3) and close(whole[-1], ride[-1], 3) and close(ride[0], CHURCH_ST["2315"], 12) and close(ride[-1], CHURCH_ST["2321"], 12)
    whole, ride = track(STREET, 0, 1, now=leave_out("2315"))
    assert close(whole[0], ride[0], 3) and close(whole[-1], ride[-1], 3) and close(ride[0], CHURCH_ST["2321"], 12) and close(ride[-1], CHURCH_ST["2325"], 12) and len(ride) > 2
    assert track(STREET, 0, 1, now=leave_out("2321")) == track(STREET, 0, 2)


def test_the_same_way_of_going_lends_its_line_first(ask):
    """The older timetable had an express 78 too, which goes round by another street."""
    def older(mode, files):
        if mode == world.TRAM:
            files["stop_times.txt"] = "".join(row for row in files["stop_times.txt"].splitlines(True) if not (row.startswith('"03-78--1-S-0523"') and '"2321"' in row))
            files["trips.txt"] = files["trips.txt"].replace('"03-78--1-S-0508",""', '"03-78--1-S-0508","all"').replace('"03-78--1-S-0523",""', '"03-78--1-S-0523","express"')
            ends = CHURCH_ST["2315"], CHURCH_ST["2325"]
            files["shapes.txt"] = world.table("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence", [(name, *p, n) for name, bend in (("all", (-37.8183, 144.9977)), ("express", (-37.82, 145.01))) for n, p in enumerate((ends[0], bend, ends[1]))])

    whole = ask("track", "track 3:03-78--1-S-0808 0 1 {folder}", NOW, None, leave_out("2321"), older)[0]
    assert " -37.82,145.01 " in whole


@pytest.mark.parametrize("bus", [False, True])
def test_a_replacement_bus_never_takes_the_line_of_a_train(ask, bus):
    """Both call at the same stations, and only the train goes along the railway."""
    def railway(mode, files):
        if mode == world.METRO:
            files["trips.txt"] = files["trips.txt"].replace('"02-GWY--1-D-0500",""', '"02-GWY--1-D-0500","G"')
            files["shapes.txt"] = world.table("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence", [("G", -37.8183, 144.9671, 1), ("G", -37.8400, 145.0600, 2), ("G", -37.8794, 145.1620, 3)])

    def works(mode, files):
        if mode == world.METRO and bus:
            files["trips.txt"] = "".join(row.replace('"vic-02-GWY"', '"vic-02-GWY-R"') if '"02-GWY--1-D' in row else row for row in files["trips.txt"].splitlines(True))
            del files["transfers.txt"]

    whole = ask("track", "track 2:02-GWY--1-D-0800 0 3 {folder}", NOW, None, works, railway)[0]
    assert (" -37.84,145.06" in whole) == (not bus)


# ---- a map of every line and vehicle ----------------------------------------------------------------------------------------------------------

METRES = (111_195, 87_861)


def shapes(tracks, change=lambda mode, files: None):
    """Draws each of these trips' lines, by mode and trip."""
    def draw(mode, files):
        change(mode, files)
        mine = {trip: line for (m, trip), line in tracks.items() if m == mode}
        for trip in mine:
            files["trips.txt"] = files["trips.txt"].replace(f'"{trip}",""', f'"{trip}","{trip}"')
        if mine:
            files["shapes.txt"] = world.table("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence", [(trip, *p, n) for trip, line in mine.items() for n, p in enumerate(line)])

    return draw


@pytest.fixture
def drawn(ask):
    """The strokes of each line, by route, as (latitude, longitude, lane)."""

    def drawn(tracks, area="", change=lambda mode, files: None):
        out = {}
        for line in ask("drawn", f"drawn {area}".strip(), NOW, change=shapes(tracks, change)):
            route, *corners = line.split(" ")
            out.setdefault(route, []).append([tuple(float(x) for x in c.split(",")) for c in corners])
        return out

    return drawn


def lane_at(stroke, lat):
    """How far east of the middle of the street a line that runs north or south is here, in lanes."""
    for a, b in zip(stroke, stroke[1:]):
        if min(a[0], b[0]) <= lat <= max(a[0], b[0]):
            lane = a[2] + (b[2] - a[2]) * (lat - a[0]) / (b[0] - a[0])
            return -lane if b[0] < a[0] else lane
    raise AssertionError(f"nothing at {lat}")


def length(stroke):
    return sum((((a[0] - b[0]) * METRES[0]) ** 2 + ((a[1] - b[1]) * METRES[1]) ** 2) ** 0.5 for a, b in zip(stroke, stroke[1:]))


# Straight down a street, and in from another one to share its southern half.
DOWN = [(-37.8100, 144.9980), (-37.8300, 144.9980)]
JOINS = [(-37.8200, 144.9880), (-37.8200, 144.9980), (-37.8300, 144.9980)]
T78, T1 = (world.TRAM, "03-78--1-S-0508"), (world.TRAM, "03-1--1-S-0505")


@pytest.mark.parametrize("other", [JOINS, JOINS[::-1]])
def test_trams_on_one_street_go_side_by_side(drawn, other):
    """The 1 is on the same side of the 78 whichever way each of them was drawn, and both have the middle to themselves elsewhere."""
    lines = drawn({T78: DOWN, T1: other})
    (long,), (short,) = lines["3:vic-03-78"], lines["3:vic-03-1"]
    assert lane_at(long, -37.8130) == 0 and short[0 if other is JOINS else -1][2] == 0
    assert sorted((lane_at(long, -37.8270), lane_at(short, -37.8270))) == pytest.approx([-0.5, 0.5], abs=0.1)
    assert length(long) == pytest.approx(2224, abs=5) and length(short) == pytest.approx(1990, abs=20)


def test_two_streets_that_cross_dont_share(drawn):
    across = [(-37.8200, 144.9880), (-37.8200, 145.0080)]
    lines = drawn({T78: DOWN, T1: across})
    assert all(corner[2] == 0 for stroke in lines["3:vic-03-78"] + lines["3:vic-03-1"] for corner in stroke)


@pytest.mark.parametrize("colour, lanes", [("152C6B", [0, 0]), ("BE1014", [-0.5, 0.5])])
def test_trains_of_one_colour_share_a_place(drawn, colour, lanes):
    """Signs in the City Loop call them one line, and every line there would be wider than the street."""
    def paint(mode, files):
        if mode == world.METRO:
            files["routes.txt"] = "".join(row.replace("152C6B", colour) if '"vic-02-BEG"' in row else row for row in files["routes.txt"].splitlines(True))

    lines = drawn({(world.METRO, "02-GWY--1-D-0500"): DOWN, (world.METRO, "02-BEG--1-D-0515"): DOWN}, change=paint)
    assert sorted(lane_at(lines[r][0], -37.8200) for r in ("2:vic-02-GWY", "2:vic-02-BEG")) == lanes


@pytest.mark.parametrize("metres, strokes", [(9, 1), (40, 1), (60, 2)])
def test_both_ways_along_a_railway_are_one_line(drawn, metres, strokes):
    """The tracks each way can have others between them near the city. Where they part, each has its own stroke."""
    back = [(lat, lon + metres / METRES[1]) for lat, lon in DOWN[::-1]]
    assert len(drawn({(world.METRO, "02-GWY--1-D-0500"): DOWN, (world.METRO, "02-GWY--1-U-0510"): back})["2:vic-02-GWY"]) == strokes


def test_a_branch_leaves_from_its_line(drawn):
    """The way back turns off halfway, and its stroke starts on the line that it leaves."""
    turns = [(-37.8300, 144.9980), (-37.8200, 144.9980), (-37.8200, 145.0080)]
    trunk, branch = drawn({(world.METRO, "02-GWY--1-D-0500"): DOWN, (world.METRO, "02-GWY--1-U-0510"): turns})["2:vic-02-GWY"]
    assert length(trunk) == pytest.approx(2224, abs=5) and length(branch) == pytest.approx(879, abs=20)
    assert close(branch[0][:2], (-37.8200, 144.9980), 20) and close(branch[-1][:2], (-37.8200, 145.0080), 2)


def test_a_way_that_hardly_anything_goes_isnt_on_the_map(drawn):
    """One 78 in 80 goes to the depot. The lines that stand in for trains, and lines without a track, aren't there at all."""
    def depot(mode, files):
        if mode == world.TRAM:
            files["stop_times.txt"] = "".join(row for row in files["stop_times.txt"].splitlines(True) if not (row.startswith('"03-78--1-S-0523"') and '"2325"' in row))
        if mode == world.METRO:
            files["routes.txt"] = files["routes.txt"].replace('"vic-02-GWY","","Glen Waverley"', '"vic-02-GWY","","Replacement Bus"')

    lines = drawn({T78: DOWN, (world.TRAM, "03-78--1-S-0523"): [DOWN[0], (-37.8000, 144.9980)], (world.METRO, "02-GWY--1-D-0500"): DOWN}, change=depot)
    assert list(lines) == ["3:vic-03-78"] and len(lines["3:vic-03-78"]) == 1


def test_buses_in_part_of_the_city(drawn):
    """The 600 goes out through the top of the area and comes back in, and the 753 is somewhere else."""
    loop = [(-37.9030, 144.9990), (-37.8900, 144.9990), (-37.8900, 145.0010), (-37.9160, 145.0010)]
    tracks = {(world.BUS, "26-600--1-S-0512"): loop, (world.BUS, "21-753--1-E-0519"): [(-37.8793, 145.1626), (-37.8905, 145.2350)], T78: DOWN}
    lines = drawn(tracks, "-37.91 144.99 -37.90 145.01")
    assert list(lines) == ["4:vic-04-600"] and [round(length(s), -2) for s in lines["4:vic-04-600"]] == [300, 1100]
    assert all(-37.91 <= lat <= -37.90 and lane == 0 for s in lines["4:vic-04-600"] for lat, _, lane in s)


@pytest.fixture
def moving(ask):
    """Each vehicle on a map as (trip, number, bearing), by trip. `moving.asked` has the live feeds that it took."""

    def moving(live, where="-", now=NOW, tracks={T78: DOWN}):
        asked, *found = ask("moving", f"moving {{now}} {{folder}} {where}", now, live, shapes(tracks))
        moving.asked = asked.split(" ")
        return sorted((trip, number, None if bearing == "-" else int(float(bearing))) for trip, number, _, _, _, bearing in (line.split(" ") for line in found))

    return moving


def test_vehicles_go_the_way_their_line_does(moving):
    """The feeds say 90 for all of these. The tram's line runs south, and nobody has drawn the train's."""
    live = world.Live(int(NOW.timestamp()))
    live.vehicle("tram", "03-78--1-S-0808", NOW, "3001", -37.8200, 144.9982)
    live.vehicle("metro", "02-GWY--1-D-0740", NOW, "1M-2M", -37.8500, 145.0300)
    assert moving(live) == [("02-GWY--1-D-0740", "1M-2M", 90), ("03-78--1-S-0808", "3001", 180)]
    # Nothing here needs the times, and nobody asked about buses.
    assert moving.asked == ["metro-vehicle-positions", "tram-vehicle-positions", "vline-vehicle-positions"]


def test_a_line_that_goes_both_ways_past_a_vehicle(moving):
    """The tram turns round at the end and comes back up the same street, so only its own bearing can say which way it's going."""
    live = world.Live(int(NOW.timestamp()))
    live.vehicle("tram", "03-78--1-S-0753", NOW, "3001", -37.8200, 144.9980)
    live.vehicles["tram"][0].position.bearing = 20
    assert moving(live, tracks={T78: [*DOWN, DOWN[0]]}) == [("03-78--1-S-0753", "3001", 0)]


def test_vehicles_that_have_finished(moving):
    """It's 8:02. The 7:38 was due at 7:46 and the 7:53 at 8:01. PTV says which of them is late, and says nothing about one that's there."""
    live = world.Live(int(NOW.timestamp()))
    live.vehicle("tram", "03-78--1-S-0738", NOW, "3001", -37.8200, 144.9980)
    live.vehicle("tram", "03-78--1-S-0723", NOW, "3002", -37.8200, 144.9980)
    live.vehicle("tram", "03-78--1-S-0753", NOW, "3003", -37.8256, 144.9967)
    live.trip("tram", "03-78--1-S-0738", NOW, [(3, "2325", 1200, 1200)])
    assert [v[1] for v in moving(live)] == ["3001"] and "tram-trip-updates" in moving.asked


def test_a_vehicle_that_stops_short(moving):
    """The first train is due at Glen Waverley at 8:12, but it skips the last two stations, so it finished at Richmond at 7:44."""
    live = world.Live(int(NOW.timestamp()))
    live.vehicle("metro", "02-GWY--1-D-0740", NOW, "1M-2M", -37.8240, 144.9902)
    live.vehicle("metro", "02-GWY--1-U-0730", NOW, "3M-4M", -37.8200, 144.9750)
    live.trip("metro", "02-GWY--1-D-0740", NOW, [(3, "11401", "skip", "skip"), (4, "11501", "skip", "skip")])
    assert [v[1] for v in moving(live)] == ["3M-4M"]


@pytest.mark.parametrize("minute, shown", [(51, True), (53, False)])
def test_a_bus_that_nobody_gives_a_time(moving, minute, shown):
    """It's due at 7:47 and could be a few minutes late. PTV's times for buses are too big to fetch only to find out."""
    now = NOW.replace(hour=7, minute=minute)
    live = world.Live(int(now.timestamp()))
    live.vehicle("bus", "26-600--1-S-0742", now, "BS01AB", -37.9050, 144.9990)
    assert bool(moving(live, "-37.91 144.99 -37.90 145.01", now)) == shown and "bus-trip-updates" not in moving.asked


def test_a_vehicle_on_two_trips_is_on_the_first_that_it_hasnt_finished(moving):
    """PTV goes on listing one on its last trip for some minutes. Two trains without a number aren't one train."""
    live = world.Live(int(NOW.timestamp()))
    for trip in ("03-78--1-S-0808", "03-78--1-S-0753", "03-78--1-S-0823"):
        live.vehicle("tram", trip, NOW, "3001", -37.8256, 144.9967)
    for trip in ("03-1--1-S-0805", "03-1--1-S-0735"):
        live.vehicle("tram", trip, NOW, "3002", -37.8137, 144.9655)
    for trip in ("02-GWY--1-D-0740", "02-GWY--1-U-0750"):
        live.vehicle("metro", trip, NOW, "", -37.8500, 145.0300)
    live.trip("tram", "03-1--1-S-0735", NOW, [(2, "2325", 900, 900)])
    assert [(trip, number) for trip, number, _ in moving(live)] == [("02-GWY--1-D-0740", ""), ("02-GWY--1-U-0750", ""), ("03-1--1-S-0735", "3002"), ("03-78--1-S-0808", "3001")]


def test_an_old_sighting(moving):
    """Someone can still use one from 9 minutes ago. After 10 it could be anywhere."""
    for age, shown in ((540, True), (660, False)):
        live = world.Live(int(NOW.timestamp()))
        live.age = age
        live.vehicle("tram", "03-78--1-S-0753", NOW, "3001", -37.8200, 144.9980)
        assert bool(moving(live)) == shown


def test_buses_on_a_map(moving):
    """Only those in the area, or on a line that someone asked about wherever they are."""
    live = world.Live(int(NOW.timestamp()))
    live.vehicle("bus", "26-600--1-S-0812", NOW, "BS01AB", -37.9050, 144.9990)
    live.vehicle("bus", "21-753--1-E-0749", NOW, "BS02CD", -37.8850, 145.2000)
    live.vehicle("tram", "03-78--1-S-0753", NOW, "3001", -37.8200, 144.9980)
    brighton, on = "-37.91 144.99 -37.90 145.01", lambda where: [v[1] for v in moving(live, where)]
    assert on(brighton) == ["3001", "BS01AB"] and "bus-trip-updates" not in moving.asked
    assert on("- 4:vic-04-753") == ["3001", "BS02CD"]
    assert on(f"{brighton} 4:vic-04-753") == ["3001", "BS02CD", "BS01AB"]


def test_a_vehicle_that_the_timetable_leaves_out(moving):
    """The times say where it goes. For a bus they're only worth fetching when it's somewhere on the map."""
    live, extra, brighton = world.Live(int(NOW.timestamp())), "vic:04600:_:R:aus._600_7001_20261224", "-37.91 144.99 -37.90 145.01"
    live.extra("bus", extra, NOW, [("5004", 7 * 60 + 58, 0), ("5005", 8 * 60 + 7, 0)])
    live.vehicle("bus", extra, NOW, "BS01AB", -37.9050, 144.9990)
    assert moving(live, brighton) == [(extra, "BS01AB", 90)] and moving.asked[-1] == "bus-trip-updates"
    assert moving(live, "-37.86 144.99 -37.85 145.01") == [] and moving.asked[-1] == "bus-vehicle-positions"
