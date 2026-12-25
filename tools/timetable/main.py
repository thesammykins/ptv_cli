"""Packs PTV's current timetable into the files that phones download.

Run it from the repository root:

    python3 tools/timetable/main.py build/ptv build/published previous.json

It writes victoria-FORMAT-BUILT.pack.gz and timetable-FORMAT.json, which says where the pack is and
how to check it. FORMAT is the pack format, because an app reads only its own. previous.json is the
last published timetable-FORMAT.json, and can be left out. Nothing is written when the new
timetable looks wrong, so the published one stays.
"""

import datetime
import gzip
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zoneinfo

RELEASE = "https://github.com/thesammykins/ptv_cli/releases/download/timetable"


def ask(ptv, folder, *words):
    # Without a keyring or any other setting, so the answer comes from the pack alone.
    alone = {"PATH": os.environ["PATH"], "HOME": folder, "PTV_DATA_DIR": folder}
    return json.loads(subprocess.run([ptv, *words, "--json"], env=alone, stdout=subprocess.PIPE, check=True).stdout)


def days_covered(made, previous):
    today = datetime.datetime.now(zoneinfo.ZoneInfo("Australia/Melbourne")).date()
    first, last = (datetime.date.fromisoformat(made["coverage"][end]) for end in ("start", "end"))
    if not first <= today <= last - datetime.timedelta(days=7):
        sys.exit(f"PTV's timetable covers {first} to {last}, which isn't the week from {today}")
    if previous and made["trips"] < previous["trips"] / 2:
        sys.exit(f"PTV's timetable has {made['trips']} trips, less than half of the {previous['trips']} before it")
    return first.isoformat(), last.isoformat()


def main(ptv, out, previous):
    ptv = str(pathlib.Path(ptv).resolve())
    with tempfile.TemporaryDirectory() as made_in, tempfile.TemporaryDirectory() as opened_in:
        made = ask(ptv, made_in, "gtfs", "update")
        first, last = days_covered(made, previous)
        pack = pathlib.Path(made_in, "victoria.pack").read_bytes()
        packed = gzip.compress(pack, 9, mtime=0)

        # What a phone does with the download: unpack it, open it and plan with it.
        pathlib.Path(opened_in, "victoria.pack").write_bytes(gzip.decompress(packed))
        if ask(ptv, opened_in, "gtfs", "status", "--no-update-check")["counts"] != made["counts"]:
            sys.exit("the unpacked timetable isn't the one that was made")
        if not ask(ptv, opened_in, "plan", "Flinders Street", "Geelong Station", "--no-update-check")["options"]:
            sys.exit("the timetable has no trip from Flinders Street to Geelong")

    form = made["generation"]["schema_version"]
    name = f"victoria-{form}-{made['generation']['id'].removeprefix('g-')}.pack.gz"
    about = {
        "format": form,
        "url": f"{RELEASE}/{name}",
        "bytes": len(packed),
        "sha256": hashlib.sha256(packed).hexdigest(),
        "unpacked_bytes": len(pack),
        "first_day": first,
        "last_day": last,
        "trips": made["trips"],
        "built_at": made["generation"]["published_at_utc"],
        "built_by": ask(ptv, ".", "version")["version"],
        "feed_published_at": made["provenance"]["publication_time"],
        "feed_etag": made["provenance"]["etag"],
        "source": "https://opendata.transport.vic.gov.au/dataset/gtfs-schedule",
        "attribution": "Contains GTFS Schedule data from the Victorian Department of Transport and Planning, repacked, under CC BY 4.0.",
        "licence": "https://creativecommons.org/licenses/by/4.0/",
    }
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    pathlib.Path(out, name).write_bytes(packed)
    pathlib.Path(out, f"timetable-{form}.json").write_text(json.dumps(about, indent=2) + "\n", encoding="utf-8")
    print(f"{name}: {len(packed)} bytes, {about['trips']} trips, {first} to {last}")


if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
main(sys.argv[1], sys.argv[2], json.loads(pathlib.Path(sys.argv[3]).read_text(encoding="utf-8")) if len(sys.argv) == 4 else None)
