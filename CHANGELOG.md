# Changelog

## 0.1.0 — 2026-12-25

- First release: a draft queue, an approval code bound to the exact text, account and media bytes, and a receipt ledger with intent rows.
- Default to dry-run; live posting requires `--live` and goes through a local browser bridge so no password, cookie or API token is stored in the repository.
- Refuse drafts that contain credential or session fields.
- Platform rules for LinkedIn, Facebook, Instagram and YouTube, including a private default for YouTube uploads and an AI-disclosure flag.
- Offline tests for hashing, guards, unknown state, platform rules, CLI exit codes and the bridge client; a local HTTP round-trip test needs no network.
- Three public, non-client dry-run examples and a static landing page.
