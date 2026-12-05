"""Build slack-active-not-in-hierarchy.csv: active Slack members with no match in
the management hierarchy report. Reads both exports from input/, writes to output/.

    python3 build_list.py
"""
import csv, re, unicodedata, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
D = str(ROOT / "input") + "/"
def norm(s):
    s=unicodedata.normalize("NFKD",s).encode("ascii","ignore").decode().lower()
    return re.sub(r"[^a-z ]"," ",s).split()
# management: workers (primary) + names appearing only as managers
workers, managers = {}, {}
with open(D+"Management_Hierarchy_Report.csv",newline="",encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        def names(cell):
            cell=re.sub(r"\(\d+\)|\[C\]","",cell)
            return [n.strip() for n in cell.split("|") if n.strip()]
        for n in names(r["Worker"]): workers[n]=r["Business Title"]
        for k,v in r.items():
            if k and "Manager Name" in k and v:
                for n in names(v): managers.setdefault(n,"(manager column only)")
allnames={**managers,**workers}
def keys(name):
    t=norm(name); return t
def match(row):
    user=row["email"].split("@")[0].lower()
    user_alpha=re.sub(r"[^a-z]","",user)
    cands=[]
    for n,title in allnames.items():
        t=keys(n)
        if len(t)<2: continue
        first,last=t[0],t[-1]
        full=" ".join(norm(row["fullname"])); disp=" ".join(norm(row["displayname"]))
        how=None
        for src in (full,disp):
            st=src.split()
            if st and len(st)>=2 and st[0]==first and st[-1]==last: how="name"
        if not how and last in user_alpha and len(last)>=3 and user_alpha.startswith(first[0]):
            how="email"
        if not how and last in " ".join([full,disp]).split() and first in " ".join([full,disp]).split(): how="name"
        if how: cands.append((how,n,title))
    return cands
with open(D+"slack-members.csv",newline="",encoding="utf-8-sig") as f:
    rows=[r for r in csv.DictReader(f) if r["status"] not in ("Deactivated","Bot")]
print("active non-bot:",len(rows))
matched,unmatched=[],[]
for r in rows:
    c=match(r)
    (matched if c else unmatched).append((r,c))
print("\n== MATCHED ==")
for r,c in matched: print(f'{r["status"]:<22}{r["email"]:<34}{r["fullname"]:<28} -> '+"; ".join(f"{h}:{n} [{t}]" for h,n,t in c))
print("\n== UNMATCHED ==")
for r,c in unmatched: print(f'{r["status"]:<22}{r["email"]:<34}{r["fullname"]:<28}{r["displayname"]:<24}{r["expiration-timestamp"]}')

# People to leave off the list (matched by hand, or kept on purpose). Kept in a
# local file so names and addresses never end up in the repository.
exceptions_file = Path(D) / "exceptions.txt"
exceptions = set()
if exceptions_file.exists():
    for line in exceptions_file.read_text().splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if line:
            exceptions.add(line)
manual_match = {}
possible = {}
exempt_status = {"Admin", "Owner", "Primary Owner"}
out = str(ROOT / "output" / "slack-active-not-in-hierarchy.csv")
n = 0
with open(out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["email", "username", "fullname", "displayname", "slack_status", "guest_expiration", "note"])
    for r, c in unmatched:
        e = r["email"].lower()
        if e in manual_match or e in exceptions or r["status"] in exempt_status: continue
        exp = r["expiration-timestamp"]
        exp = "" if exp in ("", "0") else __import__("datetime").datetime.fromtimestamp(int(exp)).date().isoformat()
        w.writerow([r["email"], r["username"], r["fullname"], r["displayname"], r["status"], exp, possible.get(e, "")])
        n += 1
print("\nwrote", n, "rows to", out)
