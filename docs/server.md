# Hosting a server for the Android app

`ptv server` lets one computer ask PTV for everybody in a household. You give it your
PTV keys, invite each phone once, and they all get live times, notices about buses and
V/Line, and a timetable that's ready to use. The app doesn't need a server: without one,
each phone asks PTV itself.

Whoever runs a server can see which lines each phone looks up, so roughly where people
go. It never gets anyone's location, and it doesn't write down what anybody asked.

## Setting it up

You need a computer that stays on, a web address that reaches it over HTTPS, and
[PTV's keys](../README.md). The server speaks plain HTTP on port 8080, so put a proxy
that adds HTTPS in front of it, such as Pangolin, Caddy or a Cloudflare tunnel. Turn off
any login page that the proxy puts in the way, because the app can't get past one.
The server checks each phone itself.

The quickest way is a container. Fill in the settings in
[`compose.yaml`](../container/compose.yaml), then run `docker compose up`.

On Unraid, save the template with this in its terminal, then go to Docker, choose Add
Container, and pick `ptv-server` from the list of templates:

```sh
curl -fo /boot/config/plugins/dockerMan/templates-user/my-ptv-server.xml \
  https://raw.githubusercontent.com/thesammykins/ptv_cli/main/container/unraid.xml
```

Or run it as it is:

```sh
export PUBLIC_URL=https://ptv.example.com
export PTV_OPENDATA_KEY_ID=your-key
export PTV_TIMETABLE_DEV_ID=your-id
export PTV_TIMETABLE_API_KEY=your-key
ptv server run
```

It prints a QR code, and a container has that in its log. Scan it with the first phone,
which can then add others from Settings. That first code lasts until somebody uses it.

| Setting | What it's for |
| --- | --- |
| `PUBLIC_URL` | The address that phones use. Only `https://` and a name, with no path. |
| `PORT` | The port to listen on. 8080 unless you say. |
| `PTV_OPENDATA_KEY_ID` | Live times. Without it, phones use their own key or the timetable. |
| `PTV_TIMETABLE_DEV_ID`, `PTV_TIMETABLE_API_KEY` | Notices about buses and V/Line. |
| `PTV_DATA_DIR` | Where the timetable and the list of phones are kept. |

The first start fetches PTV's timetable, about 290 MB, and takes a minute or so. After
that the server looks for a new one every day. Making one needs about 600 MB of memory.

## Who can use it

```sh
ptv server invite     # a code for one more phone, for 10 minutes
ptv server phones     # who has joined, and the day each last asked for something
ptv server remove 2   # that phone has to be invited again
```

Run these on the same computer, with the same `PTV_DATA_DIR`. In a container, put
`docker exec ptv-server` in front of them. An invitation works once.
Each phone then has a key of its own, and the server keeps only a hash of it.

## What a phone can ask

Every question needs `Authorization: Bearer KEY`, except the first three.

| Question | Answer |
| --- | --- |
| `GET /health` | 200 while the server is up |
| `GET /join` | The page behind an invitation |
| `POST /v1/phones` with `{"code", "name"}` | `{"key"}`, or 410 when the invitation is spent |
| `GET /v1/server` | `{"live", "notices", "format"}`: what this server has, and its timetable's format |
| `GET /v1/live/FEED` | A live feed as PTV sent it, such as `metro-trip-updates`. `?lines=736,901` keeps only those lines of a bus feed, and every trip that doesn't say its line |
| `GET /v1/notices` | PTV's notices about buses and V/Line |
| `GET /v1/timetable/FORMAT` | The timetable, zipped. Its `ETag` is PTV's own for the file it came from |
| `POST /v1/invitations` | `{"link", "qr", "seconds"}` |
| `DELETE /v1/phones/me` | Leaves the server |

202 means that the server is asking PTV, so ask again in a moment. 502 means that PTV
isn't answering, and 404 that this server doesn't have it.
