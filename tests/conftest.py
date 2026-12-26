"""Runs the real program with a set clock, no keyring, and a stand-in for every website."""

import datetime as dt
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import zoneinfo

import hypothesis
import pytest
from syrupy.extensions.single_file import SingleFileSnapshotExtension, WriteMode

import world
from server import DEV_ID, DEV_KEY, LIVE_KEY, PUBLISHED, SECRETS, Site

HERE = pathlib.Path(__file__).parent
TODAY = dt.date(2026, 12, 24)
CRASHES = (132, 134, 135, 136, 137, 139)

# The usual run asks the same questions every time. `--hypothesis-profile long` asks many new ones.
usual = {"deadline": None, "suppress_health_check": list(hypothesis.HealthCheck)}
hypothesis.settings.register_profile("usual", max_examples=60, derandomize=True, **usual)
hypothesis.settings.register_profile("long", max_examples=1500, **usual)
hypothesis.settings.load_profile("usual")


def pytest_addoption(parser):
    parser.addoption("--feeds", type=int, default=160, help="how many invented feeds to plan trips on")
    parser.addoption("--real", nargs="?", const="https://data.ptv.vic.gov.au/downloads/gtfs.zip", metavar="FILE", help="also test on the timetable that Transport Victoria publishes today, or on a copy of it. Put it last, or it takes the next word as FILE")


def pytest_collection_modifyitems(config, items):
    # The slow tests go first, and the slowest before the rest, so that no core is left with one at the end.
    slow = lambda item: hypothesis.is_hypothesis_test(item.function) or "group" in item.fixturenames
    items.sort(key=lambda item: (item.name != "test_api_answers", not slow(item)))
    if not config.getoption("--real"):
        for item in items:
            if "real" in item.keywords:
                item.add_marker(pytest.mark.skip(reason="needs --real"))


@pytest.fixture(scope="session")
def program():
    path = pathlib.Path(os.environ.get("PTV", HERE.parent / "build/ptv"))
    assert path.exists(), f"build ptv first: blood build ptvcli.main -o build/ptv"
    return path.resolve()


@pytest.fixture(scope="session")
def fake_clock():
    """What makes a program believe the time it is told, on Linux or a Mac.

    Programs with a fake clock share a file, which the one that made it deletes as it exits. A program that it
    left in the background can't start if it opens the file just then, so they go without. The `faketime` command
    always makes one, so this only looks for the library beside it.
    """
    command = shutil.which("faketime")
    assert command, "install faketime first"
    root = pathlib.Path(command).resolve().parents[1]
    if sys.platform == "darwin":
        library = {"DYLD_INSERT_LIBRARIES": f"{root}/lib/faketime/libfaketime.1.dylib", "DYLD_FORCE_FLAT_NAMESPACE": "1"}
    else:
        # The system puts its own name for the folder in place of $LIB.
        library = {"LD_PRELOAD": f"{root}/$LIB/faketime/libfaketime.so.1"}
    return {**library, "FAKETIME_DISABLE_SHM": "1"}


class Ran:
    def __init__(self, args, code, out, err):
        self.args, self.code, self.out, self.err = args, code, out, err

    @property
    def json(self):
        return json.loads(self.out)

    @property
    def warnings(self):
        return [line for line in self.err.splitlines() if not line.startswith("error: ")]


