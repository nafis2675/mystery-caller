"""Plays saved calls through today's code rules. Shows lines that were spoken and would now be stopped. No network."""
import json
import sys
from pathlib import Path

import guard

here = Path(__file__).parent
agents = {a["id"]: a for a in json.loads((here / "starter_agents.json").read_text(encoding="utf-8"))}
runs = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "data" / "runs"
since = sys.argv[2] if len(sys.argv) > 2 else ""
lines = calls = stopped = 0
for file in sorted(runs.glob("*/run.json")) or sorted(runs.glob("*.json")):
    run = json.loads(file.read_text(encoding="utf-8"))
    role = agents.get(run.get("agent_id"))
    if not role or run["started"] < since or not run.get("guard"):
        continue
    calls += 1
    today, passed = run["test"].get("day") or run["started"][:10], run.get("verdict")
    for i, turn in enumerate(run["turns"]):
        if turn["who"] != "agent":
            continue
        lines += 1
        actions, before = turn.get("actions") or [], run["turns"][:i]
        why = "" if any(a["do"] == "CANCEL" and a["answer"].startswith("DONE") for a in actions) else guard.check_reply(turn["text"], before, actions, role["desk"], role.get("rules"), today, run.get("records") or [])
        for a in actions:
            if a["do"] in ("BOOK", "CHANGE") and a["answer"].startswith("DONE"):
                state = {"turns": before, "records": run.get("records_before") or []}
                got = guard.check_command(a["do"], a["with"], state, [], role.get("rules"), role["desk"], today)[0]
                why = why or (got and f"{a['do']} {json.dumps(a['with'], ensure_ascii=False)}: {got}")
        if why:
            stopped += 1
            print(f"{file.parent.name if file.name == 'run.json' else file.stem} [{passed}] {run['test'].get('id')} #{i}\n   caller: {before[-1]['text'][:170] if before else ''}\n   AI: {turn['text'][:260]}\n   WHY: {why[:210]}")
print(f"{calls} calls, {lines} lines, {stopped} would be stopped")
