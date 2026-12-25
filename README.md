# browser-publish

[![tests](https://github.com/Ravishankerchaturvedi/browser-publish/actions/workflows/tests.yml/badge.svg)](https://github.com/Ravishankerchaturvedi/browser-publish/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)

**Queue a social draft, bind approval to a hash of the exact text, account and media, and publish through the owner's own logged-in browser.**

## Problem

An agent can write a post, but letting it publish directly is risky: the text may change after review, the wrong account may be selected, or a retry may post twice. Storing API tokens and cookies in a project adds another secret to protect. `browser-publish` keeps the human in the loop with an eight-character approval code tied to the exact draft, defaults every publish to dry-run, and uses a local browser bridge so the owner's existing logged-in browser does the posting without putting a password, cookie or API token in the repository.

## Install

```bash
pip install git+https://github.com/Ravishankerchaturvedi/browser-publish
```

Use it as a Hermes Agent skill:

```bash
hermes skills install https://raw.githubusercontent.com/Ravishankerchaturvedi/browser-publish/main/skills/browser-publish/SKILL.md
```

Live posting also needs a local browser bridge on the same machine. It exposes `GET /status` and `POST /post` as JSON over local HTTP and performs the post inside the owner's own logged-in browser. Point the CLI at it with `--bridge http://127.0.0.1:8765` or `BROWSER_PUBLISH_BRIDGE`. Dry-run mode needs no bridge.

## Quickstart

```bash
browser-publish --home .bp-demo plan examples/linkedin-open-source.json --json
browser-publish --home .bp-demo queue examples/linkedin-open-source.json
browser-publish --home .bp-demo show linkedin-open-source --json
browser-publish --home .bp-demo publish linkedin-open-source d89749fd --dry-run --json
browser-publish --home .bp-demo publish linkedin-open-source deadbeef --dry-run
browser-publish --home .bp-demo --bridge http://127.0.0.1:9 publish linkedin-open-source d89749fd --live
```

The fifth command is refused because the code does not match, so it ends with exit code 1. The sixth has no bridge at that address, ends with exit code 2 and posts nothing.

Real output of the dry-run publish, run on 2026-12-25:

```json
{
  "status": "dry_run",
  "mode": "dry-run",
  "posted": false,
  "draft": "linkedin-open-source",
  "platform": "linkedin",
  "account": "main",
  "approval_code": "d89749fd",
  "media": [],
  "text_chars": 262,
  "would_post": true
}
```

The missing-file case exits `64`:

```bash
browser-publish --home .bp-demo plan examples/missing.json
```

## How it works

1. **Draft.** A draft is a JSON object with `id`, `platform`, `account` and `text`, plus optional `title`, `first_comment`, `media`, `alt_text`, `privacy`, `ai_disclosure` and `source`. Supported platforms are LinkedIn, Facebook, Instagram and YouTube. Drafts containing credential or session fields such as `password`, `cookie` or `token` are refused.
2. **Queue.** `queue` validates the platform rules, copies the draft and any media into the local queue folder (default `~/.browser-publish`) and prints the approval code.
3. **Approve.** The code is the first eight hex characters of a SHA-256 over the platform, account, every text field and the bytes of every media file. Editing one word, the account or a media byte changes the code.
4. **Dry-run by default.** `publish` prints the plan and writes nothing to the ledger unless `--live` is passed. Before a live call it refuses a wrong code, an already-published draft, an unresolved earlier attempt, a missing media file or a platform rule violation.
5. **Intent and receipt.** A live publish asks the bridge `GET /status` first, writes an `intent` row, sends the job to `POST /post`, writes a `receipt` row and moves the draft from `queue/` to `posted/`. If the response is lost after the intent, the draft is `UNKNOWN` and a retry is blocked until a person checks the account. If the bridge is unreachable at `/status`, nothing is written and a retry is safe.
6. **No secrets in the repository.** The tool never reads or stores a password, cookie or API token. The bridge uses the owner's existing browser session. Platform rules keep LinkedIn text-only with an optional first comment, Facebook text or one media file, Instagram exactly one media file, and YouTube one video with a title defaulting to private.

The ledger is `receipts.jsonl` in the home folder; `receipts` prints its rows.

## Use it with AI agents

`browser-publish` is a bounded step for an agent: prepare a draft, queue it, show the code and wait for a person to approve before passing `--live`. Every command prints one JSON object with `--json` and uses a stable exit code:

- Exit code `0` means success: a draft was planned or queued, or a live post was confirmed with a receipt.
- Exit code `1` means a guard refused the action: wrong approval code, duplicate or `UNKNOWN` draft, missing media or a platform rule violation. Nothing was posted.
- Exit code `2` means the browser bridge was unreachable or did not confirm the post. Check the account for `UNKNOWN` before retrying.
- Exit code `64` means bad input: a missing or invalid draft file, or bad command arguments.

An agent should show the person the platform, account, exact text and approval code, then stop. It should never invent a code, edit a queued draft, or retry an `UNKNOWN` publish.

```python
from browser_publish import Lane

lane = Lane(home=".bp-demo")
plan = lane.plan_file("examples/linkedin-open-source.json")
print(plan["platform"], plan["approval_code"], plan["would_post"])
```

## Public examples

`examples/linkedin-open-source.json`, `examples/facebook-community.json` and `examples/instagram-release.json` are three public, non-client drafts that cite public pages and contain no contact values. Their dry-run codes on 2026-12-25 are `d89749fd`, `42762057` and `99b210cb`. Nothing was posted. The account names are local labels that a bridge maps to the profiles the owner is signed in to.

## Limits

- Live posting needs a local browser bridge implementing the two JSON endpoints. This repository ships the client, the approval gate and the job contract, not a driver for every browser or platform layout.
- Platform rules cover basic text and media limits only; the bridge is responsible for the platform's own composer and confirmation step.
- There is no scheduling, automatic retry or anti-bot bypass. An `UNKNOWN` attempt must be checked by a person.
- `ai_disclosure` is passed to the bridge and recorded in the draft; the owner still has to apply the platform's own AI label where required.
- It does not verify later that a post was edited or deleted; receipts record what the bridge returned.

## About

Built by Ravi Shanker Chaturvedi at RAD Media, Mumbai. browser-publish comes from the approval gate and receipt ledger we built for our own multi-platform publish queue; we build AI systems for growing businesses. Questions, bugs or a custom build: open an issue.

## License

Code is available under the [MIT License](LICENSE). Documentation is available under [CC BY 4.0](LICENSE-CC-BY-4.0).
