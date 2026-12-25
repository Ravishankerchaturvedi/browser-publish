---
name: browser-publish
description: Queue social drafts, bind approval to an exact content hash and publish through the owner's own logged-in browser bridge. Use when an agent prepares posts for LinkedIn, Facebook, Instagram or YouTube and a person must approve the exact text, account and media before anything goes live.
---

# browser-publish

The agent queues a draft; a person reads the approval code and runs the publish command with `--live`. Drafts are JSON, publishing is dry-run by default, and the browser bridge uses the owner's own logged-in session so the repository never holds a password, cookie or API token.

Read the full procedure and rules in `skills/browser-publish/SKILL.md`.
