"""The full test on a frozen version: every T test of every business, rules off and on, without voices.

Run: caffeinate -i .venv/bin/python full_test.py 3
It can be stopped and started again: finished calls are kept in data/full-test/results.json.
It stops by itself if a code file, a role or a test changes, because then the score would mix two versions.
"""
import hashlib
import json
import sys
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import server

HERE = Path(__file__).parent
CODE = ("features.py", "server.py", "guard.py", "japanese_booking.py", "japanese_change.py", "japanese_dental.py", "cancellation.py", "desk.py", "said.py", "saved_details.py", "scene.py", "full_test.py",
        "reference_profiles.json", "starter_agents.json")
OUT = server.DATA / "full-test"
LOCK = threading.Lock()
FINISHED = {"PASS", "FAIL", "REVIEW"}


def version():
    paths = [HERE / name for name in CODE]
    paths.extend(sorted((HERE / "profiles").glob("*.md")))
    paths.extend(server.DATA / name for name in ("agents.json", "settings.json"))
    paths.extend(sorted((server.DATA / "tests").glob("*.json")))
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        try:
            digest.update(b"\0" + path.read_bytes())
        except FileNotFoundError:
            digest.update(b"\xff")
        digest.update(b"\0")
    return digest.hexdigest()[:12]


def table(rows):
    lines = []
    for role in ("restaurant", "dental", "company", ""):
        for guarded in (False, True):
            mine = [r for r in rows.values() if r["rules"] == guarded and (not role or r["role"] == role)]
            lost = sum(r["verdict"] not in FINISHED for r in mine)  # shown apart, never counted as "not pass"
            count = defaultdict(int)
            for r in mine:
                count[r["verdict"]] += 1
            lines.append(f"{role or 'all':<11} rules {'on ' if guarded else 'off'}  pass {count['PASS']:>3} of {len(mine) - lost:>3}   fail {count['FAIL']:>3}   review {count['REVIEW']:>3}" + f"   no verdict {lost:>3}" * bool(lost))
    return "\n".join(lines)


def main():
    times = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    if times < 1:
        raise SystemExit("Repeat count must be at least one.")
    server.agents()  # Initialize default profiles before freezing the input files.
    frozen = version()
    cases = [(agent, test) for agent in server.agents() for test in server.get_tests(agent["id"])
             if test["id"].startswith("T")]
    if not cases:
        raise SystemExit("No T tests are available.")
    if version() != frozen:
        print("STOPPED: a file changed", flush=True)
        return
    OUT.mkdir(exist_ok=True)
    file = OUT / "results.json"
    old = json.loads(file.read_text()) if file.exists() else {}
    if old and old["version"] != frozen:
        file.rename(OUT / f"results-{old['version']}.json")
        old = {}
    rows = old.get("rows", {})
    jobs = [(agent, test, guarded, n) for n in range(times) for guarded in (False, True) for agent, test in cases]

    def key(job):
        agent, test, guarded, n = job
        return f"{agent['id']} {test['id']} {guarded} {n}"

    todo = [job for job in jobs if rows.get(key(job), {}).get("verdict") not in FINISHED]
    changed = threading.Event()

    def still_frozen():
        if version() != frozen:
            changed.set()
        return not changed.is_set()

    print(f"version {frozen}, {len(todo)} calls to go", flush=True)

    def one(job):
        agent, test, guarded, n = job
        run = None
        for _ in range(3):  # the free service is sometimes busy
            if not still_frozen():
                return
            if not (run and run.get("ended")):  # a finished call without a verdict is only graded again
                run = server.new_run(agent, test, "normal", False, guarded=guarded)
            server.work(agent, [run])
            if run["verdict"] in FINISHED:
                break
        with LOCK:
            if not still_frozen():
                return
            rows[key(job)] = {"role": agent["id"], "test": test["id"], "title": test["title"], "source": test["source"], "rules": guarded, "n": n,
                              "verdict": run["verdict"], "run": run["id"]}
            server.write_json(file, {"version": frozen, "rows": rows})
            print(len(rows), agent["id"], test["id"], "on " if guarded else "off", run["verdict"], flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one, todo))
    if not still_frozen():
        print("STOPPED: a file changed", flush=True)
        return
    chosen = {key(job): rows[key(job)] for job in jobs if key(job) in rows}
    incomplete = sum(row["verdict"] not in FINISHED for row in chosen.values()) + len(jobs) - len(chosen)
    if incomplete:
        print(f"{table(chosen)}\nINCOMPLETE: {incomplete} calls need a retry", flush=True)
        return
    score = table(chosen)
    (OUT / "score.txt").write_text(f"version {frozen}\n{score}\n")
    print(score + "\nFULL TEST DONE", flush=True)


if __name__ == "__main__":
    main()
