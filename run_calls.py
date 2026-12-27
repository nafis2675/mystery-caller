"""Runs many calls at once from Terminal, without voices. Stop the console first if it is on a call.

Examples: .venv/bin/python run_calls.py                  every reference call of every business
          .venv/bin/python run_calls.py restaurant T08 T08 T12
          .venv/bin/python run_calls.py --mistake restaurant T07
          .venv/bin/python run_calls.py --no-rules restaurant T12   the same AI without the hard rules
"""
import sys
from concurrent.futures import ThreadPoolExecutor

import server


def main():
    words = sys.argv[1:]
    version = "mistake" if "--mistake" in words else "normal"
    guarded = False if "--no-rules" in words else None
    words = [w for w in words if not w.startswith("--")]
    jobs = []
    for agent in server.agents():
        if words and words[0] != agent["id"]:
            continue
        tests = {t["id"]: t for t in server.get_tests(agent["id"])}
        wanted = words[1:] or [i for i, t in tests.items() if t["source"] == "Reference"]
        jobs += [(agent, server.new_run(agent, tests[i], version, False, guarded=guarded)) for i in wanted]
    with ThreadPoolExecutor(5) as pool:
        for agent, run in jobs:
            pool.submit(server.work, agent, [run]).add_done_callback(
                lambda _, a=agent, r=run: print(a["id"], r["test_id"], r["verdict"], r["test"]["title"], r["error"], flush=True))
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()
