import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from browser_publish import Lane, Refused, BadInput, BridgeUnavailable, draft_hash
from browser_publish import adapters
from browser_publish.bridge import BridgeClient, BridgeError

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def write_draft(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class FakeBridge:
    def __init__(self, status=None, post=None, status_error=None, post_error=None):
        self.status_value = {"ok": True, "platforms": ["linkedin"]} if status is None else status
        self.post_value = {"id": "p1", "link": "https://example.org/p1"} if post is None else post
        self.status_error = status_error
        self.post_error = post_error
        self.jobs = []
        self.status_calls = 0

    def status(self):
        self.status_calls += 1
        if self.status_error:
            raise self.status_error
        return self.status_value

    def post(self, job):
        self.jobs.append(job)
        if self.post_error:
            raise self.post_error
        return self.post_value


def test_plan_file_returns_stable_code_and_writes_nothing(tmp_path):
    lane = Lane(home=tmp_path / "home")
    result = lane.plan_file(EXAMPLES / "linkedin-open-source.json")
    assert result["status"] == "dry_run"
    assert result["posted"] is False and result["would_post"] is True
    assert len(result["approval_code"]) == 8
    assert result["platform"] == "linkedin"
    assert not lane.ledger.exists()


def test_hash_binds_text_account_platform_and_media_bytes(tmp_path):
    media = tmp_path / "a.png"
    media.write_bytes(b"one")
    base = {"platform": "instagram", "account": "one", "text": "hello", "media": ["a.png"]}
    h = draft_hash(base, [media])
    assert draft_hash(dict(base, text="hello!"), [media]) != h
    assert draft_hash(dict(base, account="two"), [media]) != h
    assert draft_hash(dict(base, platform="facebook"), [media]) != h
    media.write_bytes(b"two")
    assert draft_hash(base, [media]) != h


def test_media_change_changes_code(tmp_path):
    src = tmp_path / "work"
    (src / "media").mkdir(parents=True)
    png = src / "media" / "instagram-release.png"
    png.write_bytes((EXAMPLES / "media" / "instagram-release.png").read_bytes())
    draft = json.loads((EXAMPLES / "instagram-release.json").read_text())
    path = write_draft(src, "draft.json", draft)
    lane = Lane(home=tmp_path / "home")
    first = lane.plan_file(path)["approval_code"]
    png.write_bytes(png.read_bytes() + b"\x00")
    assert lane.plan_file(path)["approval_code"] != first


def test_queue_copies_draft_and_media_and_keeps_code(tmp_path):
    home = tmp_path / "home"
    lane = Lane(home=home)
    plan = lane.plan_file(EXAMPLES / "instagram-release.json")
    queued = lane.queue_draft(EXAMPLES / "instagram-release.json")
    assert queued["status"] == "queued"
    assert queued["approval_code"] == plan["approval_code"]
    assert (lane.queue / "instagram-release.json").is_file()
    copied = home / "media" / "instagram-release" / "instagram-release.png"
    assert copied.is_file()
    draft, media, _ = lane.load_queued("instagram-release")
    assert [p.name for p in media] == ["instagram-release.png"]
    assert draft_hash(draft, media)[:8] == plan["approval_code"]


def test_wrong_code_refuses_and_posts_nothing(tmp_path):
    lane = Lane(home=tmp_path / "home")
    lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    with pytest.raises(Refused, match="does not match"):
        lane.publish("linkedin-open-source", "deadbeef", live=True, client=FakeBridge())
    assert not lane.ledger.exists()


def test_dry_run_does_not_write_ledger_or_move_draft(tmp_path):
    lane = Lane(home=tmp_path / "home")
    queued = lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    result = lane.publish("linkedin-open-source", queued["approval_code"], live=False)
    assert result["status"] == "dry_run" and result["posted"] is False
    assert (lane.queue / "linkedin-open-source.json").is_file()
    assert not lane.ledger.exists()


def test_live_publish_writes_intent_receipt_and_moves_draft(tmp_path):
    lane = Lane(home=tmp_path / "home")
    queued = lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    bridge = FakeBridge()
    result = lane.publish("linkedin-open-source", queued["approval_code"], live=True, client=bridge)
    assert result["status"] == "posted" and result["posted"] is True
    assert result["link"] == "https://example.org/p1"
    job = bridge.jobs[0]
    assert job["platform"] == "linkedin" and job["account"] == "main"
    assert "Wikimedia" in job["fields"]["text"]
    assert job["fields"]["first_comment"].startswith("Mission and public pages:")
    kinds = [row["kind"] for row in lane.all_receipts()]
    assert kinds == ["intent", "receipt"]
    assert not (lane.queue / "linkedin-open-source.json").exists()
    assert (lane.posted / "linkedin-open-source.json").is_file()
    with pytest.raises(Refused, match="already published"):
        lane.publish("linkedin-open-source", queued["approval_code"], live=False)
    lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    with pytest.raises(Refused, match="already published"):
        lane.publish("linkedin-open-source", queued["approval_code"], live=True, client=FakeBridge())


def test_lost_response_is_unknown_and_blocks_retry(tmp_path):
    lane = Lane(home=tmp_path / "home")
    queued = lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    broken = FakeBridge(post_error=BridgeError("connection reset"))
    with pytest.raises(BridgeUnavailable, match="UNKNOWN"):
        lane.publish("linkedin-open-source", queued["approval_code"], live=True, client=broken)
    assert [row["kind"] for row in lane.all_receipts()] == ["intent"]
    assert (lane.queue / "linkedin-open-source.json").is_file()
    healthy = FakeBridge()
    with pytest.raises(Refused, match="UNKNOWN"):
        lane.publish("linkedin-open-source", queued["approval_code"], live=True, client=healthy)
    assert not healthy.jobs


def test_unreachable_bridge_writes_no_intent_and_allows_retry(tmp_path):
    lane = Lane(home=tmp_path / "home")
    queued = lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    unreachable = FakeBridge(status_error=BridgeError("bridge unreachable"))
    with pytest.raises(BridgeUnavailable, match="nothing posted"):
        lane.publish("linkedin-open-source", queued["approval_code"], live=True, client=unreachable)
    assert not lane.ledger.exists()
    assert (lane.queue / "linkedin-open-source.json").is_file()
    result = lane.publish(
        "linkedin-open-source", queued["approval_code"], live=True, client=FakeBridge()
    )
    assert result["posted"] is True


def test_bridge_reports_not_ready_writes_no_intent(tmp_path):
    lane = Lane(home=tmp_path / "home")
    queued = lane.queue_draft(EXAMPLES / "facebook-community.json")
    bridge = FakeBridge(status={"ok": False})
    with pytest.raises(BridgeUnavailable, match="not ready"):
        lane.publish("facebook-community", queued["approval_code"], live=True, client=bridge)
    assert not lane.ledger.exists()


def test_platform_rules():
    assert any("text only" in p for p in adapters.problems(
        {"platform": "linkedin", "account": "a", "text": "hi", "media": ["x.png"]},
        [Path("x.png")]))
    assert any("exactly one" in p for p in adapters.problems(
        {"platform": "instagram", "account": "a", "text": "hi", "media": []}, []))
    assert any("one video" in p for p in adapters.problems(
        {"platform": "youtube", "account": "a", "title": "T", "text": "d", "media": []}, []))
    assert any("title" in p for p in adapters.problems(
        {"platform": "youtube", "account": "a", "title": "", "text": "d",
         "media": ["v.mp4"]}, [Path("v.mp4")]))
    assert any("one media" in p for p in adapters.problems(
        {"platform": "facebook", "account": "a", "text": "hi"},
        [Path("a.png"), Path("b.png")]))
    assert any("unknown platform" in p for p in adapters.problems(
        {"platform": "other", "account": "a", "text": "hi"}, []))


def test_credentials_are_refused_in_a_draft(tmp_path):
    path = write_draft(tmp_path, "bad.json", {
        "platform": "linkedin", "account": "main", "text": "hi",
        "nested": {"password": "never-store-this"},
    })
    lane = Lane(home=tmp_path / "home")
    with pytest.raises(Refused, match="credential or session fields"):
        lane.plan_file(path)


def test_show_and_list(tmp_path):
    lane = Lane(home=tmp_path / "home")
    lane.queue_draft(EXAMPLES / "linkedin-open-source.json")
    lane.queue_draft(EXAMPLES / "facebook-community.json")
    shown = lane.show("linkedin-open-source")
    assert shown["approval_code"] in shown["approve_with"]
    assert shown["fields"]["text"].startswith("Public-interest")
    rows = lane.queue_list()
    assert {row["draft"] for row in rows} == {"linkedin-open-source", "facebook-community"}


def test_missing_draft_is_bad_input(tmp_path):
    lane = Lane(home=tmp_path / "home")
    with pytest.raises(BadInput):
        lane.plan_file(tmp_path / "missing.json")
    with pytest.raises(BadInput):
        lane.publish("absent", "deadbeef", live=False)


def test_source_examples_all_plan(tmp_path):
    lane = Lane(home=tmp_path / "home")
    for name in ("linkedin-open-source.json", "facebook-community.json",
                 "instagram-release.json"):
        result = lane.plan_file(EXAMPLES / name)
        assert result["would_post"] is True


class _Handler(BaseHTTPRequestHandler):
    posted = []

    def log_message(self, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/status":
            self._send(200, {"ok": True, "platforms": ["linkedin"]})
        else:
            self._send(404, {"ok": False})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        job = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/post":
            _Handler.posted.append(job)
            self._send(200, {"id": "b1", "link": "https://example.org/b1"})
        else:
            self._send(404, {"ok": False})


def test_bridge_client_http_roundtrip():
    _Handler.posted = []
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = BridgeClient(f"http://127.0.0.1:{port}", timeout=3)
        assert client.status()["ok"] is True
        job = {"platform": "linkedin", "account": "main", "action": "post",
               "fields": {"text": "hello"}, "media": []}
        response = client.post(job)
        assert response["id"] == "b1"
        assert _Handler.posted[0]["fields"]["text"] == "hello"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_bridge_client_unreachable_raises():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    client = BridgeClient(f"http://127.0.0.1:{port}", timeout=2)
    with pytest.raises(BridgeError):
        client.status()
