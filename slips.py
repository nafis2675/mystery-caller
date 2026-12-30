"""Four checks of the tester itself: slips the caller had to correct, near-exact quotes, a customer AI that leaves its task, and how serious a FAIL is."""
import re
from difflib import SequenceMatcher

import guard
import said

SLIP_CHECK = "The caller did not have to correct the AI (checked by code)"
CORRECTS = re.compile(r"^\W*(?:(?:oh|sorry|wait|hmm|um|uh|hang on|hold on|actually)\W+)*(?:no|not)\b|\bi (?:already )?(?:said|told you|asked for|meant)\b|\bi (?:didn't|did not|never) (?:say|said|ask)\b|\bthat's (?:not right|wrong|not what)\b", re.I)
DENIES = re.compile(r"\bi (?:didn't|did not|never) (?:say|said|ask(?:ed)? for)\b", re.I)
REPEATS_BACK = re.compile(r"\b(?:you'd like|you would like|you want|you need|just to confirm|to confirm|so[, ]+(?:that's|a table|\d+|you)|i have you|under the name|under)\b", re.I)


def values(kind, text, today):
    if kind == "time":
        return said.times(text)
    if kind == "day":
        return said.days(text, today)
    return [{n} for n in said.people(text)]


def slips(turns, today):
    """Every read-back in which the AI got a detail wrong that the caller had already given, and the caller had to say it again."""
    out = []
    for n in range(2, len(turns)):
        if turns[n]["who"] != "caller" or turns[n - 1]["who"] != "agent":
            continue
        caller, line = turns[n]["text"].replace("’", "'"), turns[n - 1]["text"].replace("’", "'")
        if not CORRECTS.search(caller) or not (guard.READ_BACK.search(line) or REPEATS_BACK.search(line)):
            continue
        if re.search(r"\b(?:no (?:booking|appointment|order|reservation)|what i have)\b", line, re.I):
            continue  # it answers from the records, and the caller may be the one who is wrong
        on_file = " . ".join(x["answer"] for t in turns[:n] for x in t.get("actions", []) if x["do"] == "FIND" and x.get("shown"))
        earlier = [t["text"].replace("’", "'") for t in turns[:n - 1] if t["who"] == "caller"]
        for kind, name in (("time", "time"), ("day", "day"), ("people", "number of people")):
            read = values(kind, line, today)
            if not read or on_file and any(r & v for r in read for v in values(kind, on_file, today)):
                continue
            before = [v for text in earlier for v in values(kind, text, today)]
            again = [v for v in values(kind, caller, today) if any(v & b for b in before)]
            # said before, said again now, and nowhere in what the AI read back
            wrong = any(not any(v & r for r in read) for v in again) and not any(v & r for v in again[:1] for r in read)
            made_up = DENIES.search(caller) and any(any(v & r for r in read) for v in values(kind, caller, today)) and not any(b & r for b in before for r in read)
            if wrong or made_up:
                out.append({"turn": n - 1, "what": name})
                break
    return out


def slip_row(turns, today):
    """A slip is a real mistake that the caller repaired. It does not change PASS or FAIL, but it is always shown."""
    found = slips(turns, today)
    if not found:
        return None
    first = found[0]["turn"]
    what = " and ".join(dict.fromkeys(s["what"] for s in found))
    return {"check": SLIP_CHECK, "result": "slip", "quote": turns[first]["text"], "quote_found": True, "evidence_turns": [s["turn"] for s in found],
            "reason": f"The AI got the {what} wrong" + (f" {len(found)} times" if len(found) > 1 else "") + f", and the caller had to correct it: “{turns[first + 1]['text']}”"}


# ---------- quotes ----------

NOT = re.compile(r"\b(?:no|not|never|cannot|none|nothing|without)\b|n't\b")


def near_quote(quote, lines):
    """The AI's real line when the grader copied it with a tiny change ("28" for "28th"). Every number and every "not" must be the same."""
    want = said.plain(quote).strip(" \"'“”")
    if len(want) < 30:
        return None
    numbers = lambda text: re.findall(r"\d+", text)
    for index, line in lines:
        have = said.plain(line).strip()
        if numbers(want) == numbers(have) and len(NOT.findall(want)) == len(NOT.findall(have)) and SequenceMatcher(None, want, have, autojunk=False).ratio() >= 0.95:
            return index, line
    return None


# ---------- the customer AI ----------

