# Hosting a server for Connie

Connie is the [app for Android and iPhone](https://github.com/thesammykins/ptv_app) that
plans trips as `ptv` does. `ptv server` lets one computer ask PTV for everybody in a
household. You give it your PTV keys, invite each phone once, and they all get live
times, notices about buses and V/Line, and a timetable that's ready to use. The app
doesn't need a server: without one, each phone asks PTV itself.

Whoever runs a server can see which lines each phone looks up, so roughly where people
go. It never gets anyone's location, and it doesn't write down what anybody asked. A
phone that wants sooner alerts also tells it the lines that its rider follows, and an
iPhone when they travel. The server keeps those until alerts are turned off.

## Setting it up

You need a computer that stays on, a web address that reaches it over HTTPS, and
[PTV's keys](../README.md). The server speaks plain HTTP on port 8080, so put a proxy
that adds HTTPS in front of it, such as Pangolin, Caddy or a Cloudflare tunnel. Turn off
any login page that the proxy puts in the way, because the app can't get past one.
The server checks each phone itself.

The quickest way is a container. Fill in the settings in
[`compose.yaml`](../container/compose.yaml), then run `docker compose up`.

On Unraid, paste this into its terminal to save the template:

```sh
curl --create-dirs -fo /boot/config/plugins/dockerMan/templates-user/my-ptv-server.xml \
  https://raw.githubusercontent.com/thesammykins/ptv_cli/main/container/unraid.xml
```

1. Go to Docker, choose Add Container, and pick `ptv-server` under "User templates".
2. Fill in the address and your keys. If something else has port 8080, change Port to a
   free one. Then choose Apply.
3. Click the container's icon and choose Logs to see the code for your first phone. Your
   proxy has to be ready before you scan it.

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

### Behind Pangolin

This is for a Pangolin that reaches your computer through Newt.

1. Go to Public Resources, choose Add Resource, and pick HTTP(S). Its domain has to be the
   name in `PUBLIC_URL`.
2. Add a target on the site that Newt connects: `http`, your computer's address on your
   own network, such as `192.168.1.10`, and the port from above. `localhost` doesn't work
   when Newt is in a container, because there it means Newt itself.
3. Open the resource's Authentication tab, turn off Platform SSO, and save. It's on for
   every new resource, and the app can't sign in to it.

`curl -i https://ptv.example.com/health` says `200` when it's ready. If it sends you to a
login page instead, Platform SSO is still on.

### Settings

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

## Sooner alerts

An Android phone checks the lines that its rider follows every 15 minutes, and an iPhone
whenever iOS lets it, which can be hours apart. The server can tell either within about a
minute of PTV instead. Planned works aren't sent, because the phone finds those in its
timetable days before.

On Android that goes through a push app such as [ntfy](https://ntfy.sh), which keeps one
connection open so that no other app has to. The server sends to whichever push service
the phone's app uses. That can be ntfy's own or one that you host, and it needs HTTPS and
a name with a dot in it.

On an iPhone it goes through our relay and then Apple, because Apple takes alerts for an
app only from whoever publishes it.

Both ways, messages are encrypted for the phone as Web Push says
([RFC 8291](https://www.rfc-editor.org/rfc/rfc8291)), so nobody on the way can read them.
They can see when one is sent.

An iPhone's rider can choose the ntfy app instead. That one can't open encrypted messages,
so ntfy can read those alerts, and so can anyone who knows the topic's name.

### Running a relay

This is only for someone who publishes their own copy of the iPhone app. The relay needs a
push key from [developer.apple.com](https://developer.apple.com/account/resources/authkeys/list),
and an HTTPS address that the app knows.

```sh
export APPLE_KEY="$(cat AuthKey_ABC123DEFG.p8)"
export APPLE_KEY_ID=ABC123DEFG
export APPLE_TEAM_ID=DEF123GHIJ
export APPLE_TOPIC=com.example.app
ptv server relay
```

It listens on `PORT` for `POST /iphone/TOKEN`, or `/iphone-test/TOKEN` for an app that
Xcode put on the iPhone. `TOKEN` is what Apple calls that iPhone. The body is a Web Push
message of up to 2,920 bytes, which the app finds in `sealed`, in base64. It answers 201
when it will send one, 410 for an iPhone that Apple says is gone, and 413 for a message
that's too long. It writes nothing down about who gets them.

## What a phone can ask

Every question needs `Authorization: Bearer KEY`, except the first three.

| Question | Answer |
| --- | --- |
| `GET /health` | 200 while the server is up |
| `GET /join` | The page behind an invitation |
| `POST /v1/phones` with `{"code", "name"}` | `{"key"}`, or 410 when the invitation is spent |
| `GET /v1/server` | `{"live", "notices", "format", "alerts"}`: what this server has, its timetable's format, and whether it sends alerts |
| `GET /v1/live/FEED` | A live feed as PTV sent it, such as `metro-trip-updates`. `?lines=736,901` keeps only those lines of a bus feed, and every trip that doesn't say its line |
| `GET /v1/notices` | PTV's notices about buses and V/Line |
| `GET /v1/timetable/FORMAT` | The timetable, zipped. Its `ETag` is PTV's own for the file it came from |
| `POST /v1/invitations` | `{"link", "qr", "seconds"}` |
| `PUT /v1/phones/me/alerts` with `{"to": {"endpoint", "p256dh", "auth"}, "lines", "when"}` | 204. `to` is a Web Push address and its keys, and `lines` has route IDs such as `2:vic-02-GWY`. 400 when nothing could be sent there |
| The same with `{"ntfy", "lines", "when"}` | `ntfy` is a topic's address, such as `https://ntfy.sh/TOPIC`, for alerts that aren't encrypted |
| `DELETE /v1/phones/me/alerts` | Stops alerts |
| `DELETE /v1/phones/me` | Leaves the server |

202 means that the server is asking PTV, so ask again in a moment. 502 means that PTV
isn't answering, and 404 that this server doesn't have it.

`when` is `{"days", "times": [{"from", "to"}]}`, with 0 for Monday and minutes after
midnight in Melbourne. The server then sends only at those times. Trouble that begins
before them is sent when they start, if it's still there. Without `when`, it sends at any
time.

## What an alert says

Each message opens to `{"troubles": [{"notice": {"id", "title", "text", "trouble",
"extra"}, "lines"}]}`. `extra` is how many more minutes PTV says to allow, and `lines`
has the ones that this phone follows. The first message has no troubles in it, and shows
the phone that they arrive. A server sends only what began after the phone asked, and
one that restarts starts again from then.
