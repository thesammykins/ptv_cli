"""Writes cli/lines_saved.blood, PTV's numbers for every line, so that ptv can ask all about one line at once.

Run it from the repository root, with Timetable API credentials set:

    python3 tools/lines/main.py

It asks PTV about 800 questions in a minute or two. The numbers only decide what ptv asks for early.
Its answers still come from PTV, so an old number makes a line slower to look up and never wrong.
"""

import concurrent.futures
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

SAVED = "cli/lines_saved.blood"
SITE = "https://timetableapi.ptv.vic.gov.au"
NAMES = [("PTV_TIMETABLE_DEV_ID", "PTV_USER_ID", "PTV_API_USERID", "PTV_DEV_ID"), ("PTV_TIMETABLE_API_KEY", "PTV_API_KEY")]


def ask(path):
    path += ("&" if "?" in path else "?") + f"devid={who}"
    signature = hmac.new(key.encode(), path.encode(), hashlib.sha1).hexdigest().upper()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{SITE}{path}&signature={signature}", timeout=30) as answer:
                return json.load(answer)
        except (urllib.error.URLError, TimeoutError) as error:
            # The address holds the credentials, so it stays out of the message.
            why = getattr(error, "code", None) or type(error).__name__
            time.sleep(5 * (attempt + 1))
    sys.exit(f"PTV didn't answer: {why}")


def text(value):
    return json.dumps(value or "", ensure_ascii=False).replace("$", "\\$")


def ways(line):
    found = ask(f"/v3/directions/route/{line['route_id']}")["directions"]
    return ",".join(str(n) for n in sorted({d["direction_id"] for d in found}))


found = [next((os.environ[name] for name in names if os.environ.get(name)), None) for names in NAMES]
if None in found:
    sys.exit("set PTV_TIMETABLE_DEV_ID and PTV_TIMETABLE_API_KEY first")
who, key = found
lines = [r for mode in range(4) for r in ask(f"/v3/routes?route_types={mode}")["routes"]]
if len(lines) < 500:
    sys.exit(f"PTV gave only {len(lines)} lines, so the saved ones stay")
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    rows = sorted(
        (r["route_type"], r["route_id"], f"    ({r['route_type']}, {r['route_id']}, {text(r['route_number'])}, {text(r['route_name'])}, {text(w)})\n")
        for r, w in zip(lines, pool.map(ways, lines))
    )
with open(SAVED, "w", encoding="utf-8") as file:
    file.write(
        "namespace ptvcli\n\n"
        "// Written by `tools/lines/main.py`. Source: licensed from Public Transport Victoria under CC BY 4.0.\n\n"
        "/// Mode, PTV's number for the line, its public number, its name, and PTV's numbers for its directions.\n"
        f"const LINES: [(i64, i64, str, str, str); {len(rows)}] = [\n{''.join(row for *_, row in rows)}]\n"
    )
print(f"saved {len(rows)} lines")
