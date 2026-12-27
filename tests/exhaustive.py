"""Small invented feeds full of awkward rules, and a search over them that tries everything.

The search only throws away a way to board a service that another way beats outright, so it is slow
and easy to trust. `test_planner.py` checks that ptv's planner finds the same trips.
"""

import collections
import csv
import datetime as dt
import functools
import io
import random
import zipfile
import zoneinfo

MELBOURNE = zoneinfo.ZoneInfo("Australia/Melbourne")
NEVER = 1 << 60
# What the planner promises: see `core/plan/search.blood`.
LONGEST_WALK, WORTH_A_RIDE, WALK_FOR_A_RIDE, HORIZON = 900, 1800, 300, 129_600
LONGER_WALK, WORTH_A_LONGER_WALK = 1800, 1800
# The clocks go forward on 4 October 2026, and back on 4 April 2027.
STARTS = [dt.date(2027, 4, 2), dt.date(2026, 10, 2)]

# A call is (stop, arrives, departs, pickup rule, drop-off rule).
Run = collections.namedtuple("Run", "trip route calls")
Rule = collections.namedtuple("Rule", "from_stop to_stop from_route to_route from_trip to_trip kind seconds")
# `aboard` is a run, the calls where the rider got on and will get off, and whether they could get off anywhere.
# `whole` says of the start and the end whether nobody walks on from there to another stop.
Question = collections.namedtuple("Question", "leaving at phones spare live start end aboard whole", defaults=[None, (False, False)])
Feed = collections.namedtuple("Feed", "zip runs rules links questions days on late real parent measured")


def service_start(day):
    return int(dt.datetime.combine(day, dt.time(12), MELBOURNE).timestamp()) - 43_200


