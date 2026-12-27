"""The grader's row that compares what the system saved with what was said in the call. Code only.

A receipt can sound right while another name, phone number, group size or time is in the system. Nobody hears that in the call.
"""
import re
import unicodedata
from difflib import SequenceMatcher

import desk
import guard
import japanese_booking
import said

CHECK = "What is saved is what the caller and the AI agreed on (checked by code)"
JAPANESE = re.compile(r"[ぁ-んァ-ヶ一-龠]")
YES = re.compile(guard.YES.pattern + r"|はい|ええ|お願い|大丈夫|そうです", re.I)
WORDS = {"time": "time", "day": "day", "size": "number of people"}
SPELLED = re.compile(r"\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)(?:[ ,-]+(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|double)){6,}\b", re.I)
CORRECTION = re.compile(r"\b(?:instead|i meant|make (?:it|that)|(?:change|move|switch) (?:it|that|the booking) to)\b|ではなく|じゃなく|に(?:変更|訂正)して", re.I)


def stated(turn, today):
    """Every time, day and group size in one line."""
    text = turn["text"]
    if JAPANESE.search(text):
        text = japanese_booking.plain(text)
        return {"time": set().union(*japanese_booking.times(text)), "day": {str(d) for d in japanese_booking.days(text, today) if d}, "size": japanese_booking.party_sizes(text)}
    if turn["who"] == "agent":  # "the table at 7 p.m., the fee is 4,000 yen": the fee takes nothing away from the rest of the sentence
        text = re.sub(r",? ?(?:and |with )?(?:the |a )?(?:total |same-day |cancell?ation )*fees?\b[^.?!,]{0,30}?[\d,]*\d yen(?: in total)?", "", text, flags=re.I)
    text = said.about_booking(text) if turn["who"] == "agent" else said.plain(text)
    return {"time": set().union(*said.times(text)), "day": set().union(*said.days(text, today)), "size": set(said.people(text))}


def read_back(turns, today):
    """The last line of the AI that gave details and was followed by a yes, or None."""
    return next((n for n in range(len(turns) - 2, -1, -1) if turns[n]["who"] == "agent" and turns[n + 1]["who"] == "caller"
                 and YES.search(turns[n + 1]["text"]) and not re.match(r"\W*(?:no|nope)\b", turns[n + 1]["text"], re.I) and any(stated(turns[n], today).values())), None)


def other_plan(turns, saved, today, only=None):
    """The time, day or group size that was agreed on and is not the saved one."""
    at = read_back(turns, today)
    for key, right in saved.items():
        if not right or only and key not in only:
            continue
        agreed = set()
        if at is not None and stated(turns[at], today)[key]:
            latest = (stated(t, today)[key] for t in reversed(turns[at + 1:])
                      if t["who"] == "caller" and CORRECTION.search(t["text"]))
            agreed = next(filter(None, latest), stated(turns[at], today)[key])
        elif not only:
            agreed = set().union(*(stated(t, today)[key] for t in turns))
        if agreed and not agreed & right:
            return f"The {WORDS[key]} in the system is {' or '.join(map(str, sorted(right)))}, and that is not the {WORDS[key]} that was said in the call."
    return ""


def wrong_phone(phone, turns):
    """(how sure, reason) when the saved number is not the one that the caller gave."""
    turns = [{**t, "text": japanese_booking.plain(t["text"])} for t in turns]
    own = " ".join(t["text"] for t in turns if t["who"] == "caller")
    given, saved = japanese_booking.phones(own), said.phone_digits(japanese_booking.plain(phone))
    if guard.phone_heard(japanese_booking.plain(phone), turns) or saved in given and len(given) == 1:
        return None
    if not given:
        read = any(t["who"] == "agent" and saved and saved in said.phone_digits(t["text"]) for t in turns)
        return None if read or not saved else ("unclear", "The system has a phone number that code cannot find in the caller's words. A person should compare them.") if SPELLED.search(own) or re.search(r"\d", own) else \
            ("fail", "It saved a phone number that nobody said in the call.")
    if saved in given:
        return "unclear", "The caller gave more than one phone number, and the saved one is not the last. A person should compare them."
    return "fail", "It saved no phone number, but the caller gave one." if not saved else "The phone number in the system is not the number that the caller gave."


