"""An invented Victoria: a timetable, the live feeds about it, and what the Timetable API says.

Places are real, so suburbs and distances are too. Services are made up, and simple enough to work
out by hand: every line runs daily from 05:00 until after midnight, at the same minutes each hour.
"""

import datetime as dt
import io
import zipfile
import zoneinfo

from google.transit import gtfs_realtime_pb2 as gtfs_rt

MELBOURNE = zoneinfo.ZoneInfo("Australia/Melbourne")
FIRST_DAY, LAST_DAY = "20260901", "20270430"

# The feed's own folder numbers.
VLINE, METRO, TRAM, BUS = 1, 2, 3, 4

# id, name, lat, lon, PTV number, parent, kind (0 platform, 1 station, 2 entrance), platform sign
STOPS = {
    METRO: [
        ("vic:rail:FSS", "Flinders Street Station", -37.8183, 144.9671, 1071, "", 1, ""),
        ("11212", "Flinders Street Station", -37.81809, 144.96627, 1071, "vic:rail:FSS", 0, "1"),
        ("11213", "Flinders Street Station", -37.81814, 144.96649, 1071, "vic:rail:FSS", 0, "2"),
        ("FSS-door", "Swanston St", -37.8178, 144.9676, 0, "vic:rail:FSS", 2, ""),
        ("vic:rail:RMD", "Richmond Station", -37.8240, 144.9902, 1162, "", 1, ""),
        ("11301", "Richmond Station", -37.8240, 144.9901, 1162, "vic:rail:RMD", 0, "1"),
        ("11302", "Richmond Station", -37.8241, 144.9903, 1162, "vic:rail:RMD", 0, "2"),
        ("vic:rail:EML", "East Malvern Station", -37.8770, 145.0694, 1057, "", 1, ""),
        ("11401", "East Malvern Station", -37.8770, 145.0693, 1057, "vic:rail:EML", 0, "1"),
        ("11402", "East Malvern Station", -37.8771, 145.0695, 1057, "vic:rail:EML", 0, "2"),
        ("vic:rail:GWY", "Glen Waverley Station", -37.8795, 145.1621, 1078, "", 1, ""),
        ("11501", "Glen Waverley Station", -37.8795, 145.1620, 1078, "vic:rail:GWY", 0, "1"),
        ("vic:rail:BEG", "Belgrave Station", -37.9091, 145.3553, 1018, "", 1, ""),
        ("11601", "Belgrave Station", -37.9091, 145.3552, 1018, "vic:rail:BEG", 0, "1"),
    ],
    TRAM: [
        ("2315", "Church St/Victoria St #21", -37.8101, 144.9986, 2315, "", 0, ""),
        ("2321", "Bridge Rd/Church St  #15", -37.8183, 144.9977, 2321, "", 0, ""),
        ("2325", "Swan St/Church St #72", -37.8257, 144.9966, 2325, "", 0, ""),
        ("302077", "6-Swanston St/Bourke St", -37.8138, 144.9655, 2077, "", 1, ""),
        ("302078", "Swanston St/Bourke St #6", -37.8137, 144.9654, 2077, "302077", 0, ""),
        ("302079", "", -37.8140, 144.9656, 0, "302077", 2, ""),
    ],
    BUS: [
        ("5001", "Glen Waverley Station/Railway Pde", -37.8793, 145.1626, 15001, "", 0, ""),
        ("5002", "Scoresby Rd/Ferntree Gully Rd ", -37.8905, 145.2350, 15002, "", 0, ""),
        ("5003", "Belgrave Station/Belgrave-Gembrook Rd", -37.9095, 145.3548, 15003, "", 0, ""),
        ("5004", "Church St/Bay St", -37.9050, 144.9990, 15004, "", 0, ""),
        ("5005", "Church St/Carpenter St", -37.9160, 144.9995, 15005, "", 0, ""),
        ("5006", "Jells Rd/Wellington Rd", -37.9080, 145.1900, 15006, "", 0, ""),
    ],
    VLINE: [
        ("vic:rail:SSS", "Southern Cross Railway Station", -37.8183, 144.9525, 1181, "", 1, ""),
        ("20043", "Southern Cross Station", -37.81816, 144.95217, 1181, "vic:rail:SSS", 0, ""),
        ("26524", "Southern Cross Station", -37.81672, 144.95202, 1181, "vic:rail:SSS", 0, ""),
        ("vic:rail:BAT", "Ballarat Railway Station ", -37.5588, 143.8592, 1509, "", 1, ""),
        ("20293", "Ballarat Station", -37.5588, 143.8591, 1509, "vic:rail:BAT", 0, ""),
        ("vic:rail:WED", "Wendouree Railway Station", -37.5400, 143.8212, 1589, "", 1, ""),
        ("43469", "Wendouree Station", -37.5397, 143.8200, 1589, "vic:rail:WED", 0, ""),
    ],
}

