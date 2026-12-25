"""Queue, approval gate and receipt ledger for posting through a local browser bridge.

Nothing here stores or transmits a password, cookie or API token. A draft is a small
JSON object; its approval code is the first eight hex characters of a SHA-256 over the
platform, account, every text field and the bytes of every media file. Publishing writes
an intent row before the bridge call and a receipt after it. An intent without a receipt
is UNKNOWN and blocks a retry until a person checks the account.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import adapters
from .bridge import BridgeClient, BridgeError

VERSION = "0.1.0"

TEXT_FIELDS = (
    "title",
    "text",
    "first_comment",
    "privacy",
    "ai_disclosure",
    "link",
    "alt_text",
    "kind",
)

FORBIDDEN_DRAFT_KEYS = frozenset({
    "password", "passwords", "passwd", "cookie", "cookies", "session_cookie",
    "session_cookies", "token", "tokens", "access_token", "refresh_token",
    "page_token", "api_key", "apikey", "secret", "client_secret", "credentials",
    "authorization", "auth_header", "bearer",
})

DRAFT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class BadInput(Exception):
    """A draft or argument could not be read or parsed (exit code 64)."""


class Refused(Exception):
    """A guard refused the action; nothing was posted (exit code 1)."""


class BridgeUnavailable(Exception):
    """The browser bridge could not be reached or did not confirm (exit code 2)."""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def default_home() -> Path:
    value = os.environ.get("BROWSER_PUBLISH_HOME")
    return Path(value).expanduser() if value else Path.home() / ".browser-publish"


def _walk_keys(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from _walk_keys(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk_keys(value)


def _check_no_credentials(draft) -> None:
    found = sorted({
        str(key).lower()
        for key in _walk_keys(draft)
        if str(key).lower() in FORBIDDEN_DRAFT_KEYS
    })
    if found:
        raise Refused(
            "drafts must not contain credential or session fields: " + ", ".join(found)
        )


def _as_text(value, field):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Refused(f"{field} must be a string")
    return value


def _as_media(value):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise Refused("media must be a list of file paths")
    return list(value)


def draft_id_of(draft, fallback: str) -> str:
    value = draft.get("id") or fallback
    if not isinstance(value, str) or not DRAFT_ID_RE.match(value):
        raise Refused(
            "draft id must be lowercase letters, digits and hyphens (max 64 chars)"
        )
    return value


def validate_shape(draft) -> dict:
    if not isinstance(draft, dict):
        raise Refused("draft must be a JSON object")
    _check_no_credentials(draft)
    for key in ("platform", "account", "text"):
        if not isinstance(draft.get(key), str) or not draft.get(key).strip():
            raise Refused(f"draft field '{key}' is required and must be a non-empty string")
    normalized = dict(draft)
    normalized["platform"] = normalized["platform"].strip().lower()
    normalized["account"] = normalized["account"].strip()
    for key in TEXT_FIELDS:
        if key in normalized and key != "ai_disclosure" and normalized[key] is not None:
            normalized[key] = _as_text(normalized[key], key)
    normalized["media"] = _as_media(normalized.get("media"))
    return normalized


def draft_hash(draft: dict, media_paths) -> str:
    h = hashlib.sha256()
    h.update(f"{draft.get('platform', '')}\n{draft.get('account', '')}\n".encode("utf-8"))
    for key in TEXT_FIELDS:
        value = draft.get(key)
        if isinstance(value, bool):
            value = "true" if value else "false"
        h.update(f"{key}={'' if value is None else value}\n".encode("utf-8"))
    for path in media_paths:
        path = Path(path)
        h.update(path.name.encode("utf-8") + b"\n")
        h.update(path.read_bytes() if path.exists() else b"<missing>")
    return h.hexdigest()


def _resolve_media(draft: dict, base: Path) -> list[Path]:
    paths = []
    for item in draft.get("media") or []:
        p = Path(item).expanduser()
        paths.append(p if p.is_absolute() else base / p)
    return paths


def load_draft_file(path) -> tuple[dict, list[Path], Path]:
    path = Path(path).expanduser()
    if not path.is_file():
        raise BadInput(f"draft file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise BadInput(f"draft file is not valid JSON: {e}") from None
    draft = validate_shape(raw)
    media = _resolve_media(draft, path.parent)
    return draft, media, path


def _plan_result(draft: dict, media_paths: list[Path], draft_id: str, code: str,
                 mode: str, posted: bool, extra=None) -> dict:
    result = {
        "status": "posted" if posted else "dry_run",
        "mode": mode,
        "posted": posted,
        "draft": draft_id,
        "platform": draft["platform"],
        "account": draft["account"],
        "approval_code": code,
        "media": [Path(p).name for p in media_paths],
        "text_chars": len(draft.get("text", "")),
        "would_post": not posted,
    }
    if extra:
        result.update(extra)
    return result


class Lane:
    """One queue, posted folder, media store and receipts ledger."""

    def __init__(self, home=None, bridge=None):
        self.home = Path(home).expanduser() if home else default_home()
        self.bridge_url = (
            bridge
            or os.environ.get("BROWSER_PUBLISH_BRIDGE")
            or "http://127.0.0.1:8765"
        )
        self.queue = self.home / "queue"
        self.posted = self.home / "posted"
        self.media_dir = self.home / "media"
        self.ledger = self.home / "receipts.jsonl"

    # ---- ledger ---------------------------------------------------------------------------
    def rows(self, did: str) -> list[dict]:
        if not self.ledger.exists():
            return []
        out = []
        for line in self.ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                raise BadInput("receipts ledger contains a line that is not valid JSON") from None
            if row.get("draft") == did:
                out.append(row)
        return out

    def all_receipts(self) -> list[dict]:
        if not self.ledger.exists():
            return []
        return [
            row for row in
            (json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()
             if line.strip())
        ]

    def _append(self, row: dict) -> None:
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ---- draft files ----------------------------------------------------------------------
    def prepare_file(self, path) -> tuple[dict, list[Path], str]:
        draft, media, _ = load_draft_file(path)
        did = draft_id_of(draft, Path(path).stem)
        problems = adapters.problems(draft, media)
        if problems:
            raise Refused("; ".join(problems))
        return draft, media, did

    def queue_draft(self, path) -> dict:
        draft, media, did = self.prepare_file(path)
        h = draft_hash(draft, media)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.queue.mkdir(parents=True, exist_ok=True)
        stored_media = []
        names = set()
        for src in media:
            if not src.is_file():
                raise Refused(f"media file not found: {src.name}")
            if src.name in names:
                raise Refused(f"two media files share the name {src.name!r}")
            names.add(src.name)
            target_dir = self.media_dir / did
            target_dir.mkdir(parents=True, exist_ok=True)
            target = target_dir / src.name
            if src.resolve() != target.resolve():
                shutil.copyfile(src, target)
            stored_media.append(f"{did}/{src.name}")
        stored = dict(draft)
        stored["id"] = did
        stored["media"] = stored_media
        (self.queue / f"{did}.json").write_text(
            json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return {
            "status": "queued",
            "draft": did,
            "platform": draft["platform"],
            "account": draft["account"],
            "approval_code": h[:8],
            "media": [Path(p).name for p in media],
            "would_post": False,
        }

    def load_queued(self, did: str) -> tuple[dict, list[Path], Path]:
        if not isinstance(did, str) or not DRAFT_ID_RE.match(did):
            raise BadInput("draft id is not valid")
        path = self.queue / f"{did}.json"
        if not path.is_file():
            raise BadInput(f"no draft {did!r} in the queue")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise BadInput(f"queued draft is not valid JSON: {e}") from None
        draft = validate_shape(raw)
        media = _resolve_media(draft, self.media_dir)
        return draft, media, path

    def plan_file(self, path) -> dict:
        draft, media, did = self.prepare_file(path)
        h = draft_hash(draft, media)
        return _plan_result(draft, media, did, h[:8], "dry-run", False)

    def show(self, did: str) -> dict:
        draft, media, _ = self.load_queued(did)
        h = draft_hash(draft, media)
        return {
            "draft": did,
            "platform": draft["platform"],
            "account": draft["account"],
            "approval_code": h[:8],
            "approve_with": f"browser-publish publish {did} {h[:8]} --live",
            "fields": {
                k: draft[k] for k in ("title", "text", "first_comment", "link", "alt_text",
                                      "privacy", "ai_disclosure", "source")
                if k in draft and draft[k] not in (None, "")
            },
            "media": [Path(p).name for p in media],
            "media_missing": [Path(p).name for p in media if not p.is_file()],
        }

    def queue_list(self) -> list[dict]:
        if not self.queue.is_dir():
            return []
        rows = []
        for path in sorted(self.queue.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                draft = validate_shape(raw)
                media = _resolve_media(draft, self.media_dir)
                h = draft_hash(draft, media)
            except (OSError, json.JSONDecodeError, Refused):
                continue
            rows.append({
                "draft": path.stem,
                "platform": draft["platform"],
                "account": draft["account"],
                "approval_code": h[:8],
                "preview": (draft.get("title") or draft.get("text", ""))[:60],
            })
        return rows

    # ---- publishing -----------------------------------------------------------------------
    def publish(self, did: str, code: str, live: bool = False, client=None) -> dict:
        if not isinstance(did, str) or not DRAFT_ID_RE.match(did):
            raise BadInput("draft id is not valid")
        if not (self.queue / f"{did}.json").is_file():
            prior = self.rows(did)
            if any(row.get("kind") == "receipt" for row in prior):
                raise Refused(f"draft {did} was already published; nothing posted")
            if any(row.get("kind") == "intent" for row in prior):
                raise Refused(
                    f"draft {did} has an earlier attempt with no receipt (UNKNOWN). "
                    "Check the account; nothing posted"
                )
            raise BadInput(f"no draft {did!r} in the queue")
        draft, media, path = self.load_queued(did)
        problems = adapters.problems(draft, media)
        if problems:
            raise Refused("; ".join(problems))
        h = draft_hash(draft, media)
        if not code or not h.lower().startswith(str(code).lower()):
            raise Refused(
                f"code does not match draft {did} (text, account or media changed). "
                f"Use show {did} to read the current code; nothing posted."
            )
        rows = self.rows(did)
        if any(row.get("kind") == "receipt" for row in rows):
            raise Refused(f"draft {did} was already published; nothing posted")
        if any(row.get("kind") == "intent" for row in rows):
            raise Refused(
                f"draft {did} has an earlier attempt with no receipt (UNKNOWN). "
                "Check the account; nothing posted"
            )
        if not live:
            return _plan_result(draft, media, did, h[:8], "dry-run", False)
        bridge = client or BridgeClient(self.bridge_url)
        try:
            status = bridge.status()
        except BridgeError as e:
            raise BridgeUnavailable(f"{e}; nothing posted") from None
        if isinstance(status, dict) and status.get("ok") is False:
            raise BridgeUnavailable("bridge reported not ready; nothing posted")
        job = adapters.job(draft, media)
        self._append({
            "kind": "intent",
            "draft": did,
            "hash": h,
            "platform": draft["platform"],
            "account": draft["account"],
            "at": now(),
        })
        try:
            response = bridge.post(job)
        except BridgeError as e:
            raise BridgeUnavailable(
                f"{e}. Status UNKNOWN; check the account before retrying"
            ) from None
        if not isinstance(response, dict):
            raise BridgeUnavailable(
                "bridge returned an unexpected response. Status UNKNOWN; check the account"
            )
        receipt = {
            "kind": "receipt",
            "draft": did,
            "hash": h,
            "platform": draft["platform"],
            "account": draft["account"],
            "at": now(),
            "id": response.get("id", ""),
            "link": response.get("link", ""),
            "note": response.get("note", ""),
        }
        self._append(receipt)
        self.posted.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(self.posted / path.name))
        return _plan_result(
            draft, media, did, h[:8], "live", True,
            extra={
                "id": receipt["id"],
                "link": receipt["link"],
                "note": receipt["note"],
                "would_post": False,
            },
        )
