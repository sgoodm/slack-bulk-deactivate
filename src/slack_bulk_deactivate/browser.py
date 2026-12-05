"""Deactivate Slack accounts listed in a CSV by driving the admin page in a browser.

For workspaces whose plan doesn't include the SCIM API, where Slack answers
"plus_teams_only". It does what you would do by hand on the Manage members
page, one person at a time: filter by email, check the row, open its Actions
menu, choose "Deactivate account", and confirm.

Each person is checked before anything is clicked: exactly one row must have
that exact email, and owners and already-deactivated accounts are skipped.
The run stops at the first screen it doesn't recognise. Every run writes a
results CSV, and a rerun skips people already deactivated.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PWTimeout

from .config import BROWSERS, default_profile_dir

# What the script looks for on Slack's Manage members page. If Slack changes
# the page, these are what to update (and tests/mock-admin.html to match).
SEARCH = '[data-qa="workspace-members__table-header-search_input"]'
ROW = '[data-qa="workspace-members_table_data_table_row"]'
CELL = '[data-qa="workspace-members_table_data_table_cell"]'
ACTIONS = '[data-qa="table_row_actions_button"]'
DEACTIVATE_ITEM = '[data-qa="ws-members-action_deactivate"]'

# Reads the rows currently rendered. The table splits each member over two
# row elements (pinned name/actions columns, and the rest) sharing one
# data-qa-id, so cells are merged by that id.
ROWS_JS = """
([row, cell]) => {
  const members = {};
  for (const r of document.querySelectorAll(row)) {
    const id = r.getAttribute('data-qa-id');
    if (!id || id === 'undefined') continue;  // the "no results" placeholder row
    const m = members[id] ||= {id};
    for (const c of r.querySelectorAll(cell)) {
      const col = (c.getAttribute('data-qa-column') || '').replace('workspace-members_table_', '');
      if (col) m[col] = c.innerText.trim();
    }
  }
  return Object.values(members);
}
"""

# Options that can also come from the config file, with their built-in defaults.
# profile_dir's default depends on the browser, so it is filled in later.
CONFIG_DEFAULTS = {
    "workspace": None,
    "admin_url": None,
    "browser": "chrome",
    "profile_dir": None,
    "column": "email",
    "out_dir": ".",
}


class Stop(Exception):
    """Something on the page wasn't as expected; stop the whole run."""


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("csv", type=Path, help="CSV file with an email column")
    p.add_argument("--apply", action="store_true", help="actually deactivate; without this it is a dry run")
    p.add_argument("--confirm-each", action="store_true", help="show each dialog and ask before confirming")
    p.add_argument("--limit", type=int, help="stop after this many deactivations")
    p.add_argument("--skip-email", action="append", default=[], help="never touch this address (repeatable)")
    p.add_argument("-w", "--workspace", help="workspace name or URL, e.g. myteam or myteam.slack.com")
    p.add_argument(
        "--admin-url",
        help="full URL of the Manage members page, if it isn't "
        "https://<workspace>.slack.com/admin (Enterprise Grid, for example)",
    )
    p.add_argument(
        "--browser", choices=BROWSERS, help="browser to open (default: chrome, your installed Google Chrome)"
    )
    p.add_argument(
        "--profile-dir", type=Path, help="browser profile folder (default: a per-user data folder for this tool)"
    )
    p.add_argument(
        "--cdp-port",
        type=int,
        help="instead of opening a browser, attach to a Chrome already running with "
        "--remote-debugging-port=<this port> and an admin tab open",
    )
    p.add_argument("--column", help="name of the email column (default: email)")
    p.add_argument("--out-dir", type=Path, help="where the results CSV goes (default: current folder)")
    # For automated tests against tests/mock-admin.html; signing in needs a window.
    p.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)


def read_emails(csv_path: Path, column: str) -> list[str]:
    """Unique, lower-cased addresses from one column of a CSV, in file order."""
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


def admin_url(workspace: str) -> str:
    """'myteam', 'myteam.slack.com' or a full URL -> the Manage members URL."""
    w = workspace.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    w = w.removesuffix(".slack.com")
    return f"https://{w}.slack.com/admin"


