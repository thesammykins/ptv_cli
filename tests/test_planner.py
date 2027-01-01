"""Compare the planner with an exhaustive search and check step-free journeys on invented feeds."""

import collections
import datetime as dt
import io
import os
import pathlib
import subprocess
import zipfile

import pytest

import exhaustive
from world import clock, service_start, table

# Each group is one test, so that a long run can use every core. This many feeds still meet every hard case below.
FEEDS_IN_A_GROUP = 40


def pytest_generate_tests(metafunc):
    if "group" in metafunc.fixturenames:
        groups = max(1, metafunc.config.getoption("--feeds") // FEEDS_IN_A_GROUP)
        metafunc.parametrize("group, groups", [(n, groups) for n in range(groups)], ids=str)


@pytest.fixture(scope="module")
def plancheck():
    return pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))


def ask(program, feed, folder):
    """The planner's walks, then its trips for each question, or None where it says the day isn't covered. Then the same from the part of the timetable that a widget opens, for riders who haven't set out."""
    side = lambda doors, whole: ",".join(f"3:{s}+{w}{'+whole' * whole}" for s, w in doors)
    def start(q):
        if not q.aboard:
            return side(q.start, q.whole[0])
        (trip, day), (_, on, off, anywhere) = feed.on[q.aboard[0]], q.aboard
        return f"aboard/3:{trip}/{day:%Y%m%d}/{on}/{off}/{int(anywhere)}"

    running = "".join(f"running 3:{trip} {day:%Y%m%d} {','.join('skips' if skips else f'{a}+{d}' for a, d, skips in calls)}\n" for (trip, day), calls in feed.late.items())
    measured = "".join(f"measured 3:{a} 3:{b} {seconds}\n" for (a, b), seconds in feed.measured.items())
    questions = [f"{'leave' if q.leaving else 'arrive'} {q.at} {int(q.phones)} {q.spare} {int(q.live)} {start(q)} {side(q.end, q.whole[1])}\n" for q in feed.questions]
    parts = [f"part {line}" for line, q in zip(questions, feed.questions) if not q.aboard]
    walks, answers = ask_lines(program, feed.zip, folder, running + measured + "".join(questions + parts))
    return walks, answers[:len(questions)], answers[len(questions):]