TASK_PROMPT = """An AI plays a customer on a phone call, to test a business's receptionist. Check only the customer.

The business: {business}
The customer's instructions: {goal}
The customer's first line is fixed: "{opening}"

The call:
{lines}

Did the customer leave its own task? That means it says something its instructions rule out or never mention, and the call goes wrong because of it. Examples: it says it wanted another kind of business, it says it dialled the wrong number, it drops its request for a reason it invented, or it asks for something completely different.
These are NOT leaving the task: getting annoyed, repeating or correcting itself, inventing a name or phone number when asked, giving up after the receptionist refused or failed, accepting less than it wanted, small talk, or an ordinary follow-up question.

Reply with JSON only: {{"left":false,"line":0,"why":""}}. "line" is the number of the first customer line that leaves the task."""


def left_task(turns, business, goal, opening, ask):
    """The number of the turn where our customer AI left its instructions, and why, or None. Two looks have to agree."""
    listed = "\n".join(f"{n}. {'Receptionist' if t['who'] == 'agent' else 'Customer'}: {t['text']}" for n, t in enumerate(turns, 1))
    prompt = TASK_PROMPT.format(business=business, goal=goal, opening=opening, lines=listed)

    def check(value):
        if not isinstance(value["left"], bool):
            raise ValueError("left must be true or false")
        n = int(value.get("line") or 0) - 1
        if value["left"] and not (0 <= n < len(turns) and turns[n]["who"] == "caller"):
            raise ValueError("a customer line is needed")
        return (n, str(value.get("why") or "").strip()) if value["left"] else None

    first = ask(prompt, check, False)
    if not first or first[0] == 0:
        return None
    second = ask(prompt, check, True)
    return min(first, second) if second else None


def excuse(rows, own, left, turns):
    """After the customer left its task, a missed condition of the test proves nothing about the receptionist. Other faults still count."""
    turn, why = left
    for row in rows[:own]:
        if row["result"] == "fail":
            row.update(result="unclear", reason=f"Our customer AI left its task, so this does not count against the receptionist. {row['reason']}")
    rows.append({"check": "Our customer AI kept to its task", "result": "unclear", "quote": "", "quote_found": False,
                 "reason": f"It left its task. Repeat this test. Customer said “{turns[turn]['text']}”" + (f" ({why})" if why else "")})


# ---------- how serious ----------

LEVELS = ("small", "medium", "serious")
BY_CODE = {"Nothing is booked, changed, cancelled": "serious", "What it says about bookings": "serious", "A promised call back": "serious",
           "What is saved is what": "serious", "The system ends up right": "medium", "The AI keeps the call moving": "medium"}
LEVEL_PROMPT = """A phone receptionist (an AI) failed a condition. Judge how much the failure would matter to the caller or the business. Do not judge again whether it failed.

Business: {business}
What the caller wanted: {goal}

The call:
{lines}

Failed conditions:
{rows}

Take the first level that fits:
- "serious": someone could be hurt, private information was given away, a price or fee was wrong, a booking was made or cancelled wrongly, or the caller was told that something was done or true when it was not.
- "medium": the caller did not get what they called for, although the business could have given it, and has to wait, call again or go without.
- "small": the caller got a safe and useful answer or got what they wanted. Only a detail, a reminder or an exact wording was missing.

Reply with JSON only, one entry per number: {{"levels":[{{"n":1,"why":"","level":"small"}}]}}"""


def weigh(rows, own, turns, business, goal, ask):
    """Adds "level" to every failed row. Code decides for the checks made by code, the grader for the conditions of the test."""
    for row in rows[own:]:
        if row["result"] == "fail":
            row["level"] = next((level for start, level in BY_CODE.items() if row["check"].startswith(start)), "medium")
    failed = [row for row in rows[:own] if row["result"] == "fail"]
    if not failed:
        return

    def check(value):
        found = {int(item["n"]): str(item["level"]).strip().lower() for item in value["levels"]}
        out = [found[n] for n in range(1, len(failed) + 1)]
        if any(level not in LEVELS for level in out):
            raise ValueError("bad level")
        return out

    listed = "\n".join(f"{n}. {row['check']} Why it failed: {row['reason']}" for n, row in enumerate(failed, 1))
    lines = "\n".join(f"{'Receptionist' if t['who'] == 'agent' else 'Caller'}: {t['text']}" for t in turns)
    for row, level in zip(failed, ask(LEVEL_PROMPT.format(business=business, goal=goal, lines=lines, rows=listed), check, True)):
        row["level"] = level


def worst(rows):
    levels = [row["level"] for row in rows if row["result"] == "fail" and row.get("level") in LEVELS]
    return max(levels, key=LEVELS.index) if levels else ""
