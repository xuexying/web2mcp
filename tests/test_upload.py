"""File upload: web2mcp sends multipart and raw-binary uploads, under the write-safety
flow (preview sends nothing; confirm sends once). Reads files from disk at send time."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from web2mcp.client import Client
from web2mcp.storage import save_private


def _server():
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _capture(self):
            n = int(self.headers.get("content-length", 0))
            received["raw"] = self.rfile.read(n)
            received["ctype"] = self.headers.get("content-type", "")
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true, "id": "ep123"}')

        def do_POST(self):
            self._capture()

        def do_PUT(self):
            self._capture()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, received


def _op(**kw):
    base = {
        "query": {},
        "body": None,
        "credential_ref": "d",
        "read_only": False,
        "response_schema": {"type": "object"},
        "response_validation": "observe",
        "samples": 1,
    }
    base.update(kw)
    return base


def _profile(tmp_path, origin, operations):
    save_private(
        tmp_path / "manifest.json",
        {"version": 2, "allowed_origins": [origin], "operations": operations},
    )
    save_private(
        tmp_path / "credentials.json",
        {"auth": {"d": {"type": "none"}}, "headers": {"d": {}}, "cookies": []},
    )


def test_multipart_upload_preview_then_send(tmp_path):
    server, received = _server()
    origin = f"http://127.0.0.1:{server.server_port}"
    audio = tmp_path / "episode.mp3"
    audio.write_bytes(b"FAKE-AUDIO-BYTES")
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"FAKE-PNG")
    _profile(
        tmp_path,
        origin,
        [
            _op(
                name="create_episode",
                method="POST",
                url=origin + "/episodes",
                body_type="multipart",
                body={"title": "placeholder"},
                input_schema={
                    "type": "object",
                    "properties": {"files": {"type": "object"}, "body": {"type": "object"}},
                    "additionalProperties": False,
                },
            )
        ],
    )
    args = {
        "files": {"audio": str(audio), "cover": str(cover)},
        "body": {"title": "Starry Night", "is_ai_generated": True},
    }
    try:
        with Client(tmp_path) as client:
            # Preview: nothing is sent, and the files are described (not their bytes).
            preview = client.call("create_episode", args)
            assert preview["preview"] is True
            assert preview["body"]["uploads"]["audio"]["bytes"] == len(b"FAKE-AUDIO-BYTES")
            assert "raw" not in received
            # Confirm: the multipart request actually goes out with both files and the fields.
            result = client.call("create_episode", args, confirm=True)
            assert result["data"]["id"] == "ep123"
    finally:
        server.shutdown()
    assert "multipart/form-data" in received["ctype"]
    assert b"FAKE-AUDIO-BYTES" in received["raw"]
    assert b"FAKE-PNG" in received["raw"]
    assert b"Starry Night" in received["raw"]


def test_binary_put_upload(tmp_path):
    server, received = _server()
    origin = f"http://127.0.0.1:{server.server_port}"
    blob = tmp_path / "audio.m4a"
    blob.write_bytes(b"RAW-BINARY-AUDIO-CONTENT")
    _profile(
        tmp_path,
        origin,
        [
            _op(
                name="put_audio",
                method="PUT",
                url=origin + "/blob/audio.m4a",
                body_type="binary",
                input_schema={
                    "type": "object",
                    "properties": {"file": {"type": "string"}},
                    "additionalProperties": False,
                },
            )
        ],
    )
    try:
        with Client(tmp_path) as client:
            preview = client.call("put_audio", {"file": str(blob)})
            assert preview["preview"] is True
            assert preview["body"]["uploads"]["(body)"]["bytes"] == len(b"RAW-BINARY-AUDIO-CONTENT")
            assert "raw" not in received
            client.call("put_audio", {"file": str(blob)}, confirm=True)
    finally:
        server.shutdown()
    assert received["raw"] == b"RAW-BINARY-AUDIO-CONTENT"


def test_missing_upload_file_is_a_clear_error(tmp_path):
    server, received = _server()
    origin = f"http://127.0.0.1:{server.server_port}"
    _profile(
        tmp_path,
        origin,
        [
            _op(
                name="put_audio",
                method="PUT",
                url=origin + "/blob",
                body_type="binary",
                input_schema={
                    "type": "object",
                    "properties": {"file": {"type": "string"}},
                    "additionalProperties": False,
                },
            )
        ],
    )
    try:
        with Client(tmp_path) as client:
            from web2mcp.client import CallError
            import pytest

            with pytest.raises(CallError, match="uploads a file"):
                client.call("put_audio", {"file": str(tmp_path / "nope.m4a")}, confirm=True)
    finally:
        server.shutdown()
    assert "raw" not in received  # nothing sent


def test_discover_generates_upload_ops_from_multipart_and_binary_captures(tmp_path):
    from web2mcp.discover import discover
    from web2mcp.storage import load_json

    origin = "https://api.example.com"
    multipart_body = (
        '------b\r\nContent-Disposition: form-data; name="audio"; filename="ep.mp3"\r\n'
        "Content-Type: audio/mpeg\r\n\r\n<bytes>\r\n"
        '------b\r\nContent-Disposition: form-data; name="cover"; filename="c.png"\r\n\r\n<bytes>\r\n'
        '------b\r\nContent-Disposition: form-data; name="title"\r\n\r\nStarry Night\r\n------b--\r\n'
    )
    capture = {
        "format": "web2mcp-capture-v1",
        "exchanges": [
            {
                "request": {
                    "method": "POST",
                    "url": origin + "/api/episodes",
                    "headers": {"Content-Type": "multipart/form-data; boundary=----b"},
                    "postData": multipart_body,
                },
                "response": {"status": 200, "body": '{"id": "ep1"}'},
                "label": "create episode",
            },
            {
                "request": {
                    "method": "PUT",
                    "url": origin + "/api/blob/upload",
                    "headers": {"Content-Type": "application/octet-stream"},
                    "postData": "<raw bytes>",
                },
                "response": {"status": 200, "body": '{"ok": true}'},
                "label": "put blob",
            },
        ],
        "cookies": [],
    }
    save_private(tmp_path / "cap.json", capture)
    discover(tmp_path / "cap.json", tmp_path / "profile", [origin])
    manifest = load_json(tmp_path / "profile" / "manifest.json")
    mp = next(op for op in manifest["operations"] if op["body_type"] == "multipart")
    assert set(mp["input_schema"]["properties"]["files"]["properties"]) == {"audio", "cover"}
    assert "title" in mp["input_schema"]["properties"]["body"]["properties"]
    assert mp["read_only"] is False
    binr = next(op for op in manifest["operations"] if op["body_type"] == "binary")
    assert "file" in binr["input_schema"]["properties"]