class Ptv:
    """The program on one computer: its settings, its files and its clock."""

    def __init__(self, program, clock, site, home):
        self.program, self.site, self.home = program, site, home
        self.data = home / "data"
        self.at(8, 2)
        # A Mac with System Integrity Protection off, like GitHub's, loads the fake clock into its own
        # shell too, and that can't start with it. The Python running this can.
        curl = home / "bin/curl"
        curl.parent.mkdir()
        curl.write_text(f"#!{os.path.realpath(sys.executable)} -IS\n{(HERE / 'stand_ins/curl.py').read_text()}")
        curl.chmod(0o755)
        self.env = {
            "PATH": os.pathsep.join([str(curl.parent), str(HERE / "stand_ins"), os.environ["PATH"]]),
            "HOME": str(home), "TZ": "Australia/Melbourne", "LANG": "C.UTF-8", "TERM": "dumb",
            "PTV_DATA_DIR": str(self.data), "PTV_GTFS_URL": f"{site.url}/gtfs.zip", "PTV_BASE_URL": site.url, "PTV_GEOCODER_URL": f"{site.url}/search",
            "STAND_IN_ARGS": str(home / "args"), "STAND_IN_ESCAPES": str(home / "escapes"), "STAND_IN_KEYRING": str(home / "keyring"),
            "STAND_IN_SITE": site.url, "STAND_IN_CURL": shutil.which("curl"),
            "DONT_FAKE_MONOTONIC": "1", "FAKETIME_NO_CACHE": "1", **clock,
        }

    def at(self, hour, minute, day=TODAY):
        """Sets the clock, and what the live services think the time is."""
        self.now = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=world.MELBOURNE)
        self.site.live, self.site.api = world.Live(int(self.now.timestamp())), world.Api(int(self.now.timestamp()))
        return self

    def sign_in(self):
        self.env |= {"PTV_TIMETABLE_DEV_ID": DEV_ID, "PTV_TIMETABLE_API_KEY": DEV_KEY, "PTV_OPENDATA_KEY_ID": LIVE_KEY}
        return self

    def environment(self):
        self.site.computer = self.env["HOME"]
        local = self.now.astimezone(zoneinfo.ZoneInfo(self.env["TZ"]))
        return {**self.env, "FAKETIME": local.strftime("%Y-%m-%d %H:%M:%S")}

    def __call__(self, *args, code=0, typed=""):
        """Runs one command, and checks what is true of every command. With `code=None` it may answer or refuse."""
        args = [str(a) for a in args]
        ran = subprocess.run([self.program, *args], input=typed, capture_output=True, text=True, env=self.environment(), timeout=60)
        r = Ran(args, ran.returncode, ran.stdout, ran.stderr)
        told = f"ptv {' '.join(args)}\nexit {r.code}\n{r.out}\n{r.err}"
        assert r.code >= 0 and r.code not in CRASHES, f"crashed: {told}"
        assert r.code == code if code is not None else r.code in (0, 1), told
        self.check_private(r)
        if "--json" in args and r.code == 0:
            check_clean(json.loads(r.out))
            assert r.out.endswith("}\n"), told
        for text in (r.out, r.err):
            assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", text), f"control characters: {told!r}"
        if r.code:
            assert any(line.startswith("error: ") for line in r.err.splitlines()), told
        return r

    def check_private(self, r):
        args = pathlib.Path(self.env["STAND_IN_ARGS"])
        seen = r.out + r.err + (args.read_text() if args.exists() else "")
        for secret in (*SECRETS, "signature="):
            assert secret not in seen, f"{secret!r} was shown or passed as an argument"
        escapes = pathlib.Path(self.env["STAND_IN_ESCAPES"])
        assert not escapes.exists(), f"tried to reach {escapes.read_text()}"


LOCAL_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+1[01]:00")
UTC_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")


def check_clean(x, path=""):
    """What anyone who reads the JSON can count on, whichever command wrote it."""
    if isinstance(x, dict):
        for k, v in x.items():
            check_clean(v, f"{path}.{k}")
    elif isinstance(x, list):
        for v in x:
            check_clean(v, f"{path}[]")
    elif isinstance(x, str):
        assert x == " ".join(x.split()), f"{path} has stray spaces: {x!r}"
        if re.match(r"\d{4}-\d\d-\d\dT", x):
            utc = path.endswith(("_utc", "_at", "publication_time")) or ".freshness." in path or ".feeds[]." in path or ".gtfs_realtime" in path or path in (".date", ".position.expiry_time")
            assert (UTC_TIME if utc else LOCAL_TIME).fullmatch(x), f"{path} isn't {'UTC' if utc else 'local'} time: {x}"
    elif isinstance(x, float):
        assert math.isfinite(x), f"{path} is {x}"


@pytest.fixture(scope="session")
def site():
    s = Site(world.timetable())
    yield s
    s.close()


@pytest.fixture(scope="session")
def pack(program, fake_clock, site, tmp_path_factory):
    """The invented timetable, built once by the program itself."""
    # An earlier test can have left another one here, and this runs before `bare` clears it away.
    site.feed, site.published, site.answer = world.timetable(), dict(PUBLISHED), None
    ptv = Ptv(program, fake_clock, site, tmp_path_factory.mktemp("built")).at(7, 0)
    ptv("gtfs", "update")
    return ptv.data / "victoria.pack"


@pytest.fixture
def bare(program, fake_clock, site, tmp_path):
    """A computer that has never run ptv."""
    site.feed, site.published, site.answer = world.timetable(), dict(PUBLISHED), None
    site.addresses, site.asked, site.pushed, site.push_answers = {}, [], [], []
    return Ptv(program, fake_clock, site, tmp_path)


@pytest.fixture
def ptv(bare, pack):
    """A computer with a timetable and no credentials."""
    bare.data.mkdir()
    shutil.copy(pack, bare.data)
    return bare


@pytest.fixture
def live(ptv):
    """A computer with a timetable and every credential."""
    return ptv.sign_in()


class Text(SingleFileSnapshotExtension):
    _write_mode, file_extension = WriteMode.TEXT, "txt"


class Json(SingleFileSnapshotExtension):
    _write_mode, file_extension = WriteMode.TEXT, "json"


@pytest.fixture
def same_text(snapshot):
    return snapshot.use_extension(Text)


@pytest.fixture
def same_json(snapshot):
    return snapshot.use_extension(Json)