def make(seed):
    r = random.Random(seed)
    tables = {}

    # Some stops stand 200 m along a street from the last, so changes can take several walks.
    stops, parent, rows = [f"s{i}" for i in range(r.randint(6, 16))], {}, []
    lat, station, close = -37.8, r.random() < .6, r.choice([.45, .95])
    if station:
        rows.append(["P", "Station", lat, 145.0, 1, ""])
        parent = {"s0": "P", "s1": "P"}
    for i, s in enumerate(stops):
        lat += .0018 if i and r.random() < close else .05
        rows.append([s, s.upper(), round(lat, 6), 145.0, 0, parent.get(s, "")])
    tables["stops.txt"] = [["stop_id", "stop_name", "stop_lat", "stop_lon", "location_type", "parent_station"], *rows]

    routes = [f"r{i}" for i in range(r.randint(2, 5))]
    tables["routes.txt"] = [["route_id", "route_short_name", "route_long_name", "route_type"], *([x, x, x, 3] for x in routes)]

    first, span = r.choice(STARTS), r.randint(2, 4)
    days = [first + dt.timedelta(k) for k in range(span)]
    odd = [d for d in days if r.random() < .6]
    tables["calendar.txt"] = [["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "start_date", "end_date"], ["all", *[1] * 7, f"{days[0]:%Y%m%d}", f"{days[-1]:%Y%m%d}"]]
    tables["calendar_dates.txt"] = [["service_id", "date", "exception_type"], *(["odd", f"{d:%Y%m%d}", 1] for d in odd)]

    patterns = []
    for _ in range(r.randint(2, 5)):
        calls = [r.choice(stops)]
        for _ in range(r.randint(1, 5)):
            if (s := r.choice(stops)) != calls[-1]:
                calls.append(s)
        calls = calls if len(calls) > 1 else stops[:2]
        # Mostly ordinary stops, and some where riders can't get on or off, or have to ask.
        patterns.append((r.choice(routes), [(s, r.choice([0] * 8 + [1, 2, 3]), r.choice([0] * 8 + [1, 2, 3])) for s in calls]))

    trips, base = {}, r.choice([7, 22, 25, 26]) * 3600
    # In half the feeds some rides are slow enough that an extra change is worth it.
    pace = r.choice([[0, 2, 5, 9, 17], [2, 5, 17, 50]])
    for n in range(r.choice([r.randint(5, 16), r.randint(16, 40)])):
        route, pattern = r.choice(patterns)
        at, calls = base + 60 * r.randint(0, 100), []
        for s, pickup, drop_off in pattern:
            leaves = at + 60 * r.choice([0, 0, 0, 1, 4])
            calls.append((s, at, leaves, pickup, drop_off))
            at = leaves + 60 * r.choice(pace)
        trips[f"t{n}"] = (route, "odd" if odd and r.random() < .25 else "all", calls)
    clock = lambda s: f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"
    tables["trips.txt"] = [["route_id", "service_id", "trip_id", "trip_headsign"], *([route, service, t, ""] for t, (route, service, _) in trips.items())]
    tables["stop_times.txt"] = [["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "pickup_type", "drop_off_type"],
                                *([t, clock(a), clock(d), s, k + 1, up, off] for t, (_, _, calls) in trips.items() for k, (s, a, d, up, off) in enumerate(calls))]

    names, last, start = list(trips), lambda t: trips[t][2][-1], lambda t: trips[t][2][0]
    # Changes a rider could really make, so that the rules get in the way of something.
    changes = [(x, j, y, i) for x in names for j in range(1, len(trips[x][2])) for y in names if y != x for i in range(len(trips[y][2]) - 1)
               if 0 <= trips[y][2][i][2] - trips[x][2][j][1] <= 720 and abs(stops.index(trips[y][2][i][0]) - stops.index(trips[x][2][j][0])) <= 1]
    r.shuffle(changes)
    changes = changes[: r.randint(3, 10)]

    rules, timed = {}, []
    for _ in range(r.choice([0, 8, 20, 30])):
        real = changes and r.random() < .85
        if real:
            x, j, y, i = r.choice(changes)
            a, b, gap = trips[x][2][j][0], trips[y][2][i][0], trips[y][2][i][2] - trips[x][2][j][1]
            if r.random() < .25:
                a, b = parent.get(a, a), parent.get(b, b)
        else:
            x, y = r.sample(names, 2)
            a, b, gap = r.choice([*stops, *parent.values()]), r.choice([*stops, *parent.values()]), 60 * r.randint(0, 9)
        by_trip = r.choice([x, "", ""]), r.choice([y, "", ""])
        by_route = r.choice([trips[x][0], ""]), r.choice([trips[y][0], ""])
        kind = r.choice([0, 1, 2, 2, 2, 3, 3])
        if real and kind == 2:
            timed.append((x, j, y, i))
        rules.setdefault((a, b, *by_route, *by_trip), (kind, max(0, gap + r.choice([-60, 0, 1, 60, 240])) if kind == 2 else ""))

    links = []
    for _ in range(r.choice([0, 6, 14])):
        a, b = r.sample(names, 2)
        soon = [(x, y) for x in names for y in names if x != y and 0 <= start(y)[1] - last(x)[1] <= 1200]
        if soon and r.random() < .8:
            a, b = r.choice(soon)
        key = (r.choice(["", last(a)[0], r.choice(stops)]), r.choice(["", start(b)[0]]), "", "", a, b)
        if any(key == k for k, _ in links) or key in rules:
            continue
        kind = r.choice([4, 4, 4, 5])
        links.append((key, kind))
        # One rule says riders may stay on board, and another says they may not.
        if kind == 4 and r.random() < .15:
            links.append((key, 5))
    tables["transfers.txt"] = [["from_stop_id", "to_stop_id", "from_route_id", "to_route_id", "from_trip_id", "to_trip_id", "transfer_type", "min_transfer_time"],
                               *([*k, *v] for k, v in rules.items()), *([*k, kind, ""] for k, kind in links)]

    inner, outer = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        for name, table in tables.items():
            csv.writer(text := io.StringIO()).writerows(table)
            z.writestr(name, text.getvalue())
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("3/google_transit.zip", inner.getvalue())

    on = [(t, d) for d in days for t, (_, service, _) in trips.items() if service == "all" or d in odd]
    runs = [Run(t, trips[t][0], [(s, service_start(d) + a, service_start(d) + e, up, off) for s, a, e, up, off in trips[t][2]]) for t, d in on]
    platforms = lambda s: ["s0", "s1"] if s == "P" else [s]
    flat = [Rule(x, y, *k[2:], kind, int(seconds or 0)) for k, (kind, seconds) in rules.items() for x in platforms(k[0]) for y in platforms(k[1])]
    become = linked(runs, trips, links)
    late = lateness(r, trips, on, {runs[i].trip for i in become}, {t for x, _, y, _ in timed for t in (x, y)})
    real = [really(x, late.get(k)) for x, k in zip(runs, on)]
    # Each run that becomes another, and when it really gets in.
    joins = [(runs[i], real[i][-1][0], runs[j]) for i in become for j in become[i]]
    asked = questions(r, stops, trips, runs, changes, timed, joins)
    # What somebody measured on some walks, mostly longer than they look, and riders who know every stop they could walk to.
    m = random.Random(seed + 1_000_000)
    pairs = [(a, b) for i, a in enumerate(stops) for b in stops[max(0, i - 2):i + 3] if a != b and parent.get(a, a) != parent.get(b, b)]
    measured = {p: m.choice([60, 200, 400, 850, 1000, 2500]) for p in pairs if m.random() < .25} if m.random() < .5 else {}
    several = lambda ends: [(s, m.randint(0, 950)) for s in m.sample(stops, m.randint(2, 5))] if m.random() < .5 else ends
    for q in m.sample(asked, 25):
        whole = m.choice([(True, False), (False, True), (True, True)])
        asked.append(q._replace(whole=whole, start=several(q.start) if whole[0] and not q.aboard else q.start, end=several(q.end) if whole[1] else q.end))
    return Feed(outer.getvalue(), runs, flat, become, asked, days, on, late, real, parent, measured)


def lateness(r, trips, on, firsts, timed):
    """How some services are running: seconds late getting to each stop and leaving it, and whether they skip it.

    A trip that becomes another runs later than most, so that the other is held up. Where a rule sets
    the time a change takes, a few minutes on either trip decide whether it can be made."""
    late = {}
    for t, day in on:
        if r.random() < .5:
            by, rows = 60 * r.choice([8, 20, 45] if t in firsts else [1, 2, 3, 4] if t in timed else [-2, 0, 1, 3, 8, 20, 45]), []
            for k in range(len(trips[t][2])):
                if r.random() < .3:
                    by += r.choice([-240, -60, -1, 1, 60, 300])
                skips = r.random() < (.25 if t in firsts and k == len(trips[t][2]) - 1 else .06)
                rows.append((by, max(by, 0) if r.random() < .2 else by, skips))
            late[t, day] = rows
    return late


def really(run, late):
    """When a run really gets to each stop and leaves it, and whether it skips it. Nothing leaves before it arrives,
    and nobody knows when a run passes a stop that it skips."""
    out, at, last = [], -NEVER, 0
    for (_, arrives, leaves, *_), (a, d, skips) in zip(run.calls, late or [(0, 0, False)] * len(run.calls)):
        if skips:
            out.append((arrives + last, leaves + last, True))
            continue
        gets_in = max(at, arrives + a)
        at = max(gets_in, leaves + d)
        last = at - leaves
        out.append((gets_in, at, skips))
    return out


def linked(runs, trips, links):
    """The runs each run turns into, for riders who stay on board: the second trip's next departure."""
    kinds = collections.defaultdict(list)
    for (from_stop, to_stop, _, _, a, b), kind in links:
        if from_stop not in ("", trips[a][2][-1][0]) or to_stop not in ("", trips[b][2][0][0]):
            continue
        for i, x in enumerate(runs):
            after = [(y.calls[0][2], j) for j, y in enumerate(runs) if y.trip == b and y.calls[0][2] >= x.calls[-1][1]] if x.trip == a else []
            if after:
                kinds[i, min(after)[1]].append(kind)
    become = collections.defaultdict(list)
    for (i, j), all_kinds in kinds.items():
        if 5 not in all_kinds:
            become[i].append(j)
    return become


def questions(r, stops, trips, runs, changes, timed, joins):
    out, around, extra = [], [], []

    def across(a, j, b, i, leaving):
        """From before one change to after it, setting out just in time."""
        on, off = trips[a][2][r.randrange(j)], trips[b][2][r.randrange(i + 1, len(trips[b][2]))]
        day = min(x.calls[0][1] for x in runs if x.trip == a) - trips[a][2][0][1] + 86_400 * r.choice([0, 0, 1])
        return [(on[0], 0)], [(off[0], 0)], day + (on[2] - 60 * r.randint(0, 5) if leaving else off[1] + 60 * r.randint(0, 5))

    for _ in range(30):
        leaving, phones = r.random() < .5, r.random() < .3
        at = r.choice(runs).calls[0][1] + 60 * r.randint(-60, 120) + (0 if leaving else 3600 * r.choice([0, 1, 2]))
        side = lambda: [(r.choice(stops), 0)] if r.random() < .6 else [(r.choice(stops), r.randint(0, 950)) for _ in range(r.randint(2, 3))]
        start, end, gap = side(), side(), None
        if changes and r.random() < .7:
            a, j, b, i = r.choice(changes)
            start, end, at = across(a, j, b, i, leaving)
            gap = trips[b][2][i][2] - trips[a][2][j][1]
        out.append(Question(leaving, at, phones, 0, False, start, end))
        if gap is not None:
            around.append((out[-1], gap))
    for change in timed[:8]:
        leaving = r.random() < .5
        start, end, at = across(*change, leaving)
        extra.append(Question(leaving, at, True, 0, True, start, end))
    for a, gets_in, b in r.choices(joins, k=18) if joins else []:
        # Staying on board as one trip becomes another, perhaps after a ride on something else.
        on, off, leaving = r.choice(a.calls[:-1]), r.choice(b.calls[1:]), r.random() < .4
        # A deadline is around when someone held up by the first trip gets there.
        held = off[1] + max(0, gets_in - b.calls[0][2])
        at = on[2] - 60 * r.randint(0, 40) if leaving else held - held % 60 + 60 * r.choice([-4, -2, -1, -1, 0, 0, 1])
        # Getting off sooner can mean a longer walk and more time to spare.
        sides = [(off[0], 0)] + [(c[0], r.randint(1, 600)) for c in b.calls[1:] if c[0] != off[0] and r.random() < .5]
        extra.append(Question(leaving, at, False, r.choice([0, 0, 120]), True, [(r.choice([on[0], on[0], r.choice(stops)]), 0)], sides))
    for _ in range(12):
        # A rider who set out a while ago, on a service that may not be where it should.
        i = r.choice([i for i, x in enumerate(runs) if len(x.calls) > 2] or [0])
        calls = runs[i].calls
        on = r.randrange(len(calls) - 1)
        off = r.randrange(on + 1, len(calls))
        at = r.randint(calls[on][2], max(calls[on][2], calls[-1][1])) + r.choice([0, 0, 60, 300, 1200])
        extra.append(Question(True, at, r.random() < .3, r.choice([0, 0, 120]), r.random() < .7, [], side(), (i, on, off, r.random() < .7)))
    # Some again, for a rider who wants as long as that change gives them, or a second more, and some by live times.
    return out + [q._replace(spare=gap + r.randint(0, 1)) for q, gap in around[:12]] + [q._replace(live=True, spare=r.choice([0, 0, 120])) for q in out[:15]] + extra


class Search:
    """One feed, with what every question about it needs: how far apart stops are, and which changes can be made."""

    def __init__(self, feed, walks):
        self.feed, self.seen, self.known = feed, collections.Counter(), {}
        stops = {c[0] for x in feed.runs for c in x.calls} | {s for q in feed.questions for s, _ in q.start + q.end} | {s for pair in walks for s in pair}
        self.stops, self.far = stops, {a: {b: 0 if a == b else walks.get((a, b), NEVER) for b in stops} for a in stops}
        for k in stops:
            for a in stops:
                for b in stops:
                    self.far[a][b] = min(self.far[a][b], self.far[a][k] + self.far[k][b])
        # A measured walk counts whatever the others add up to.
        for (a, b), seconds in feed.measured.items():
            self.far.setdefault(a, {})[b] = seconds
        self.rules = collections.defaultdict(list)
        for x in feed.rules:
            self.rules[x.from_stop, x.to_stop].append(x)

    def late(self, rides):
        """Seconds late that a rider gets off the last of these rides, each a trip, a day, a call and whether they stayed on board."""
        held = -NEVER
        for trip, day, j, stay in rides:
            if (trip, day) not in self.feed.on:
                return 0
            i = self.feed.on.index((trip, day))
            calls = self.feed.runs[i].calls
            held = there - calls[0][2] if stay else -NEVER
            there = calls[j][1] + max(held, self.feed.real[i][j][0] - calls[j][1])
        return there - calls[j][1]

    def changes(self, i, j, gets_in, longest, spare, live):
        """Each call that a rider getting off run `i` at call `j` can reach with time to spare: (run, call, walk)."""
        key = i, j, gets_in, longest, spare, live
        if key not in self.known:
            self.known[key] = [(k, n, walk) for k, b in enumerate(self.feed.runs) for n in range(len(b.calls) - 1) if (walk := self.change(i, j, gets_in, k, n, spare, live)) is not None and walk <= longest]
        return self.known[key]

    def change(self, i, j, gets_in, k, n, spare, live):
        """The walk from one run to another, if a rider can make it both by the timetable and at the times they really run."""
        a, b = self.feed.runs[i], self.feed.runs[k]
        (stop, arrives), (to, _, leaves) = a.calls[j][:2], b.calls[n][:3]
        goes = self.feed.real[k][n][1] if live else leaves
        walk = self.far[stop][to]
        if walk == NEVER or arrives + walk > leaves or gets_in + walk + spare > goes:
            return None
        most_exact = (0, 0)
        for x in self.rules[stop, to]:
            if x.from_route not in ("", a.route) or x.to_route not in ("", b.route) or x.from_trip not in ("", a.trip) or x.to_trip not in ("", b.trip):
                continue
            exact = 6 if x.from_trip and x.to_trip else 5 if x.from_trip and x.to_route or x.from_route and x.to_trip else 4 if x.from_trip or x.to_trip else 3 if x.from_route and x.to_route else 2 if x.from_route or x.to_route else 1
            most_exact = max(most_exact, (exact, NEVER if x.kind == 3 else 1 + x.seconds if x.kind == 2 else 0))
        self.seen["a rule applied"] += most_exact[0] > 0
        wait = max(0, most_exact[1] - 1)
        return walk if most_exact[1] < NEVER and arrives + wait <= leaves and gets_in + wait <= goes else None

    def answers(self, q):
        """The trips worth showing, as (rides, when it arrives or leaves, seconds walked), fewest rides first."""
        worth = self.worth_showing(self.look(q, LONGEST_WALK))
        if not worth:
            worth = self.worth_showing(self.look(q, NEVER - 1))
            self.seen["only a longer walk would do"] += len(worth) > 0
        elif (soonest := self.worth_showing(self.look(q, LONGER_WALK))[-1])[1] < worth[-1][1] - WORTH_A_LONGER_WALK:
            worth.append(soonest)
            self.seen["a longer walk was much sooner"] += 1
        return [(n, q.at + took if q.leaving else q.at - took, walked) for n, took, walked in worth]

    def worth_showing(self, found):
        kept = []
        for n in sorted(found):
            took, walked = found[n]
            if not kept or took < kept[-1][1]:
                kept.append((n, took, walked))
            elif took == kept[-1][1] and kept[-1][2] - walked >= WALK_FOR_A_RIDE * (n - kept[-1][0]):
                kept[-1] = (n, took, walked)
                self.seen["an extra ride saved walking"] += 1
        worth = [a for i, a in enumerate(kept) if not any(a[1] - b[1] > WORTH_A_RIDE * (b[0] - a[0]) for b in kept[i + 1:])]
        self.seen["a poor choice was hidden"] += len(kept) - len(worth)
        return worth

    def look(self, q, longest):
        """The best trip with each number of rides, as (how long it takes, how much of it is walking)."""
        feed, far = self.feed, self.far
        real = feed.real if q.live else [[(c[1], c[2], False) for c in x.calls] for x in feed.runs]
        allowed = (0, 2, 3) if q.phones else (0,)
        short = lambda walk: walk if walk <= longest else NEVER
        beside = lambda a, b: a == b or self.feed.parent.get(a, a) == self.feed.parent.get(b, b)
        into = {b: short(min((w + far[s][b] for s, w in q.start if not q.whole[0] or beside(s, b)), default=NEVER)) for b in self.stops}
        out = {a: short(min((far[a][s] + w for s, w in q.end if not q.whole[1] or beside(a, s)), default=NEVER)) for a in self.stops}
        on_foot = short(min((w + far[s][e] + x for s, w in q.start for e, x in q.end if not any(q.whole) or beside(s, e)), default=NEVER))
        latest = q.at + HORIZON if q.leaving else q.at
        boards = {(i, k) for i, x in enumerate(feed.runs) for k, c in enumerate(x.calls[:-1]) if c[3] in allowed and not real[i][k][2] and c[2] <= latest}

        @functools.cache
        def ends(i, k):
            """Every place to get off after boarding run `i` at call `k`, staying on as it becomes others, and when.

            Whoever stays on is as late as the run they were on, even when the next is said to be on time."""
            todo, done, places = [(i, k, -NEVER)], set(), []
            while todo:
                i, k, held = todo.pop()
                calls = feed.runs[i].calls
                gets_in = [max(there, c[1] + held) for c, (there, _, _) in zip(calls, real[i])]
                places += [(i, j, gets_in[j]) for j in range(k + 1, len(calls)) if calls[j][4] in allowed and not real[i][j][2] and (q.leaving or q.at - HORIZON <= calls[j][1] <= q.at)]
                self.seen["a late run held up those who stayed on"] += gets_in[-1] > real[i][-1][0]
                # The planner looks no further than 36 hours, even for a trip that becomes another.
                if k == len(calls) - 1 or (not q.leaving and calls[-1][2] < q.at - HORIZON):
                    continue
                for n in feed.links.get(i, []):
                    after = n, 0, gets_in[-1] - feed.runs[n].calls[0][2]
                    if after not in done and not (q.leaving and feed.runs[n].calls[0][1] > q.at + HORIZON):
                        done.add(after)
                        todo.append(after)
            return places

        # A way to be somewhere is when the rider set out (0 when they leave at a set time) and how far they walked.
        def ride(boarding):
            now = collections.defaultdict(set)
            for (i, k), ways in boarding.items():
                for end in ends(i, k):
                    now[end] |= ways
            # Setting out earlier to walk further is no use to anyone.
            return {end: {x for x in ways if not any(y != x and y[0] >= x[0] and y[1] <= x[1] for y in ways)} for end, ways in now.items()}

        found = {0: (on_foot, on_foot)} if on_foot < NEVER else {}
        boarding, rides, before = collections.defaultdict(set), 1, collections.defaultdict(set)
        for i, k in boards:
            stop, _, leaves = feed.runs[i].calls[k][:3]
            walk = into[stop]
            if walk < NEVER and (not q.leaving or q.at + walk <= min(leaves, real[i][k][1])):
                boarding[i, k].add((0 if q.leaving else leaves - walk, walk))
        if q.aboard:
            i, on, off, anywhere = q.aboard
            boarding[i, on].add((0, 0))
        while boarding and rides < 12:
            for call, ways in boarding.items():
                before[call] |= ways
            now = ride(boarding)
            if q.aboard and rides == 1:
                now = {end: ways for end, ways in now.items() if end[2] >= q.at and (anywhere or end[:2] == (i, off))}
                self.seen["already on board"] += len(now) > 1
            done = []
            for (i, j, gets_in), ways in now.items():
                stop, at = feed.runs[i].calls[j][:2]
                there = gets_in + out[stop]
                # Someone who has to be there by 9:00 is on time until the clock says 9:01.
                if out[stop] < NEVER and (q.leaving or at + out[stop] <= q.at and there < q.at - q.at % 60 + 60):
                    done += [(there - q.at if q.leaving else q.at - left, walked + out[stop]) for left, walked in ways]
            if done:
                found[rides] = min(done)
            boarding = collections.defaultdict(set)
            for (i, j, gets_in), ways in now.items():
                for k, n, walk in self.changes(i, j, gets_in, longest, q.spare, q.live):
                    if (k, n) in boards:
                        # Boarding here after more rides is no use to someone who already could, without walking further or setting out sooner.
                        new = {(left, walked + walk) for left, walked in ways if not any(y[0] >= left and y[1] <= walked + walk for y in before[k, n])}
                        if new:
                            boarding[k, n] |= new
            rides += 1
        return found
