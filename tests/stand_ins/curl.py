# Stands in for curl. Questions for Transport Victoria's live feeds and messages for phones go to the
# test server, and nothing reaches the internet. Arguments are written down, because other programs can see them.
import os
import sys

LIVE = "https://api.opendata.transport.vic.gov.au/opendata/public-transport/gtfs/"

for name in ("LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "DYLD_FORCE_FLAT_NAMESPACE"):
    os.environ.pop(name, None)
with open(os.environ["STAND_IN_ARGS"], "a") as f:
    print(*sys.argv[1:], file=f)
PUSH = {"https://push.example.com/": "push", "https://ntfy.sh/": "ntfy", "https://api.push.apple.com/": "apple", "https://api.sandbox.push.apple.com/": "apple-test"}
config = sys.stdin.read().replace(LIVE, os.environ["STAND_IN_SITE"] + "/")
for site, name in PUSH.items():
    config = config.replace(f'url = "{site}', f'url = "{os.environ["STAND_IN_SITE"]}/{name}/')
config = config.replace('\nproto = "=https"\n', '\nproto = "=http,https"\n')
if not config.startswith('url = "http://127.0.0.1:'):
    with open(os.environ["STAND_IN_ESCAPES"], "a") as f:
        print(config.split("\n")[0], file=f)
    sys.exit(6)
config += f'header = "From-Computer: {os.environ["HOME"]}"\n'
mine, curls = os.pipe()
os.write(curls, config.encode())
os.close(curls)
os.dup2(mine, 0)
os.execv(os.environ["STAND_IN_CURL"], ["curl", *sys.argv[1:]])