def launch_admin_page(pw, browser: str, url: str, profile: Path, headless: bool = False):
    """Open the admin page in a browser window this tool controls.

    Uses a dedicated, persistent profile, so a Slack sign-in survives between
    runs and your everyday browser profile is never touched.
    """
    profile.mkdir(parents=True, exist_ok=True)
    opts = dict(headless=headless, no_viewport=True)
    try:
        if browser == "firefox":
            context = pw.firefox.launch_persistent_context(str(profile), **opts)
        elif browser == "chrome":
            context = pw.chromium.launch_persistent_context(str(profile), channel="chrome", **opts)
        else:
            context = pw.chromium.launch_persistent_context(str(profile), **opts)
    except Exception as e:
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        hint = (
            f"slack-bulk-deactivate install-browser {browser}"
            if browser != "chrome"
            else "install Google Chrome, or use --browser firefox or --browser chromium"
        )
        sys.exit(f"Couldn't start {browser}: {first}\nTry: {hint}")

    page = context.pages[0] if context.pages else context.new_page()
    page.goto(url)
    # Slack's admin page is a single-page app: the members table appears a
    # while after the page loads. Wait for it before deciding the user still
    # has to sign in.
    try:
        page.locator(SEARCH).first.wait_for(timeout=30_000)
    except PWTimeout:
        pass
    while True:
        ready = [pg for pg in context.pages if pg.locator(SEARCH).count()]
        if ready:
            page = ready[0]
            break
        if headless:
            context.close()
            sys.exit(f"{url} isn't showing Manage members.")
        try:
            input(
                f"\nIn the {browser} window, sign in to Slack and open Manage members\n"
                f"({url}), then press Enter here. Ctrl+C to quit. "
            )
        except (KeyboardInterrupt, EOFError):
            context.close()
            sys.exit("\nAborted; nothing changed.")
    page.bring_to_front()
    return page, context


def find_admin_page(port: int, pw) -> Page:
    """Attach to a Chrome started with --remote-debugging-port and find its admin tab."""
    try:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    except Exception:
        sys.exit(f"Couldn't reach Chrome on port {port}. Start it as shown in the README.")
    pages = [pg for c in browser.contexts for pg in c.pages if ".slack.com/admin" in pg.url]
    if not pages:
        sys.exit("No Slack admin tab found. Open https://<workspace>.slack.com/admin in that Chrome.")
    page = pages[0]
    page.bring_to_front()
    if not page.locator(SEARCH).count():
        sys.exit(f"The admin tab ({page.url}) isn't showing Manage members.")
    return page


