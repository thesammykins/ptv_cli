"""Writes cli/outlets_saved.blood from the reviewed copy of the Timetable API's myki outlets.

Run it from the repository root after `internal/v3static/data/snapshot.json` changes.
"""

import json


def text(value):
    return json.dumps(value, ensure_ascii=False).replace("$", "\\$")


with open("internal/v3static/data/snapshot.json", encoding="utf-8") as file:
    saved = json.load(file)
rows = sorted(
    (o["outlet_suburb"], o["outlet_name"], o["outlet_business"], float(o["outlet_latitude"]), float(o["outlet_longitude"]))
    for o in saved["outlets"]
)
with open("cli/outlets_saved.blood", "w", encoding="utf-8") as file:
    file.write("namespace ptvcli\n\n")
    file.write("// Written by `tools/outlets/main.py`. Source: licensed from Public Transport Victoria under CC BY 4.0.\n")
    file.write(f"const OUTLETS_AT: str = {text(saved['generated_at'])}\n\n")
    file.write("/// Name, business, suburb, latitude and longitude, sorted by suburb and name.\n")
    file.write(f"const OUTLETS: [(str, str, str, f64, f64); {len(rows)}] = [\n")
    for suburb, name, business, latitude, longitude in rows:
        file.write(f"    ({text(name)}, {text(business)}, {text(suburb)}, {latitude}, {longitude})\n")
    file.write("]\n")
