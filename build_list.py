"""List active Slack members who don't appear in a roster of people who should.

Compares Slack's member export (Admin > Manage members > Export full member list)
with any roster CSV: an HR or management-hierarchy report, a staff list, a
class roster. Writes the active members with no match, ready to review and
then feed to deactivate_in_browser.py.

    uv run build_list.py input/slack-members.csv input/roster.csv
    uv run build_list.py input/slack-members.csv input/roster.csv --name-column "Full Name" -v

A member counts as matched when any of these hold:
  - their email is in one of the roster's email columns
  - their Slack full or display name has the same first and last name as a
    roster name, or contains both; or a roster name contains both of theirs
    ("Maria Garcia" matches "Maria Elena Garcia Lopez")
  - their email username is first initial + surname of a roster name
    (jsmith@... matches "Jane Smith")

Deactivated accounts, bots, and (unless --include-admins) admins and owners
are never listed. Addresses in the exceptions file are left off too.
Name matching is a heuristic: always review the list before acting on it.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SLACK_COLUMNS = ["username", "email", "status", "fullname", "displayname"]
NAME_HEADERS = {"name", "full name", "fullname", "worker", "employee", "employee name",
                "preferred name", "legal name"}
NEVER_LIST = {"Deactivated", "Bot"}
ADMIN_STATUSES = {"Admin", "Owner", "Primary Owner"}


def tokens(s: str) -> list[str]:
    """Lower-case ASCII words: 'Böer, Bentje' -> ['boer', 'bentje']."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", s).split()


def roster_names(cell: str) -> list[list[str]]:
    """Names in one roster cell, each as tokens in first ... last order.

    Handles HR-export cells with aliases and IDs ('Robert Smith | Bob Smith (100200300)'),
    bracketed tags ('[C]') and 'Last, First'.
    """
    cell = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", cell)
    names = []
    for part in cell.split("|"):
        if part.count(",") == 1:
            last, first = part.split(",")
            part = f"{first} {last}"
        t = tokens(part)
        if len(t) >= 2:
            names.append(t)
    return names


def find_columns(header: list[str], given: list[str] | None, auto) -> list[str]:
    if given:
        missing = [c for c in given if c not in header]
        if missing:
            sys.exit(f"Roster has no column(s) {missing}. Columns are: {header}")
        return given
    return [c for c in header if auto(c.strip().lower())]


def load_roster(path: Path, name_cols, email_cols):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        name_cols = find_columns(header, name_cols,
                                 lambda h: h in NAME_HEADERS or "manager name" in h)
        email_cols = find_columns(header, email_cols, lambda h: "email" in h)
        if not name_cols and not email_cols:
            sys.exit("Couldn't tell which roster columns hold names or emails; "
                     f"pass --name-column / --email-column. Columns are: {header}")
        names, emails = {}, set()
        for row in reader:
            for c in name_cols:
                for t in roster_names(row.get(c) or ""):
                    names.setdefault(tuple(t), " ".join(t))
            for c in email_cols:
                e = (row.get(c) or "").strip().lower()
                if "@" in e:
                    emails.add(e)
    return names, emails, name_cols, email_cols


def load_exceptions(path: Path | None) -> set[str]:
    if not path or not path.exists():
        return set()
    out = set()
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if line:
            out.add(line)
    return out


def match(member: dict, names: dict, emails: set) -> str | None:
    """Why this member matches the roster, or None."""
    email = member["email"].strip().lower()
    if email in emails:
        return f"email {email}"
    user = re.sub(r"[^a-z]", "", email.split("@")[0])
    slack_names = [t for t in (tokens(member["fullname"]), tokens(member["displayname"])) if t]
    slack_words = {w for t in slack_names for w in t}
    for t, label in names.items():
        first, last = t[0], t[-1]
        for s in slack_names:
            if len(s) >= 2 and s[0] == first and s[-1] == last:
                return f"name {label}"
            if len(s) >= 2 and s[0] == first and s[-1] in t:
                return f"name {label}"
        if first in slack_words and last in slack_words:
            return f"name {label}"
        if len(last) >= 3 and last in user and user.startswith(first[0]):
            return f"email username ~ {label}"
    return None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("members", type=Path, help="Slack member export CSV")
    p.add_argument("roster", type=Path, help="roster CSV of people who should keep access")
    p.add_argument("--name-column", action="append",
                   help="roster column holding names (repeatable; default: guessed from headers "
                        "such as Name, Full Name, Worker, and any '... Manager Name')")
    p.add_argument("--email-column", action="append",
                   help="roster column holding emails (repeatable; default: any header with 'email')")
    p.add_argument("--exceptions", type=Path, default=ROOT / "input" / "exceptions.txt",
                   help="emails to leave off, one per line, # for comments "
                        "(default: input/exceptions.txt, if it exists)")
    p.add_argument("--include-admins", action="store_true", help="also list admins and owners")
    p.add_argument("-o", "--output", type=Path, default=ROOT / "output" / "not-in-roster.csv",
                   help="where to write the list (default: output/not-in-roster.csv)")
    p.add_argument("-v", "--verbose", action="store_true", help="print every member and why they matched")
    args = p.parse_args()

    names, emails, name_cols, email_cols = load_roster(args.roster, args.name_column, args.email_column)
    print(f"Roster: {len(names)} names from {name_cols or 'no columns'}, "
          f"{len(emails)} emails from {email_cols or 'no columns'}")
    exceptions = load_exceptions(args.exceptions)

    with args.members.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in SLACK_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f"{args.members} doesn't look like a Slack member export (no {missing}).")
        members = list(reader)

    skip_status = NEVER_LIST | (set() if args.include_admins else ADMIN_STATUSES)
    active = [m for m in members if m["status"] not in NEVER_LIST]
    listed, counts = [], {"matched": 0, "exception": 0, "admin/owner": 0}
    for m in active:
        why = match(m, names, emails)
        email = m["email"].strip().lower()
        if why:
            counts["matched"] += 1
        elif email in exceptions:
            counts["exception"] += 1
            why = "exception"
        elif m["status"] in skip_status:
            counts["admin/owner"] += 1
            why = "admin/owner"
        else:
            listed.append(m)
        if args.verbose:
            print(f"  {m['status']:<22}{m['email']:<38}{m['fullname']:<28} {why or 'NOT IN ROSTER'}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["email", "username", "fullname", "displayname", "slack_status", "guest_expiration"])
        for m in listed:
            exp = (m.get("expiration-timestamp") or "").strip()
            exp = "" if exp in ("", "0") else datetime.fromtimestamp(int(exp)).date().isoformat()
            w.writerow([m["email"], m["username"], m["fullname"], m["displayname"], m["status"], exp])

    print(f"Active members: {len(active)}; in roster: {counts['matched']}; "
          f"exceptions: {counts['exception']}; admins/owners left off: {counts['admin/owner']}")
    print(f"Not in roster: {len(listed)} -> {args.output}")


if __name__ == "__main__":
    main()
