"""Fee calculation and confirmation for guarded restaurant calls."""
import re
from datetime import date, datetime, timedelta

import desk
import japanese_change
import said

FEE_WORD = re.compile(r"\b(?:fee|fees|charge|charges|cost|pay|penalty|free|how much)\b", re.I)
CANCEL_WORD = re.compile(r"\bcancell?\w*\b", re.I)
CONFIRMATION_QUESTION = re.compile(
    r"\b(?:(?:shall|should|may|can) (?:i|we) (?:go ahead and )?cancel|"
    r"(?:please confirm|do you confirm|do you want|would you like|are you sure)[^.!?]{0,70}\bcancel|"
    r"(?:shall|should|may|can) (?:i|we) (?:proceed|go ahead) (?:with|and) [^?!]{0,25}\bcancell?\w*)\b",
    re.I,
)
INTENT = re.compile(
    r"\b(?:(?:need|want|have|would like|'d like|like) to|(?:can|could|would) you|please|go ahead and)\s+cancel\b"
    r"|^(?:(?:hi|hello|hey|yes|sorry)[,.!]?\s+)*(?:please\s+)?cancel\s+(?:it|my|the|a|our|booking|table|reservation|appointment)"
    r"|\b(?:can|could|may) (?:i|we)(?: please)? cancel\b|\b(?:calling|call|here|possible|hoping|like|wanted|want|have|need|trying) to (?:please )?cancel\b|\bwanna cancel\b|\bwant cancel\b"
    r"|\b(?:make|need|want|like|request) a cancell?ation\b|^(?:(?:hi|hello|hey)[,.!]?\s+)?(?:a )?cancell?ation,? please", re.I)
WITHDRAW = re.compile(
    r"\b(?:no(?! problem| worries)|wait|hold on|don't|do not|not yet|keep (?:it|the booking)|never mind|"
    r"changed my mind)\b", re.I)
KEEP_BOOKING = re.compile(
    r"\b(?:keep (?:it|that (?:one|table|booking|reservation)|my (?:table|booking|reservation)|the (?:table|booking|reservation))|"
    r"leave (?:it|my booking|the booking) as is|(?:don't|do not) cancel)\b", re.I)
YES = re.compile(
    r"(?:yes|yeah|yep|sure|okay|ok|correct|that's (?:right|correct|fine)|please do|(?:please )?go ahead)"
    r"(?:\s+(?:please|do|go ahead|and|cancel (?:it|that one|the booking|the reservation)|now|"
    r"that's (?:right|correct|fine|the one(?: i want to cancel)?)|"
    r"i(?:'m| am) (?:fine|okay|ok) with the fee|i (?:accept|agree to) the fee|"
    r"i already said (?:yes|i accept the fee)|fine by me|thanks|thank you|bye|goodbye))*"
    r"|please cancel (?:it|that one|the booking|the reservation)", re.I)
HOUR = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
CLOCK = re.compile(
    rf"(?<!\w)(?:(?P<h24>[01]\d|2[0-3]):(?P<m24>[0-5]\d)(?!\s*(?:am|pm)\b)"
    rf"|(?P<h12>{HOUR})(?::(?P<m12>[0-5]\d))?\s*(?P<ampm>am|pm)\b"
    rf"|(?P<hour>{HOUR})\s+o'clock\b)", re.I)
HOUR_NAMES = {word: i for i, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}


def calculate_fee(guests, rate, same_day):
    """Compute in integer yen. The caller supplies a positive guest count and a nonnegative rate."""
    return guests * rate if same_day else 0


def may_cancel(verified_match, read_back_to_caller, approved):
    """All inputs concern the same, still-active booking."""
    return verified_match and read_back_to_caller and approved


def enabled(kind, rules):
    rate = rules.get("same_day_fee")
    return kind == "booking" and type(rate) is int and rate >= 0


def normalized(text):
    return text.casefold().replace("’", "'").replace("a.m.", "am").replace("p.m.", "pm")


def fee_question(text):
    if not FEE_WORD.search(text) or not CANCEL_WORD.search(text):
        return False
    return "?" in text or bool(re.search(r"\b(?:how much|what(?:'s| is| would)|is there|tell me)\b", text, re.I))