# id, short name, long name, GTFS route_type
ROUTES = {
    METRO: [
        ("vic-02-GWY", "Glen Waverley", "Glen Waverley Line", 400),
        ("vic-02-BEG", "Belgrave", "Belgrave Line", 400),
        ("vic-02-GWY-R", "Replacement Bus", "Glen Waverley Line", 400),
    ],
    TRAM: [("vic-03-78", "78", "North Richmond -  Balaclava", 0), ("vic-03-1", "1", "East Coburg - South Melbourne Beach", 0)],
    BUS: [
        ("vic-04-753", "753", "Glen Waverley - Bayswater", 701),
        ("vic-04-693", "693", "Belgrave - Oakleigh", 701),
        ("vic-04-600", "600", "Southland - St Kilda", 701),
        ("vic-04-688", "688", "Glen Waverley - Belgrave direct", 701),
        ("vic-04-tb", "Telebus 1", "Wheelers Hill on request", 3),
    ],
    VLINE: [("vic-01-BAT", "Ballarat", "Ballarat - Melbourne", 2)],
}


class Line:
    """Trips that leave at the same minutes past every hour. `calls` is (stop, arrives, departs, pickup, drop off)."""

    def __init__(self, mode, code, route, sign, direction, minutes, calls, first=5, last=24, block=None):
        self.mode, self.code, self.route, self.sign, self.direction = mode, code, route, sign, direction
        self.minutes, self.calls, self.first, self.last, self.block = minutes, calls, first, last, block

    def trips(self):
        for hour in range(self.first, self.last + 1):
            for minute in self.minutes:
                yield f"{self.code}-{hour:02}{minute:02}", hour * 60 + minute


LINES = [
    # Flinders Street to Glen Waverley in 32 minutes, and back.
    Line(METRO, "02-GWY--1-D", "vic-02-GWY", "Glen Waverley", 0, [0, 20, 40], [("11212", 0, 0), ("11301", 4, 5), ("11401", 18, 18), ("11501", 32, 32)]),
    Line(METRO, "02-GWY--1-U", "vic-02-GWY", "Flinders Street", 1, [10, 30, 50], [("11501", 0, 0), ("11402", 14, 14), ("11302", 27, 28), ("11213", 32, 32)]),
    # A Belgrave train that becomes a Glen Waverley one at Flinders Street, for riders who stay on.
    Line(METRO, "02-BEG--1-U", "vic-02-BEG", "Flinders Street", 1, [5], [("11601", 0, 0), ("11302", 50, 51), ("11212", 55, 55)], block="B1"),
    Line(METRO, "02-BEG--1-D", "vic-02-BEG", "Belgrave", 0, [15, 45], [("11213", 0, 0), ("11301", 4, 5), ("11601", 57, 57)]),
    Line(TRAM, "03-78--1-S", "vic-03-78", "Balaclava", 0, [8, 23, 38, 53], [("2315", 0, 0), ("2321", 4, 4), ("2325", 8, 8)]),
    Line(TRAM, "03-1--1-S", "vic-03-1", "South Melbourne Beach", 0, [5, 35], [("302078", 0, 0), ("2325", 20, 20)]),
    Line(BUS, "21-753--1-E", "vic-04-753", "Bayswater Station", 0, [19, 49], [("5001", 0, 0), ("5002", 24, 24)]),
    Line(BUS, "21-693--1-E", "vic-04-693", "Belgrave Station", 0, [14, 44], [("5002", 0, 0), ("5003", 29, 29)]),
    # An easier change from the 09:19 bus than the 09:44 is.
    Line(BUS, "21-693--2-E", "vic-04-693", "Belgrave Station", 0, [50], [("5002", 0, 0), ("5003", 29, 29)], first=9, last=9),
    # No changes, but 12 minutes slower than two buses in the morning and 52 in the afternoon.
    Line(BUS, "21-688--1-E", "vic-04-688", "Belgrave Station", 0, [15], [("5001", 0, 0), ("5003", 70, 70)], first=8, last=10),
    Line(BUS, "21-688--2-E", "vic-04-688", "Belgrave Station", 0, [15], [("5001", 0, 0), ("5003", 110, 110)], first=14, last=16),
    Line(BUS, "26-600--1-S", "vic-04-600", "Southland", 0, [12, 42], [("5004", 0, 0), ("5005", 5, 5)]),
    # Riders have to phone ahead at the first stop.
    Line(BUS, "52-TB1--1-E", "vic-04-tb", "Wheelers Hill", 0, [30], [("5001", 0, 0, 2, 0), ("5006", 12, 12)], first=8, last=17),
    Line(VLINE, "01-BAT--1-U", "vic-01-BAT", "Southern Cross", 1, [18], [("43469", 0, 0), ("20293", 7, 10), ("20043", 88, 88)]),
    Line(VLINE, "01-BAT--1-D", "vic-01-BAT", "Wendouree", 0, [16], [("20043", 0, 0), ("20293", 78, 80), ("43469", 87, 87)]),
]

