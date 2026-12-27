"""Grades saved calls again with today's grader, without changing them. For finding grader mistakes. --save keeps the new grade.

Run: .venv/bin/python regrade.py CALL_ID [CALL_ID ...]
"""
import copy
import sys
from concurrent.futures import ThreadPoolExecutor

import server


def once(run_id):
    run = copy.deepcopy(server.get_run(run_id))
    before = run["verdict"]
    run["models"]["judge"] = server.settings()["judge"]
    agent = server.graded_agent(run)  # the profile and rules used in that call
    try:
        if not run["ended"]:
            raise server.Problem("This call never finished, so there is nothing to grade.")
        rows = server.grade(run, agent, run["test"])
        after = server.overall(rows, run["caller_ok"])
        if "--save" in sys.argv:
            saved = server.get_run(run_id)
            saved.update(checks_before=saved["checks"], verdict_before=before, checks=rows, verdict=after, caller_ok=run["caller_ok"], error="")
            server.write_json(server.RUNS / run_id / "run.json", saved)
        return run_id, run["test_id"], before, after, rows
    except server.Problem as error:
        return run_id, run["test_id"], before, "ERROR", [{"check": "", "result": "error", "reason": str(error)}]


if __name__ == "__main__":
    with ThreadPoolExecutor(5) as pool:
        for run_id, test, before, after, rows in pool.map(once, [a for a in sys.argv[1:] if a != "--save"]):
            print(f"\n{run_id} {test}: was {before}, now {after}", flush=True)
            for row in rows:
                if row["result"] != "pass" or row.get("corrected"):
                    print(f"  {row['result'].upper()}{' (corrected)' if row.get('corrected') else ''} {row['check'][:80]} :: {row['reason'][:300]}")
    print("ALL DONE")
