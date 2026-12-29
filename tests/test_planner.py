"""The planner against a search that tries everything, on invented feeds."""

import collections
import datetime as dt
import os
import pathlib
import subprocess

import exhaustive

# Each group is one test, so that a long run can use every core. This many feeds still meet every hard case below.
FEEDS_IN_A_GROUP = 40


def pytest_generate_tests(metafunc):
    groups = max(1, metafunc.config.getoption("--feeds") // FEEDS_IN_A_GROUP)
    metafunc.parametrize("group, groups", [(n, groups) for n in range(groups)], ids=str)


def ask(program, feed, folder):
    """The planner's walks, then its trips for each question, or None where it says the day isn't covered. Then the same from the part of the timetable that a widget opens, for riders who haven't set out."""
    (folder / "feed.zip").write_bytes(feed.zip)
    side = lambda doors, whole: ",".join(f"3:{s}+{w}{'+whole' * whole}" for s, w in doors)
    def start(q):
        if not q.aboard:
            return side(q.start, q.whole[0])
        (trip, day), (_, on, off, anywhere) = feed.on[q.aboard[0]], q.aboard
        return f"aboard/3:{trip}/{day:%Y%m%d}/{on}/{off}/{int(anywhere)}"

    running = "".join(f"running 3:{trip} {day:%Y%m%d} {','.join('skips' if skips else f'{a}+{d}' for a, d, skips in calls)}\n" for (trip, day), calls in feed.late.items())
    measured = "".join(f"measured 3:{a} 3:{b} {seconds}\n" for (a, b), seconds in feed.measured.items())
    questions = [f"{'leave' if q.leaving else 'arrive'} {q.at} {int(q.phones)} {q.spare} {int(q.live)} {start(q)} {side(q.end, q.whole[1])}\n" for q in feed.questions]
    (folder / "questions").write_text(running + measured + "".join(questions + [f"part {line}" for line, q in zip(questions, feed.questions) if not q.aboard]))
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
    return walks, answers[:len(questions)], answers[len(questions):]


def test_the_planner_finds_what_trying_everything_finds(group, groups, pytestconfig, tmp_path):
    program = pathlib.Path(os.environ.get("PLANCHECK", pathlib.Path(__file__).parent.parent / "build/plancheck"))
    seen = collections.Counter()
    for seed in range(group, pytestconfig.getoption("--feeds"), groups):
        feed = exhaustive.make(seed)
        walks, answers, parts = ask(program, feed, tmp_path)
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
