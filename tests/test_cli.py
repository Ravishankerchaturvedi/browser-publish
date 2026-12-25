import json
import socket
from pathlib import Path

import pytest

from browser_publish import cli

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class FakeBridge:
    def __init__(self, status=None, post=None):
        self.status_value = status or {"ok": True}
        self.post_value = post or {"id": "c1", "link": "https://example.org/c1"}
        self.jobs = []

    def status(self):
        return self.status_value

    def post(self, job):
        self.jobs.append(job)
        return self.post_value


def closed_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_plan_missing_file_and_bad_usage(tmp_path, capsys):
    assert cli.main(["--home", str(tmp_path / "h"), "plan",
                     str(EXAMPLES / "linkedin-open-source.json"), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["platform"] == "linkedin" and out["would_post"] is True
    assert cli.main(["--home", str(tmp_path / "h"), "plan",
                     str(tmp_path / "missing.json")]) == 64
    with pytest.raises(SystemExit) as exc:
        cli.main(["publish", "only-id"])
    assert exc.value.code == 64


def test_queue_show_and_dry_run_flow(tmp_path, capsys):
    home = str(tmp_path / "home")
    path = str(EXAMPLES / "linkedin-open-source.json")
    assert cli.main(["--home", home, "queue", path]) == 0
    capsys.readouterr()
    assert cli.main(["--home", home, "show", "linkedin-open-source", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    code = shown["approval_code"]
    assert cli.main(["--home", home, "publish", "linkedin-open-source", code,
                     "--dry-run", "--json"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["mode"] == "dry-run" and dry["posted"] is False
    assert cli.main(["--home", home, "publish", "linkedin-open-source", "deadbeef"]) == 1
    assert "refused" in capsys.readouterr().err
    assert not Path(home, "receipts.jsonl").exists()


def test_live_unreachable_bridge_returns_2(tmp_path, capsys):
    home = str(tmp_path / "home")
    assert cli.main(["--home", home, "queue", str(EXAMPLES / "facebook-community.json")]) == 0
    capsys.readouterr()
    assert cli.main(["--home", home, "show", "facebook-community", "--json"]) == 0
    code = json.loads(capsys.readouterr().out)["approval_code"]
    rc = cli.main([
        "--home", home, "--bridge", f"http://127.0.0.1:{closed_port()}",
        "publish", "facebook-community", code, "--live",
    ])
    assert rc == 2
    assert "nothing posted" in capsys.readouterr().err


def test_live_publish_with_fake_bridge(tmp_path, capsys, monkeypatch):
    bridge = FakeBridge()
    monkeypatch.setattr("browser_publish.core.BridgeClient", lambda url: bridge)
    home = str(tmp_path / "home")
    assert cli.main(["--home", home, "queue", str(EXAMPLES / "linkedin-open-source.json")]) == 0
    capsys.readouterr()
    assert cli.main(["--home", home, "show", "linkedin-open-source", "--json"]) == 0
    code = json.loads(capsys.readouterr().out)["approval_code"]
    assert cli.main(["--home", home, "publish", "linkedin-open-source", code,
                     "--live", "--json"]) == 0
    posted = json.loads(capsys.readouterr().out)
    assert posted["posted"] is True and posted["link"] == "https://example.org/c1"
    assert bridge.jobs[0]["platform"] == "linkedin"


def test_invalid_draft_and_credentials_exit_codes(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert cli.main(["--home", str(tmp_path / "h"), "plan", str(bad)]) == 64
    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({"platform": "other", "account": "a", "text": "hi"}),
                       encoding="utf-8")
    assert cli.main(["--home", str(tmp_path / "h"), "plan", str(unknown)]) == 1
    cred = tmp_path / "cred.json"
    cred.write_text(json.dumps({"platform": "linkedin", "account": "a", "text": "hi",
                                "cookie": "not-accepted"}), encoding="utf-8")
    assert cli.main(["--home", str(tmp_path / "h"), "plan", str(cred)]) == 1
    assert "credential" in capsys.readouterr().err


def test_list_show_receipts_and_version(tmp_path, capsys):
    home = str(tmp_path / "home")
    assert cli.main(["--home", home, "list"]) == 0
    assert "empty" in capsys.readouterr().out
    assert cli.main(["--home", home, "queue", str(EXAMPLES / "instagram-release.json")]) == 0
    capsys.readouterr()
    assert cli.main(["--home", home, "list"]) == 0
    assert "instagram-release" in capsys.readouterr().out
    assert cli.main(["--home", home, "receipts"]) == 0
    assert "no ledger rows" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "browser-publish" in capsys.readouterr().out