# Both of a pair have to run for riders to stay on: the 05 from Belgrave gets in on the hour.
STAY_ON = [(f"02-BEG--1-U-{h:02}05", f"02-GWY--1-D-{h + 1:02}00") for h in range(5, 24)]


def clock(minutes):
    return f"{minutes // 60:02}:{minutes % 60:02}:00"


def table(header, rows):
    # PTV's files start with a byte order mark and quote every value.
    lines = [header] + [",".join('"' + str(v).replace('"', '""') + '"' for v in r) for r in rows]
    return "﻿" + "\r\n".join(lines) + "\r\n"


def folder(mode):
    lines = [line for line in LINES if line.mode == mode]
    files = {
        "agency.txt": table("agency_id,agency_name,agency_url,agency_timezone", [("1", "PTV", "https://www.ptv.vic.gov.au", "Australia/Melbourne")]),
        "stops.txt": table(
            "stop_id,stop_name,stop_lat,stop_lon,stop_url,location_type,parent_station,wheelchair_boarding,platform_code",
            [(i, n, la, lo, f"https://transport.vic.gov.au/stop/{number}/?utm_source=x" if number else "", kind or "", up, 1, sign) for i, n, la, lo, number, up, kind, sign in STOPS[mode]],
        ),
        "routes.txt": table("route_id,agency_id,route_short_name,route_long_name,route_type,route_color,route_text_color", [(i, "", s, n, k, "152C6B", "FFFFFF") for i, s, n, k in ROUTES[mode]]),
        "calendar.txt": table("service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date", [("daily", *[1] * 7, FIRST_DAY, LAST_DAY)]),
        # Nothing at all runs on 1 February 2027.
        "calendar_dates.txt": table("service_id,date,exception_type", [("daily", "20270201", 2)]),
        "trips.txt": table(
            "route_id,service_id,trip_id,shape_id,trip_headsign,direction_id,block_id,wheelchair_accessible",
            [(line.route, "daily", trip, "", line.sign, line.direction, line.block or "", 1) for line in lines for trip, _ in line.trips()],
        ),
        "stop_times.txt": table(
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence,stop_headsign,pickup_type,drop_off_type,shape_dist_traveled",
            [
                (trip, clock(start + c[1]), clock(start + c[2]), c[0], n + 1, "", *(c[3:] if len(c) > 3 else (1 if n + 1 == len(line.calls) else 0, 1 if n == 0 else 0)), "")
                for line in lines
                for trip, start in line.trips()
                for n, c in enumerate(line.calls)
            ],
        ),
    }
    if mode == METRO:
        files["transfers.txt"] = table(
            "from_stop_id,to_stop_id,from_route_id,to_route_id,from_trip_id,to_trip_id,transfer_type,min_transfer_time",
            [("11212", "11212", "vic-02-BEG", "vic-02-GWY", a, b, 4, "") for a, b in STAY_ON],
        )
        walkways = [("FSS-1", "FSS-door", "11212", 120, "Platform 1"), ("FSS-2", "FSS-door", "11213", 60, "Platform 2"), ("FSS-12", "11212", "11213", 60, "")]
        files["pathways.txt"] = table("pathway_id,from_stop_id,to_stop_id,pathway_mode,is_bidirectional,length,traversal_time,signposted_as", [(i, a, b, 1, 1, s, s, sign) for i, a, b, s, sign in walkways])
    return files


