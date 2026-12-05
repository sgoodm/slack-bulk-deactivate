import csv
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from slack_bulk_deactivate import config
from slack_bulk_deactivate.browser import admin_url, read_emails
from slack_bulk_deactivate.cli import main

HERE = Path(__file__).parent
MOCK = (HERE / "mock-admin.html").resolve().as_uri()


def test_admin_url():
    for w in ("myteam", "myteam.slack.com", "https://myteam.slack.com/admin/anything"):
        assert admin_url(w) == "https://myteam.slack.com/admin"


def test_read_emails_dedupes_and_lowercases(tmp_path):
    f = tmp_path / "u.csv"
    f.write_text("Email,x\nA@Example.com,1\na@example.com,2\n\nb@example.com,3\n")
    assert read_emails(f, "email") == ["a@example.com", "b@example.com"]


def test_config_file_sets_defaults_and_options_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "slack-bulk-deactivate.toml").write_text('workspace = "fromfile"\nbrowser = "firefox"\n')
    args = type("A", (), {"config": None, "workspace": None, "browser": "chromium"})()
    config.resolve(args, {"workspace": None, "browser": "chrome"})
    assert (args.workspace, args.browser) == ("fromfile", "chromium")


def test_unknown_config_key_is_an_error(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('workspce = "typo"\n')
    with pytest.raises(SystemExit, match="Unknown setting"):
        config.load_config(bad)


def installed(browser):
    with sync_playwright() as pw:
        return Path(getattr(pw, browser).executable_path).exists()


@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_deactivate_against_mock_page(browser, tmp_path, monkeypatch):
    if not installed(browser):
        pytest.skip(f"run: slack-bulk-deactivate install-browser {browser}")
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    main(
        [
            "deactivate",
            str(HERE / "users.csv"),
            "--admin-url",
            MOCK,
            "--browser",
            browser,
            "--profile-dir",
            str(tmp_path / "profile"),
            "--out-dir",
            str(tmp_path),
            "--apply",
            "--headless",
        ]
    )
    (results,) = tmp_path.glob("users-results-*.csv")
    got = {r["email"]: r["status"] for r in csv.DictReader(results.open())}
    assert got == {
        "alice@example.com": "deactivated",
        "bob@example.com": "deactivated",
        "olive@example.com": "skipped",  # owner
        "carl@example.com": "skipped",  # two rows share the email
        "nobody@example.com": "not_found",
    }
