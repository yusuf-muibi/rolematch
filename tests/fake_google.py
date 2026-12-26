"""A pretend Google, so tests never reach the real one and nothing is ever sent."""
import base64
import json
from email import message_from_bytes
from email.policy import default
from urllib.parse import parse_qs, urlsplit

import httpx

from app import gmail

CLIENT = {"web": {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "SECRET-1",
                  "redirect_uris": ["http://localhost/gmail/connected", "http://localhost:80/gmail/connected"]}}
ME = "ada@example.com"


class FakeGoogle:
    def __init__(self):
        self.sent, self.asked, self.revoked, self.messages, self.threads = [], [], [], {}, {}
        self.scope = f"{gmail.SEND} {gmail.READ}"
        self.refuse, self.break_after_sending, self.offline = None, False, False

    def __call__(self, request):
        if self.offline:
            raise httpx.ConnectError("offline")
        url, path = str(request.url), request.url.path
        self.asked.append(f"{request.method} {path}")
        if url == gmail.TOKEN:
            form = parse_qs(request.content.decode())
            assert form["client_secret"] == ["SECRET-1"]
            if self.refuse == "ended":
                return httpx.Response(400, json={"error": "invalid_grant"})
            if form["grant_type"] == ["authorization_code"]:
                assert form["code"] == ["CODE"] and form["code_verifier"] and form["redirect_uri"]
                return httpx.Response(200, json={"access_token": "ACCESS", "refresh_token": "REFRESH", "scope": self.scope})
            assert form["refresh_token"] == ["REFRESH"]
            return httpx.Response(200, json={"access_token": "ACCESS", "expires_in": 3600})
        if url == gmail.REVOKE:
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        assert request.headers["authorization"] == "Bearer ACCESS"
        if self.refuse == "off":
            return httpx.Response(403, json={"error": {"errors": [{"reason": "accessNotConfigured"}]}})
        if self.refuse:
            return httpx.Response(self.refuse, json={})
        if path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": ME.upper()})
        if path.endswith("/messages/send"):
            body = request.content if "upload" in path else base64.urlsafe_b64decode(json.loads(request.content)["raw"])
            thread = None if "upload" in path else json.loads(request.content)["threadId"]
            self.sent.append((message_from_bytes(body, policy=default), thread))
            if self.break_after_sending:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(200, json={"id": f"m{len(self.sent)}", "threadId": thread or f"t{len(self.sent)}"})
        if path.endswith("/messages"):
            self.query = request.url.params["q"]
            return httpx.Response(200, json={"messages": [{"id": i, "threadId": m["threadId"]} for i, m in self.messages.items()
                                                          if m.get("listed", True)]})
        if "/threads/" in path:
            number = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"messages": [m for m in self.messages.values() if m["threadId"] == number]})
        number = path.rsplit("/", 1)[1]
        if number in self.messages:
            return httpx.Response(200, json=self.messages[number])
        return httpx.Response(200, json={"id": number, "payload": {"headers": [{"name": "Message-Id", "value": f"<{number}@mail.gmail.com>"}]}})

    def connect(self, web):
        """What a person does: add the file, press connect, say yes at Google and come back."""
        assert web.post("/gmail/client", files={"file": ("client_secret.json", json.dumps(CLIENT))}).status_code == 303
        there = urlsplit(web.get("/gmail/connect").headers["location"])
        asked = {k: v[0] for k, v in parse_qs(there.query).items()}
        return asked, web.get("/gmail/connected", params={"state": asked["state"], "code": "CODE"})