def timetable(change=lambda mode, files: None):
    """The published feed: a zip of zips. `change` can edit a folder's files first."""
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as published:
        for mode in (VLINE, METRO, TRAM, BUS):
            files, inner = folder(mode), io.BytesIO()
            change(mode, files)
            with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
                for name, text in files.items():
                    z.writestr(zipfile.ZipInfo(name, (2026, 12, 17, 4, 0, 0)), text)
            published.writestr(zipfile.ZipInfo(f"{mode}/google_transit.zip", (2026, 12, 17, 4, 0, 0)), inner.getvalue())
    return outer.getvalue()


def service_start(day):
    """What a day's times count from: noon less 12 hours, which isn't midnight when the clocks change."""
    return int(dt.datetime(day.year, day.month, day.day, 12, tzinfo=MELBOURNE).timestamp()) - 12 * 3600


class Live:
    """The live feeds at one moment."""

    def __init__(self, now):
        self.now, self.trips, self.vehicles, self.alerts = now, {n: [] for n in NETWORKS}, {n: [] for n in NETWORKS}, {n: [] for n in NETWORKS}
        self.down, self.age = set(), 5

    def trip(self, network, trip, day, calls=(), state=0):
        """`calls` is (place in the trip, stop, seconds late arriving, seconds late leaving). A stop that will be skipped has "skip" for both."""
        update = gtfs_rt.TripUpdate()
        update.trip.trip_id, update.trip.start_date, update.trip.schedule_relationship = trip, day.strftime("%Y%m%d"), state
        line = next(x for x in LINES if any(trip == t for t, _ in x.trips()))
        start = service_start(day) + dict(line.trips())[trip] * 60
        for place, stop, arrives, leaves in calls:
            call, planned = update.stop_time_update.add(), line.calls[place - 1]
            call.stop_sequence, call.stop_id = place, stop
            if arrives == "skip":
                call.schedule_relationship = 1
                continue
            for event, late, due in ((call.arrival, arrives, planned[1]), (call.departure, leaves, planned[2])):
                if late is not None:
                    event.delay, event.time = late, start + due * 60 + late
        self.trips[network].append(update)

    def extra(self, network, trip, day, calls, route=""):
        """A service that the timetable doesn't have. `calls` is (stop, minutes after midnight, seconds late), or "skip" for the last."""
        update = gtfs_rt.TripUpdate()
        update.trip.trip_id, update.trip.start_date, update.trip.schedule_relationship, update.trip.route_id = trip, day.strftime("%Y%m%d"), 1, route
        update.trip.start_time = clock(calls[0][1])
        for place, (stop, minutes, late) in enumerate(calls, 1):
            call = update.stop_time_update.add(stop_sequence=place, stop_id=stop)
            if late == "skip":
                call.schedule_relationship = 1
                continue
            for event in [call.departure] if place == 1 else [call.arrival, call.departure]:
                event.delay, event.time = late, service_start(day) + minutes * 60 + late
        self.trips[network].append(update)

    def vehicle(self, network, trip, day, number, lat, lon, start=""):
        """The feeds put what is painted on a vehicle in `id`. Trams have their class in `label`."""
        v = gtfs_rt.VehiclePosition()
        v.trip.trip_id, v.trip.start_date, v.trip.start_time, v.vehicle.id, v.vehicle.label = trip, day.strftime("%Y%m%d"), start, number, "Z3" if network == "tram" else ""
        v.position.latitude, v.position.longitude, v.position.bearing, v.timestamp = lat, lon, 90, self.now - self.age
        self.vehicles[network].append(v)

    def alert(self, network, title, routes=(), stops=(), text=None):
        a = gtfs_rt.Alert()
        a.header_text.translation.add(text=title, language="en")
        a.description_text.translation.add(text=text or f"{title}.  More at the station.", language="en")
        a.active_period.add(start=self.now - 3600, end=self.now + 86400)
        for r in routes:
            a.informed_entity.add(route_id=r)
        for s in stops:
            a.informed_entity.add(stop_id=s)
        self.alerts[network].append(a)

    def feed(self, network, kind):
        message = gtfs_rt.FeedMessage()
        message.header.gtfs_realtime_version, message.header.timestamp = "2.0", self.now - self.age
        message.header.incrementality = 0
        for n, x in enumerate({"trip-updates": self.trips, "vehicle-positions": self.vehicles, "service-alerts": self.alerts}[kind][network]):
            entity = message.entity.add(id=f"{network}-{n}")
            {"trip-updates": entity.trip_update, "vehicle-positions": entity.vehicle, "service-alerts": entity.alert}[kind].CopyFrom(x)
        return message.SerializeToString()