def filter_to(page: Page, email: str) -> list[dict]:
    """Filter the table to one email; return the rows that match it exactly."""
    box = page.locator(SEARCH)
    box.fill("")
    box.fill(email)
    # The table filters as you type; wait until every rendered row has the
    # email in it, or until it's empty. Two identical reads in a row, so a
    # table caught mid-refresh (briefly empty, say) isn't taken as the answer.
    step, previous, rows = 250, None, []
    for _ in range(10_000 // step):
        page.wait_for_timeout(step)
        rows = page.evaluate(ROWS_JS, [ROW, CELL])
        settled = all(email in (r.get("email") or "").lower() for r in rows)
        if settled and rows == previous:
            break
        previous = rows
    return [r for r in rows if (r.get("email") or "").strip().lower() == email]


def deactivate(page: Page, member: dict, confirm_each: bool) -> bool:
    """Open the row's menu, choose Deactivate, confirm. False if the user declined."""
    row = page.locator(f'{ROW}[data-qa-id="{member["id"]}"]')
    button = row.locator(ACTIONS)
    if button.count() != 1:
        raise Stop(f"expected one Actions button for {member['id']}, found {button.count()}")
    button.click()
    try:
        page.wait_for_selector(DEACTIVATE_ITEM, timeout=5000)
    except PWTimeout:
        page.keyboard.press("Escape")
        raise Stop("the Actions menu had no 'Deactivate account' item") from None
    page.locator(DEACTIVATE_ITEM).click()

    try:
        dialog = page.locator('[role="dialog"]').last
        dialog.wait_for(timeout=5000)
    except PWTimeout:
        raise Stop("no confirmation dialog appeared after choosing 'Deactivate account'") from None
    text = " ".join(dialog.inner_text().split())
    go = dialog.locator("button").filter(has_text="Deactivate")
    if go.count() != 1:
        page.keyboard.press("Escape")
        raise Stop(f"couldn't find a single Deactivate button in the dialog: {text[:300]}")

    if confirm_each:
        print(f"      dialog: {text[:300]}")
        answer = input(f"      Click '{go.inner_text().strip()}'? [y/N] ")
        if answer.strip().lower() != "y":
            page.keyboard.press("Escape")
            return False
    go.click()
    dialog.wait_for(state="detached", timeout=15000)
    return True


def run(args) -> None:
    if not (args.cdp_port or args.admin_url or args.workspace):
        sys.exit("Give your workspace with -w/--workspace or in a config file (or use --admin-url or --cdp-port).")
    emails = read_emails(args.csv, args.column)
    if not emails:
        sys.exit("No email addresses found in the CSV.")
    never = {e.strip().lower() for e in args.skip_email}
    counts: dict[str, int] = {}
    done = 0
    out_path = None

    with sync_playwright() as pw:
        context = None
        if args.cdp_port:
            page = find_admin_page(args.cdp_port, pw)
        else:
            url = args.admin_url or admin_url(args.workspace)
            profile = args.profile_dir or default_profile_dir(args.browser)
            page, context = launch_admin_page(pw, args.browser, url, profile, args.headless)
        mode = "APPLY" if args.apply else "DRY RUN"
        print(f"{mode}: {len(emails)} address(es), using {page.url}\n")
        if args.apply and not args.confirm_each:
            n = args.limit or len(emails)
            answer = input(f"Deactivate up to {n} account(s) without asking each time? Type 'yes': ")
            if answer.strip().lower() != "yes":
                if context is not None:
                    context.close()
                sys.exit("Aborted; nothing changed.")

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        out_path = args.out_dir / f"{args.csv.stem}-results-{stamp}.csv"
        with out_path.open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["email", "status", "detail"])

            def record(email: str, status: str, detail: str) -> None:
                counts[status] = counts.get(status, 0) + 1
                writer.writerow([email, status, detail])
                out.flush()
                print(f"  {status:<20} {email}  {detail}")

            try:
                for email in emails:
                    if args.limit is not None and done >= args.limit:
                        record(email, "not_attempted", "--limit reached")
                        continue
                    if email in never:
                        record(email, "skipped", "--skip-email")
                        continue

                    matches = filter_to(page, email)
                    if not matches:
                        record(email, "not_found", "not listed: already deactivated, or hidden by a filter")
                        continue
                    if len(matches) > 1:
                        record(
                            email,
                            "skipped",
                            f"{len(matches)} rows share this email: " + ", ".join(m["id"] for m in matches),
                        )
                        continue

                    m = matches[0]
                    kind, state = m.get("account_type", ""), m.get("account_status", "")
                    label = f"{m['id']} {m.get('display_name', '')} ({kind}, {state})"
                    if "deactivated" in state.lower():
                        record(email, "already_deactivated", label)
                        continue
                    if "owner" in kind.lower():
                        record(email, "skipped", f"{label}; owner, deactivate manually if intended")
                        continue
                    if not args.apply:
                        record(email, "would_deactivate", label)
                        continue

                    print(f"  ...                  {email}  {label}")
                    if not deactivate(page, m, args.confirm_each):
                        record(email, "declined", label)
                        continue
                    after = filter_to(page, email)
                    if not after:
                        # The page's default filter hides deactivated accounts, so a
                        # row that vanished once the dialog closed is one that took.
                        record(email, "deactivated", f"{label}; now hidden by the page's filter")
                    elif len(after) == 1 and "deactivated" in after[0].get("account_status", "").lower():
                        record(email, "deactivated", label)
                    else:
                        states = ", ".join(a.get("account_status", "?") for a in after)
                        raise Stop(f"{email}: still listed as '{states}' after confirming")
                    done += 1
            except Stop as e:
                print(f"\nStopped: {e}\nNothing after this point was attempted.")
            except KeyboardInterrupt:
                print("\nInterrupted.")
            finally:
                try:
                    page.locator(SEARCH).fill("")
                except Exception:
                    pass
                if context is not None:
                    context.close()

    print("\nSummary:")
    for status, n in sorted(counts.items()):
        print(f"  {status:<20} {n}")
    print(f"\nResults written to {out_path}")
    if not args.apply:
        print("Dry run only. Re-run with --apply (start with --confirm-each --limit 2).")
