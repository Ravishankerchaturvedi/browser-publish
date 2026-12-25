"""Platform rules and bridge job builders.

The bridge does the browser work inside the owner's already-logged-in browser. This
module only checks that a draft fits the platform's basic limits and turns it into the
small JSON job the bridge receives. No API tokens, account IDs or cookies appear here.
"""

from __future__ import annotations

from pathlib import Path

PLATFORMS = ("linkedin", "facebook", "instagram", "youtube")

LIMITS = {
    "linkedin": {"text": 3000, "first_comment": 1250},
    "facebook": {"text": 63206},
    "instagram": {"text": 2200},
    "youtube": {"title": 100, "text": 5000},
}

JOB_FIELDS = ("title", "text", "first_comment", "link", "alt_text", "privacy")


def _missing_media(media_paths) -> list[str]:
    return [Path(p).name for p in media_paths if not Path(p).is_file()]


def problems(draft: dict, media_paths) -> list[str]:
    platform = draft.get("platform")
    if platform not in PLATFORMS:
        return [
            f"unknown platform {platform!r}; supported: {', '.join(PLATFORMS)}"
        ]
    out: list[str] = []
    text = draft.get("text") or ""
    limits = LIMITS[platform]

    if platform == "youtube":
        title = draft.get("title") or ""
        if not title.strip():
            out.append("youtube needs a non-empty title")
        if len(title) > limits["title"]:
            out.append(f"youtube title is {len(title)} chars (limit {limits['title']})")
    else:
        if not text.strip():
            out.append(f"{platform} needs non-empty text")
    if len(text) > limits["text"]:
        out.append(f"{platform} text is {len(text)} chars (limit {limits['text']})")

    first_comment = draft.get("first_comment") or ""
    if first_comment and platform != "linkedin":
        out.append(f"{platform} does not use first_comment")
    if first_comment and len(first_comment) > LIMITS["linkedin"]["first_comment"]:
        out.append(
            "linkedin first_comment is "
            f"{len(first_comment)} chars (limit {LIMITS['linkedin']['first_comment']})"
        )

    if platform == "linkedin" and media_paths:
        out.append("linkedin supports text only (no media) in this release")
    if platform == "facebook" and len(media_paths) > 1:
        out.append("facebook supports text or one media file")
    if platform == "instagram" and len(media_paths) != 1:
        out.append("instagram needs exactly one image or video file")
    if platform == "youtube" and len(media_paths) != 1:
        out.append("youtube needs one video file")

    if platform == "youtube":
        privacy = draft.get("privacy") or "private"
        if privacy not in ("private", "unlisted", "public"):
            out.append("youtube privacy must be private, unlisted or public")

    missing = _missing_media(media_paths)
    if missing:
        out.append("media file not found: " + ", ".join(missing))
    return out


def job(draft: dict, media_paths) -> dict:
    fields = {}
    for key in JOB_FIELDS:
        value = draft.get(key)
        if value not in (None, ""):
            fields[key] = value
    if draft.get("platform") == "youtube":
        fields.setdefault("privacy", "private")
    if "ai_disclosure" in draft:
        fields["ai_disclosure"] = bool(draft.get("ai_disclosure"))
    media = []
    for path in media_paths:
        p = Path(path)
        media.append({
            "name": p.name,
            "path": str(p.resolve()),
            "bytes": p.stat().st_size,
        })
    return {
        "platform": draft["platform"],
        "account": draft["account"],
        "action": "post",
        "fields": fields,
        "media": media,
    }
