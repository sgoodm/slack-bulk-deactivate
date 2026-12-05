import csv

from slack_bulk_deactivate.cli import main
from slack_bulk_deactivate.compare import match, roster_names

SLACK_HEADER = [
    "username",
    "email",
    "status",
    "billing-active",
    "has-2fa",
    "has-sso",
    "userid",
    "fullname",
    "displayname",
    "expiration-timestamp",
]


def write_csv(path, header, rows):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def member(email, fullname, displayname="", status="Member"):
    return [email.split("@")[0], email, status, 1, 0, 0, "U000", fullname, displayname, ""]


def test_roster_names_handles_aliases_ids_tags_and_last_first():
    assert roster_names("Robert Smith | Bob Smith (100200300)") == [["robert", "smith"], ["bob", "smith"]]
    assert roster_names("Jane Doe (123)[C]") == [["jane", "doe"]]
    assert roster_names("Doe, Jane") == [["jane", "doe"]]


def test_match_rules():
    names = {tuple(t): " ".join(t) for t in (["jane", "smith"], ["maria", "elena", "garcia", "lopez"])}
    emails = {"listed@example.org"}

    def m(email, full, disp=""):
        return match({"email": email, "fullname": full, "displayname": disp}, names, emails)

    assert m("listed@example.org", "Anyone").startswith("email")
    assert m("x@example.org", "Jane Smith").startswith("name")
    assert m("x@example.org", "Maria Garcia").startswith("name")  # roster name has extra parts
    assert m("jsmith@example.org", "J").startswith("email username")
    assert m("pat@example.org", "Pat Jones") is None


def test_compare_end_to_end(tmp_path):
    members = write_csv(
        tmp_path / "members.csv",
        SLACK_HEADER,
        [
            member("jane@example.org", "Jane Smith"),
            member("pat@example.org", "Pat Jones"),
            member("kept@example.org", "Kept Person"),
            member("boss@example.org", "The Boss", status="Admin"),
            member("gone@example.org", "Gone Person", status="Deactivated"),
            member("bot@example.org", "A Bot", status="Bot"),
        ],
    )
    roster = write_csv(tmp_path / "roster.csv", ["Worker", "Title"], [["Jane Smith (1)", "Analyst"]])
    exceptions = tmp_path / "exceptions.txt"
    exceptions.write_text("# kept on purpose\nkept@example.org\n")
    out = tmp_path / "out.csv"

    main(["compare", str(members), str(roster), "--exceptions", str(exceptions), "-o", str(out)])
    listed = [r["email"] for r in csv.DictReader(out.open())]
    assert listed == ["pat@example.org"]

    main(["compare", str(members), str(roster), "--exceptions", str(exceptions), "-o", str(out), "--include-admins"])
    listed = [r["email"] for r in csv.DictReader(out.open())]
    assert listed == ["pat@example.org", "boss@example.org"]