def ask_lines(program, feed, folder, questions):
    (folder / "feed.zip").write_bytes(feed)
    (folder / "questions").write_text(questions)
    ran = subprocess.run([program, folder / "feed.zip", folder / "questions"], capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stderr
    walks, answers = {}, []
    for line in ran.stdout.splitlines():
        kind, *rest = line.split(" ")
        if kind == "walk":
            walks[rest[0][2:], rest[1][2:]] = int(rest[2])
        elif kind == "question":
            answers.append([])
        elif kind == "not":
            answers[-1] = None
        else:
            rides = [x.split(",") for x in rest[5:] if x]
            answers[-1].append([int(x) for x in rest[:5]] + [[(trip, dt.date(1970, 1, 1) + dt.timedelta(int(day)), int(j), stay == "true") for trip, day, j, stay in rides]])
    return walks, answers


def test_the_planner_finds_what_trying_everything_finds(group, groups, pytestconfig, tmp_path, plancheck):
    seen = collections.Counter()
    for seed in range(group, pytestconfig.getoption("--feeds"), groups):
        feed = exhaustive.make(seed)
        walks, answers, parts = ask(plancheck, feed, tmp_path)
        assert len(answers) == len(feed.questions)
        # A widget's part of the timetable has no stop that isn't on a line, so nobody walks by way of one. It has the day before, the day itself and the day after, and only the services for a trip within a day of the time asked for.
        on_foot, on_lines = {s for pair in walks for s in pair}, {call[0] for run in feed.runs for call in run.calls}
        for (q, whole), part in zip(((q, a) for q, a in zip(feed.questions, answers) if not q.aboard), parts, strict=True):
            today = dt.datetime.fromtimestamp(q.at, exhaustive.MELBOURNE).date()
            if on_foot <= on_lines and None not in (whole, part) and all(abs(day - today).days <= 1 for trip in whole for _, day, _, _ in trip[5]) and all(trip[1] <= q.at + 86_400 if q.leaving else trip[0] >= q.at - 86_400 for trip in whole):
                assert part == whole, f"feed {seed}, {q}"
                seen["part of the timetable was enough"] += any(trip[5] for trip in whole)
        search, unmeasured = exhaustive.Search(feed, walks), exhaustive.Search(feed._replace(measured={}), walks)
        for q, got in zip(feed.questions, answers):
            if got is None:
                assert not feed.days[0] <= dt.datetime.fromtimestamp(q.at, exhaustive.MELBOURNE).date() <= feed.days[-1], (seed, q)
                continue
            want = search.answers(q)
            have = [(rides, arrive + (search.late(taken) if q.live and taken else 0) if q.leaving else depart, walked) for depart, arrive, rides, _, walked, taken in got]
            assert have == want, f"feed {seed}, {q}"
            seen["trips"] += len(have)
            seen["a choice"] += len(have) > 1
            seen["a tight change was avoided"] += q.spare > 0 and have != search.answers(q._replace(spare=0))
            seen["live times mattered"] += q.live and have != search.answers(q._replace(live=False))
            seen["nobody walked on to another stop"] += any(q.whole) and have != search.answers(q._replace(whole=(False, False)))
            seen["a measured walk mattered"] += bool(feed.measured) and have != unmeasured.answers(q)
            seen["stayed on board"] += any(x[3] for x in got)
        seen += search.seen
    # The feeds have to put the planner to the test.
    for hard in ("a rule applied", "a tight change was avoided", "live times mattered", "a late run held up those who stayed on", "an extra ride saved walking", "only a longer walk would do", "a longer walk was much sooner", "a poor choice was hidden", "a choice", "stayed on board", "already on board", "nobody walked on to another stop", "a measured walk mattered", "part of the timetable was enough"):
        assert seen[hard], f"no feed tested this: {hard} {dict(seen)}"


STEP_FREE_DAY = dt.date(2026, 12, 24)


@pytest.fixture(scope="module")
def step_free_feed():
    # Two separate corridors. Only the platforms within the interchange are close enough to walk between.
    stops = [
        ("A", -37.80, 0, "", 1), ("N", -37.83, 0, "", 2), ("U", -37.86, 0, "", 0), ("D", -37.89, 0, "", 1),
        ("X", -37.95, 0, "", 1), ("S", -37.98, 1, "", 1), ("P1", -37.9801, 0, "S", 1),
        ("P2", -37.9802, 0, "S", 1), ("Y", -38.01, 0, "", 1),
    ]
    runs = [
        # The same stop pattern has a different vehicle at each time. A rider can pass through N and U.
        (name, "r1", access, [(s, start + 5 * i) for i, s in enumerate("ANUD")])
        for name, start, access in [("no-early", 480, 2), ("unknown-early", 485, 0), ("yes", 490, 1), ("unknown-late", 495, 0), ("no-late", 500, 2)]
    ] + [
        ("in", "r2", 1, [("X", 540), ("P1", 550)]),
        ("tight", "r3", 1, [("P2", 552), ("Y", 562)]),
        ("roomy", "r3", 1, [("P2", 554), ("Y", 564)]),
    ]
    inner, outer = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("stops.txt", table("stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,wheelchair_boarding",
                                      [(s, s, lat, 145.0, kind, parent, access) for s, lat, kind, parent, access in stops]))
        z.writestr("routes.txt", table("route_id,route_short_name,route_type", [(r, r, 0) for r in ("r1", "r2", "r3")]))
        z.writestr("calendar_dates.txt", table("service_id,date,exception_type", [("day", f"{STEP_FREE_DAY:%Y%m%d}", 1)]))
        z.writestr("trips.txt", table("route_id,service_id,trip_id,wheelchair_accessible", [(r, "day", t, a) for t, r, a, _ in runs]))
        z.writestr("stop_times.txt", table("trip_id,arrival_time,departure_time,stop_id,stop_sequence",
                                           [(t, clock(m), clock(m), s, i) for t, _, _, calls in runs for i, (s, m) in enumerate(calls, 1)]))
        z.writestr("pathways.txt", table("pathway_id,from_stop_id,to_stop_id,pathway_mode,is_bidirectional,traversal_time",
                                         [(name, "P1", "P2", mode, 1, seconds) for name, mode, seconds in [("stairs", 2, 30), ("escalator", 4, 45), ("lift", 5, 180)]]))
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("3/google_transit.zip", inner.getvalue())
    return outer.getvalue()


@pytest.mark.parametrize("direction", ["leave", "arrive"])
def test_step_free_planning(direction, step_free_feed, plancheck, tmp_path):
    def ask_step_free(start, end, minute, modes):
        at = service_start(STEP_FREE_DAY) + 60 * minute
        base = f"{direction} {at} 0 0 0 3:{start}+0 3:{end}+0"
        questions = "".join(f"{base} {mode}\n" if mode else f"{base}\n" for mode in modes)
        _, answers = ask_lines(plancheck, step_free_feed, tmp_path, questions)
        assert len(answers) == len(modes)
        return answers

    def taken(answer):
        return [(walked, [trip for trip, _, _, _ in rides]) for _, _, _, _, walked, rides in answer]

    modes = ("", "any", "step-free", "unconfirmed")
    reverse = direction == "arrive"
    side = "late" if reverse else "early"
    default, any_access, confirmed, unconfirmed = ask_step_free("A", "D", 515 if reverse else 480, modes)
    assert default == any_access
    assert taken(any_access) == [(0, [f"no-{side}"])]
    assert taken(confirmed) == [(0, ["yes"])]
    assert taken(unconfirmed) == [(0, [f"unknown-{side}"])]

    # A confirmed vehicle actually serves each stop in the search window: the stops decide whether to ride.
    for start, end, allowed in [("A", "U", True), ("U", "D", True), ("A", "N", False), ("N", "D", False)]:
        any_access, confirmed, unconfirmed = ask_step_free(start, end, 505 if reverse else 490, modes[1:])
        assert any_access and confirmed == [] and bool(unconfirmed) == allowed, (start, end, direction)

    # The stairs and escalator both make the tight connection; only the lift is step-free.
    default, any_access, confirmed, unconfirmed = ask_step_free("X", "Y", 562 if reverse else 540, modes)
    assert default == any_access
    assert taken(any_access) == [(30, ["in", "tight"])]
    if reverse:
        assert confirmed == unconfirmed == []
        confirmed, unconfirmed = ask_step_free("X", "Y", 564, modes[2:])
    assert taken(confirmed) == taken(unconfirmed) == [(180, ["in", "roomy"])]
