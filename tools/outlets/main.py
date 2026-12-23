"""Writes cli/outlets_saved.blood, the myki outlets that ptv shows people without an account.

Run it from the repository root, with Timetable API credentials set:

    build/ptv outlets --json | python3 tools/outlets/main.py

Nothing changes when PTV's list is the same as the saved one.
"""

import datetime
import json
import re
import sys

SAVED = "cli/outlets_saved.blood"


def text(value):
    return json.dumps(value, ensure_ascii=False).replace("$", "\\$")


def page(outlets, at):
    rows = sorted({(o["outlet_suburb"], o["outlet_name"], o["outlet_business"], float(o["outlet_latitude"]), float(o["outlet_longitude"])) for o in outlets})
    lines = [f"    ({text(name)}, {text(business)}, {text(suburb)}, {latitude}, {longitude})\n" for suburb, name, business, latitude, longitude in rows]
    return (
        "namespace ptvcli\n\n"
        "// Written by `tools/outlets/main.py`. Source: licensed from Public Transport Victoria under CC BY 4.0.\n"
        f"const OUTLETS_AT: str = {text(at)}\n\n"
        "/// Name, business, suburb, latitude and longitude, sorted by suburb and name.\n"
        f"const OUTLETS: [(str, str, str, f64, f64); {len(rows)}] = [\n{''.join(lines)}]\n"
    )


found = json.load(sys.stdin)
if found["data_source"] != "ptv_api_v3":
    sys.exit("these are the saved outlets; set PTV_TIMETABLE_DEV_ID and PTV_TIMETABLE_API_KEY first")
if len(found["outlets"]) < 500:
    sys.exit(f"PTV gave only {len(found['outlets'])} outlets, so the saved ones stay")
with open(SAVED, encoding="utf-8") as file:
    before = file.read()
saved_at = re.search(r'OUTLETS_AT: str = "([^"]+)"', before)[1]
if page(found["outlets"], saved_at) == before:
    print(f"unchanged: {len(found['outlets'])} outlets")
else:
    with open(SAVED, "w", encoding="utf-8") as file:
        file.write(page(found["outlets"], datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    print(f"updated: {len(found['outlets'])} outlets")
