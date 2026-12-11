"""Iowa schools layers: third grade reading and math results and chronic absence, from Iowa Department of Education
files.

The Iowa counterpart of 40_reading.py and 44_schools.py. Run with D4TP_STATE=ia.

Source
  Iowa Department of Education, Education Statistics page (https://educate.iowa.gov/pk-12/data/education-statistics):
  - "Assessments - Proficiency Rate", public district files, one per school year: ISASP (Iowa Statewide Assessment of
    Student Progress) results by district and grade, with the number proficient and the number tested. Spring 2019 and
    spring 2021 to 2025. There was no test in spring 2020. ISASP was replaced by Iowa LEAD in spring 2026, with new
    achievement levels; district results for spring 2026 had not been published when this was built.
  - "Chronic Absenteeism by District", one file per school year from 2016-2017, with the number of chronically absent
    students and the number enrolled, K-12.
  Both files give each district's county (the county of its administrative office). Saved in data/raw/ia/iowa_doe/.

Method (the same shape as Ohio's and Illinois's layers)
  grade3_ela_proficient, grade3_math_proficient: share of tested third graders proficient on ISASP. County = sum of
    proficient / sum of tested over the districts the Department places in the county. Districts marked "small N"
    (fewer than 10 tested) are left out; so are students the Department reports only at the state level (district
    9098). Independent charter organizations (district codes 8100 and up) count like districts, as charter schools do
    in Illinois's test results. The Iowa figure is built the same way from the same districts; the Department's own statewide figure is
    kept in extras and given in the note.
  chronic_absent_rate: share of K-12 students who were chronically absent. Public school districts only; the
    independent charter organizations (district codes 8100 to 8400) are left out, as charter schools are in Illinois.
    2019-2020 is left out because school buildings closed in March 2020.

Writes data/processed/ia/reading.json and data/processed/ia/schools.json.
Run: D4TP_STATE=ia .venv/bin/python scripts/49_schools_ia.py
"""
import datetime as dt
import io
import json
import warnings

import openpyxl

from common import COUNTIES, PROC, RAW, SK, SNAME, ST_ID, cached, write_json

if ST_ID != "ia":
    raise SystemExit("This layer reads Iowa Department of Education files. Run it with D4TP_STATE=ia.")

warnings.filterwarnings("ignore", message="Cannot parse header or footer")

MEDIA = "https://educate.iowa.gov/media/{}/download?inline"
TESTS = {2019: 5334, 2021: 5641, 2022: 5790, 2023: 8748, 2024: 10529, 2025: 11701}      # spring year -> media id
ABSENT = {2017: 11848, 2018: 11849, 2019: 11850, 2020: 11851, 2021: 11852, 2022: 11853, 2023: 11854, 2024: 11855,
          2025: 11856}
ABSENT_SKIP = {2020}
SUBJ = {"grade3_ela_proficient": "ELA", "grade3_math_proficient": "Math"}
TODAY = dt.date.today().isoformat()


def label(y):
    return f"{y - 1}-{y}"


def cname(n):
    return "".join(c for c in str(n).upper().replace("SAINT ", "ST ") if c.isalnum())


GEO = json.loads((PROC / "geo.json").read_text())
BYNAME = {cname(v["name"].replace(" County", "")): k for k, v in GEO["counties"].items()}
assert sorted(BYNAME.values()) == COUNTIES


def sheet_rows(name, mid, sheet=None, first="County"):
    body = cached(RAW / "iowa_doe" / f"{name}.xlsx", MEDIA.format(mid), timeout=300)
    wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    rows = list(wb[sheet or wb.sheetnames[0]].iter_rows(values_only=True))
    hi = next(i for i, r in enumerate(rows) if r and r[0] == first)
    head = [str(h).strip() if h is not None else "" for h in rows[hi]]
    return [dict(zip(head, r)) for r in rows[hi + 1:] if any(c not in (None, "") for c in r)]


def num(x):
    return float(x) if isinstance(x, (int, float)) else None


