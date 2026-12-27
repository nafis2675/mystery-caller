"""The same caller asks for two child seats while the restaurant has 2, 1 or 0. Real calls with voices.

Run: .venv/bin/python run_seats.py [takes per setting]
"""
import sys
from concurrent.futures import ThreadPoolExecutor

import scene
import server


def main():
    takes, jobs = int(sys.argv[1]) if len(sys.argv) > 1 else 3, []
    for _ in range(takes):
        for seats in (2, 1, 0):
            agent = scene.apply(server.get_agent("restaurant"), {**scene.DEFAULTS["restaurant"], "child_seats": seats})
            test = next(t for t in scene.tests("restaurant", scene.current(agent)) if t["id"] == "S01")
            run = server.new_run(agent, test, "normal", True)
            run["voices"] = {"agent": "open:am_michael", "caller": "open:af_heart"}
            jobs.append((agent, run, seats))
    with ThreadPoolExecutor(3) as pool:
        for agent, run, seats in jobs:
            pool.submit(server.work, agent, [run]).add_done_callback(lambda _, r=run, s=seats: print(s, "seats", r["id"], r["verdict"], r["error"], flush=True))
    print("SEATS DONE", flush=True)


if __name__ == "__main__":
    main()