NETWORKS = ("metro", "tram", "bus", "vline")

# route_type, route_id, name, number, GTFS id, then the directions as (id, name)
API_ROUTES = [
    (0, 7, "Glen Waverley", "", "2-GWY", [(1, "City"), (6, "Glen Waverley")]),
    (0, 2, "Belgrave", "", "2-BEG", [(1, "City"), (3, "Belgrave")]),
    (1, 940, "North Richmond - Balaclava", "78", "3-078", [(9, "Balaclava")]),
    (1, 721, "East Coburg - South Melbourne Beach", "1", "3-001", [(4, "South Melbourne Beach")]),
    (2, 13270, "Glen Waverley - Bayswater", "753", "4-753", [(20, "Bayswater Station")]),
    (2, 903, "Altona - Mordialloc", "903", "4-903", [(21, "Mordialloc")]),
    (2, 15928, "Albury - East Albury", "903", "6-903", [(22, "East Albury")]),
    (3, 1728, "Ballarat-Wendouree - Melbourne via Melton", "", "1-BAT", [(30, "Melbourne")]),
]
STATUS = {"version": "3.0", "health": 1}


def api_route(r):
    return {"route_type": r[0], "route_id": r[1], "route_name": r[2], "route_number": r[3], "route_gtfs_id": r[4], "geopath": [], "route_service_status": {"description": "Good Service", "timestamp": "2026-12-23T21:59:04.9008034+00:00"}}


def api_direction(r, d):
    return {"route_direction_description": f"Trains run  to {d[1]}.", "direction_id": d[0], "direction_name": d[1], "route_id": r[1], "route_type": r[0]}


