# /// script
# requires-python = ">=3.10"
# dependencies = ["requests>=2.31"]
# ///
"""Bulk-deactivate Slack accounts listed in a CSV, by email.

Deactivation is Slack-only: the person's Google Workspace account is untouched,
their messages and files stay in Slack, and they can be reactivated later.

Needs a user token (xoxp-...) from a Slack app installed by a Workspace/Org
Owner, with scopes: admin, users:read, users:read.email. The SCIM API that
does the deactivation requires a Business+ or Enterprise Grid plan.

    export SLACK_ADMIN_TOKEN=xoxp-...
    uv run deactivate_users.py users.csv            # dry run: show what would happen
    uv run deactivate_users.py users.csv --apply    # actually deactivate

The CSV needs a header row with an email column (default name "email"; change
it with --column). Every run writes a results CSV next to the input.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

API = "https://slack.com/api"
SCIM = "https://api.slack.com/scim/v1"


class Slack:
    def __init__(self, token: str):
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"

    def _send(self, method: str, url: str, **kw) -> requests.Response:
        for attempt in range(6):
            r = self.s.request(method, url, timeout=30, **kw)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 2**attempt)))
                continue
            if r.status_code >= 500 and attempt < 5:
                time.sleep(2**attempt)
                continue
            return r
        return r

    def web(self, method: str, **params) -> dict:
        data = self._send("GET", f"{API}/{method}", params=params).json()
        return data

    def scim_deactivate(self, user_id: str) -> requests.Response:
        # In Slack's SCIM API, DELETE deactivates the user; it does not erase them.
        return self._send("DELETE", f"{SCIM}/Users/{user_id}")


def read_emails(csv_path: Path, column: str) -> list[str]:
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = {name.strip().lower(): name for name in (reader.fieldnames or [])}
        if column.lower() not in fields:
            sys.exit(f"Column '{column}' not found. Columns are: {reader.fieldnames}")
        key = fields[column.lower()]
        seen, emails = set(), []
        for row in reader:
            email = (row.get(key) or "").strip().lower()
            if email and email not in seen:
                seen.add(email)
                emails.append(email)
    return emails


def process(slack: Slack, email: str, me: str, apply: bool) -> tuple[str, str]:
    res = slack.web("users.lookupByEmail", email=email)
    if not res.get("ok"):
        err = res.get("error", "unknown")
        if err == "users_not_found":
            return "not_found", "no Slack user with this email"
        return "error", f"lookup failed: {err}"

    u = res["user"]
    uid, name = u["id"], u.get("real_name") or u.get("name", "")
    label = f"{uid} {name}".strip()
    if u.get("deleted"):
        return "already_deactivated", label
    if uid == me:
        return "skipped", f"{label}; this is the token owner's account"
    if u.get("is_bot") or u.get("is_app_user"):
        return "skipped", f"{label}; bot/app user"
    if u.get("is_primary_owner") or u.get("is_owner"):
        return "skipped", f"{label}; workspace owner, deactivate manually if intended"
    if not apply:
        role = " (admin)" if u.get("is_admin") else " (guest)" if u.get("is_restricted") else ""
        return "would_deactivate", label + role

    r = slack.scim_deactivate(uid)
    if r.status_code in (200, 204):
        return "deactivated", label
    if "plus_teams_only" in r.text:
        sys.exit("\nStopped: Slack's SCIM API needs a Business+ or Enterprise Grid plan, and this "
                 "workspace's plan doesn't include it. Nothing after this row was attempted.")
    detail = r.text[:200].replace("\n", " ")
    return "error", f"{label}; SCIM HTTP {r.status_code}: {detail}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", type=Path, help="CSV file with an email column")
    p.add_argument("--column", default="email", help="name of the email column (default: email)")
    p.add_argument("--apply", action="store_true", help="actually deactivate; without this it is a dry run")
    args = p.parse_args()

    token = os.environ.get("SLACK_ADMIN_TOKEN")
    if not token:
        sys.exit("Set SLACK_ADMIN_TOKEN to your xoxp- user token first.")

    emails = read_emails(args.csv, args.column)
    if not emails:
        sys.exit("No email addresses found in the CSV.")

    slack = Slack(token)
    auth = slack.web("auth.test")
    if not auth.get("ok"):
        sys.exit(f"Token rejected by Slack: {auth.get('error')}")
    me = auth["user_id"]

    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"{mode}: {len(emails)} address(es) in {auth.get('team') or auth.get('url')}, "
          f"token owner {auth.get('user')} ({me})\n")

    if args.apply:
        answer = input(f"Deactivate up to {len(emails)} Slack account(s)? Type 'yes' to continue: ")
        if answer.strip().lower() != "yes":
            sys.exit("Aborted; nothing changed.")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = args.csv.with_name(f"{args.csv.stem}-results-{stamp}.csv")
    counts: dict[str, int] = {}

    with out_path.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["email", "status", "detail"])
        for email in emails:
            status, detail = process(slack, email, me, args.apply)
            counts[status] = counts.get(status, 0) + 1
            writer.writerow([email, status, detail])
            print(f"  {status:<20} {email}  {detail}")

    print("\nSummary:")
    for status, n in sorted(counts.items()):
        print(f"  {status:<20} {n}")
    print(f"\nResults written to {out_path}")
    if not args.apply:
        print("Dry run only. Re-run with --apply to deactivate.")


if __name__ == "__main__":
    main()
