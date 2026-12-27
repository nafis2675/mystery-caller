"""Real calls with changed settings, without voices. The saved roles are not changed.

Run: .venv/bin/python run_scenarios.py [restaurant|dental|company]
"""
import sys
from concurrent.futures import ThreadPoolExecutor

import scene
import server

SETUPS = [
    ("restaurant", {}, "S01 S02 S05 S06 S07"),
    ("restaurant", {"child_seats": 0, "allergy": "menu", "max_people": 4, "same_day_fee": 0, "seven": "full", "parking": 6, "pets": "no"}, "S01 S02 S03 S04 S05 S06 S07"),
    ("restaurant", {"child_seats": 1, "allergy": "refuse", "same_day_fee": 1500, "pets": "yes"}, "S01 S02 S04 S07"),
    ("dental", {"new_patients": "no", "today": "none", "english": "none"}, "S01 S02 S03"),
    ("dental", {"today": "one", "english": "dentist"}, "S01 S02 S03"),
    ("company", {}, "S01 S02 S03"),
    ("company", {"return_days": 30, "opened": "yes", "express": "yes", "accounts": "away"}, "S01 S02 S03"),
    ("company", {"return_days": 0, "express": "no"}, "S01 S02"),
]


def main():
    jobs = []
    for role, change, names in SETUPS:
        if len(sys.argv) > 1 and role not in sys.argv[1:]:
            continue
        agent = scene.apply(server.get_agent(role), {**scene.DEFAULTS[role], **change})
        for test in scene.tests(role, scene.current(agent)):
            if test["id"] in names.split():
                jobs.append((agent, server.new_run(agent, test, "normal", False)))
    with ThreadPoolExecutor(5) as pool:
        for agent, run in jobs:
            pool.submit(server.work, agent, [run]).add_done_callback(
                lambda _, a=agent, r=run: print(a["id"], r["test_id"], r["verdict"], r["test"]["title"], "|", scene.label(a) or "original", r["error"], flush=True))
    print("SCENARIOS DONE", flush=True)


if __name__ == "__main__":
    main()
