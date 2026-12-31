"""A stand-in for Immich, just enough for immich-go 0.32.0 to upload to it.

    python tests/raidcloud/fake_immich.py [port]

For computers where the real Immich cannot run, such as GitHub's Windows ones.
It accepts any key, keeps nothing but checksums, and forgets them when it ends.
Like the real one, it refuses the jobs call that only an administrator may make.
"""

import base64
import hashlib
import json
import re
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER = str(uuid.uuid4())
# What a customer's key may do: no asset.delete.
PERMISSIONS = [
    "asset.read",
    "asset.statistics",
    "asset.update",
    "asset.upload",
    "asset.copy",
    "asset.download",
    "album.create",
    "album.read",
    "albumAsset.create",
    "server.about",
    "stack.create",
    "tag.asset",
    "tag.create",
    "user.read",
]
LOCK = threading.Lock()
ASSETS: dict[str, dict] = {}
ALBUMS: dict[str, dict] = {}
MEDIA = {
    "image": [".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif"],
    "video": [".mp4", ".mov"],
    "sidecar": [".xmp"],
}


def _form(body: bytes, content_type: str) -> dict[str, tuple[str, bytes]]:
    """The fields of an upload: name -> (file name, content)."""
    match = re.search(r'boundary="?([^";]+)', content_type)
    if match is None:
        return {}
    fields = {}
    for part in body.split(b"--" + match[1].encode())[1:-1]:
        head, _, content = part[2:-2].partition(b"\r\n\r\n")
        text = head.decode("utf-8", "replace")
        name = re.search(r'\bname="([^"]*)"', text)
        file = re.search(r'filename="([^"]*)"', text)
        if name:
            fields[name[1]] = (file[1] if file else "", content)
    return fields


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _body(self) -> bytes:
        if self.headers.get("Transfer-Encoding", "").lower() != "chunked":
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = b""
        while size := int(self.rfile.readline().split(b";")[0], 16):
            body += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return body

    def _answer(self, status: int, value: object) -> None:
        data = b"" if status == 204 else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self) -> None:
        path = self.path.split("?")[0].removeprefix("/api")
        try:
            body = self._body()
            with LOCK:
                status, value = self._route(self.command, path, body)
            self._answer(status, value)
        except (ConnectionError, ValueError):  # the upload was stopped
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = _handle

    def _route(self, method: str, path: str, body: bytes) -> tuple[int, object]:
        match (method, path):
            case ("GET", "/server/ping"):
                return 200, {"res": "pong"}
            case ("GET", "/server/about"):
                return 200, {"version": "v3.4.2", "licensed": False}
            case ("GET", "/server/version"):
                return 200, {"major": 3, "minor": 4, "patch": 2}
            case ("GET", "/server/media-types"):
                return 200, MEDIA
            case ("GET", "/api-keys/me"):
                return 200, {"id": USER, "name": "test", "permissions": PERMISSIONS}
            case ("GET", "/users/me"):
                return 200, {
                    "id": USER,
                    "email": "test@example.com",
                    "name": "Test",
                    "isAdmin": False,
                    "quotaSizeInBytes": None,
                    "quotaUsageInBytes": 0,
                }
            case ("GET", "/assets/statistics"):
                total = 0 if "isTrashed=true" in self.path else len(ASSETS)
                return 200, {"images": total, "videos": 0, "total": total}
            case ("POST", "/search/metadata"):
                items = list(ASSETS.values())
                return 200, {
                    "albums": {"total": 0, "count": 0, "items": [], "facets": []},
                    "assets": {
                        "total": len(items),
                        "count": len(items),
                        "items": items,
                        "facets": [],
                        "nextPage": None,
                    },
                }
            case ("POST", "/assets"):
                return self._upload(body)
            case ("GET", "/albums"):
                return 200, list(ALBUMS.values())
            case ("POST", "/albums"):
                album = json.loads(body)
                album = {
                    "id": str(uuid.uuid4()),
                    "albumName": album.get("albumName", ""),
                    "description": album.get("description", ""),
                    "assets": [],
                    "assetCount": len(album.get("assetIds") or ()),
                }
                ALBUMS[album["id"]] = album
                return 201, album
            case ("PUT", p) if p.startswith("/albums/"):
                ids = json.loads(body).get("ids") or []
                return 200, [{"id": i, "success": True} for i in ids]
            case ("GET" | "PUT", p) if p.startswith("/assets/"):
                return 200, ASSETS.get(p.removeprefix("/assets/"), {})
            case (_, p) if p.startswith("/jobs"):
                return 403, {"message": "Forbidden", "statusCode": 403}
        print("not known:", method, path, flush=True)
        return 404, {"message": "Not found", "statusCode": 404}

    def _upload(self, body: bytes) -> tuple[int, object]:
        fields = _form(body, self.headers.get("Content-Type", ""))
        name, content = fields["assetData"]
        checksum = base64.b64encode(
            hashlib.sha1(content, usedforsecurity=False).digest()
        ).decode()
        for asset in ASSETS.values():
            if asset["checksum"] == checksum:
                return 200, {"id": asset["id"], "status": "duplicate"}
        taken = fields.get("fileCreatedAt", ("", b""))[1].decode()
        asset = {
            "id": str(uuid.uuid4()),
            "ownerId": USER,
            "type": "IMAGE",
            "originalFileName": name,
            "originalPath": name,
            "checksum": checksum,
            "fileCreatedAt": taken,
            "fileModifiedAt": taken,
            "localDateTime": taken,
            "isTrashed": False,
            "exifInfo": {"fileSizeInByte": len(content), "dateTimeOriginal": taken},
        }
        ASSETS[asset["id"]] = asset
        print("uploaded:", name, len(content), flush=True)
        return 201, {"id": asset["id"], "status": "created"}

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2283
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