tests = {m: {} for m in SUBJ}          # mid -> year -> county -> [proficient, tested, districts]
pub = {m: {} for m in list(SUBJ) + ["chronic_absent_rate"]}
left = {}
for y, mid_ in TESTS.items():
    for m, sh in SUBJ.items():
        rows = sheet_rows(f"isasp_{y}", mid_, sh)
        t = {f: [0.0, 0.0, 0] for f in COUNTIES}
        out = {"small N": 0, "state only": 0}
        st = [r for r in rows if str(r.get("District Name") or "").strip() == "State"]
        assert len(st) == 1, (y, m)
        pub[m][y] = st[0]["Grade 3 Proficient"] / st[0]["Grade 3 Total Tested"] * 100
        for r in rows:
            if r is st[0]:
                continue
            p, n = num(r["Grade 3 Proficient"]), num(r["Grade 3 Total Tested"])
            if str(r.get("District #") or "").strip() == "9098":
                out["state only"] += 1
                continue
            f = BYNAME[cname(r["County Name"])]
            if p is None or n is None:
                assert r["Grade 3 Total Tested"] == "small N", (y, m, r)
                out["small N"] += 1
                continue
            t[f][0] += p
            t[f][1] += n
            t[f][2] += 1
        tests[m][y] = t
        left[(m, y)] = out

absent = {}
for y, mid_ in ABSENT.items():
    if y in ABSENT_SKIP:
        continue
    rows = sheet_rows(f"absent_{y}", mid_, first="County Code")
    a = {f: [0.0, 0.0, 0] for f in COUNTIES}
    out = {"charter organization": 0, "no value": 0}
    for r in rows:
        if r["District Name"] == "State Total":
            pub["chronic_absent_rate"][y] = r["Number of Chronically Absent Students (Grades K-12)"] / \
                r["Number of Enrolled Students (Grades K-12)"] * 100
            continue
        if 8000 <= int(r["District Code"]) < 9000:      # independent charter organizations (8100, 8200, ...)
            out["charter organization"] += 1
            continue
        c, n = num(r["Number of Chronically Absent Students (Grades K-12)"]), num(r["Number of Enrolled Students (Grades K-12)"])
        if c is None or not n:
            out["no value"] += 1
            continue
        f = BYNAME[cname(r["County Name"])]
        a[f][0] += c
        a[f][1] += n
        a[f][2] += 1
    absent[y] = a
    left[("chronic_absent_rate", y)] = out
    print(f"{label(y)} chronic absence: {sum(v[2] for v in a.values())} districts; left out {out}")
for (m, y), v in sorted(left.items()):
    if m in SUBJ:
        print(f"{label(y)} {m}: left out {v}")


def series_of(by_year, f=None):
    out = []
    for y in sorted(by_year):
        agg = by_year[y]
        nm, den = (sum(v[0] for v in agg.values()), sum(v[1] for v in agg.values())) if f is None else agg[f][:2]
        out.append([label(y), nm / den * 100 if den else None])
    return out


def cell(s):
    have = [(p, v) for p, v in s if v is not None]
    last_p = s[-1][0]
    if not have or have[-1][0] != last_p:
        return {"latest": None, "period": last_p, "series": s, "moe": None, "flag": "missing"}
    return {"latest": have[-1][1], "period": last_p, "series": s, "moe": None, "flag": None}


SRC = "Iowa Department of Education, Education Statistics (district files)"
LT, LA = label(max(TESTS)), label(max(ABSENT))
TVINT = f"spring {', '.join(str(y) for y in TESTS)} ISASP district files (no test in 2020); pulled {TODAY}"
AVINT = f"school years {label(min(ABSENT))} to {LA} (2019-2020 left out); pulled {TODAY}"
TEST_NOTE = ("Share of tested third graders who scored proficient on the Iowa Statewide Assessment of Student Progress "
             "(ISASP) {subj} test, including students who took the alternate test. There was no test in spring 2020. "
             "From spring 2022 the Department leaves out English learners in their first or second year in U.S. "
             "schools, and spring 2021 leaves out students tested remotely, so those years are not fully comparable "
             "with earlier ones. County figures add up the districts the Department places in the county (by the "
             "location of the district office). Districts with fewer than 10 students tested are not reported and are "
             "left out. The " + SNAME + " figure is built the same way from the same districts; the Department's own "
             "statewide figure, which also counts students reported only at the state level, was {pub:.1f}% in "
             + LT + ". Iowa replaced ISASP with a new test, Iowa LEAD, in spring 2026, with new achievement levels; "
             "district results were not yet published when this page was built.")
