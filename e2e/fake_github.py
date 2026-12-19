"""A recording fake of the GitHub REST endpoints Raphael's publish path calls.

Stands in for api.github.com only. It authenticates like GitHub does for an App:
the installation-token exchange verifies the RS256 JWT against the App's public key,
and every other call must carry the token that exchange issued. Every request is
recorded for assertions. Nothing here talks to the network.
"""
from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

BASE_SHA = "b" * 40
INSTALLATION_TOKEN = "ghs_fake_installation_token"


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class FakeGitHub:
    def __init__(self, public_key, app_id: str, installation_id: str, repo: str, extra_installations: dict[str, str] | None = None):
        self.public_key, self.app_id, self.installation_id, self.repo = public_key, app_id, installation_id, repo
        # installation id -> (issued token, the one repo that installation can reach). The first keeps the
        # historical single-installation token; each extra installation gets its own token and repo.
        self.installations = {str(installation_id): (INSTALLATION_TOKEN, repo)}
        for extra_id, extra_repo in (extra_installations or {}).items():
            self.installations[str(extra_id)] = (f"{INSTALLATION_TOKEN}_{extra_id}", extra_repo)
        self.requests: list[dict] = []
        self.refs = {"main": BASE_SHA}
        self.files: dict[tuple[str, str], str] = {}
        self.pulls: list[dict] = []
        self.writes: list[tuple[str, str, str]] = []  # (repo, path, branch) of every committed file
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _reply(self, status, body=None):
                data = json.dumps(body if body is not None else {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method):
                url = urlsplit(self.path)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(raw) if raw else None
                auth = self.headers.get("Authorization", "")
                entry = {"method": method, "path": url.path, "query": parse_qs(url.query), "body": body,
                         "authorization": auth.split(" ", 1)[0] + " [redacted]" if auth else None}
                fake.requests.append(entry)
                status, payload = fake.route(method, url.path, parse_qs(url.query), body, auth)
                entry["status"] = status
                self._reply(status, payload)

            def do_GET(self):  # noqa: N802
                self._handle("GET")

            def do_POST(self):  # noqa: N802
                self._handle("POST")

            def do_PUT(self):  # noqa: N802
                self._handle("PUT")

            def do_PATCH(self):  # noqa: N802
                self._handle("PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    def _jwt_valid(self, token: str) -> bool:
        try:
            header, payload, signature = token.split(".")
            self.public_key.verify(_unb64(signature), f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
            claims = json.loads(_unb64(payload))
            return claims.get("iss") == self.app_id and json.loads(_unb64(header)).get("alg") == "RS256"
        except (ValueError, InvalidSignature):
            return False

    def route(self, method, path, query, body, auth):
        token = auth.removeprefix("Bearer ").strip()
        for installation_id, (issued, _) in self.installations.items():
            if path == f"/app/installations/{installation_id}/access_tokens" and method == "POST":
                if not self._jwt_valid(token):
                    return 401, {"message": "A JSON web token could not be decoded"}
                return 201, {"token": issued, "expires_at": "2099-01-01T00:00:00Z"}
        repo = next((r for issued, r in self.installations.values() if issued == token), None)
        if repo is None:
            return 401, {"message": "Bad credentials"}
        prefix = f"/repos/{repo}"
        if not path.startswith(prefix + "/"):
            return 404, {"message": "Not Found"}
        rest = path[len(prefix):]
        if rest.startswith("/git/ref/heads/") and method == "GET":
            branch = rest.removeprefix("/git/ref/heads/")
            sha = self.refs.get(branch)
            return (200, {"ref": f"refs/heads/{branch}", "object": {"sha": sha}}) if sha else (404, {"message": "Not Found"})
        if rest == "/git/refs" and method == "POST":
            self.refs[body["ref"].removeprefix("refs/heads/")] = body["sha"]
            return 201, {"ref": body["ref"], "object": {"sha": body["sha"]}}
        if rest.startswith("/contents/"):
            file_path = rest.removeprefix("/contents/")
            branch = (query.get("ref") or [body and body.get("branch") or "main"])[0]
            if method == "GET":
                return (404, {"message": "Not Found"}) if (file_path, branch) not in self.files else (200, {"sha": "f" * 40})
            if method == "PUT":
                self.files[(file_path, branch)] = base64.b64decode(body["content"]).decode()
                self.writes.append((repo, file_path, branch))
                return 201, {"content": {"path": file_path}, "commit": {"sha": "c" * 40}}
        if rest == "/pulls" and method == "GET":
            return 200, [p for p in self.pulls if p["repo"] == repo and p["head"]["ref"] == (query.get("head") or [""])[0].split(":", 1)[-1]]
        if rest == "/pulls" and method == "POST":
            pull = {"repo": repo, "number": len(self.pulls) + 1, "draft": body.get("draft"), "title": body["title"], "body": body["body"],
                    "head": {"ref": body["head"]}, "base": {"ref": body["base"]},
                    "html_url": f"https://github.com/{repo}/pull/{len(self.pulls) + 1}"}
            self.pulls.append(pull)
            return 201, pull
        if method == "POST" and (rest.endswith("/labels") or rest.endswith("/requested_reviewers")):
            return 200, []
        return 404, {"message": "Not Found"}
