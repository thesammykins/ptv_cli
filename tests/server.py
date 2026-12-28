"""Every website that ptv talks to, on this computer."""

import hashlib
import hmac
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEV_ID, DEV_KEY, LIVE_KEY = "3001234", "9c132d31-6a30-4cac-8d8b-8a1970834799", "live-key-5d41402abc4b2a76"
SECRETS = (DEV_ID, DEV_KEY, LIVE_KEY)
PUBLISHED = {"ETag": '"feed-1"', "Last-Modified": "Thu, 17 Dec 2026 04:22:45 GMT"}


class Site:
    """`feed`, `live`, `api` and `addresses` say what to answer, and `asked` and `pushed` say what came in."""

    def __init__(self, feed):
        self.feed, self.published = feed, dict(PUBLISHED)
        self.live = self.api = None
        self.addresses, self.asked = {}, []
        self.answer = None
        # The one whose questions count. A server that has stopped can leave one on its way from an earlier test.
        self.computer = ""
        # Messages that came for phones, and what to answer the next ones with: a status, or one and what Apple says about
        # it. Once those run out it takes them all.
        self.pushed, self.push_answers = [], []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def parse_request(self):
                return super().parse_request() and self.headers["From-Computer"] == site.computer

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(url.query)
                site.asked.append((self.command, url.path, query))
                status, headers, body = site.reply(self.path, url.path, query, self.headers)
                headers = {"Content-Length": str(len(body)), **headers}
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            do_HEAD = do_GET

            def do_POST(self):
                site.pushed.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                answer = site.push_answers.pop(0) if site.push_answers else 201
                status, reason = answer if isinstance(answer, tuple) else (answer, None)
                body = json.dumps({"reason": reason}).encode() if reason else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def reply(self, full, path, query, headers):
        if self.answer and (special := self.answer(path)):
            return special
        if path == "/gtfs.zip":
            return 200, self.published, self.feed
        if path == "/search":
            found = self.addresses.get(query["q"][0].lower())
            return 200, {}, json.dumps([found] if found else []).encode()
        if path.startswith("/realtime/v1/"):
            network, kind = path.split("/")[3:]
            if headers.get_all("KeyID") != [LIVE_KEY]:
                # The real gateway repeats the key it was given.
                return 401, {"WWW-Authenticate": f"key {headers.get('KeyID')}"}, b"{}"
            if network in self.live.down:
                return 503, {}, b"down"
            return 200, {}, self.live.feed(network, kind)
        if path.startswith("/v3/"):
            return self.reply_v3(full, path, query)
        return 404, {}, b""

    def reply_v3(self, full, path, query):
        say = lambda status, body: (status, {"Content-Type": "application/json"}, json.dumps(body).encode())
        refused = {"message": f"Forbidden (403): Supplied signature is invalid for request devid={query.get('devid')}", "status": {"version": "3.0", "health": 0}}
        if "devid" not in query:
            return 403, {"Content-Type": "text/html"}, b"<html>403</html>"
        asked, _, signature = full.rpartition("&signature=")
        if query["devid"] != [DEV_ID] or signature != hmac.new(DEV_KEY.encode(), asked.encode(), hashlib.sha1).hexdigest().upper():
            return say(403, refused)
        if self.api.fail:
            return self.api.fail, {"Content-Type": "text/html"}, b"<html>busy</html>"
        answer = self.api.answer(path, query)
        return say(200, answer) if answer else say(404, {"message": "Requested resource not found.", "status": {"version": "3.0", "health": 1}})
