"""Writes core/suburbs/boundaries.blood from Vicmap's locality boundaries.

Usage: python3 tools/suburbs/main.py [localities.json]

Without a file it downloads the current boundaries, about 50 MB, from Land Use Victoria's open
data service. Run it when suburbs change, which is a few times a year at most.
"""

import base64
import json
import math
import pathlib
import re
import sys
import urllib.request

SOURCE = (
    "https://opendata.maps.vic.gov.au/geoserver/wfs?service=WFS&version=2.0.0&request=GetFeature"
    "&typeNames=open-data-platform:locality_polygon&outputFormat=application/json"
)
OUT = pathlib.Path(__file__).resolve().parents[2] / "core" / "suburbs" / "boundaries.blood"
# How far a simplified boundary may move. A road is wider than this, so a stop keeps its suburb.
TOLERANCE_METRES = 15
UNITS_PER_DEGREE = 20_000  # about five metres


def simplify(ring):
    """Douglas-Peucker, in metres."""
    x = [p[0] * 111_320 * math.cos(math.radians(p[1])) for p in ring]
    y = [p[1] * 110_950 for p in ring]
    keep = {0, len(ring) - 1}
    stack = [(0, len(ring) - 1)]
    while stack:
        a, b = stack.pop()
        dx, dy = x[b] - x[a], y[b] - y[a]
        size = dx * dx + dy * dy
        far, at = 0.0, None
        for i in range(a + 1, b):
            t = max(0.0, min(1.0, ((x[i] - x[a]) * dx + (y[i] - y[a]) * dy) / size)) if size else 0.0
            d = math.hypot(x[i] - x[a] - t * dx, y[i] - y[a] - t * dy)
            if d > far:
                far, at = d, i
        if at is not None and far > TOLERANCE_METRES:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [ring[i] for i in sorted(keep)]


def title(name):
    """Vicmap writes names in capitals, such as MCKINNON and HILLSIDE (GREATER MELBOURNE)."""
    name = re.sub(r"[A-Z]+", lambda m: m[0].capitalize(), name)
    name = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m[1].upper(), name)
    return name.replace("-Y-", "-y-")


def varint(out, n):
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)


def main():
    raw = pathlib.Path(sys.argv[1]).read_bytes() if len(sys.argv) > 1 else urllib.request.urlopen(SOURCE).read()
    found = json.loads(raw)
    features = found["features"]
    if len(features) != found["numberMatched"]:
        sys.exit(f"got {len(features)} of {found['numberMatched']} localities")
    features.sort(key=lambda f: (f["properties"]["locality_name"], f["properties"]["pfi"]))
    out = bytearray()
    varint(out, len(features))
    points = 0
    for f in features:
        if f["geometry"]["type"] != "Polygon":
            sys.exit(f"{f['id']} is a {f['geometry']['type']}")
        name = title(f["properties"]["locality_name"]).encode()
        varint(out, len(name))
        out += name
        rings = [simplify(r) for r in f["geometry"]["coordinates"]]
        rings = [r for r in rings if len(r) > 3]
        varint(out, len(rings))
        for ring in rings:
            # A ring closes itself, so its last point is left out.
            varint(out, len(ring) - 1)
            points += len(ring) - 1
            x = y = 0
            for lon, lat, *_ in ring[:-1]:
                nx, ny = round((lon - 140) * UNITS_PER_DEGREE), round((lat + 40) * UNITS_PER_DEGREE)
                for d in (nx - x, ny - y):
                    varint(out, d << 1 if d >= 0 else (-d << 1) - 1)
                x, y = nx, ny
    text = base64.b64encode(out).decode()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(
        "namespace ptv.suburbs\n\n"
        "/// Victoria's localities, simplified from Vicmap Admin (CC BY 4.0, State of Victoria).\n"
        "/// `tools/suburbs/main.py` writes this file and describes the format.\n"
        f'const BOUNDARIES: str = "{text}"\n'
    )
    print(f"{len(features)} localities, {points} points, {len(text)} characters")


main()