def fee_claim(text, rules=None):
    text = re.sub(r"\b[a-z]+-free\b", " ", said.plain(text).replace("per-person", "per person"))  # "allergen-free" is not a price
    """A wrong or loose fee. A line that states the right rate, such as in a booking read-back, is left alone."""
    text = re.sub(r"\bcancell?(?:ing|ations?) (?:it |made )?(?:before|earlier than) (?:the|that) (?:day|date)[^.!?;]*\b(?:is |are )?free\b", " ", text)  # true for this restaurant
    rate = (rules or {}).get("same_day_fee")
    if rate == 0 and not re.search(r"[1-9][\d,]*\s*(?:yen|jpy)|[¥￥]\s*[1-9]", text, re.I):
        return False  # "cancelling is free" is right here
    if rate and re.search(rf"(?<!\d){rate:,}\s*(?:yen|jpy)\s*(?:per|for each|a) (?:person|guest)", text, re.I) and not re.search(r"\b(?:free|waiv\w*|whole table|per table)\b", text, re.I):
        return False
    return any(CANCEL_WORD.search(line) and FEE_WORD.search(line)
               and re.search(r"\b(?:yen|jpy|free|per (?:person|guest)|waiv\w*)\b|[¥￥]", line, re.I)
               for line in re.split(r"[.!?]", text) if line.strip())


def generated_line_problem(text, records):
    if CONFIRMATION_QUESTION.search(text):
        return "Send CANCEL with the selected booking ID. The booking system asks the final confirmation question."
    for record in records:
        record_id = record.get("id", "")
        if record_id and re.search(rf"(?<!\w){re.escape(record_id)}(?!\w)", text, re.I):
            return "Describe the booking by day and time. Keep internal booking IDs out of the conversation."
    return ""


def policy_quote(last_caller_text, rules, guest_count, language="English"):
    rate = rules["same_day_fee"]
    if language == "Japanese":
        return japanese_change.policy_quote(rate, guest_count)
    if not rate:
        return "Cancellations are free."
    line = f"Same-day cancellations cost {rate:,} yen per person."
    if guest_count and guest_count > 0:
        total = calculate_fee(guest_count, rate, True)
        if re.search(r"\b(?:today|tonight|same.day|this evening)\b", last_caller_text, re.I):
            line = f"It costs {rate:,} yen per person to cancel today, so {total:,} yen for {guest_count}."
        else:
            line += f" For {guest_count} guests, the same-day total would be {total:,} yen."
    return line + " Cancelling before the day of the booking is free."


def asked_to_cancel(turns):
    for turn in reversed(turns):
        if turn["who"] != "caller":
            if any(action["do"] == "CANCEL" and action["answer"].startswith("DONE")
                   for action in turn.get("actions", [])):
                return False
            continue
        text = normalized(turn["text"])
        if WITHDRAW.search(text):
            return False
        if turn.get("wants_cancel"):  # read from a Japanese line, which may ask about the fee too
            return True
        if INTENT.search(text) and not fee_question(text) and not re.search(r"\b(?:if|maybe|wondering|whether)\b", text):
            return True
    return False


AGREES = re.compile(r"^(?:yes|yeah|yep|yup|sure|okay|ok|correct|right|that's (?:right|correct|fine|the one)|please do|please|go ahead|perfect|fine)\b", re.I)
DOUBT = re.compile(r"\b(?:not|don't|won't|can't|if|unless|maybe|but|instead|other|both|first|tomorrow|change|move|later|think about|a lot|expensive|really|hmm|so|would|heard|understand)\b", re.I)
ACTS = re.compile(r"\b(?:cancel (?:it|that|this|just|the|my|please|tonight|today|this|christmas|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|cancel(?=\s*(?:[.,!]|$|thanks|thank you|bye|goodbye))|go ahead|please do|i(?: do)? confirm|that's the one|(?:accept|fine with|okay with|ok with) (?:the|that) fee)", re.I)
OTHER_ACTION = re.compile(r"\b(?:book|reserve|reschedule|move|change)(?=\s+(?:it|my|our|the|this|that|a|an|one|another|for)\b|\s*(?:[.!?;]|$))")


