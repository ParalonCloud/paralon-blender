# SPDX-License-Identifier: GPL-3.0-or-later
"""The Render API (https://paraloncloud.com/docs/render-api). No bpy in here:
everything runs in worker threads."""
import json
import os
import platform

import requests

BASE = os.environ.get("PARALON_BASE_URL", "https://paraloncloud.com").rstrip("/")
VERSION = "0.4.0"
UA = f"ParalonCloud-Blender/{VERSION} ({platform.system()})"
TIMEOUT = (15, 60)


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


class Offline(Exception):
    """No answer: worth trying again."""


def _send(method, url, **kw):
    kw.setdefault("timeout", TIMEOUT)
    kw["headers"] = {"User-Agent": UA, **kw.get("headers", {})}
    try:
        return requests.request(method, url, **kw)
    except requests.RequestException as e:
        raise Offline("ParalonCloud cannot be reached. Check your connection.") from e


def _answer(r):
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.ok:
        return body
    text = body.get("message") or body.get("error_description") or f"ParalonCloud answered {r.status_code}."
    if r.status_code >= 500:
        raise Offline(text)
    raise ApiError(r.status_code, body.get("error", ""), text)


def post_public(path, **kw):
    return _answer(_send("POST", BASE + path, **kw))


class Client:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, **kw):
        kw["headers"] = {"Authorization": "Bearer " + self.token}
        return _answer(_send(method, f"{BASE}/api/v1/renders{path}", **kw))

    def options(self):
        return self.call("GET", "/options")

    def upload(self, path, name, progress, stopped):
        """Send the file in parts, straight to storage. A part that fails is
        sent again; returns the upload's id, or None when stopped."""
        size = os.path.getsize(path)
        up = self.call("POST", "/uploads", json={"file_name": name, "file_size": size})
        urls, sent = dict(up.get("urls") or {}), 0
        with open(path, "rb") as f:
            for n in range(1, up["parts"] + 1):
                f.seek((n - 1) * up["part_size"])
                data = f.read(up["part_size"])
                for attempt in range(4):
                    if stopped():
                        self.discard(up["id"])
                        return None
                    if str(n) not in urls:
                        last = min(n + 19, up["parts"])
                        urls.update(self.call("POST", f"/uploads/{up['id']}/parts", json={"parts": list(range(n, last + 1))})["urls"])
                    try:
                        # No key here: the address itself is signed.
                        r = _send("PUT", urls[str(n)], data=_Body(data, lambda b: progress((sent + b) / size), stopped), timeout=(15, 300))
                        if r.ok:
                            break
                    except Offline:
                        pass
                    urls.pop(str(n), None)
                else:
                    self.discard(up["id"])
                    raise Offline("The upload was interrupted. Try again.")
                sent += len(data)
                progress(sent / size)
        return up["id"]

    def discard(self, upload_id):
        try:
            self.call("DELETE", f"/uploads/{upload_id}")
        except (ApiError, Offline):
            pass

    def start(self, upload_id, settings):
        return self.call("POST", "", json={"upload_id": upload_id, **settings})

    def get(self, job_id):
        return self.call("GET", f"/{job_id}")

    def cancel(self, job_id):
        return self.call("POST", f"/{job_id}/cancel")

    def go_on(self, job_id, group=False):
        """The frames it lacks, in the same render: free minutes, then credits."""
        return self.call("POST", f"{'/groups' if group else ''}/{job_id}/continue", json={})

    def group(self, group_id):
        """Several cameras in one render, each with its own entry."""
        return self.call("GET", f"/groups/{group_id}")

    def cancel_group(self, group_id):
        return self.call("POST", f"/groups/{group_id}/cancel")

    def files(self, job_id, after=None):
        return self.call("GET", f"/{job_id}/files", params={"after": after} if after is not None else {})


class _Body:
    """Bytes read in pieces, so that the progress moves inside a part and a
    cancel does not wait for the end of it."""

    def __init__(self, data, progress, stopped):
        self.data, self.pos, self.progress, self.stopped = data, 0, progress, stopped

    def __len__(self):
        return len(self.data)

    def read(self, n=-1):
        if self.stopped():
            raise requests.ConnectionError("stopped")
        n = 1 << 18 if n is None or n < 0 else max(n, 1 << 18)
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        self.progress(self.pos)
        return chunk


def download(url, path, size=None):
    """Written beside its name first, so that a file with its final name is whole."""
    part = path + ".part"
    try:
        with _send("GET", url, stream=True) as r:
            if not r.ok:
                raise Offline(f"A file could not be downloaded ({r.status_code}).")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 18):
                    f.write(chunk)
    except requests.RequestException as e:
        raise Offline("A download was interrupted.") from e
    if size and os.path.getsize(part) != size:
        raise Offline("A download was interrupted.")
    os.replace(part, path)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, value):
    """Only this user may read it: one of these files holds the key."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f)
    os.replace(tmp, path)
