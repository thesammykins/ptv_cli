"""`ptv server`: who may join, what phones get, and how often PTV is asked."""

import base64
import datetime as dt
import gzip
import http.client
import json
import re
import signal
import socket
import subprocess
import time

import http_ece
import pytest
import qrcode
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
from google.transit import gtfs_realtime_pb2 as gtfs_rt
from qrcode.util import MODE_8BIT_BYTE, QRData

from server import SECRETS

PUBLIC = "https://ptv.example.com"


class Host:
    """A running server, or a relay, and the computer that it's on."""

    def __init__(self, ptv, command="run", **settings):
        self.ptv, self.clock = ptv, ptv.home / "clock"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        ptv.env |= {"PUBLIC_URL": PUBLIC, "PORT": str(self.port), **settings}
        self.later(0)
        env = {k: v for k, v in ptv.environment().items() if k != "FAKETIME"} | {"FAKETIME_TIMESTAMP_FILE": str(self.clock)}
        self.log = (ptv.home / "log").open("w+")
        self.process = subprocess.Popen([ptv.program, "server", command], env=env, stdout=self.log, stderr=subprocess.STDOUT)
        until(lambda: self.process.poll() is not None or self.is_up())

    def later(self, seconds):
        """Moves the wall clock."""
        # The fake clock ends a program that reads this file while it's empty, so it never is.
        new = self.clock.with_suffix(".new")
        new.write_text((self.ptv.now + dt.timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S"))
        new.replace(self.clock)

    def is_up(self):
        try:
            return self.ask("GET", "/health")[0] == 200
        except OSError:
            return False

    def ask(self, method, path, key=None, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request(method, path, json.dumps(body) if isinstance(body, dict) else body, {**({"Authorization": f"Bearer {key}"} if key else {}), **headers})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def get(self, path, key, **headers):
        """Asks as the app does: again, while the server is still asking PTV."""
        answer = []
        until(lambda: answer.append(self.ask("GET", path, key, **headers)) or answer[-1][0] != 202)
        return answer[-1]

    def invitation(self):
        return self.ptv("server", "invite", "--json").json

    def join(self, link=None, name="Pixel 9"):
        code = (link or self.invitation()["link"]).split("#")[1]
        status, _, body = self.ask("POST", "/v1/phones", body={"code": code, "name": name})
        return json.loads(body)["key"] if status == 200 else status

    def printed(self):
        self.log.flush()
        return (self.ptv.home / "log").read_text()

    def stop(self):
        self.process.send_signal(signal.SIGTERM)
        assert self.process.wait(10) == 0, self.printed()[-2000:]
        said = self.printed()
        for secret in (*SECRETS, "signature="):
            assert secret not in said


def until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


@pytest.fixture
def host(live):
    h = Host(live)
    yield h
    h.stop()


def asked(host, path):
    return sum(p == path for _, p, _ in host.ptv.site.asked)


def test_the_first_phone(live):
    host = Host(live)
    said = host.printed()
    link = re.search(rf"{PUBLIC}/join#\w+", said)[0]
    # The first invitation outlives the time it takes to set up a proxy.
    host.later(3 * 86_400)
    key = host.join(link)
    assert json.loads(host.get("/v1/server", key)[2]) == {"live": True, "notices": True, "format": 8, "alerts": True}
    assert host.join(link) == 410
    host.stop()
    # A phone stays joined when the server starts again, and nobody new is let in.
    host = Host(live)
    assert "join#" not in host.printed()
    assert host.get("/v1/server", key)[0] == 200
    host.stop()


def test_the_code_to_scan(host):
    i = host.invitation()
    assert i["seconds"] == 600 and re.fullmatch(rf"{PUBLIC}/join#[A-Z2-7]{{24}}", i["link"])
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, mask_pattern=0, border=0)
    q.add_data(QRData(i["link"].encode(), mode=MODE_8BIT_BYTE))
    q.make(fit=True)
    assert i["qr"] == "".join("01"[bool(x)] for row in q.modules for x in row)
    # The same squares on a terminal, inside a light edge.
    side = len(q.modules)
    drawn = [line for line in host.ptv("server", "invite").out.splitlines() if set(line) <= set("█▀▄ ") and line]
    rows = [[c in light for c in line] for line in drawn for light in ("█▀", "█▄")][: side + 8]
    assert all(all(row) for row in rows[:4] + rows[-4:]) and [len(row) for row in rows] == [side + 8] * (side + 8)


def test_an_invitation_works_once_and_not_for_long(host):
    used, late, other = (host.invitation()["link"] for _ in range(3))
    assert len({used, late, other}) == 3
    assert len(host.join(used)) == 64 and host.join(used) == 410
    host.later(599)
    assert len(host.join(other)) == 64
    host.later(600)
    assert host.join(late) == 410
    assert host.join(f"{PUBLIC}/join#") == 410
    for body in (b"", b"{", b"[]", b'{"code": 5}', b'{"name": "x"}'):
        assert host.ask("POST", "/v1/phones", body=body)[0] == 400
    assert host.ask("POST", "/v1/phones", body=b"x" * 5000)[0] == 413


def test_the_host_can_remove_a_phone(host):
    first, second = host.join(name="Sam’s\x1b[31m phone"), host.join(name="x" * 200)
    phones = host.ptv("server", "phones", "--json").json["phones"]
    assert phones == [
        {"number": 1, "name": "Sam’s[31m phone", "joined": "2026-12-24", "last_seen": "2026-12-24"},
        {"number": 2, "name": "x" * 40, "joined": "2026-12-24", "last_seen": "2026-12-24"},
    ]
    host.later(86_400)
    assert host.get("/v1/server", second)[0] == 200
    assert [p["last_seen"] for p in host.ptv("server", "phones", "--json").json["phones"]] == ["2026-12-24", "2026-12-25"]
    assert "Removed" in host.ptv("server", "remove", "1").out
    assert host.ask("GET", "/v1/server", first)[0] == 401 and host.ask("GET", "/v1/server", second)[0] == 200
    assert "no phone has the number 1" in host.ptv("server", "remove", "1", code=1).err
    # A phone can leave by itself, and the next one doesn't get its number.
    assert host.ask("DELETE", "/v1/phones/me", second)[0] == 204 and host.ask("GET", "/v1/server", second)[0] == 401
    host.join()
    assert [p["number"] for p in host.ptv("server", "phones", "--json").json["phones"]] == [3]
    # Nothing on the disk opens the door.
    kept = (host.ptv.data / "phones.json").read_text()
    assert first not in kept and second not in kept
    for name in ("phones.json", "server.key"):
        assert (host.ptv.data / name).stat().st_mode & 0o077 == 0


def test_strangers_get_nothing(host):
    key = host.join()
    for method, path in [("GET", p) for p in ("/v1/server", "/v1/timetable/8", "/v1/notices", "/v1/live/metro-trip-updates", "/v1/phones", "/", "/nothing")] + [("POST", "/v1/invitations"), ("DELETE", "/v1/phones/me"), ("DELETE", "/v1/phones/1"), ("PUT", "/v1/phones/me/alerts"), ("DELETE", "/v1/phones/me/alerts")]:
        for wrong in (None, "", "x", key[:-1], key + "0", key.upper()):
            assert host.ask(method, path, wrong)[0] == 401, (method, path)
    # A phone can add another, but only the host can see or remove them.
    link = json.loads(host.ask("POST", "/v1/invitations", key)[2])["link"]
    assert len(host.join(link)) == 64
    assert host.ask("GET", "/v1/phones", key)[0] == host.ask("DELETE", "/v1/phones/1", key)[0] == 404
    assert host.ask("GET", "/v1/live/../../etc/passwd", key)[0] == host.ask("GET", "/v1/live/", key)[0] == 404
    assert not any(p.startswith("/realtime") or p.startswith("/v3") for _, p, _ in host.ptv.site.asked)


def test_the_page_behind_the_code(host):
    status, headers, body = host.ask("GET", "/join")
    assert status == 200 and headers["Content-Type"] == "text/html; charset=utf-8" and "default-src 'none'" in headers["Content-Security-Policy"]
    assert b"'intent://'" in body and b"'ptv://'" in body and b"Open in Connie" in body


def bus(site, *trips):
    for trip in trips:
        update = gtfs_rt.TripUpdate()
        update.trip.trip_id, update.trip.start_date = trip, "20261224"
        update.stop_time_update.add(stop_sequence=1, stop_id="5001").departure.delay = 60
        site.live.trips["bus"].append(update)


def heard(body):
    m = gtfs_rt.FeedMessage()
    m.ParseFromString(body)
    return m.header.timestamp, [e.trip_update.trip.trip_id for e in m.entity]


NAMED = ["21-736--1-MF1-79", "vic:19736:_:R:aus._736_21-736--1-Sun1-16356_20261226", "14-73--1-MF1-1", "45-B50--1-MF3-2", "21-695-F--1-Sat1-10", "1.T0.6-13-vpt-1.1.H", "21-695-F-1-Sat1-10", ""]


@pytest.mark.parametrize("lines, those", [
    ("736", [0, 1, 5, 6, 7]), ("73", [2, 5, 6, 7]), ("B50,695-F", [3, 4, 5, 6, 7]), ("none", [5, 6, 7]), ("736,736", [0, 1, 5, 6, 7]), ("", [5, 6, 7]), (None, range(8)),
])
def test_only_the_lines_a_phone_asks_for(host, lines, those):
    # Trips that don't say their line stay, so that nobody misses one.
    bus(host.ptv.site, *NAMED)
    status, _, body = host.get("/v1/live/bus-trip-updates" + ("" if lines is None else f"?lines={lines}"), host.join())
    assert status == 200 and heard(body) == (int(host.ptv.now.timestamp()) - 5, [NAMED[i] for i in those])


def test_what_ptv_said(host):
    key, site = host.join(), host.ptv.site
    for number in range(5):
        site.api.notice(number, "metro_bus", "Stop closed", "Planned Works", [13270])
    status, headers, body = host.get("/v1/notices", key, **{"Accept-Encoding": "gzip"})
    assert status == 200 and headers["Content-Encoding"] == "gzip"
    assert [n["disruption_id"] for n in json.loads(gzip.decompress(body))["disruptions"]["metro_bus"]] == [0, 1, 2, 3, 4]
    assert [q["route_types"] for _, p, q in site.asked if p == "/v3/disruptions"] == [["2", "3"]]
    for network in ("metro", "tram", "bus", "vline"):
        for kind in ("trip-updates", "vehicle-positions"):
            assert host.get(f"/v1/live/{network}-{kind}", key)[::2] == (200, site.live.feed(network, kind))


def test_ptv_is_asked_once_for_everybody(host):
    keys = [host.join() for _ in range(3)]
    path, began = "/realtime/v1/metro/trip-updates", time.monotonic()
    while time.monotonic() - began < 29:
        for key in keys:
            assert host.get("/v1/live/metro-trip-updates", key)[0] == 200
        time.sleep(0.2)
    assert asked(host, path) == 1
    until(lambda: asked(host, path) == 2, 5)
    # Whatever the first screen asks for next is on its way before it asks, but only once, and the map's vehicles aren't.
    assert [asked(host, p) for p in ("/realtime/v1/tram/trip-updates", "/realtime/v1/tram/service-alerts", "/v3/disruptions", "/realtime/v1/tram/vehicle-positions")] == [1, 1, 1, 0]


def test_when_ptv_is_down(host):
    key, site = host.join(), host.ptv.site
    site.live.down.add("tram")
    assert host.get("/v1/live/tram-trip-updates", key)[0] == 502 and host.get("/v1/live/metro-trip-updates", key)[0] == 200
    # A failure isn't asked about again at once.
    for _ in range(20):
        assert host.ask("GET", "/v1/live/tram-trip-updates", key)[0] == 502
    assert asked(host, "/realtime/v1/tram/trip-updates") == 1
    assert host.printed().count("tram-trip-updates:") == 1


@pytest.mark.parametrize("missing, offer, gone", [
    (["PTV_OPENDATA_KEY_ID"], (False, True), "/v1/live/metro-trip-updates"), (["PTV_TIMETABLE_API_KEY"], (True, False), "/v1/notices"),
])
def test_without_a_key(live, missing, offer, gone):
    for name in missing:
        del live.env[name]
    host = Host(live)
    key = host.join()
    page = json.loads(host.get("/v1/server", key)[2])
    assert page["alerts"] and (page["live"], page["notices"]) == offer and host.ask("GET", gone, key)[0] == 404
    assert missing[0] in host.printed()
    host.stop()


def test_the_timetable(host):
    key = host.join()
    number = json.loads(host.get("/v1/server", key)[2])["format"]
    status, headers, body = host.ask("GET", f"/v1/timetable/{number}", key)
    assert status == 200 and headers["Content-Encoding"] == "gzip" and gzip.decompress(body) == (host.ptv.data / "victoria.pack").read_bytes()
    assert headers["ETag"] == '"feed-1"'
    for tag in ('"feed-1"', 'W/"feed-1"'):
        assert host.ask("GET", f"/v1/timetable/{number}", key, **{"If-None-Match": tag})[::2] == (304, b"")
    assert host.ask("GET", f"/v1/timetable/{number}", key, **{"If-None-Match": '"feed-0"'})[0] == 200
    assert host.ask("GET", "/v1/timetable/7", key)[0] == 404
    assert host.ask("GET", f"/v1/timetable/{number + 1}", key)[0] == 404


def test_the_server_makes_its_own_timetable(bare):
    host = Host(bare.sign_in())
    key = host.join()
    until(lambda: "the timetable is ready" in host.printed(), 30)
    assert host.ask("GET", "/v1/timetable/8", key)[0] == 200
    host.stop()
    # PTV's next one replaces it, and the old one is there until then.
    bare.site.published = {"ETag": '"feed-2"', "Last-Modified": "Thu, 24 Dec 2026 04:22:45 GMT"}
    bare.at(8, 2, bare.now.date().replace(day=25))
    host = Host(bare)
    until(lambda: host.ask("GET", "/v1/timetable/8", key)[1]["ETag"] == '"feed-2"', 30)
    host.stop()


def plain(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Phone:
    """A phone with a push app, which is the only one that can open its messages."""

    def __init__(self, host, name, *lines):
        self.host, self.name, self.key = host, name, host.join(name=name)
        self.private, self.secret = ec.generate_private_key(ec.SECP256R1()), name.encode().ljust(16, b"-")
        self.box = {"endpoint": f"https://push.example.com/{name}?up=1", "p256dh": plain(self.private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)), "auth": plain(self.secret)}
        self.status = self.follow(*lines)

    def follow(self, *lines, **other):
        return self.host.ask("PUT", "/v1/phones/me/alerts", self.key, {"to": {**self.box, **other}, "lines": lines})[0]

    def heard(self):
        out = []
        for path, headers, body in self.host.ptv.site.pushed:
            if path == f"/push/{self.name}?up=1":
                assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == "900" and headers["Urgency"] == "high" and len(body) <= 4096
                out.append(json.loads(http_ece.decrypt(body, private_key=self.private, auth_secret=self.secret))["troubles"])
        return out


def test_alerts(host):
    """A phone hears about trouble on its own lines once, soon after PTV says it, and never about what was wrong already."""
    site, long = host.ptv.site, "The driver’s radio failed. " * 300
    site.live.alert("metro", "Minor Delays", ["vic-02-GWY"], text="Old trouble at Glen Waverley.")
    site.api.notice(1, "metro_bus", "Old trouble on the 753", "Diversion", [13270])
    first = Phone(host, "first", "2:vic-02-GWY", "3:vic-03-78", "4:vic-04-753", "2:gone")
    until(lambda: asked(host, "/realtime/v1/metro/service-alerts") == asked(host, "/v3/disruptions") == 1)
    time.sleep(0.5)
    # These two follow once the server has looked through PTV's answer, and what comes in the next one is news to them too.
    other, quiet = Phone(host, "other", "2:vic-02-BEG", "2:vic-02-GWY"), Phone(host, "quiet", "2:vic-02-BEG")
    assert [p.status for p in (first, other, quiet)] == [204] * 3
    # Each one first gets a message with nothing in it, which shows that they arrive.
    until(lambda: [p.heard() for p in (first, other, quiet)] == [[[]]] * 3)
    assert asked(host, "/realtime/v1/metro/service-alerts") == asked(host, "/v3/disruptions") == 1
    site.live.alert("metro", "Minor Delays", ["vic-02-GWY"], text="Minor delays due to a trespasser near Kooyong. Allow extra travel time of up to 20 minutes.")
    site.live.alert("metro", "Suspended", ["vic-02-GWY-R"], text=long)
    site.live.alert("metro", "Planned Works: Buses replace trains", ["vic-02-GWY"])
    site.live.alert("metro", "Lift out of service at Kooyong", ["vic-02-GWY"])
    site.api.notice(2, "metro_bus", "Route 753 diverting around a fire", "Diversion", [13270])
    site.api.notice(2, "regional_coach", "Route 753 diverting around a fire", "Diversion", [13270])
    site.api.notice(3, "metro_bus", "Timetable for Christmas", "Service Information", [13270])
    site.api.notice(4, "metro_bus", "Starts tomorrow", "Diversion", [13270], start=80_000)
    until(lambda: all(sum(map(len, p.heard())) == 2 for p in (first, other)), 45)
    delay = {"notice": {"id": "metro-1", "title": "Minor delays", "text": "Minor delays due to a trespasser near Kooyong. Allow extra travel time of up to 20 minutes.", "trouble": True, "extra": 20}, "lines": ["2:vic-02-GWY"]}
    for phone in (first, other):
        news = sorted((t for m in phone.heard() for t in m), key=lambda t: t["notice"]["id"])
        assert len(phone.heard()) <= 3 and news[0] == delay and [t["notice"]["id"] for t in news] == ["metro-1", "metro-2"]
        assert long.startswith(news[1]["notice"]["text"]) and len(news[1]["notice"]["text"]) > 1_800
    until(lambda: any(t["notice"]["id"] == "2" for m in first.heard() for t in m), 40)
    until(lambda: asked(host, "/realtime/v1/metro/service-alerts") == 3, 40)
    time.sleep(1)
    assert [t["notice"]["title"] for m in first.heard() for t in m][2:] == ["Route 753 diverting around a fire"]
    assert sum(map(len, other.heard())) == 2 and quiet.heard() == [[]]
    assert not [p.name for p in host.ptv.data.iterdir() if p.name.startswith("alert-")]
    assert "/first" not in host.printed()


def test_a_push_service_that_falters(host):
    site = host.ptv.site
    site.push_answers = [503, 503, 201, 410]
    gone = Phone(host, "gone", "2:vic-02-GWY")
    until(gone.heard)
    phone = Phone(host, "slow", "2:vic-02-GWY")
    until(phone.heard)
    assert host.ask("DELETE", "/v1/phones/me/alerts", gone.key)[0] == 204
    until(lambda: len(phone.heard()) == 2, 30)
    kept = lambda: json.loads((host.ptv.data / "phones.json").read_text())["all"][1].get("alerts")
    # The same address gets no second greeting when its rider follows another line, and a new one does.
    assert phone.follow("2:vic-02-BEG") == 204 and kept
    time.sleep(1.5)
    assert len(phone.heard()) == 2 and kept()["lines"] == ["2:vic-02-BEG"]
    assert (host.ptv.data / "phones.json").stat().st_mode & 0o077 == 0
    # One that's gone isn't written to again.
    assert phone.follow("2:vic-02-GWY", endpoint="https://push.example.com/new?up=1") == 204
    until(lambda: kept() is None)
    # Nor is one whose rider turned alerts off while a message was waiting to go again.
    assert [p for p, *_ in site.pushed] == ["/push/gone?up=1"] + ["/push/slow?up=1"] * 2 + ["/push/new?up=1"]


def test_alerts_outlast_a_restart(live):
    host = Host(live)
    phone = Phone(host, "phone", "2:vic-02-GWY")
    until(lambda: phone.heard() == [[]])
    host.stop()
    live.site.live.alert("metro", "Minor Delays", ["vic-02-GWY"], text="It began while the server was off.")
    before = len(live.site.asked)
    host = phone.host = Host(live)
    until(lambda: any(p == "/realtime/v1/metro/service-alerts" for _, p, _ in live.site.asked[before:]))
    assert host.ask("DELETE", "/v1/phones/me/alerts", phone.key)[0] == 204
    host.stop()
    assert phone.heard() == [[]]
    assert json.loads((live.data / "phones.json").read_text())["all"][0].get("alerts") is None


def test_alerts_that_cannot_be_sent(host):
    phone = Phone(host, "odd", "2:vic-02-GWY")
    assert phone.status == 204
    for wrong in ({"endpoint": "http://push.example.com/odd"}, {"endpoint": "https://localhost/odd"}, {"endpoint": "file:///etc/passwd"}, {"endpoint": ""}, {"endpoint": 5}, {"p256dh": ""}, {"p256dh": phone.box["p256dh"][:-2] + "AA"}, {"auth": "AAAA"}):
        assert phone.follow("2:vic-02-GWY", **wrong) == 400, wrong
    topics = ["http://ntfy.sh/ours", "https://ntfy.sh/", "https://ntfy.sh", "https://ntfy.sh/a/b", "https://ntfy.sh/a?b", "https://localhost/ours", "https://ntfy.sh/caf%C3%A9", "https://ntfy.sh/" + "a" * 65]
    for body in (b"", b"{}", b"[]", b'{"to": null, "lines": []}', {"to": phone.box, "ntfy": "https://ntfy.sh/ours", "lines": []}, *({"ntfy": t, "lines": []} for t in topics)):
        assert host.ask("PUT", "/v1/phones/me/alerts", phone.key, body)[0] == 400
    # The host's own key isn't a phone's.
    mine = (host.ptv.data / "server.key").read_text().split(" ")[1]
    assert host.ask("PUT", "/v1/phones/me/alerts", mine, {"to": phone.box, "lines": []})[0] == 404


def test_many_at_once_and_none_that_hang(host):
    """Idle connections and broken questions don't keep anybody else waiting."""
    key = host.join()
    idle = [socket.create_connection(("127.0.0.1", host.port)) for _ in range(400)]
    for n, s in enumerate(idle):
        s.sendall((b"", b"GET /v1/server HTTP/1.1\r\n", b"\x00\xff\x16\x03", b"GET " + b"/" * 9000)[n % 4])
    for _ in range(200):
        assert host.ask("GET", "/v1/server", key)[0] == 200
    for s in idle:
        s.close()
    assert host.ask("GET", "/v1/server", key)[0] == 200


@pytest.mark.parametrize("settings, why", [
    ({"PUBLIC_URL": ""}, "set PUBLIC_URL"), ({"PUBLIC_URL": "http://ptv.example.com"}, "must use https"), ({"PUBLIC_URL": "https://example.com/ptv"}, "only https:// and a name"),
    ({"PORT": "0"}, "PORT must be"), ({"PORT": "x"}, "PORT must be"), ({"PORT": "70000"}, "PORT must be"),
])
def test_settings_that_wont_work(live, settings, why):
    live.env |= {"PUBLIC_URL": PUBLIC, **settings}
    assert why in live("server", "run", code=1).err


def test_no_server_here(live):
    for command in (["invite"], ["phones"], ["remove", "1"]):
        assert "isn't running here" in live("server", *command, code=1).err


def test_a_damaged_list_of_phones(live):
    (live.data / "phones.json").write_text("{")
    live.env["PUBLIC_URL"] = PUBLIC
    assert "phones.json is damaged" in live("server", "run", code=1).err


def told_ntfy(site):
    return [(path, headers["Title"].encode("latin-1").decode(), body.decode(), headers.get("Click")) for path, headers, body in site.pushed if path.startswith("/ntfy/")]


def test_alerts_in_the_ntfy_app(host):
    """A rider who reads alerts in the ntfy app gets them in words, and one alert about a fault that's on several lines."""
    site, key = host.ptv.site, host.join(name="iPhone")
    lines = ["2:vic-02-BEG", "2:vic-02-GWY", "3:vic-03-78", "4:vic-04-753", "2:gone"]
    assert host.ask("PUT", "/v1/phones/me/alerts", key, {"ntfy": "https://ntfy.sh/ptv-k3_9", "lines": lines})[0] == 204
    until(lambda: told_ntfy(site) == [("/ntfy/ptv-k3_9", "Alerts work", "Trouble on your lines will show up here", None)])
    until(lambda: asked(host, "/realtime/v1/tram/service-alerts") == asked(host, "/v3/disruptions") == 1)
    time.sleep(0.5)
    fault = "Minor delays due to a trespasser near Kooyong – allow extra time."
    for line in ("vic-02-GWY", "vic-02-BEG"):
        site.live.alert("metro", "Minor Delays", [line], text=fault)
    site.live.alert("tram", "Delays", ["vic-03-78"], text="A tram has broken down.")
    site.api.notice(2, "metro_bus", "Route 753 diverting around a fire", "Diversion", [13270])
    until(lambda: len(told_ntfy(site)) == 4, 80)
    said = {title: (text, click) for _, title, text, click in told_ntfy(site)[1:]}
    assert said["Glen Waverley, Belgrave"] == (fault, "ptv://line?id=2:vic-02-GWY")
    assert said["Tram 78"] == ("A tram has broken down.", "ptv://line?id=3:vic-03-78")
    assert said["Bus 753"][0].startswith("Route 753 diverting around a fire") and said["Bus 753"][1] == "ptv://line?id=4:vic-04-753"
    # Whoever knows the topic can read it, so nothing prints it.
    assert "k3_9" not in host.printed()


def test_alerts_wait_until_they_travel(host):
    """Trouble in the night is news in the morning if it's still there, and otherwise never."""
    site, now = host.ptv.site, host.ptv.now
    minute = now.hour * 60 + now.minute
    assert minute < 21 * 60
    soon = {"days": [now.weekday()], "times": [{"from": minute + 60, "to": minute + 120}]}
    site.live.alert("metro", "Minor Delays", ["vic-02-GWY"], text="It was there when they asked.")
    waits, other_day, any_time = (Phone(host, name) for name in ("waits", "day", "any"))
    for phone, when in ((waits, soon), (other_day, {**soon, "days": [(now.weekday() + 1) % 7]}), (any_time, None)):
        assert host.ask("PUT", "/v1/phones/me/alerts", phone.key, {"to": phone.box, "lines": ["2:vic-02-GWY"], "when": when})[0] == 204
    until(lambda: asked(host, "/realtime/v1/metro/service-alerts") == 1)
    site.live.alert("metro", "Major Delays", ["vic-02-GWY"], text="It's still there when they travel.")
    site.live.alert("metro", "Minor Delays", ["vic-02-GWY"], text="It ends before they travel.")
    news = lambda phone: sorted(t["notice"]["text"] for m in phone.heard() for t in m)
    until(lambda: len(news(any_time)) == 2, 45)
    assert news(waits) == news(other_day) == []
    site.live.alerts["metro"].pop()
    host.later(3_700)
    until(lambda: news(waits), 45)
    time.sleep(1)
    assert news(waits) == ["It's still there when they travel."] and news(other_day) == []


IPHONE = "8f" * 32


@pytest.fixture
def relay(live):
    key = ec.generate_private_key(ec.SECP256R1())
    h = Host(live, "relay", APPLE_KEY=key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode(), APPLE_KEY_ID="ABC123DEFG", APPLE_TEAM_ID="DEF123GHIJ")
    h.key = key
    yield h
    h.stop()


def signed_by(key, token):
    """What a JSON Web Token says, once its signature is checked."""
    unplain = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    said, _, signature = token.rpartition(".")
    raw = unplain(signature)
    assert len(raw) == 64
    key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])), said.encode(), ec.ECDSA(hashes.SHA256()))
    return [json.loads(unplain(part)) for part in said.split(".")]


