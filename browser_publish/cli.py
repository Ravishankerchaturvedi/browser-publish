"""Command-line interface for browser-publish.

Exit codes:
  0  success (a plan was made, a draft was queued, or a live post was confirmed)
  1  refused by a guard (bad approval code, duplicate, UNKNOWN state, platform rules)
  2  the browser bridge was unreachable or did not confirm the post
  64 bad input (missing or invalid draft file, bad arguments)
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .core import (
    BadInput,
    BridgeUnavailable,
    Lane,
    Refused,
)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"browser-publish: error: {message}", file=sys.stderr)
        raise SystemExit(64)


def _add_common_opts(parser, suppress=False):
    default = argparse.SUPPRESS if suppress else None
    parser.add_argument("--home", default=default,
                        help="queue and ledger directory (default ~/.browser-publish)")
    parser.add_argument("--bridge", default=default,
                        help="local browser bridge URL (default http://127.0.0.1:8765)")
    parser.add_argument("--json", action="store_true",
                        default=argparse.SUPPRESS if suppress else False,
                        help="print one JSON object")


def _parser():
    p = Parser(prog="browser-publish", description="Approval-gated posting through your own browser")
    p.add_argument("--version", action="version", version=f"browser-publish {__version__}")
    _add_common_opts(p)
    sub = p.add_subparsers(dest="cmd")

    def subparser(name, help_text):
        sp = sub.add_parser(name, help=help_text)
        _add_common_opts(sp, suppress=True)
        return sp

    sp = subparser("plan", "validate a draft file and print its approval code")
    sp.add_argument("draft")

    sp = subparser("queue", "validate a draft file and copy it into the queue")
    sp.add_argument("draft")

    subparser("list", "list drafts in the queue")

    sp = subparser("show", "show one queued draft and its approval code")
    sp.add_argument("draft_id")

    sp = subparser("publish", "publish a queued draft (dry-run unless --live)")
    sp.add_argument("draft_id")
    sp.add_argument("code")
    sp.add_argument("--dry-run", action="store_true", help="print the plan; never contact the bridge")
    sp.add_argument("--live", action="store_true", help="actually post through the browser bridge")

    subparser("receipts", "list ledger rows")
    return p


def _print_human(result: dict) -> None:
    status = result.get("status")
    if status == "dry_run":
        print("browser-publish: dry-run (nothing posted)")
        print(f"draft: {result['draft']}")
        print(f"platform: {result['platform']}")
        print(f"account: {result['account']}")
        print(f"approval code: {result['approval_code']}")
        media = ", ".join(result.get("media") or []) or "none"
        print(f"media: {media}")
        print(f"text chars: {result['text_chars']}")
        print("would post: yes")
    elif status == "posted":
        print(f"browser-publish: posted on {result['platform']} as {result['account']}")
        print(f"draft: {result['draft']}  code: {result['approval_code']}")
        print(f"id: {result.get('id') or '(none returned, check the account)'}")
        print(f"link: {result.get('link') or '(none returned)'}")
        if result.get("note"):
            print(f"note: {result['note']}")
    elif status == "queued":
        print(f"queued: {result['draft']}  approval code: {result['approval_code']}")
        print(f"platform: {result['platform']}  account: {result['account']}")
        print(f"next: browser-publish publish {result['draft']} {result['approval_code']} --live")
    elif status == "list":
        rows = result.get("drafts") or []
        if not rows:
            print("(queue is empty)")
        for row in rows:
            print(
                f"{row['draft']}  {row['platform']}/{row['account']}  "
                f"code {row['approval_code']}  {row['preview']!r}"
            )
    elif status == "draft":
        print(f"draft: {result['draft']}  platform: {result['platform']}  account: {result['account']}")
        print(f"approval code: {result['approval_code']}")
        print(f"approve with: {result['approve_with']}")
        for key, value in (result.get("fields") or {}).items():
            print(f"{key}: {value}")
        media = result.get("media") or []
        print(f"media: {', '.join(media) if media else 'none'}")
        if result.get("media_missing"):
            print(f"missing media: {', '.join(result['media_missing'])}")
    elif status == "receipts":
        rows = result.get("rows") or []
        if not rows:
            print("(no ledger rows)")
        for row in rows:
            print(
                f"{row.get('kind')}  {row.get('draft')}  "
                f"{row.get('platform', '')}/{row.get('account', '')}  "
                f"{row.get('at', '')}  {row.get('link') or row.get('id') or ''}"
            )
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 0
    lane = Lane(home=args.home, bridge=args.bridge)
    try:
        if args.cmd == "plan":
            result = lane.plan_file(args.draft)
            result["status"] = "dry_run"
        elif args.cmd == "queue":
            result = lane.queue_draft(args.draft)
        elif args.cmd == "list":
            result = {"status": "list", "drafts": lane.queue_list()}
        elif args.cmd == "show":
            result = lane.show(args.draft_id)
            result["status"] = "draft"
        elif args.cmd == "publish":
            if args.live and args.dry_run:
                parser.error("--live and --dry-run cannot be used together")
            result = lane.publish(args.draft_id, args.code, live=bool(args.live))
        elif args.cmd == "receipts":
            result = {"status": "receipts", "rows": lane.all_receipts()}
        else:
            parser.error(f"unknown command {args.cmd!r}")
    except BadInput as e:
        print(f"browser-publish: bad input: {e}", file=sys.stderr)
        return 64
    except Refused as e:
        print(f"browser-publish: refused: {e}", file=sys.stderr)
        return 1
    except BridgeUnavailable as e:
        print(f"browser-publish: bridge: {e}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_human(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