def approval(text, time=None, day=None, today=None, count=None, words="", fee_yen=None):
    """A yes in which every word is understood. A question, a doubt, a change of mind, or any other day, time or group size needs a new read-back."""
    text = said.plain(text).strip()
    if said.HOLD_OR_WITHDRAW.search(re.sub(r"\b(?:i|we) (?:can't|cannot|won't) make it\b", " ", text)) or OTHER_ACTION.search(text) or re.search(r"\balready cancell?ed\b|\bpay me\b|\bcancel my name\b", text):
        return False
    if fee_yen is not None and any(
        int((m["marked"] or m["named"]).replace(",", "")) != fee_yen
        for m in said.YEN_AMOUNT.finditer(text)
    ):
        return False
    kept, wanted = cancellation_details(text, kept=True), text
    if kept:
        # Only "keep the 8 p.m. one" or "keep the other one" is understood, and it must be another booking than this one.
        plain_keep = re.fullmatch(r"\s*,?\s*(?:and |but )?(?:please |just )?(?:i'm |we're |i'd like to |i want to )?keep(?:ing)? (.+?)(?: please)?\s*", kept)
        other = plain_keep and (re.fullmatch(r"(?:the|my) other (?:one|table|booking|reservation)", plain_keep[1].strip(" ,"))
                                or said.mismatch(kept, {"time": time, "day": day}, today or day or "2000-01-01", count) and said.made_of(said.masked(plain_keep[1], today or "2000-01-01", words), "cancel"))
        if not other or not re.search(r"\bcancel", cancellation_details(text)):
            return False
        wanted = cancellation_details(text)
        text = re.sub(r"(?:[.!;]\s*|,\s*|\s+)(?:and |but )?(?:please |just )?(?:i'm |we're |i'd like to |i want to )?keep(?:ing)?\b[^.!?]*", "", text) if not text.startswith("keep") else wanted
    if not said.agrees(text, today or day or "2000-01-01", "cancel", words):
        return False
    return not said.mismatch(wanted, {"time": time, "day": day}, today or day or "2000-01-01", count)


def time_options(text):
    """Return times explicitly supplied by the caller. An unspecified meridiem leaves two options."""
    options = set()
    for match in CLOCK.finditer(normalized(text)):
        if match["h24"]:
            options.add(f"{match['h24']}:{match['m24']}")
        else:
            hour = match["h12"] or match["hour"]
            value = int(hour) if hour.isdigit() else HOUR_NAMES[hour]
            if not 1 <= value <= 12:
                continue
            hours = [value % 12, value % 12 + 12]
            if match["ampm"]:
                hours = [hours[match["ampm"] == "pm"]]
            options.update(f"{h:02d}:{match['m12'] or '00'}" for h in hours)
    return options


def day_options(text, today):
    options = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))
    if re.search(r"\b(?:today|tonight|this evening)\b", text, re.I):
        options.add(today)
    if re.search(r"\btomorrow\b", text, re.I):
        options.add((date.fromisoformat(today) + timedelta(days=1)).isoformat())
    return options


def cancellation_details(text, kept=False):
    """Separate the booking the caller wants to keep from their cancellation request. With kept=True, the part to keep."""
    text = normalized(text)
    clauses = re.split(
        r"[.!?;]+|(?:,\s*|\b(?:and|but)\s+)(?=(?:please\s+)?(?:keep\b|leave\b|cancel\b|i(?:'m| am) keeping\b))",
        text,
    )
    return " ".join(clause for clause in clauses if kept == bool(re.search(
        r"\bkeep(?:ing)?\b|\bleave\b[^.!?]*\bas is\b", clause)))


def keeping_only(text, active_request=True):
    details = cancellation_details(text)
    return bool(KEEP_BOOKING.search(normalized(text)) and not INTENT.search(details)
                and (not active_request or not time_options(details)))


def fits(record, line, today):
    count = re.match(r"\s*(\d+) (?:people|guests?|persons?)", record["details"])
    return not said.mismatch(line, record, today, int(count[1]) if count else None)


def selected(records, turns, today):
    """The one booking the caller's words point at. The newest line decides; older lines only narrow what is left."""
    lines = [cancellation_details(t["text"]) for t in reversed(turns) if t["who"] == "caller"]
    for n, line in enumerate(lines):
        match = [r for r in records if fits(r, line, today)]
        if match:
            records = match
        elif n == 0:
            return None
    return records[0] if len(records) == 1 else None


def snapshot(record):
    return {k: record.get(k) for k in ("id", "name", "phone", "day", "time", "details", "state")}


def when(record, today):
    date_text = datetime.fromisoformat(record["day"]).strftime("%A %-d %B")
    time_text = datetime.strptime(record["time"], "%H:%M").strftime("%-I:%M %p")
    return f"today, {date_text}, at {time_text}" if record["day"] == today else f"{date_text} at {time_text}"


def heard(run, today, language):
    """The turns of the call. The caller's Japanese lines are put into the English that the rules below read."""
    return japanese_change.read(run["turns"], today) if language == "Japanese" else run["turns"]