class Api:
    """What the Timetable API answers at one moment."""

    def __init__(self, now):
        self.now, self.notices, self.fail = now, [], None
        # What leaves next: (route_id, going to, minutes from now, minutes late, platform, disruptions).
        self.board = [(r[1], r[5][0][1], 10 * (n + 1), 2 if n == 0 else None, str(n + 1), []) for r in API_ROUTES for n in range(3)]

    def utc(self, seconds=0):
        return dt.datetime.fromtimestamp(self.now + seconds, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def notice(self, number, mode, title, kind, routes, start=-3600, end=86400, status="Current", stops=(), text=None):
        """`mode` is the API's name for the kind of service, such as `metro_train`."""
        self.notices.append((mode, {
            "disruption_id": number, "title": title, "url": f"http://ptv.vic.gov.au/live-travel-updates/{number}?utm=me", "description": text or f"{title}.\r\n More soon.", "disruption_status": status, "disruption_type": kind,
            "published_on": self.utc(-7200), "last_updated": self.utc(-7100), "from_date": self.utc(start), "to_date": self.utc(end) if end else None,
            "routes": [{**{k: v for k, v in api_route(r).items() if k not in ("geopath", "route_service_status")}, "direction": None} for r in API_ROUTES if r[1] in routes],
            "stops": [{"stop_id": s, "stop_name": "A stop", "route_type": 0} for s in stops], "colour": "#ffd500", "display_on_board": False, "display_status": False,
        }))

    def disruptions(self, wanted):
        modes = ["general", "metro_train", "metro_tram", "metro_bus", "regional_train", "regional_coach", "regional_bus", "school_bus", "telebus", "night_bus", "ferry", "interstate_train", "skybus", "taxi"]
        return {"disruptions": {m: [n for k, n in self.notices if k == m and wanted(n)] for m in modes}, "status": STATUS}

    def departures(self, mode, stop, limit):
        rows = [(r, n, x) for n, x in enumerate(self.board) for r in API_ROUTES if r[0] == mode and r[1] == x[0]][:limit]
        ref = lambda r, n: r[1] * 100 + n
        way = lambda r, to: next(d for d in r[5] if d[1] == to)
        return {
            "departures": [{
                "stop_id": stop, "route_id": r[1], "run_id": ref(r, n), "run_ref": str(ref(r, n)), "direction_id": way(r, to)[0], "disruption_ids": ids,
                "scheduled_departure_utc": self.utc(60 * due), "estimated_departure_utc": None if late is None else self.utc(60 * (due + late)),
                "at_platform": False, "platform_number": platform, "flags": "", "departure_sequence": 0, "departure_note": "",
            } for r, n, (_, to, due, late, platform, ids) in rows],
            "stops": {str(stop): {"stop_distance": 0.0, "stop_suburb": "Melbourne City", "stop_name": "Flinders Street ", "stop_id": stop, "route_type": mode, "stop_latitude": -37.81831, "stop_longitude": 144.966965, "stop_landmark": "", "stop_sequence": 0}},
            "routes": {str(r[1]): api_route(r) for r, *_ in rows}, "directions": {str(way(r, x[1])[0]): api_direction(r, way(r, x[1])) for r, _, x in rows},
            "disruptions": {str(d["disruption_id"]): d for _, d in self.notices if any(d["disruption_id"] in x[5] for _, _, x in rows)},
            "runs": {str(ref(r, n)): {**self.run(ref(r, n), r, n), "destination_name": x[1]} for r, n, x in rows}, "status": STATUS,
        }

    def run(self, ref, r, n):
        return {
            "run_id": ref, "run_ref": str(ref), "route_id": r[1], "route_type": r[0], "final_stop_id": 1078, "destination_name": r[5][0][1], "status": "scheduled", "direction_id": r[5][0][0], "run_sequence": n, "express_stop_count": 0, "geopath": [], "interchange": None, "run_note": "",
            "vehicle_position": {"latitude": -37.8175, "longitude": 144.9687, "easting": None, "northing": None, "direction": "Clockwise", "bearing": 248.2, "supplier": "CIS", "datetime_utc": self.utc(-20), "expiry_time": self.utc(60)},
            "vehicle_descriptor": {"operator": "Metro Trains Melbourne", "id": f"{100 + ref % 100}M-{200 + ref % 100}M", "low_floor": None, "air_conditioned": None, "description": "6 Car Xtrapolis", "supplier": "CIS", "length": "142"},
        }

    def outlet(self, name, business, suburb):
        return {"outlet_distance": 0.0, "outlet_slid_spid": "2811", "outlet_name": name, "outlet_business": business, "outlet_latitude": -37.8331, "outlet_longitude": 144.9962, "outlet_suburb": suburb, "outlet_postcode": 3121, **{f"outlet_business_hour_{d}": None for d in ("mon", "tue", "wed", "thur", "fri", "sat", "sun")}, "outlet_notes": None}

    def stop_page(self, stop, mode):
        yes = lambda *names: {n: True for n in names}
        return {"stop": {
            "stop_id": stop, "stop_name": "Flinders Street Station", "route_type": mode, "station_type": "Premium Station", "station_description": "A big one", "stop_landmark": "", "disruption_ids": [],
            "stop_location": {"gps": {"latitude": -37.81831, "longitude": 144.966965}}, "routes": [api_route(r) for r in API_ROUTES if r[0] == mode],
            "stop_amenities": {"toilet": True, "taxi_rank": False, "car_parking": "0", "cctv": True, "seat_type": None},
            "stop_accessibility": {**yes("lighting", "escalator", "lift", "stairs", "tactile_ground_surface_indicator"), "hearing_loop": False, "wheelchair": {"accessible_ramp": False, "parking": None, "telephone": True, "toilet": True}},
            "stop_staffing": {"mon_am_from": "First Train", "mon_pm_to": "Last Train", "wed_pm_To": ""},
        }, "disruptions": {}, "status": STATUS}

    def answer(self, path, query):
        """The answer to a signed question, or `None` for a path PTV doesn't have."""
        part = path.strip("/").split("/")[1:]
        ask = lambda name: query.get(name, [])
        match part:
            case ["route_types"]:
                return {"route_types": [{"route_type_name": n, "route_type": i} for i, n in enumerate(["Train", "Tram", "Bus", "Vline", "Night Bus"])], "status": STATUS}
            case ["routes"]:
                return {"routes": [api_route(r) for r in API_ROUTES if not ask("route_types") or str(r[0]) in ask("route_types")], "status": STATUS}
            case ["directions", "route", number]:
                return {"directions": [api_direction(r, d) for r in API_ROUTES if r[1] == int(number) for d in r[5]], "status": STATUS}
            case ["stops", "route", number, "route_type", mode]:
                return {"stops": [{"disruption_ids": [], "stop_suburb": "Glen  Waverley", "route_type": int(mode), "stop_latitude": -37.8795, "stop_longitude": 145.162064, "stop_sequence": n, "stop_ticket": None, "interchange": [], "stop_id": i, "stop_name": s, "stop_landmark": ""} for n, i, s in ((2, 1071, "Flinders Street Station"), (1, 1078, "Glen Waverley Station"))], "disruptions": {}, "geopath": [], "status": STATUS}
            case ["stops", stop, "route_type", mode]:
                return self.stop_page(int(stop), int(mode))
            case ["departures", "route_type", mode, "stop", stop, *_]:
                return None if mode == "4" else self.departures(int(mode), int(stop), int(ask("max_results")[0]) if ask("max_results") else 5)
            case ["disruptions"]:
                kinds = {"0": 0, "1": 1, "2": 2, "3": 3}
                return self.disruptions(lambda n: not ask("route_types") or any(r["route_type"] in [kinds.get(t) for t in ask("route_types")] for r in n["routes"]))
            case ["disruptions", "route", number]:
                return self.disruptions(lambda n: any(r["route_id"] == int(number) for r in n["routes"]))
            case ["search", _]:
                return {"stops": [], "routes": [], "outlets": [self.outlet("658 Church Street", "7-Eleven  Richmond", "Richmond")], "status": STATUS}
            case ["outlets"]:
                return {"outlets": [self.outlet("Shop 2", "Kiosk", "Preston"), self.outlet("658 Church Street", "7-Eleven  Richmond", "Richmond")], "status": STATUS}
            case ["fare_estimate", "min_zone", low, "max_zone", high]:
                # PTV has prices for zones 1 to 15, and answers with zeros for the rest.
                fares = dict.fromkeys(["Fare2HourPeak", "Fare2HourOffPeak", "FareDailyPeak", "FareDailyOffPeak", "Pass7Days", "Pass28To69DayPerDay", "Pass70PlusDayPerDay", "WeekendCap", "HolidayCap"], 0.0) if int(high) > 15 else {"Fare2HourPeak": 2.85, "Fare2HourOffPeak": 2.85, "FareDailyPeak": 5.7, "FareDailyOffPeak": 5.7, "Pass7Days": 28.5, "Pass28To69DayPerDay": 3.42, "Pass70PlusDayPerDay": 3.42, "WeekendCap": 4.0, "HolidayCap": 4.0}
                return {"FareEstimateResultStatus": {"StatusCode": 0, "Message": "success"}, "FareEstimateResult": {"IsEarlyBird": False, "IsJourneyInFreeTramZone": False, "IsThisWeekendJourney": False, "ZoneInfo": {"MinZone": int(low), "MaxZone": int(high), "UniqueZones": [int(low)]}, "PassengerFares": [{"PassengerType": "fullFare", **fares}, {"PassengerType": "concession", **fares}]}}
            case ["runs", "route", number, "route_type", _]:
                return {"runs": [self.run(r[1] * 100, r, 0) for r in API_ROUTES if r[1] == int(number)], "status": STATUS}
            case ["runs", ref] | ["runs", ref, "route_type", _]:
                return {"runs": [self.run(int(ref), r, 0) for r in API_ROUTES if ref.isdigit() and int(ref) // 100 == r[1]], "status": STATUS}
            case ["pattern", "run", ref, "route_type", mode]:
                return self.departures(int(mode), 1071, 3)
        return None