def test_the_relay(relay):
    """An iPhone gets what a server sealed for it, and Apple gets nothing that says what it is."""
    site, private, secret = relay.ptv.site, ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
    sealed = http_ece.encrypt(b"x" * 2_800, private_key=ec.generate_private_key(ec.SECP256R1()), dh=private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint), auth_secret=secret)
    send = lambda path, body=sealed, coding="aes128gcm": relay.ask("POST", path, body=body, **{"Content-Encoding": coding, "TTL": "900", "Urgency": "high"})[0]
    assert send(f"/iphone/{IPHONE}") == 201 and send(f"/iphone-test/{IPHONE}") == 201
    until(lambda: len(site.pushed) == 2)
    assert sorted(path for path, *_ in site.pushed) == [f"/apple-test/3/device/{IPHONE}", f"/apple/3/device/{IPHONE}"]
    for _, headers, body in site.pushed:
        assert (headers["apns-topic"], headers["apns-push-type"], headers["apns-priority"]) == ("com.sammykins.ptv", "alert", "10")
        head, claims = signed_by(relay.key, headers["Authorization"].removeprefix("bearer "))
        assert head == {"alg": "ES256", "kid": "ABC123DEFG"} and claims["iss"] == "DEF123GHIJ"
        assert int(headers["apns-expiration"]) - 900 == pytest.approx(claims["iat"], abs=5)
        said = json.loads(body)
        assert len(body) <= 4_096 and said["aps"]["mutable-content"] == 1 and said["aps"]["alert"]["title"]
        assert http_ece.decrypt(base64.b64decode(said["sealed"]), private_key=private, auth_secret=secret) == b"x" * 2_800
    assert [send(f"/iphone/{IPHONE}", b"x" * 2_921), send(f"/iphone/{IPHONE}", b""), send(f"/iphone/{IPHONE}", coding="gzip")] == [413, 400, 400]
    for path in ("/", "/iphone/", f"/iphone/{IPHONE[:-1]}g", f"/iphone/{IPHONE}/x", f"/ipad/{IPHONE}", "/iphone/" + "a" * 201):
        assert send(path) == 404, path
    assert IPHONE not in relay.printed()


