# slack-bulk-deactivate

[![PyPI](https://img.shields.io/pypi/v/slack-bulk-deactivate)](https://pypi.org/project/slack-bulk-deactivate/)
[![CI](https://github.com/sgoodm/slack-bulk-deactivate/actions/workflows/ci.yml/badge.svg)](https://github.com/sgoodm/slack-bulk-deactivate/actions/workflows/ci.yml)
[![Coverage Status](https://coveralls.io/repos/github/sgoodm/slack-bulk-deactivate/badge.svg?branch=main)](https://coveralls.io/github/sgoodm/slack-bulk-deactivate?branch=main)
[![Downloads](https://static.pepy.tech/personalized-badge/slack-bulk-deactivate?period=total&units=international_system&left_color=lightgrey&right_color=brightgreen&left_text=Downloads)](https://pepy.tech/project/slack-bulk-deactivate)

Deactivate a list of Slack members in one go, **for workspace admins and owners whose Slack plan doesn't give them API access to do it in bulk**.

Slack only lets you deactivate members through its API ([SCIM](https://api.slack.com/scim)) on the Business+ and Enterprise Grid plans. On other plans, the API answers `plus_teams_only`, and the only supported way is clicking through the admin page one person at a time ([Slack help: Deactivate a member's account](https://slack.com/help/articles/204475027)). This tool does those same clicks for you, from a CSV of email addresses, in a browser window it controls. You stay signed in as yourself, and it can only do what your admin role already allows.

> **If you have SCIM, use it instead.** If your workspace is on Business+ or Enterprise Grid and an owner can install an app with the `admin` scope, Slack's [SCIM API](https://api.slack.com/scim) is the supported, faster route: one `DELETE /Users/{id}` call per person deactivates them. This repository's history has a small script that does exactly that:
> `git show "$(git rev-list -n 1 HEAD -- deactivate_users.py)^:deactivate_users.py"`

> **Unofficial.** This project isn't affiliated with or endorsed by Slack. It works by reading and clicking Slack's admin page, which Slack can change at any time, so it may stop working until it's updated. Use it at your own risk, and always start with a dry run.

## Before you start

- You must be a **Workspace Admin or Owner**. Admins can't deactivate owners, and the tool skips owners anyway.
- Deactivation is reversible. People are signed out and can't sign back in, but their messages, files and profile stay, and you can reactivate them from the same admin page.
- **Always do a dry run first.** Nothing changes unless you pass `--apply`.
- This works by reading Slack's admin page. If Slack redesigns that page, the tool stops at the first screen it doesn't recognise instead of guessing. See [Troubleshooting](#troubleshooting).

## Install

It's on PyPI as [`slack-bulk-deactivate`](https://pypi.org/project/slack-bulk-deactivate/) and needs Python 3.11 or newer. The easiest way is with [uv](https://docs.astral.sh/uv/getting-started/installation/) or [pipx](https://pipx.pypa.io/), which install it as a command in its own environment:

```bash
uv tool install slack-bulk-deactivate      # or: pipx install slack-bulk-deactivate
```

`pip install slack-bulk-deactivate` into a virtual environment works too. In that case, run it as `python -m slack_bulk_deactivate` if the command isn't on your PATH.

Then set up the browser you'll use. You only need one:

- **Chrome:** nothing to install if Google Chrome is already on your computer. This is the default.
- **Firefox:** run `slack-bulk-deactivate install-browser firefox`. This downloads a copy of Firefox that the tool can control. It does not use or change the Firefox you browse with.
- **Chromium** (Chrome's open-source base, if you don't have Chrome): run `slack-bulk-deactivate install-browser chromium`.

### Optional: save your settings

Put the options you'd otherwise type every time in a TOML file. Use `slack-bulk-deactivate.toml` in the folder you run from, or the per-user config file named in `slack-bulk-deactivate --help`, for example `~/.config/slack-bulk-deactivate/config.toml` on Linux:

```toml
workspace = "yourworkspace"
browser = "firefox"
```

[`slack-bulk-deactivate.example.toml`](slack-bulk-deactivate.example.toml) lists every setting. Options you do type override the file, and `--config path/to/file.toml` picks a different file, such as one per workspace.

## 1. Make the list of people to deactivate

You need a CSV with an `email` column, one person per row. Other columns are ignored:

```csv
email
former.staff@example.org
old.contractor@example.com
```

Or let the `compare` command find the people for you:

1. In Slack, go to **Admin → Manage members → Export full member list** ([Slack help: Download a list of members](https://slack.com/help/articles/4405848563603)).
2. Get a roster CSV of the people who *should* keep access, such as an HR report, staff list or class roster. Any CSV with a name column (`Name`, `Full Name`, `Worker`, …) or an email column works. Name the columns yourself with `--name-column` or `--email-column` if they aren't guessed correctly.
3. Run:

   ```bash
   slack-bulk-deactivate compare slack-members.csv roster.csv -v
   ```

   It writes `not-in-roster.csv`: active members who aren't deactivated, bots, admins or owners, and who don't match anyone on the roster. A member matches by email, by name, or by an email username built from first initial + surname.
4. **Review that file.** Name matching is a heuristic. People who should keep access but aren't on the roster (collaborators, faculty, new hires) will show up. To leave someone off, put their email in a text file, one per line with `#` for comments. Pass it with `--exceptions exceptions.txt`, or set `exceptions = "exceptions.txt"` in your settings, and run the command again.

## 2. Dry run

This opens a browser window, finds every person and **changes nothing**. Use your workspace's name, the part before `.slack.com`. You can leave `-w` and `--browser` off if they're in your settings.

**Chrome**

```bash
slack-bulk-deactivate deactivate not-in-roster.csv -w yourworkspace
```

**Firefox**

```bash
slack-bulk-deactivate deactivate not-in-roster.csv -w yourworkspace --browser firefox
```

The first time, the window opens on Slack's sign-in page. Sign in as usual (SSO and two-factor work) and wait for **Manage members** to load, then go back to the terminal and press Enter. The browser keeps its own profile in a per-user data folder (`~/.local/share/slack-bulk-deactivate/<browser>` on Linux), so later runs start already signed in. It never touches your everyday browser profile.

In the browser window, leave the members page alone while the tool runs, and clear any filters you set there.

The terminal shows what would happen to each person, and the results are also saved as a CSV in the current folder:

```
  would_deactivate     former.staff@example.org  U0123ABCD Pat Example (Member, Active)
  skipped              boss@example.org  U0456EFGH Sam Owner (Workspace Owner, Active); owner, deactivate manually if intended
  not_found            typo@example.org  not listed: already deactivated, or hidden by a filter
```

## 3. Deactivate

Start with a couple of people, confirming each dialog yourself:

```bash
slack-bulk-deactivate deactivate not-in-roster.csv -w yourworkspace --apply --confirm-each --limit 2
```

Check them on the admin page, then do the rest. The tool asks you to type `yes` once before it starts:

```bash
slack-bulk-deactivate deactivate not-in-roster.csv -w yourworkspace --apply
```

Add `--browser firefox` to either command to use Firefox. A rerun is safe: anyone already deactivated is reported as such (or as `not_found`) and left alone.

### Options for `deactivate`

| Option | Meaning |
|---|---|
| `-w`, `--workspace` | Workspace name or URL (`yourworkspace`, `yourworkspace.slack.com`). |
| `--browser` | `chrome` (default), `firefox` or `chromium`. |
| `--apply` | Actually deactivate. Without it, the run is a dry run. |
| `--confirm-each` | Show each confirmation dialog and ask before clicking it. |
| `--limit N` | Stop after N deactivations. |
| `--skip-email ADDR` | Never touch this address. Repeatable. |
| `--column NAME` | Name of the email column, if it isn't `email`. |
| `--admin-url URL` | Full URL of the Manage members page, if it isn't `https://<workspace>.slack.com/admin` (for example on Enterprise Grid). |
| `--profile-dir DIR` | Use a different browser profile folder. |
| `--cdp-port PORT` | Attach to a Chrome you started yourself instead of opening one (see below). |
| `--out-dir DIR` | Where the results CSV goes (default: the current folder). |
| `--config FILE` | Settings file to use. |

`slack-bulk-deactivate <command> --help` lists every option, including those for `compare`.

### Using a Chrome window you started yourself

If you'd rather drive a Chrome window you opened yourself, start Chrome with remote debugging and a separate profile folder. Chrome refuses remote debugging on your normal profile. Then sign in and open **Manage members**:

```bash
# Linux
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.config/chrome-slack-admin"
# macOS
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/chrome-slack-admin"
# Windows (PowerShell)
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="$env:USERPROFILE\chrome-slack-admin"
```

Then add `--cdp-port 9222` instead of `-w`:

```bash
slack-bulk-deactivate deactivate not-in-roster.csv --cdp-port 9222
```

Firefox has no equivalent mode, so use the default approach above with `--browser firefox`.

## Results

Each run writes `<input name>-results-<date-time>.csv` with one row per address:

| Status | Meaning |
|---|---|
| `would_deactivate` | Dry run: found, and would be deactivated. |
| `deactivated` | Deactivated in this run. |
| `already_deactivated` | Was already deactivated. |
| `not_found` | No active member with that exact email (already deactivated, typo, or never a member). |
| `skipped` | Owner, several rows with the same email, or `--skip-email`. |
| `declined` | You answered no with `--confirm-each`. |
| `not_attempted` | `--limit` was reached. |

## Troubleshooting

- **"…isn't showing Manage members"** or it keeps asking you to sign in: make sure the window shows the members table, not a sign-in page or another admin section. On Enterprise Grid, pass the exact members-page URL with `--admin-url`.
- **"Couldn't start chrome"**: Google Chrome isn't installed where Playwright looks. Use Firefox, or `--browser chromium` after `slack-bulk-deactivate install-browser chromium`.
- **It stops with "expected one Actions button…", "no confirmation dialog appeared…" or similar**: Slack's admin page has probably changed. Nothing after that person was attempted. The page details the tool relies on are near the top of [`browser.py`](src/slack_bulk_deactivate/browser.py) (`SEARCH`, `ROW`, `CELL`, `ACTIONS`, `DEACTIVATE_ITEM`). Issues and fixes are welcome; see [Development](#development).
- **A person shows as `not_found` but is active**: their Slack email differs from the one in your CSV (an alias, for example). Look them up on the admin page.

## Privacy

Member exports, rosters and results name real people. Keep them out of version control and delete them when you're done. In a clone of this repository, `.gitignore` already excludes CSV and spreadsheet files (except the made-up test fixtures), `exceptions.txt`, your settings file, and `input/` and `output/` folders if you like to work in them.

## Development

```bash
git clone https://github.com/sgoodm/slack-bulk-deactivate.git
cd slack-bulk-deactivate
uv sync                                   # installs the package and dev tools
uv run slack-bulk-deactivate --help       # or: uv run python -m slack_bulk_deactivate --help
uv run slack-bulk-deactivate install-browser chromium   # and/or firefox, for the tests
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

`tests/mock-admin.html` is a stand-in for the Manage members page. It has the same page details the tool looks for, plus an owner, a duplicate email and a slow confirmation, and it holds made-up members with `example.com` addresses. The tests run `deactivate --apply` against it, headless, in each installed browser. To watch it work, or to try a change by hand:

```bash
uv run slack-bulk-deactivate deactivate tests/users.csv --admin-url "file://$PWD/tests/mock-admin.html" --apply
```

On Windows, use a URL like `file:///C:/path/to/slack-bulk-deactivate/tests/mock-admin.html`. Each run starts with the page reset. If Slack's real page changes, update the mock to match it as well as the selectors in the code.

### Releasing

Releases are published to PyPI by [`.github/workflows/publish.yml`](.github/workflows/publish.yml) when a `v*` tag is pushed, using PyPI [trusted publishing](https://docs.pypi.org/trusted-publishers/), so no API token is stored. One-time setup: on PyPI, add a trusted publisher for this repository with workflow `publish.yml` and environment `pypi`; on GitHub, create an environment named `pypi`. Then, for each release:

1. Bump `version` in `pyproject.toml` (e.g. `uv version --bump minor`) and commit.
2. Tag and push: `git tag v0.2.0 && git push origin main v0.2.0`. The workflow refuses a tag that doesn't match the version.

## License

[GNU Affero General Public License v3.0 or later](LICENSE).
