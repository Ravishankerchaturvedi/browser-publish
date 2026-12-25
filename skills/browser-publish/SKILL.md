---
name: browser-publish
description: Queue social drafts, bind approval to an exact content hash and publish through the owner's own logged-in browser bridge. Use when an agent prepares posts for LinkedIn, Facebook, Instagram or YouTube and a person must approve the exact text, account and media before anything goes live.
version: 0.1.0
author: Ravi Shanker Chaturvedi
license: MIT
platforms: [linux, macos, windows]
tags: [publishing, social-media, approval-gate, browser-bridge, ai-agents]
metadata:
  hermes:
    tags: [Publishing, Social-Media, Approval-Gate, Browser-Bridge, AI-Agents]
---

# browser-publish

Prepare a post as a JSON draft and put it in a local queue. A person approves the exact
draft by reading its eight-character code, then runs the publish command with `--live`.
The tool never asks for a password, cookie or API token; live posting goes through a
local browser bridge attached to the owner's own logged-in browser. Publishing is
dry-run by default.

## When to Use

Use this skill when a draft is ready for LinkedIn, Facebook, Instagram or YouTube and a
person must approve the exact text, account and media before it goes live. Use it for
reviewable scheduling, not for scraping, mass posting or bypassing a platform limit.

## Prerequisites

The CLI must be installed:

```bash
pip install git+https://github.com/Ravishankerchaturvedi/browser-publish
```

A local browser bridge must be running when you want to post live. It exposes
`GET /status` and `POST /post` on a local URL (default `http://127.0.0.1:8765`) and
performs the post inside the owner's already-logged-in browser. Pass its URL with
`--bridge` or `BROWSER_PUBLISH_BRIDGE`.

## Procedure

1. Write the draft as JSON with `id`, `platform`, `account` and `text`, plus optional
   `title`, `first_comment`, `media`, `alt_text`, `privacy`, `ai_disclosure` and
   `source`. Keep `id` lowercase with hyphens. Never include a password, cookie or
   token field; the tool refuses drafts that contain one.
2. Validate and queue it:

```bash
browser-publish --home ~/.browser-publish queue draft.json
```

3. Read the approval code from `browser-publish show <id> <code> --json` or the queue
   output, and tell the person the platform, account, exact text and code. Do not
   invent a code; changing any word, the account or a media byte changes it.
4. The person posts with:

```bash
browser-publish --home ~/.browser-publish publish <id> <code> --live
```

5. Read `receipts.jsonl` for the post id and link. If a publish says `UNKNOWN`, do not
   retry; ask the person to check the account first.

## Rules

- Dry-run is the default; only pass `--live` when the person has approved the current
  code. Never edit a queued draft after it has been shown; queue a new id instead.
- Never store credentials, cookies, session files or platform API tokens in a draft,
  environment file or the repository.
- Keep platform rules: LinkedIn is text with an optional first comment, Facebook is
  text or one media file, Instagram needs exactly one media file, YouTube needs one
  video and a title and defaults to private.
- Set `ai_disclosure: true` when the media is realistic AI and follow the platform's
  own label step.
- If the bridge is unreachable, nothing was posted; fix the bridge and retry. If the
  response was lost after an intent row, treat the post as unknown and stop.

## Verification

Confirm the queued draft's code, then confirm the receipt row and link after a live
publish. Check that `show` reports no missing media before asking for approval.