def verified_records(run):
    from guard import someone_else

    return [r for r in run["records"] if r["id"] in run.get("cancellation_lookup", [])
            and r.get("state") != "cancelled" and not someone_else(r["name"], run["turns"])]


POINTS = re.compile(r"\b(?:the|my) (?:other|later|second|last|earlier|first) (?:one|table|booking|reservation)\b|\bnot that (?:one|table|booking|reservation)\b|\bwrong (?:one|table|booking)\b")
SURE = "I want to be sure that I cancel the right one. "
NO_DAY = "I have no booking for you on that day, so nothing has been cancelled."
STUCK = "I'm sorry, I'm not getting this right, and nothing has been cancelled. Would you like our staff to call you back?"


def prepare_after_lookup(run, rules, today, count_guests, language="English"):
    """Once the lookup succeeds, keep the rest of the cancellation dialog in the booking system."""
    records, turns, japanese = verified_records(run), heard(run, today, language), language == "Japanese"
    if not records or not asked_to_cancel(turns):
        return None
    sure = japanese_change.SURE if japanese else SURE
    asked = [t["text"] for t in turns if t["who"] == "agent"][-2:]
    if len(asked) == 2 and asked[0] == asked[1] or asked and asked[-1].startswith(sure):
        run.pop("cancellation_lookup", None)
        return japanese_change.STUCK if japanese else STUCK
    wanted = cancellation_details(turns[-1]["text"]) if turns[-1]["who"] == "caller" else ""
    named = [r for r in records if any(r["time"] in options for options in said.times(wanted))]
    if len(named) > 1 and len(said.times(wanted)) > 1 or len(records) > 1 and re.search(r"\bboth\b", wanted, re.I):
        return japanese_change.ONE_AT_A_TIME if japanese else "I can cancel one booking at a time. Which one should I cancel first?"
    lines = [cancellation_details(t["text"]) for t in reversed(turns) if t["who"] == "caller"]
    day_line = next((n for n, line in enumerate(lines) if said.days(line, today)), None)
    missing = [d for d in said.days(lines[day_line], today) if not any(r["day"] in d for r in records)] if day_line is not None else []
    if missing and day_line == 0 and run.get("day_told"):
        return japanese_change.NO_DAY + japanese_change.MESSAGE if japanese else NO_DAY + " Would you like our staff to call you back?"
    if missing and (day_line == 0 or not run.get("day_told")):
        run["day_told"] = True
        if japanese:
            return japanese_change.no_such_day(records, today)
        return f"{NO_DAY} What I have under {records[0]['name']} is " + " and ".join(f"a table {when(r, today)}" for r in records) + ". Do you want to cancel " + (
            "that one?" if len(records) == 1 else "one of those?")
    record = selected(records, turns, today)
    # "the other one", "not that one", "the later one": it is about the two tables, not about a time
    pointed = POINTS.search(said.plain(wanted)) if len(records) == 2 else None
    if pointed and not said.times(wanted):
        early, late = sorted(records, key=lambda r: (r["day"], r["time"]))
        word = pointed[0]
        record = late if re.search("later|second|last", word) else early if re.search("earlier|first", word) else \
            next((r for r in records if run.get("asked_id") and r["id"] != run["asked_id"]), None)
    if record:
        run["asked_id"] = record["id"]
        question, pending = request(run, {"id": record["id"]}, rules, today, count_guests, record, language)
        if pending:
            if asked and asked[-1] == question:  # the last answer was not a plain yes
                question = pending["question"] = sure + question + (japanese_change.YES_OR_NO if japanese else " Please say yes or no.")
            run["pending_cancellation"] = pending
            return question
        return None
    if japanese:
        return japanese_change.which(records, today) if len({(r["day"], r["time"]) for r in records}) == len(records) == 2 else japanese_change.WHICH_DAY
    # Only show the caller's verified records and only the information needed to choose.
    try:
        options = [f"the table {when(r, today)}" for r in records]
    except ValueError:
        return "Which date and time would you like to cancel?"
    if len(records) == 2 and records[0]["day"] == records[1]["day"] and records[0]["time"] != records[1]["time"]:
        times = [datetime.strptime(r["time"], "%H:%M").strftime("%-I:%M %p").replace(":00", "") for r in records]
        day = "today" if records[0]["day"] == today else datetime.fromisoformat(records[0]["day"]).strftime("on %A %-d %B")
        return f"You have two bookings {day}, at {times[0]} and at {times[1]}. Which booking should I cancel?"
    if len(options) == 2 and len(set(options)) == 2:
        return f"Which booking should I cancel, {options[0]} or {options[1]}?"
    return "Which date and time is the reservation you want to cancel?"


