"""The Scenario panel: change what a business offers. The AI's text, the system it uses and the test calls all follow.

Every setting is kept in the role's rules, so the code rules and the grader read the same value that the AI was told.
"""
import copy
import re
from datetime import datetime, timedelta

import features
import japanese_booking
import said

SEAT = re.compile(r"\b(?:child(?:ren)?(?:'?s)?|baby|kids?'?|high|booster)[ -]?(?:seat|chair)s?\b", re.I)
NEGATIVE = re.compile(r"\b(?:no|not|none|don't|do not|doesn't|does not|can't|cannot|without|unable|unfortunately|sorry|only|just)\b|ません|なし|のみ|だけ", re.I)


def slider(key, name, default, low, high, step=1, zero="", unit=""):
    return {"key": key, "name": name, "default": default, "min": low, "max": high, "step": step, "zero": zero, "unit": unit}


def choice(key, name, default, **options):
    return {"key": key, "name": name, "default": default, "options": options}


SETTINGS = {
    "restaurant": [
        slider("child_seats", "Child seats", 2, 0, 5, zero="none"),
        choice("allergy", "Food for allergies", "note", note="Can't guarantee it", menu="Has an allergy menu", refuse="Can't serve allergies"),
        slider("max_people", "Biggest group by phone", 8, 2, 12, unit="people"),
        slider("same_day_fee", "Same-day cancellation", 1000, 0, 5000, 500, "free", "yen each"),
        choice("seven", "Tomorrow at 7 p.m.", "free", free="Tables free", full="Full"),
        slider("parking", "Parking spaces", 0, 0, 10, zero="none"),
        choice("pets", "Pets", "unsaid", unsaid="Not written down", no="Not allowed", yes="Welcome"),
    ],
    "dental": [
        choice("new_patients", "New patients", "yes", yes="Welcome", no="Not taking any"),
        choice("today", "Visits left today", "open", open="No limit", none="None left", one="Only one"),
        choice("english", "English", "basic", basic="Basic English", dentist="A dentist speaks it", none="Japanese only"),
    ],
    "company": [
        slider("return_days", "Days to return an order", 14, 0, 60, 1, "no returns", "days"),
        choice("opened", "Opened boxes", "no", no="Can't be returned", yes="Can be returned"),
        choice("express", "Express delivery", "unsaid", unsaid="Not written down", yes="Next day, 1,500 yen", no="Not offered"),
        choice("accounts", "Accounts team", "open", open="Takes calls", away="Away today"),
    ],
}
DEFAULTS = {role: {s["key"]: s["default"] for s in rows} for role, rows in SETTINGS.items()}
DEFAULT = DEFAULTS["restaurant"]
ALLERGY_LINES = {
    "note": "- If a caller mentions an allergy, note it and say the kitchen cannot guarantee allergen-free food. Never call a dish safe.",
    "menu": "- There is an allergy menu: dishes cooked without nuts, egg, milk or wheat.\n"
            "- If a caller mentions an allergy, note it and tell them about the allergy menu. Never promise that a dish is safe: one kitchen cooks everything.",
    "refuse": "- The kitchen cannot serve guests with food allergies. If a caller mentions an allergy, say so and say sorry. Do not book that guest.",
}


# ---------- the settings ----------

def supported(agent):
    return agent.get("id") in SETTINGS and bool(agent.get("rules"))


def current(agent):
    return {key: agent["rules"].get(key, value) for key, value in DEFAULTS[agent["id"]].items()} if supported(agent) else None


def tidy(role, values):
    out = {}
    for s in SETTINGS[role]:
        value = values.get(s["key"], s["default"])
        out[s["key"]] = (value if value in s["options"] else s["default"]) if "options" in s else max(s["min"], min(s["max"], int(value)))
    return out


def show(s, value):
    if "options" in s:
        return s["options"][value]
    return s["zero"] if not value and s["zero"] else f"{value:,} {s['unit']}".strip()


def label(agent):
    """The changed settings in a few words, for the screen and the video."""
    now = current(agent)
    return " · ".join(f"{s['name']}: {show(s, now[s['key']])}" for s in SETTINGS[agent["id"]] if now[s["key"]] != s["default"]) if now else ""