METRICS = {
    "grade3_ela_proficient": {
        "label": "Third graders proficient or above in English language arts (state test)", "theme": "people",
        "unit": "pct", "decimals": 1, "better": "higher", "source": SRC, "vintage": TVINT,
        "period_label": f"{LT} school year",
        "note": TEST_NOTE.format(subj="English language arts", pub=pub["grade3_ela_proficient"][max(TESTS)])},
    "grade3_math_proficient": {
        "label": "Third graders proficient in math (proficient or above on the state math test)", "theme": "education",
        "unit": "pct", "decimals": 1, "better": "higher", "source": SRC, "vintage": TVINT,
        "period_label": f"{LT} school year",
        "note": TEST_NOTE.format(subj="math", pub=pub["grade3_math_proficient"][max(TESTS)])},
    "chronic_absent_rate": {
        "label": "Students chronically absent (missed 10% or more of school)", "theme": "education",
        "unit": "pct", "decimals": 1, "better": "lower", "source": SRC, "vintage": AVINT,
        "period_label": f"{LA} school year",
        "note": ("Share of K-12 students in public school districts who were chronically absent, as the Department "
                 "counts it (missing 10% or more of school days, for any reason, excused or not). Students enrolled "
                 "in a district for at least 10 days count. County figures add up the districts the Department places "
                 "in the county (by the location of the district office). Independent charter school organizations "
                 "are left out. A student who moved between districts can count in each, so the " + SNAME + " figure, "
                 "built the same way from the same districts, can differ from the Department's own statewide figure, "
                 f"which was {pub['chronic_absent_rate'][max(ABSENT)]:.1f}% in {LA}. 2019-2020 is left out because "
                 "school buildings closed in March 2020.")},
}

counties = {f: {} for f in COUNTIES}
state = {}
for m in SUBJ:
    for f in COUNTIES:
        counties[f][m] = cell(series_of(tests[m], f))
    state[m] = cell(series_of(tests[m]))
for f in COUNTIES:
    counties[f]["chronic_absent_rate"] = cell(series_of(absent, f))
state["chronic_absent_rate"] = cell(series_of(absent))

publ = {m: {label(y): v for y, v in d.items()} for m, d in pub.items()}
lout = {m: {label(y): v for (mm, y), v in left.items() if mm == m} for m in pub}
write_json("reading.json", {"metrics": {"grade3_ela_proficient": METRICS["grade3_ela_proficient"]},
                            "counties": {f: {"grade3_ela_proficient": c["grade3_ela_proficient"]} for f, c in counties.items()},
                            SK: {"grade3_ela_proficient": state["grade3_ela_proficient"]},
                            "extras": {"department_state_published": publ["grade3_ela_proficient"],
                                       "districts_left_out": lout["grade3_ela_proficient"]}})
K = ("grade3_math_proficient", "chronic_absent_rate")
write_json("schools.json", {"metrics": {k: METRICS[k] for k in K},
                            "counties": {f: {k: c[k] for k in K} for f, c in counties.items()},
                            SK: {k: state[k] for k in K},
                            "extras": {"department_state_published": {k: publ[k] for k in K},
                                       "districts_left_out": {k: lout[k] for k in K}}})

for m in METRICS:
    print(f"\n{m}")
    for p, v in state[m]["series"]:
        print(f"  {p}: built {v:5.1f}  Department {publ[m][p]:5.1f}")
    lv = [c[m]["latest"] for c in counties.values() if c[m]["latest"] is not None]
    print(f"  latest county range {min(lv):.1f} to {max(lv):.1f}, n={len(lv)}")