def test_an_iphone_that_is_gone(relay):
    site = relay.ptv.site
    send = lambda name: relay.ask("POST", f"/iphone/{name * 32}", body=b"sealed", **{"Content-Encoding": "aes128gcm", "TTL": "900"})[0]
    for name, answer in (("aa", (410, "Unregistered")), ("bb", (400, "BadDeviceToken")), ("cc", (503, "Shutdown"))):
        site.push_answers = [answer]
        before = len(site.pushed)
        assert send(name) == 201
        until(lambda: len(site.pushed) > before)
    # Apple was only busy for the last one, which goes again.
    until(lambda: len(site.pushed) == 4, 15)
    assert [send("aa"), send("bb"), send("cc")] == [410, 410, 201]


def test_a_relay_without_its_key(live):
    settings = {"PORT": "18080", "APPLE_KEY": "key", "APPLE_KEY_ID": "ABC123DEFG", "APPLE_TEAM_ID": "DEF123GHIJ"}
    for missing in ("APPLE_KEY", "APPLE_KEY_ID", "APPLE_TEAM_ID"):
        live.env |= {**settings, missing: ""}
        assert f"set {missing} to" in live("server", "relay", code=1).err
    live.env |= settings
    assert "isn't a push key" in live("server", "relay", code=1).err