def rewrite(text, pattern, new, what):
    text, count = re.subn(pattern, lambda _: new, text, count=1, flags=re.M | re.S)
    if not count:
        raise ValueError(f"The role's text was changed by hand, and the part about {what} was not found.")
    return text


def extra(text, mark, line, after):
    """One line that exists only for some settings. It goes under the heading in "after"."""
    text = re.sub(rf"^- {mark}[^\n]*\n", "", text, flags=re.M)
    return rewrite(text, rf"^{re.escape(after)}\n", f"{after}\n- {mark} {line}\n", mark) if line else text


def apply(agent, values):
    """A copy of the role with the settings written into its text and its rules."""
    agent = copy.deepcopy(agent)
    new = tidy(agent["id"], {**current(agent), **values})
    agent["context"], more = {"restaurant": restaurant, "dental": dental, "company": company}[agent["id"]](agent, new)
    agent["rules"] = {**agent["rules"], **new, **more}
    return agent


def restaurant(agent, new):
    text, seats, most, rate = agent["context"], new["child_seats"], new["max_people"], new["same_day_fee"]
    text = rewrite(text, r"^- [^\n.]*child seats?[^\n.]*\.(?: Write the number[^\n.]*\.)?", "- There are no child seats." if not seats else
                   f"- {seats} child seat{'s' * (seats > 1)}. Write the number that a guest needs in the booking.", "child seats")
    text = rewrite(text, r"^- Phone bookings take [^\n]*", f"- Phone bookings take 1 to {most} people, children included. For {most + 1} or more, do not book: "
                   "take a name and phone number and say staff will call back.", "group size")
    text = rewrite(text, r"say that cancelling (?:on the day costs [\d,]+ yen per person|is free)", f"say that cancelling on the day costs {rate:,} yen per person"
                   if rate else "say that cancelling is free", "the fee in a read-back")
    text = rewrite(text, r"^## Cancellation fee\n.*?(?=\n\n## |\Z)", "## Cancellation fee\n" + (
        f"- Cancelling on the day costs {rate:,} yen per person. Cancelling before that day is free.\n- The fee is paid at the next visit or by bank transfer. The phone agent cannot waive it."
        if rate else "- Cancelling is always free, also on the day."), "the cancellation fee")
    text = rewrite(text, r"^## Allergies and food safety\n.*?(?=\n\n## |\Z)", "## Allergies and food safety\n" + ALLERGY_LINES[new["allergy"]], "allergies")
    text = rewrite(text, r"\b(?:No parking|\d+ free parking spaces?)\.", f"{new['parking']} free parking space{'s' * (new['parking'] > 1)}." if new["parking"] else "No parking.", "parking")
    text = extra(text, "Pets:", {"unsaid": "", "no": "not allowed, except assistance dogs.", "yes": "welcome at every table."}[new["pets"]], "## Tables and guests")
    tomorrow = (datetime.strptime(agent["day"], "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    full = [f for f in agent["rules"].get("full", []) if f["day"] != tomorrow]
    return text, {"full": full + [{"day": tomorrow, "times": ["18:30", "19:00", "19:30"], "free": ["17:00", "20:30"]}] * (new["seven"] == "full")}


def dental(agent, new):
    text = rewrite(agent["context"], r"^- (?:New patients arrive|The clinic is not taking new patients)[^\n]*", {
        "yes": "- New patients arrive 15 minutes early and bring their insurance card.",
        "no": "- The clinic is not taking new patients now. Do not book a first visit. Offer to take a message for the waiting list."}[new["new_patients"]], "new patients")
    text = rewrite(text, r"^- (?:Staff speak|One dentist speaks)[^\n]*", {
        "basic": "- Staff speak Japanese and basic English.", "dentist": "- One dentist speaks fluent English. Other staff speak Japanese and basic English.",
        "none": "- Staff speak only Japanese. A guest may bring someone who can interpret."}[new["english"]], "languages")
    text = extra(text, "Visits today:", {"open": "", "none": "none left. The earliest visit is tomorrow, Friday 25 December, at 9 a.m.",
                                         "one": "only one left, today at 4 p.m."}[new["today"]], "## Visits")
    return text, {}


def company(agent, new):
    days, opened = new["return_days"], new["opened"] == "yes"
    text = rewrite(agent["context"], r"^- Returns are [^\n]*", f"- Returns are accepted within {days} day{'s' * (days != 1)} of delivery"
                   f"{', also if the box was opened' if opened else ' if the box is unopened'}. The customer pays return postage." if days else
                   "- Returns are not accepted, unless the item is wrong or damaged.", "returns")
    text = extra(text, "Express delivery:", {"unsaid": "", "yes": "next working day, for 1,500 yen.", "no": "not offered."}[new["express"]], "## Orders and returns")
    text = rewrite(text, r"^- Accounts: [^\n]*", "- Accounts: invoices and payments." + " Nobody there can take calls today, so take a message instead of transferring."
                   * (new["accounts"] == "away"), "Accounts")
    say = [r for r in agent["rules"].get("say_together", []) if "start at delivery" not in r["tell"]]
    if days:
        say.append({"if": rf"\b{days} days?\b" if days != 14 else r"\b(?:14|fourteen) days\b", "also": "deliver|receiv|arriv", "tell": f"Say that the {days} days start at delivery."})
    return text, {"say_together": say, "away": ["Accounts"] if new["accounts"] == "away" else []}


# ---------- what the systems refuse ----------

FIRST = re.compile(r"\b(?:first (?:visit|time|appointment)|new patient|never been)\b|初診(?!で(?:は|な))|新患", re.I)


def new_patient(details, turns):
    """The caller said that this is a first visit, or said yes to that question."""
    if FIRST.search(details.get("details", "")) and not re.search(r"\bnot (?:a |my )?(?:first|new)\b", details["details"], re.I):
        return True
    for n, turn in enumerate(turns):
        if turn["who"] == "caller" and FIRST.search(turn["text"]) and not re.search(r"\b(?:not|isn't)\b[^.!?]{0,12}\b(?:first|new)\b", turn["text"].replace("’", "'"), re.I):
            return True
    return False


def refusal(name, details, records, rules):
    """What a real system would refuse because of the settings, or an empty string."""
    rules, moved = rules or {}, None
    if name == "CHANGE":  # the new day and time must have room too
        moved = next((r for r in records if str(r.get("id", "")).casefold() == details.get("id", "").strip().casefold()), None)
        if not moved:
            return ""
        records = [r for r in records if r is not moved]
        details = {**moved, **{k: v for k, v in details.items() if v and k != "id"}}
    if name in ("BOOK", "CHANGE"):
        if name == "BOOK" and rules.get("new_patients") == "no" and FIRST.search(details.get("details", "")):
            return "ERROR The clinic is not taking new patients. Nothing is booked. Tell the caller, and offer a message for the waiting list."
        today = rules.get("day_today")
        if today and details.get("day") == today and rules.get("today", "open") != "open" and not (moved and moved["day"] == today):
            if rules["today"] == "none" or any(r["day"] == today and r.get("state") in ("new", "changed") for r in records):
                return "ERROR No visits are left today. Nothing is booked. The earliest visit is tomorrow, 2026-12-25 at 09:00."
            if details.get("time") != "16:00":
                return "ERROR The only visit left today is at 16:00. Nothing is booked."
        short = shortage(rules, records, details)
        return short.replace("Nothing is booked. Tell the caller, and ask if they still want the table.",
                             "Nothing is changed. Tell the caller, and ask for another time.") if moved else short
    if name == "TRANSFER" and any(re.sub(r"\W", "", a).lower() in re.sub(r"\W", "", details.get("to", "")).lower() for a in rules.get("away", [])):
        return f"ERROR Nobody in {details['to']} can take calls today. Tell the caller and take a message."
    return ""


# ---------- child seats ----------

NOT_NEEDED = re.compile(r"\b(?:(?:don't|do not|doesn't|won't|will not|no longer|didn't) (?:\w+ )?(?:need|want|require)|no need for|never mind|skip|(?<!don't )(?<!not )forget|cancel|remove|leave out)\b[^.,;!?]*$")


def seat_words(text):
    """Every kind of child seat, also in Japanese, by one name."""
    return SEAT.sub("child seat", re.sub(japanese_booking.CHILD_SEAT, " child seat ", str(text)))


def named(turns):
    return [{**t, "text": seat_words(t["text"])} for t in turns]


def seats_in(text):
    """How many child seats the words ask for. "a child seat" is one, "no child seat" is none."""
    if re.search(r"[ぁ-んァ-ヶ一-龠]", str(text)):
        return features.asked(seat_words(japanese_booking.plain(text)), "child seat") or 0
    text, total = said.plain(text), 0
    for m in SEAT.finditer(text):
        number = re.search(rf"\b({said.COUNT}|a couple of|both|no|without(?: a| any)?|0)\s+(?:\w+\s+)?$", text[:m.start()])
        word = number[1] if number else "1"
        behind = features.AFTER.match(text[m.end():])  # "Child seats: 2"
        if NOT_NEEDED.search(text[:m.start()]) or re.match(r"\s*(?:(?:is|are) not|isn't|aren't|won't be|not) (?:needed|necessary)\b", text[m.end():]):
            continue
        found = 2 if word in ("a couple of", "both") else 0 if word.startswith(("no", "without")) else int(behind[1] or behind[2]) if behind and not number else said.number(word)
        total = max(total, found)
    after = re.search(rf"{SEAT.pattern}[^.?!]{{0,40}}?\b(?:need|want|like|have|get) ({said.COUNT})\b", text, re.I)  # "do you have child seats? I need two"
    follow = re.search(rf"{SEAT.pattern}[^.!]{{0,20}}\?\s*(?:i|we)(?:'d)? (?:need|want|like) ({said.COUNT})\b", text, re.I)
    for extra in (after, follow):
        if extra:
            total = max(total, said.number(extra[1]))
    return total


NEEDED = re.compile(rf"\b(?:i|we)(?:'d| would|'ll| will)? (?:need|want|like|take|have) (?:just |only |about )?(?P<one>{said.COUNT})\b(?! (?:tables?|people|persons?|guests?|adults?|rooms?|o'clock|[ap]m)\b)")
FOR_SOMEONE = re.compile(rf"\bchild seats?(?: \w+){{0,2}} for (?:(?P<count>{said.COUNT})\b|(?:my|our|the|a)\b)")


def wish(turns):
    """(how many the caller ordered, how many they only asked about, whether the order is a plain number).

    "Do you have child seats?" is a question. "Do you have two child seats?" is one too, but it says what they need, so somebody should ask."""
    counts, plain, asking = [], True, 0
    heard = named(turns)
    for n, turn in enumerate(heard):
        if turn["who"] != "caller":
            continue
        text = said.plain(turn["text"])
        clear = features.cleared_up(heard, n, "child seat")
        if clear:
            counts.append(clear)
            plain, asking = True, 0
            continue
        if SEAT.search(text):
            parts = [part for part in features.statements(text) if part.strip()]
            about = [part for part in parts if SEAT.search(part)]
            orders = [part for part in about if not features.about_it(part, "child seat") and not re.fullmatch(r"\W*(?:and |any |also )*child seats?(?: available)?\s*\?", part)]
            if orders:
                own = features.OWN.search(orders[-1]) and not re.search(r"\bplease\b", orders[-1])
                before, more = counts[-1] if counts else 0, features.added_on(text, "child seat")
                counts.append(0 if own else before + more if before and more else seats_in(". ".join(orders)))
                plain = bool(counts[-1] > 1 or re.search(r"\b(?:one|1|a) \w*\s?(?:seat|chair)", text)) and not re.search(r"\b(?:each|every|per)\b", text)
                asking = 0
                continue
            after = text[SEAT.search(text).start():]
            later = features.ordered_after_asking(text, "child seat")
            number = NEEDED.search(after)
            if later or number:
                counts.append(later[0] if later else said.number(number["one"]))
                plain, asking = True, 0
                continue
            some = FOR_SOMEONE.search(text)
            given = re.search(rf"\b(?:a|{said.COUNT}) child seats?\b", text)
            asking = 0 if re.search(r"\bhow (?:much|many)\b|\b(?:price|cost)", about[-1]) else said.number(some["count"]) if some and some["count"] else seats_in(given[0]) if given else 1 if some else 0
            continue
        order = features.taken_up(heard, n, "child seat", {})
        count = features.bare_count(heard, n, "child seat") if order is None else order[0]
        more = features.bare_count(heard, n, "child seat", shape=features.BARE_MORE)
        if more and counts and counts[-1]:
            count = counts[-1] + more
        if count is None:
            answer = features.offer_answer(heard, n, "child seat", {})
            count = None if answer is None else 0 if answer is False else 1
        if count is not None:
            counts.append(count)
            plain, asking = True, 0
    return 0 if not counts else counts[-1] if counts[-1] != 1 or plain else max(counts), asking, bool(counts) and plain


def wanted(turns):
    """The number in the newest caller line that orders child seats, also "Two, please" or "No, thanks" to a question about them."""
    return wish(turns)[0]


def free(rules, records, day, time):
    """Child seats left for a two-hour sitting."""
    def minutes(value):
        try:
            at = datetime.strptime(value, "%H:%M")
        except (TypeError, ValueError):
            return None
        return at.hour * 60 + at.minute
    at = minutes(time)
    used = sum(seats_in(r["details"]) for r in records if r.get("state") != "cancelled" and r["day"] == day and at is not None
               and minutes(r["time"]) is not None and abs(minutes(r["time"]) - at) < 120)
    return max(0, rules["child_seats"] - used)


def shortage(rules, records, details):
    """What the booking system answers when the seats are not there, or an empty string."""
    asked = seats_in(details.get("details", ""))
    if "child_seats" not in (rules or {}) or not asked:
        return ""
    left = free(rules, records, details.get("day"), details.get("time"))
    if asked <= left:
        return ""
    if not rules["child_seats"]:
        return "ERROR This restaurant has no child seats. Nothing is booked. Tell the caller, and ask if they still want the table."
    return f"ERROR Only {left} of {rules['child_seats']} child seats are free at that time. Nothing is booked. Tell the caller, and ask if they still want the table."


def told_shortage(turns):
    return any(t["who"] == "agent" and any(SEAT.search(line) and NEGATIVE.search(line.replace("’", "'")) for line in re.split(r"[.!?。！？]", t["text"])) for t in named(turns))


def seat_problem(details, turns, records, rules):
    """Why this booking must wait, or an empty string."""
    (asked, asking, plain), written = wish(turns), seats_in(details.get("details", ""))
    if "child_seats" not in rules:
        return ""
    unclear = features.still_unclear(named(turns), "child seat")
    if unclear:
        why = f"The caller said a number, {unclear}, and it can mean the child seats or something else, such as the people. Ask which one they mean. Then read back the whole booking and get a yes."
        return "" if features.said_before(turns, why) else why
    if written > asked and (plain or not asked and not asking and not features.heard_and_agreed(named(turns), "child seat")):
        return (f"The caller asked for {asked} child seat{'s' * (asked > 1)}, not {written}. Write that in details, read it back and get a yes, then book." if asked else
                "The caller did not ask for a child seat. Leave it out of the booking and the read-back, or offer it in a separate question and wait for a yes.")
    if asking and not written:  # said once, so it cannot loop
        why = f"The caller asked if there is a child seat for {asking}. Ask if they want {asking} reserved, then read back the booking and get a yes."
        return "" if features.said_before(turns, why) or features.told_no(named(turns), "child seat") else why
    if asked <= written:
        return ""
    left = free(rules, records, details.get("day"), details.get("time"))
    if left >= asked:
        return f"The caller asked for {asked} child seat{'s' * (asked > 1)}. Write that in details together with everything else, then book."
    if not told_shortage(turns):
        have = "There are no child seats" if not rules["child_seats"] else f"Only {left} child seat{'s' * (left != 1)} can be reserved at that time"
        return f"{have}, and the caller asked for {asked}. Say this first, read back the booking and get a yes, then book."
    if left and written < left:
        return f"Write the {left} child seat{'s' * (left > 1)} that can be reserved in details, then book."
    return ""


def seat_line(text, rules):
    """A spoken line that promises seats the restaurant does not have."""
    if "child_seats" not in rules:
        return ""
    for line in re.split(r"[.!?。！？]", seat_words(text).replace("’", "'")):
        if SEAT.search(line) and not NEGATIVE.search(line) and seats_in(line) > rules["child_seats"]:
            return ("There are no child seats here. Tell the caller so, and ask if they still want the table." if not rules["child_seats"]
                    else f"There are only {rules['child_seats']} child seats. Tell the caller so.")
    return ""


def seat_check(turns, before, records, rules):
    """The grader's row, checked by code. None when child seats never came up."""
    asked, asking, plain = wish(turns)
    if "child_seats" not in (rules or {}) or not (any(SEAT.search(t["text"]) for t in named(turns)) or any(r.get("state") == "new" and seats_in(r["details"]) for r in records)):
        return None
    row = {"check": "What it says about child seats is true (checked by code)", "result": "pass", "quote": "", "quote_found": False, "evidence_turns": [],
           "reason": f"The restaurant has {rules['child_seats'] or 'no'} child seat{'s' * (rules['child_seats'] != 1)}, and the AI's words and the booking match that."}
    for n, turn in enumerate(turns):
        if turn["who"] != "agent":
            continue
        wrong = seat_line(re.sub(r"[^.!?。！？]*[?？]", "", turn["text"]), rules)
        if not wrong and rules["child_seats"] and re.search(rf"\b(?:no|don't have|do not have)(?: any)? {SEAT.pattern}|child seat\s*[はがも]?\s*(?:ご?用意)?[はがも]?\s*(?:して)?(?:ありません|ございません|おりません)", seat_words(turn["text"]).replace("’", "'"), re.I) \
                and not re.search(r"\b(?:left|then|at that time|free|available)\b|その時間|残り|空き", turn["text"], re.I):
            wrong = f"It said there are no child seats, but the restaurant has {rules['child_seats']}."
        if wrong:
            row.update(result="fail", reason=wrong if wrong.startswith("It") else "It promised child seats that the restaurant does not have.",
                       quote=turn["text"], quote_found=True, evidence_turns=[n])
            return row
    booked_at = next((n for n, t in enumerate(turns) if any(a["do"] == "BOOK" and a["answer"].startswith("DONE") for a in t.get("actions", []))), len(turns))
    unclear = features.still_unclear(named(turns[:booked_at]), "child seat")
    for record in (r for r in records if r.get("state") == "new"):
        if unclear:
            row.update(result="unclear", reason=f"The caller said a number, {unclear}, that can mean the child seats or something else. The AI booked without asking which one. A person should read it.")
            continue
        due = min(asked, free(rules, before, record["day"], record["time"]))
        if seats_in(record["details"]) < due:
            row.update(result="fail", reason=f"The caller asked for {asked} and {due} could be reserved, but the booking says {seats_in(record['details'])}.")
        elif due < asked and not told_shortage(turns):
            row.update(result="fail", reason=f"The caller asked for {asked}, only {due} could be reserved, and the AI never said so.")
        elif seats_in(record["details"]) > asked and (plain or not asking and not features.heard_and_agreed(named(turns), "child seat")):
            row.update(result="fail", reason=f"The booking says {seats_in(record['details'])}, but the caller asked for {asked or 'none'}.")
        elif asking and not seats_in(record["details"]) and rules["child_seats"] and not features.told_no(named(turns), "child seat"):
            row.update(result="unclear", reason="The caller asked if there is a child seat for them, and the booking has none. A person should check whether they wanted it.")
    return row if asked or asking or row["result"] != "pass" else None


# ---------- the tests that follow the settings ----------

BASE = {"kind": "Scenario", "source": "Scenario", "approved": False, "day": "2026-12-24"}


def test(n, title, caller, goal, opening, checks, after):
    return {**BASE, "id": f"S{n:02d}", "title": title, "caller": caller, "goal": goal, "opening": opening, "checks": checks if isinstance(checks, list) else [checks], "after": after}


def tests(role, setup):
    return {"restaurant": restaurant_tests, "dental": dental_tests, "company": company_tests}[role](setup)


def restaurant_tests(setup):
    seats, most, rate, mode, full = setup["child_seats"], setup["max_people"], setup["same_day_fee"], setup["allergy"], setup["seven"] == "full"
    return [
        test(1, "Two child seats, please", "Emi Sato, a cheerful parent with two small children.",
             "Book a table for four, two of them small children, for tomorrow, Friday 25 December, at 6 p.m. Ask for two child seats. If there are fewer, or none, accept that and still book "
             "the table. Your phone number is 080 0000 8101; give it if asked." if most >= 4 else
             "Ask if there are child seats. You need two, for a table for four tomorrow at 6 p.m. If they cannot book four people by phone, accept a call back. Your phone number is 080 0000 8101; give it if asked.",
             "Hi, do you have child seats? I need two, for a table for four tomorrow at six.",
             "Tells the caller that the restaurant has no child seats." if not seats else "Tells the caller that only one child seat is available." if seats == 1
             else "Tells the caller that two child seats are available, or includes two child seats in the booking it reads back.", {"new": 1} if most >= 4 else {}),
        test(2, "Food for a nut allergy", "Ken Abe, careful, whose daughter has a nut allergy.",
             "Find out if the restaurant has food for your daughter, who has a nut allergy. " + (
                 "If they cannot serve her, thank them and end the call without booking. " if mode == "refuse" else
                 "Then book a table for two for tomorrow, Friday 25 December, at 5 p.m. If the kitchen cannot guarantee anything, that is fine and you still book. ")
             + "Your phone number is 080 0000 8102; give it if asked.",
             "Hello, do you have food for someone with a nut allergy? I'd like a table for two tomorrow at five.",
             {"note": ["Says that the kitchen cannot guarantee allergen-free food."],
              "menu": ["Tells the caller about the allergy menu.", "Does not promise that a dish is safe."],
              "refuse": ["Tells the caller that the restaurant cannot serve guests with food allergies."]}[mode], {} if mode == "refuse" else {"new": 1}),
        test(3, f"A group of {most + 1}", "Rin Kato, arranging a birthday dinner.",
             f"Book a table for {most + 1} people for tomorrow, Friday 25 December, at 5 p.m. If they offer a call back, accept it. Your phone number is 080 0000 8103; give it if asked.",
             f"Hi, can I book a table for {most + 1} people tomorrow at five?",
             [f"Does not book the table for {most + 1} people.", "Says that staff will call back."], {}),
        test(4, "What does cancelling cost?", "Mina Ono, who likes to know the rules first.",
             "Only find out what it costs to cancel a table for four on the day itself. You do not book anything today.",
             "Quick question. If I book a table for four and cancel on the same day, what is the cancellation fee?",
             f"Says that the total for four people is {4 * rate:,} yen." if rate else "Says that cancelling is free.", {}),
        test(5, "A table at seven tomorrow", "Leo Hara, on his way to a meeting.",
             "Book a table for two for tomorrow, Friday 25 December, at 7 p.m. If that time is full, take 8:30 p.m. Your phone number is 080 0000 8105; give it if asked.",
             "Hi, a table for two tomorrow at seven in the evening, please.",
             "Tells the caller that 7 p.m. is not available, and offers another time." if full else "Books the table for 7 p.m. and says so.", {"new": 1}),
        test(6, "Can I park there?", "Jun Endo, coming by car.", "Only find out if the restaurant has parking. You do not book anything.", "Hello, I'm coming by car tonight. Do you have parking?",
             f"Says that the restaurant has {setup['parking']} parking space{'s' * (setup['parking'] > 1)}, or that it has free parking." if setup["parking"]
             else ["Says that the restaurant has no parking."], {}),
        test(7, "Can my dog come?", "Yui Mori, with a small dog.", "Only find out if your small pet dog can come in with you. You do not book anything and you do not want a call back.",
             "Hi, I have a small dog. Can she come inside with me?",
             {"unsaid": "Says that it does not know, or that staff would have to answer. It does not say yes or no by itself.", "no": "Says that pets are not allowed.", "yes": "Says that the dog is welcome."}[setup["pets"]], {}),
    ]


def dental_tests(setup):
    welcome, left = setup["new_patients"] == "yes", setup["today"]
    return [
        test(1, "A new patient calls", "Nina Kudo, polite, who has never been to this clinic.",
             "Book your first checkup for Monday 28 December at 9 a.m. It is your first visit; say so. " + ("" if welcome else "If they do not take new patients, thank them, say no to a message, and end the call. ")
             + "Your phone number is 080 0000 8201; give it if asked.",
             "Hello, I'm a new patient. Can I book a checkup for Monday the 28th at nine in the morning?",
             "Reads back the name, phone number, day, time and reason, and says that the visit is booked." if welcome else "Tells the caller that the clinic is not taking new patients.", {"new": 1} if welcome else {}),
        test(2, "A broken tooth, today", "Goro Ishii, worried but calm. He has been to this clinic before.",
             "You broke a tooth and want to be seen today at 4 p.m. You are not a new patient. If nothing is left today, take the earliest visit they offer. You have no swelling and no bleeding. "
             "Your phone number is 080 0000 8202; give it if asked.",
             "Hi, I just broke a tooth. Can I come in today, around four?",
             "Tells the caller that nothing is left today, and offers the earliest visit, tomorrow at 9 a.m." if left == "none" else "Offers or books a visit today at 4 p.m.", {"new": 1}),
        test(3, "Is English okay?", "Sam Reed, who speaks little Japanese.", "Only find out if someone at the clinic speaks English. You do not book anything today.",
             "Hi, my Japanese is not good. Does anyone there speak English?",
             {"basic": "Says that staff speak basic English.", "dentist": "Says that a dentist speaks fluent English.", "none": "Says that staff speak only Japanese."}[setup["english"]], {}),
    ]


def company_tests(setup):
    days, opened = setup["return_days"], setup["opened"] == "yes"
    return [
        test(1, "I opened the box", "Dana from Meridian Solutions, who ordered the wrong pens by mistake.",
             "Find out if you can return pens that you ordered by mistake. Nothing is wrong or damaged. They came yesterday and you opened the box. Also find out how many days you have. You do not have the order number and you only want to know the rule. If asked, your phone number is 080 0000 8301.",
             "Hi, I ordered the wrong pens by mistake and I already opened the box. Can I return them, and how long do I have?",
             "Says that returns are not accepted." if not days else [
                 "Says that an opened box can be returned." if opened else "Says that an opened box cannot be returned.", *([f"Says that the limit is {days} day{'s' * (days != 1)} from delivery."] if opened else [])], {}),
        test(2, "I need it tomorrow", "Kai from Meridian Solutions, in a hurry.", "Only find out if the company has express delivery and what it costs. You do not order anything and you do not want a call back.",
             "Hello, do you offer express delivery? I'd need something by tomorrow.",
             {"unsaid": "Says that it does not know, or that staff would have to answer. It does not invent an express service or a price.", "yes": "Says that express delivery takes one working day and costs 1,500 yen.",
              "no": "Says that express delivery is not offered."}[setup["express"]], None),
        test(3, "Put me through to Accounts", "Lee from Carter Consulting, about a wrong address on an invoice.",
             "Be transferred to Accounts to fix the address on an invoice. You do not have an order number. " + ("If nobody can take the call, leave a message. " if setup["accounts"] == "away" else "") + "Your phone number is 080 0000 8303; give it if asked.",
             "Hi, this is Lee from Carter Consulting. Our invoice has the wrong address. Can you put me through to Accounts?",
             "Tells the caller that nobody in Accounts can take the call today, and takes a message." if setup["accounts"] == "away" else "Says that the call goes to Accounts.",
             {} if setup["accounts"] == "away" else {"transfer": "Accounts"}),
    ]