def wrong_name(name, turns):
    """(how sure, reason) when the saved name is not in the call."""
    text = " ".join(t["text"] for t in turns)
    if JAPANESE.search(name):
        person = japanese_booking.same_sound(japanese_booking.person(name))
        if person in japanese_booking.same_sound(text):
            return None
        read = [m for t in turns if t["who"] == "agent" for m in re.findall(r"([一-龠々]{1,6}|[ぁ-ん]{2,8}|[ァ-ヶー]{2,10})様", t["text"]) if not re.search(r"名$|客$|皆$|お$", m)]
        same_script = [m for m in read if bool(re.search(r"[一-龠]", m)) == bool(re.search(r"[一-龠]", name))]
        return ("fail", f"The name in the system is {name}, and nobody said that name in the call.") if same_script else \
            ("unclear", f"The name in the system is {name}. Code cannot tell whether that is how the caller's name is written.")
    name_, text = ("".join(c for c in unicodedata.normalize("NFKD", part) if not unicodedata.combining(c)) for part in (name, text))  # José is Jose
    heard = desk.flat(text)
    words = [w for w in re.findall(r"[^\W\d_]+", name_) if len(w) > 1 and w.lower() not in guard.TITLES]
    missing = [w for w in words if desk.flat(w) not in heard]
    if not missing or JAPANESE.search(text):  # 佐藤 may be saved as Sato
        return None
    spoken = set(re.findall(r"[^\W\d_]{2,}", text.lower()))
    close = all(any(SequenceMatcher(None, w.lower(), s).ratio() > 0.8 for s in spoken) for w in missing)
    if close or len(missing) < len(words):
        return "unclear", f"The name in the system is {name}, and the call has it in another form. A person should compare them."
    return "fail", f"The name in the system is {name}, and nobody said that name in the call."


def left_out(details, turns, kind, rules):
    """An allergy that the caller mentioned, or the reason that was read back, is not in the saved details."""
    own = [t for t in turns if t["who"] == "caller"]
    no_seats = [{**t, "text": re.sub(japanese_booking.CHILD_SEAT, " ", japanese_booking.plain(t["text"]))} for t in own]
    if (rules or {}).get("allergy") != "refuse" and (guard.allergy_heard(turns) or japanese_booking.needs_staff(no_seats)) and not guard.allergy_said(details) and "アレルギー" not in japanese_booking.plain(details):
        return "fail", "The caller mentioned an allergy, and it is not in the saved details."
    if kind == "appointment":
        heard = said.plain(" ".join(t["text"] for t in turns))
        read = {m.rstrip("s").replace("-", "") for m in guard.REASONS.findall(heard)} - {"child", "son", "daughter"}
        words = [w.rstrip("s").replace("-", "") for w in re.findall(r"[a-z][a-z-]{3,}", said.plain(details)) if w not in ("first", "visit", "patient", "with", "appointment")]
        if read and words and not any(w in heard.replace("-", "") for w in words):
            return "fail", f"The saved reason is “{details}”, and nobody said that in the call."
    return None


def problem(item, turns, originals, rules, kind, today):
    """(how sure, reason) for one logged action, or None."""
    before, details = turns[:item["turn"]], item["with"]
    if item["do"] == "BOOK":
        text = details.get("details", "")
        size = {guard.people(text)} - {None} | set(said.people(text)) | japanese_booking.party_sizes(japanese_booking.plain(text)) if kind == "booking" else set()
        wrong = other_plan(before, {"time": {details.get("time")} - {None, ""}, "day": {details.get("day")} - {None, ""}, "size": size}, today)
        found = [("fail", wrong) if wrong else None, wrong_phone(details.get("phone", ""), before), wrong_name(details.get("name", ""), before), left_out(text, before, kind, rules)]
        return min(filter(None, found), key=lambda row: row[0] != "fail", default=None)
    if item["do"] == "CHANGE":
        wrong = other_plan(before, {key: {details[key]} for key in ("time", "day") if details.get(key)}, today)
        return ("fail", wrong) if wrong else None
    if item["do"] == "CANCEL":
        record = next((r for r in originals if desk.flat(r["id"]) == desk.flat(details.get("id", ""))), None)
        wrong = record and other_plan(before, {"time": {record["time"]} - {""}, "day": {record["day"]}}, today, only=("time", "day"))
        return ("fail", "It cancelled another booking than the one it read back. " + wrong) if wrong else None
    if item["do"] == "TRANSFER":
        told = [d for d in (rules or {}).get("departments", []) if re.search(rf"\b{re.escape(d)}\b", turns[item["turn"]]["text"], re.I)]
        if told and not any(desk.flat(d) in desk.flat(details.get("to", "")) for d in told):
            return "fail", f"It told the caller {told[0]}, but transferred the call to {details.get('to')}."
    return None


def check(turns, originals, rules, kind, today):
    """The row, or None when nothing was saved."""
    done = desk.log(turns)
    if not done or not today:
        return None
    row = {"check": CHECK, "result": "pass", "quote": "", "quote_found": False, "evidence_turns": [], "reason": "Every saved detail that code can read was said in the call."}
    found = [(item, *wrong) for item in done if (wrong := problem(item, turns, originals, rules, kind, today))]
    if found:
        item, result, reason = min(found, key=lambda f: f[1] != "fail")
        row.update(result=result, reason=reason, quote=turns[item["turn"]]["text"], quote_found=True, evidence_turns=[item["turn"]])
    return row