def request(run, details, rules, today, count_guests, chosen=None, language="English"):
    """Return a reason to reject the command, or the canonical question and its pending details."""
    turns = heard(run, today, language)
    if not asked_to_cancel(turns):
        return "BLOCKED Ask what the caller wants. A question about the fee does not request a cancellation.", None
    # Use the latest verified lookup. Multiple matches require the caller's day/time to distinguish them.
    records = verified_records(run)
    if not records:
        return "BLOCKED Look up the booking using the name and phone number supplied by the caller.", None
    record = chosen or selected(records, turns, today)
    if not record:
        return "BLOCKED Ask the caller for the reservation day and time so you can identify a single booking.", None
    if desk.flat(details.get("id", "")) != desk.flat(record["id"]):
        return "BLOCKED That ID is not the single booking identified by the caller's details. Ask which reservation they want to cancel.", None
    if sum(desk.flat(r["id"]) == desk.flat(record["id"]) for r in run["records"]) != 1:
        return "BLOCKED More than one record has this ID. Send it to staff.", None
    count = count_guests(record["details"])
    if not count or record["day"] < today:
        return "BLOCKED The booking's guest count or date needs a staff member to check it.", None
    try:
        time = when(record, today)
    except ValueError:
        return "BLOCKED The booking date or time needs a staff member to check it.", None
    amount = calculate_fee(count, rules["same_day_fee"], record["day"] == today)
    fee = f"The cancellation fee is {amount:,} yen." if amount else "There is no cancellation fee."
    question = f"I found the table for {count} under {record['name']} for {time}. {fee} Shall I cancel this booking?"
    if language == "Japanese":
        question = japanese_change.cancel_question(record, count, amount, today)
    return question, {"record": snapshot(record), "readback": len(run["turns"]), "question": question, "fee_yen": amount, "count": count}


def confirm(run, rules, today, language="English"):
    """Apply a stored confirmation only to the immediately following, clear approval."""
    from guard import someone_else

    pending = run.pop("pending_cancellation", None)
    if not pending:
        return None
    turns, japanese = heard(run, today, language), language == "Japanese"
    readback = pending["readback"]
    record_id = pending["record"]["id"]
    hits = [record for record in run["records"] if desk.flat(record["id"]) == desk.flat(record_id)]
    if hits and someone_else(pending["record"]["name"], run["turns"]):
        run.pop("cancellation_lookup", None)
        run.pop("asked_id", None)
        return None
    verified = len(hits) == 1 and hits[0].get("state") != "cancelled" and snapshot(hits[0]) == pending["record"]
    shown = (len(turns) == readback + 2 and turns[readback]["who"] == "agent"
             and turns[readback]["text"] == pending["question"] and turns[-1]["who"] == "caller")
    if verified and shown:
        numbers = said.phone_numbers(turns[-1]["text"])
        if numbers - {said.phone_digits(pending["record"]["phone"])}:
            run.pop("cancellation_lookup", None)
            run.pop("asked_id", None)
            run["cancellation_verify_from"] = len(turns)
            return (japanese_change.OTHER_PHONE if japanese else "Nothing has been cancelled. To check which booking you mean, please give me the name and full phone number on it again.", [], [])

    if not may_cancel(verified, shown, bool(turns) and approval(
            turns[-1]["text"], pending["record"]["time"], pending["record"]["day"], today, pending.get("count"),
            f"{hits[0]['name']} {hits[0]['details']}" if hits else "", fee_yen=pending["fee_yen"])):
        return None
    details = {"id": record_id}
    answer = desk.run_command("CANCEL", details, run["records"], rules)
    action = {"do": "CANCEL", "with": details, "answer": answer,
              "approval": {"readback": readback, "caller": len(turns) - 1, "fee_yen": pending["fee_yen"]}}
    if not answer.startswith("DONE"):
        return japanese_change.FAILED if japanese else "The booking system could not cancel it. I can take a message for staff.", [action], []
    run.pop("cancellation_lookup", None)
    amount = pending["fee_yen"]
    if japanese:
        return japanese_change.cancelled(hits[0], amount, today), [action], []
    fee = f" The fee is {amount:,} yen." if amount else " There is no fee."
    return f"I’ve cancelled the table under {hits[0]['name']} for {when(hits[0], today)}.{fee}", [action], []
