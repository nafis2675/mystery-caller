"""Features that a person adds in the console: a birthday cake, a private room, a late visit.

A feature is kept in the role's rules. From there it is written into the tested AI's business profile,
enforced by the business system, watched by the code rules and checked by the grader.
"""
import copy
import functools
import hashlib
import json
import re
import unicodedata
from datetime import datetime

import japanese_booking
import said

TYPES = {
    "yesno": "Yes or no: we offer it, or we don't",
    "policy": "We choose one rule from a list",
    "one": "The customer picks one",
    "many": "The customer picks any",
    "number": "The customer says how many",
    "value": "A number we set (slider)",
    "info": "Information only",
}
BOOKABLE = ("yesno", "one", "many", "number")  # only these can be counted and refused by code
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
HEADING = "## Added features"
NO = (r"\b(?:no|not|none|never|without|don't|do not|doesn't|does not|can't|cannot|won't|unable|unfortunately|sorry|only|skip|forget|cancel)\b"
      r"|isn't|aren't|ありません|ございません|できません|ません|なし|不可|だけ|のみ")


def whole(value, high=1_000_000):
    """A whole number from a form field, or None when the field is empty."""
    text = str("" if value is None else value).replace(",", "").strip()
    if not text:
        return None
    if not re.fullmatch(r"\d{1,9}", text):
        raise ValueError(f"“{text}” is not a whole number.")
    return min(int(text), high)


def line(value, size=80):
    return re.sub(r"\s+", " ", str(value or "")).strip().strip("#-| ")[:size]


def other_names(value):
    """Other words that callers use for the same thing, for example its Japanese name."""
    parts = value if isinstance(value, list) else re.split(r"[,、/／\n]", str(value or ""))
    return [name for name in dict.fromkeys(line(p, 40) for p in parts) if len(name) >= 2][:4]


def tidy(body):
    kind = body.get("type")
    name = line(body.get("name"), 40)
    if kind not in TYPES:
        raise ValueError("Choose a type.")
    if len(name) < 2:
        raise ValueError("Give the feature a name.")
    feature = {"id": str(body.get("id") or "")[:12], "name": name, "type": kind, "note": line(body.get("note"), 300)}
    if kind == "info":
        if not feature["note"]:
            raise ValueError("Write the information that the AI should know.")
        return feature
    if kind == "policy":
        choices = [c for c in (line(c, 160) for c in (body.get("choices") or [])) if c][:8]
        if len(choices) < 2:
            raise ValueError("Write at least two rules to choose from, one per line.")
        chosen = line(body.get("chosen"), 160)
        return {**feature, "choices": choices, "chosen": chosen if chosen in choices else choices[0]}
    if kind == "value":
        high = whole(body.get("max")) or 100
        return {**feature, "unit": line(body.get("unit"), 20), "max": high, "value": min(whole(body.get("value")) or 0, high)}
    feature["offered"] = bool(body.get("offered", True))
    if kind in ("one", "many"):
        options, seen = [], set()
        for raw in (body.get("options") or [])[:12]:
            option = line(raw.get("name"), 40)
            if not option or option.casefold() in seen:
                continue
            seen.add(option.casefold())
            options.append({"name": option, "also": other_names(raw.get("also")), "price": whole(raw.get("price")), "available": whole(raw.get("available"), 999),
                            "offered": bool(raw.get("offered", True))})
        if len(options) < 2:
            raise ValueError("Write at least two options, one per line.")
        feature["options"] = options
    else:
        feature.update(also=other_names(body.get("also")), price=whole(body.get("price")), available=whole(body.get("available"), 999))
    days = [d for d in DAYS if d in (body.get("days") or [])]
    times = {}
    for key in ("from", "to"):
        times[key] = str(body.get(key) or "").strip()
        if times[key] and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", times[key]):
            raise ValueError("Write times like 17:00.")
    return {**feature, "days": [] if len(days) == len(DAYS) else days, **times, "per_booking": whole(body.get("per_booking"), 999),
            "min_people": whole(body.get("min_people"), 99), "notice_days": whole(body.get("notice_days"), 365)}


def stamp(feature):
    """Changes when anything that a test could depend on changes."""
    return hashlib.sha256(json.dumps(feature, sort_keys=True).encode()).hexdigest()[:8]


def items(feature):
    """What a booking can reserve. Policy, value and information features reserve nothing."""
    if feature["type"] not in BOOKABLE:
        return []
    if feature["type"] in ("yesno", "number"):
        return [{"name": feature["name"], "also": feature.get("also") or [], "price": feature.get("price"), "available": feature.get("available"), "offered": feature.get("offered", True)}]
    return [{**option, "offered": option["offered"] and feature.get("offered", True)} for option in feature["options"]]


def yen(price):
    return "" if price is None else "free" if price == 0 else f"{price:,} yen"


def conditions(feature):
    out = []
    if feature.get("days"):
        out.append("Only on " + ", ".join(feature["days"]) + ".")
    if feature.get("from") or feature.get("to"):
        out.append(f"Only for bookings {('from ' + feature['from']) if feature.get('from') else ''}{(' until ' + feature['to']) if feature.get('to') else ''}.".replace("  ", " "))
    if feature.get("min_people"):
        out.append(f"Only for {feature['min_people']} or more people.")
    if feature.get("notice_days"):
        out.append(f"Must be booked {feature['notice_days']} day{'s' * (feature['notice_days'] != 1)} or more ahead.")
    if feature.get("per_booking"):
        out.append(f"At most {feature['per_booking']} per booking.")
    return " ".join(out)


def describe(feature):
    """The feature as one line of the business profile."""
    kind, name = feature["type"], feature["name"]
    if kind == "info":
        text = feature["note"]
    elif kind == "policy":
        text = feature["chosen"]
    elif kind == "value":
        text = f"{feature['value']:,} {feature['unit']}".strip() + "."
    else:
        offered = [i for i in items(feature) if i["offered"] and i["available"] != 0]
        if not offered:
            return f"- {name}: not offered. Say so if a caller asks."
        parts = [", ".join(x for x in (i["name"] if kind in ("one", "many") else "offered", yen(i["price"]),
                                       f"{i['available']} a day" if i["available"] is not None else "") if x) for i in offered]
        lead = {"one": "a guest picks one of: ", "many": "a guest picks any of: ", "number": "a guest says how many. ", "yesno": ""}[kind]
        missing = [i["name"] for i in items(feature) if i not in offered]
        text = lead + "; ".join(parts) + "." + (f" Not offered: {', '.join(missing)}." if missing else "")
    also = "; ".join(f"{i['name']} = {' / '.join(i['also'])}" for i in items(feature) if i.get("also"))
    extra = [conditions(feature), f"Also called: {also}." if also else ""] + ([feature["note"]] if kind != "info" and feature.get("note") else [])
    return f"- {name}: " + " ".join(x for x in [text] + extra if x)


def write(context, features):
    """The profile with one section for the added features. Every other part is left as it was."""
    context = re.sub(rf"\n*^{HEADING}\n.*?(?=\n\n## |\Z)", "", context, flags=re.M | re.S).rstrip()
    return context + (f"\n\n{HEADING}\n" + "\n".join(map(describe, features)) if features else "")


def added(rules):
    return (rules or {}).get("features") or []


def manual(rules):
    names = [i["name"] for f in added(rules) for i in items(f)]
    if not names:
        return ""
    paid = " When you read back a booking with a paid one, say its price." if any(i.get("price") for f in added(rules) for i in items(f)) else ""
    return (paid + "\nTo reserve an added feature, write its number and exact name in details, for example "
            f"\"4 people, 1 {names[0]}\". Names: {', '.join(names)}.")


# ---------- reading what was said ----------

JOIN = "\u2060"  # an invisible mark between the letters of a Japanese name that holds another name


@functools.lru_cache(maxsize=1024)
def pattern(name):
    out, end, name = "", 0, name.casefold().replace("’", "'")
    for word in re.finditer(r"\w+", name):
        w, between = word[0], set(re.sub(r"[\s-]", "", name[end:word.start()]))
        if end:  # "Children's menu", "Surf & turf": the marks inside a name may be said or left out
            out += rf"(?:[\s{JOIN}-]" + "".join("|" + ("['’]" if mark == "'" else re.escape(mark)) for mark in sorted(between)) + ("|\\band\\b" if "&" in between else "") + ")*"
        out += (re.escape(w[:-1]) + "(?:s|es)?" if len(w) > 3 and w.isascii() and w.endswith("s")
                else re.escape(w) + "(?:s|es)?" if w.isascii() else f"(?:{re.escape(w)}|{JOIN.join(map(re.escape, w))})")
        end = word.end()
    return rf"(?<![a-z0-9{JOIN}])" + out + rf"(?![a-z0-9{JOIN}])"


def canon(text, rules):
    """The words with every other name put back to the exact name, so one set of code rules reads both.

    A name that holds another one is written as one word: "Cakeplate" is a Cake plate, and is not also a Cake.
    Japanese has no spaces between words, so there the letters of the longer name are tied together with JOIN."""
    names, exact_names = {}, [i["name"] for f in added(rules) for i in items(f)]
    joined = {name: ("" if name.isascii() else JOIN).join(re.sub(r"[\W_]", "", name)) for name in exact_names
              if any(other.casefold() != name.casefold() and re.search(pattern(other), name.casefold()) for other in exact_names)}
    for item in (i for f in added(rules) for i in items(f)):
        for word in (item["name"], *(item.get("also") or [])):
            names.setdefault(unicodedata.normalize("NFKC", word).casefold(), item["name"])
    if not joined and all(word == name.casefold() for word, name in names.items()):
        return str(text)
    found = "|".join(pattern(w) if w.isascii() else re.escape(w) for w in sorted(names, key=len, reverse=True))

    def exact(match):
        for word, name in names.items():
            if re.fullmatch(pattern(word) if word.isascii() else re.escape(word), match[0].casefold()):
                return f" {joined.get(name, name)} "
        return match[0]
    text = re.sub(found, exact, unicodedata.normalize("NFKC", str(text)), flags=re.I)

    def short(match):  # "ケーキはなしで" turns down the ケーキプレート when no other extra starts with that word
        meant = {name for word, name in names.items() if not word.isascii() and word.startswith(match[1].casefold())}
        return f" {joined.get(next(iter(meant)), next(iter(meant)))} " if len(meant) == 1 else match[0]
    return re.sub(rf"(?<![ァ-ヶー一-龯])([ァ-ヶー一-龯]{{2,12}}?)(?={JA_DECLINE})", short, text)


_GONE = r"(?:(?:not|no longer) (?:be )?(?:available|free|possible|open)|unavailable|(?:already |fully )?(?:taken|booked|full|gone|reserved))"
NOT_TO_BE_HAD = (rf"if (?:(?:it|that|this|they|the [\w' ]{{2,30}}?)(?:'s| is|'re| are)(?: all)? {_GONE}|(?:it|that|this|they|the [\w' ]{{2,30}}?) (?:isn't|aren't) (?:available|free|possible|open)"
                 r"|(?:it|that) (?:doesn't work|can't be done)|you (?:don't|do not) have (?:it|one|that|any)|not (?:available|possible|free)|not(?=,))")
SECOND_CHOICE = [re.compile(p, re.I) for p in (
    rf"[,;]?\s+(?:or|otherwise)\s+(?P<second>[^.!?;]*?),?\s+(?P<when>{NOT_TO_BE_HAD})",  # "or a window seat if it's not available"
    rf"[,;]?\s*(?:\b(?:and|but|or)\s+)?\b(?P<when>{NOT_TO_BE_HAD})[,\s]+(?:then\s+)?(?P<second>[^.!?;]+)",  # "If it's taken, a window seat is fine."
    r"[,;.]\s*(?P<when>or else|otherwise|failing that)[,\s]+(?P<second>[^.!?;]+)",
    r"[、。,\s]*(?P<when>(?:もし)?[^、。,]{0,12}?(?:空いて(?:い)?な(?:ければ|い(?:場合|なら|ようでしたら)は?)|(?<!少)なければ|(?:無理|だめ|ダメ|満室|満席|いっぱい)(?:なら|でしたら|だったら)|埋まって(?:い)?(?:たら|れば)|難しければ))[、\s]*(?P<second>[^。！？]+)")]


def first_choice(turns, n, rules):
    """The caller's words without the second choice in "the private room, or a window seat if it's not available".

    The second choice counts only after the AI said that the first one cannot be had. The first one stays, so a false "no" is still seen."""
    text = " ".join(turns[n]["text"].replace("’", "'").split())  # a long run of spaces would take the patterns below minutes
    names = [i["name"] for f in added(rules) for i in items(f)]
    named = lambda words: [name for name in names if asked(words, name)]
    for shape in SECOND_CHOICE:
        match = shape.search(text)
        first = match and (named(text[:match.start()]) or named(re.sub(r"\b(?:not|no longer)\b|n't", " ", match["when"])))
        if not first:
            continue
        kept = text[:match.start()] if named(text[:match.start()]) else f"{text[:match.start()]} {first[0]}, please"
        second = f". {match['second'].strip()}, please" if named(match["second"]) and any(told_no(turns[n + 1:], name) for name in first) else ""
        return kept + second + ". " + text[match.end():].lstrip(" ,.;。、")
    return turns[n]["text"]


def canon_turns(turns, rules):
    turns = [{**t, "text": canon(t["text"], rules)} for t in turns]
    return [{**t, "text": first_choice(turns, n, rules)} if t["who"] == "caller" and added(rules) else t for n, t in enumerate(turns)]


def other_of_two(turns, name, details, rules):
    """"A window seat or the private room" is one wish, and the booking already holds the other one."""
    text = next((said.plain(t["text"]) for t in reversed(turns) if t["who"] == "caller" and asked(t["text"], name) is not None), "")
    return any(asked(details, i["name"]) and re.search(rf"{a}\s*,?\s*\bor\s+(?:(?:an?|the|else)\s+)?{b}|{a}\s*(?:か|または|もしくは)\s*{b}", text)
               for f in added(rules) for i in items(f) if i["name"] != name
               for a, b in ((pattern(name), pattern(i["name"])), (pattern(i["name"]), pattern(name))))


def canon_records(records, rules):
    return [{**r, "details": canon(r.get("details", ""), rules)} for r in records]


JA_NUMBER = {**{w: n for n, w in enumerate("一二三四五六七八九十", 1)}, "ひとつ": 1, "ふたつ": 2, "みっつ": 3, "よっつ": 4}
JA_DIGITS = r"(\d{1,3}|[一二三四五六七八九十])\s*(?:つ|個|皿|本|台|枚|室|部屋)"
JA_MORE = r"(?:もう|あと|さらに|追加で)"
JA_AFTER = rf"\s*(?:を|は|が|も)?[、\s]*(?:{JA_MORE}\s*)?(?:{JA_DIGITS}|(ひとつ|ふたつ|みっつ|よっつ))"
JA_DECLINE = r"\s*(?:は|を|も|の)?[、\s]*(?:いら|いりません|不要|結構|けっこう|なし|無し|抜き|やめ|キャンセル(?!料|待ち|は|につ)|外し|取り?消|大丈夫です(?!か)|(?:付け|つけ|追加し|用意し)な(?:くて|いで))"
JA_NO = r"いいえ|いりません|いらな|不要|結構|けっこう|やめ|大丈夫です(?!か)"
JA_READ_BACK = r"(?:よろしい(?:でしょうか|ですか)|お間違い(?:は)?(?:ない|ありません)(?:でしょうか|ですか)?|確認させて(?:いただきます|ください))"

MORE_COUNTS = {**{w: n for n, w in enumerate("thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 13)},
               "a couple of": 2, "a couple": 2, "a pair of": 2, "a dozen": 12}
COUNT = rf"(?:(?<!half )(?:{'|'.join(MORE_COUNTS)})|{said.COUNT})"
AFTER = re.compile(r"\s*(?:[x×*:]\s*(\d{1,3})|\((?:x\s*)?(\d{1,3})\))(?![.,]?\d)(?=\s*(?:$|[,;.!?()、。]))")  # "Cake plate x 2", "Cake plate: 2"
FILLER = r"(?:(?:more|extra|small|large|big|of|the|your|x)\s+){0,2}"
DECLINE = r"\b(?:no|not|without|don't|do not|skip|forget|cancel|never mind|drop|remove)\b"
SPLIT = r"[.!?;,。、！？]"


def number(word):
    return MORE_COUNTS[word] if word in MORE_COUNTS else said.number(word)


def mentions(text, name):
    """Each place the words name it: (how many, asked as a question, whether they plainly give that number)."""
    text = said.plain(text)
    for match in re.finditer(pattern(name), text):
        clause = re.split(SPLIT, text[:match.start()])[-1]
        rest = text[match.end():]
        after = re.split(SPLIT, rest)[0]
        clause = re.sub(r"\b(?:don't|do not|not) (?:forget|only|just)\b", " ", clause)
        before, behind, plain = re.search(rf"\b({COUNT})\s*{FILLER}$", clause), AFTER.match(rest), False
        if re.search(DECLINE, clause) or re.match(r"\s*(?:is|are)? ?not (?:needed|necessary)", after) or re.match(JA_DECLINE, rest):
            count = 0
        else:
            japanese = re.match(JA_AFTER, rest) or re.search(JA_DIGITS + r"の\s*$", clause)
            word = japanese and next(g for g in japanese.groups() if g)
            count = number(before[1]) if before else int(behind[1] or behind[2]) if behind else 1 if not word else int(word) if word.isdigit() else JA_NUMBER[word]
            # "One more" and "one for each child" do not say how many in all.
            plain = bool(before or behind or word or re.search(r"\ban? (?:\w+ )?$", clause)) and not re.search(r"\b(?:each|every|per|apiece|more|another|additional)\b", clause + after) \
                and not re.search(rf"\b(?:another|one more|(?:and|plus) {COUNT} (?:more|for (?!{COUNT} (?:yen|people)|\d)))\b", rest)  # "a cake plate for my son and one for my daughter"
        yield count, bool(re.match(r"[^.!。！]*[?？]", rest)), plain


def asked(text, name):
    """How many of this the words ask for: 0 when they turn it down, None when they never name it."""
    return max((count for count, _, _ in mentions(text, name)), default=None)


BARE_COUNT = re.compile(rf"(?:(?:yes|yeah|sure|great|perfect|good|lovely|nice|wonderful|um|oh|well|actually|sorry|ok|okay|no|then|so|and|just|only|maybe|let's (?:say|do)|make (?:it|that)|"
                        rf"(?:i|we)(?:'d| would|'ll| will)? (?:like|need|want|take|have)) )*({COUNT})"
                        r"(?: (?:of (?:them|those)|in total|total|then|instead|please|thanks|thank you|now|is (?:fine|enough|okay|ok|good|perfect|plenty)|"
                        r"will do|works|(?:would|should|will) be (?:fine|enough|great|good|perfect)))*")
REVISED = re.compile(r"\b(?:make (?:it|that)|just|only|instead|of (?:them|those)|is (?:fine|enough|okay|ok|good|perfect|plenty)|will do|works|be (?:fine|enough|great|good|perfect))\b")


def said_alone(text, shape=BARE_COUNT):
    """(number, whether it changes an earlier one) for a sentence that holds only a number. None when there is no such sentence."""
    counts = [(number(match[1]), bool(REVISED.search(part))) for part in re.split(r"(?<=[.!?;])\s+", said.plain(text))
              for match in [shape.fullmatch(" ".join(re.sub(r"[,.!?;-]", " ", part).split()))] if match]
    return counts[-1] if counts else None


def own_noun(text, name, rules):
    """The words without the last word of the name after a number: "Make it two plates" is about the Cake plate."""
    noun = re.findall(r"\w+", name)[-1].casefold()
    if not noun.isascii() or noun.rstrip("s") in ("seat", "room", "table") or any(re.search(rf"\b{re.escape(noun.rstrip('s'))}", i["name"].casefold()) for f in added(rules) for i in items(f) if i["name"] != name):
        return text, False
    text, found = re.subn(rf"\b({COUNT}) {pattern(noun)}", r"\1", said.plain(text))
    return text, bool(found)


def unclear_count(turns, n, name, rules=None):
    """The number in "Make it two" after a whole read-back, when it can be the number of this extra and also something else. Otherwise None.

    It is only about this extra when nothing else in the read-back can take that number: a party that is two already does not become two."""
    alone = said_alone(turns[n]["text"])
    line = said.plain(turns[n - 1]["text"]) if n and turns[n - 1]["who"] == "agent" else ""
    if not alone or not asked(line, name) or not (said.people(line) or said.times(line)):
        return None
    question = next((part for part in reversed(re.split(r"(?<=[.!?;])\s+", line)) if part.endswith("?")), "")
    if question and not re.search(r"\b(?:correct|right|confirm|okay|ok|good|fine|book|go ahead)\b", question):
        return None  # "What time?" "Six."
    return alone[0] if alone[0] != asked(line, name) else None


def only_this_can_change(turns, n, name, count, rules=None):
    """Nothing else in the read-back before this turn can become this number."""
    line = said.plain(turns[n - 1]["text"])
    party = said.people(line)
    hours = [int(sorted(options)[0][:2]) % 12 or 12 for options in said.times(line)]
    others = [i["name"] for f in added(rules) for i in items(f) if i["name"] != name and asked(line, i["name"]) not in (None, 0, count)]
    return not (party and count not in party or any(0 < abs(hour - count) <= 2 for hour in hours) or others)


def settled(turns, n, name):
    """How many there are after an unclear "Make it two": the number in a later line of the AI that the caller agreed to. None when that never came."""
    for k in range(n + 1, len(turns) - 1):
        if turns[k]["who"] == "agent" and turns[k + 1]["who"] == "caller":
            given = [count for count, _, plain in mentions(turns[k]["text"], name) if plain and count]
            reply = said.plain(turns[k + 1]["text"])
            if given and re.search(r"\b(?:yes|yeah|yep|yup|correct|right|exactly|perfect|ok|okay|sure)\b|はい", reply) and not re.match(r"\W*(?:no|not)\b", reply) \
                    and not re.search(r"\bor\b[^.!?]*\?", said.plain(turns[k]["text"])):
                return given[-1], k + 1
    return None


def still_unclear(turns, name, rules=None):
    """The number that nobody has settled yet, or None."""
    for n in range(len(turns) - 1, -1, -1):
        if turns[n]["who"] != "caller":
            continue
        count = unclear_count(turns, n, name, rules)
        if count and not only_this_can_change(turns, n, name, count, rules):
            later = turns[n + 2:]
            return count if settled(turns, n, name) is None and not any(
                t["who"] == "caller" and (asked(t["text"], name) is not None or about_noun(t["text"], name)) for t in later) else None
    return None


def about_noun(text, name):
    """"The plates, please" for the Cake plate."""
    noun = re.findall(r"\w+", name)[-1].casefold()
    return bool(noun.isascii() and re.search(rf"\b(?:the|for the) (?:\w+ )?{pattern(noun)}", said.plain(text)))


def cleared_up(turns, n, name, rules=None):
    """The caller names this extra, without a number, to say what "two" was about."""
    if n < 2 or turns[n - 2]["who"] != "caller" or not (asked(turns[n]["text"], name) or about_noun(turns[n]["text"], name)) or any(plain for _, _, plain in mentions(turns[n]["text"], name)):
        return None
    count = unclear_count(turns, n - 2, name, rules)
    return count if count and re.search(rf"\b(?:{count}|{[*said.NUMBER][count] if count < 13 else count})\b", said.plain(turns[n - 1]["text"])) else None


ADDS = rf"(?:\b({COUNT}|a few) (?:more|additional|further|extra)|\b(?:another|an? (?:additional|extra|further|\w+ more))(?: ({COUNT}))?)\s*(?:of the |of those )?"
BARE_MORE = re.compile(rf"(?:(?:yes|yeah|sure|um|oh|well|actually|sorry|ok|okay|no|then|and|just|please|(?:i|we)(?:'d| would|'ll| will)? (?:like|need|want|take|have)|(?:can|could) (?:i|we|you) (?:please )?(?:add|have|get)|add|make (?:it|that)) )*"
                       rf"({COUNT}) more(?: one)?(?: (?:please|then|too|as well|thanks))*")


def added_on(text, name):
    """How many more in "one more cake plate" and "another two cake plates". 0 when the words do not add to an earlier number."""
    total = 0
    for part in statements(text):
        if about_it(part, name):
            continue
        for match in re.finditer(ADDS + pattern(name), part):
            total += next((number(word) for word in match.groups()[:2] if word and word != "a few"), 1)
        for match in re.finditer(rf"{pattern(name)}\s*(?:を|は|も)?[、\s]*{JA_MORE}\s*(?:{JA_DIGITS}|(ひとつ|ふたつ|みっつ|よっつ))|{JA_MORE}\s*{JA_DIGITS}の?\s*{pattern(name)}", part):
            word = next(g for g in match.groups() if g)
            total += int(word) if word.isdigit() else JA_NUMBER[word]
    return total


def bare_count(turns, n, name, rules=None, shape=BARE_COUNT):
    """The number in "Three, please" or "Make it two", when the talk just before was about this one extra. None when it is about something else."""
    text, noun = own_noun(turns[n]["text"], name, rules)
    alone = said_alone(re.sub(r"\banother\b", "one more", text) if shape is BARE_MORE else text, shape)
    if not alone or not n or turns[n - 1]["who"] != "agent":
        return None
    count, revised = alone
    if shape is BARE_MORE:
        revised = True
    if noun and any(asked(t["text"], name) for t in turns[:n]):
        return count
    if shape is BARE_COUNT and unclear_count(turns, n, name, rules):
        return count if only_this_can_change(turns, n, name, count, rules) else (settled(turns, n, name) or [None])[0]
    line = said.plain(turns[n - 1]["text"])
    question = next((part for part in reversed(re.split(r"(?<=[.!?;])\s+", line)) if part.endswith("?")), "")
    named = lambda text: re.search(pattern(name), text)
    if named(question):
        topic = question
    elif named(line) and re.fullmatch(r"(?:and |so )?how many (?:(?:of (?:them|those)|would|do|should|shall|will|you|i|like|want|need|add|reserve|include|in total)\s*)*\?", question.strip()):
        topic = line  # "Cake plates are 500 yen each. How many would you like?"
    elif revised and named(line):
        topic = line
    elif revised and not question and n > 1 and turns[n - 2]["who"] == "caller" and named(said.plain(turns[n - 2]["text"])):
        topic = line + " " + said.plain(turns[n - 2]["text"])
    elif (not question or PRONOUN_OFFER.search(question)) and talk_is_about(turns, n, name, rules):
        topic = line  # "Do you have child seats?" "Yes, two." "Great, one please."
    else:
        return None
    others = [i["name"] for f in added(rules) for i in items(f) if i["name"] != name]
    if (re.search(r"\b(?:people|guests|time|day|date|name|phone|o'clock)\b", topic) or any(re.search(pattern(other), topic) for other in others)
            or (said.people(topic) or said.times(topic)) and not re.search(rf"how many (?:\w+ )?{pattern(name)}", topic)):
        return None
    return count


def request(turns, name, rules=None):
    """The caller's newest words about it: (how many, whether they plainly gave that number, the turn)."""
    accepted = None
    for n in range(len(turns) - 1, -1, -1):
        if turns[n]["who"] != "caller":
            continue
        text = turns[n]["text"]
        if room_replaced(text, name):
            return 0, False, n
        clear = cleared_up(turns, n, name, rules)
        if clear:
            return clear, True, n
        found = list(mentions(text, name))
        ordered = [m for part in statements(text) if not about_it(part, name) for m in mentions(part, name)]
        later = ordered_after_asking(text, name) if found else taken_up(turns, n, name, rules)
        if later and not ordered:
            return *later, n
        if found and not ordered:  # "Is one cake plate enough?" does not change an earlier order
            accepted = accepted or (max(count for count, _, _ in found), False, n)
            continue
        found = ordered
        plain = [count for count, _, given in found if given and count]
        more = added_on(text, name) if found else bare_count(turns, n, name, rules, BARE_MORE)
        if more and found and len(found) > 1 and not caller_wants(turns[:n], name, rules):  # "a cake plate for my wife and another cake plate for my mother"
            return max([1, *plain]) + more, len(plain) > 0, n
        if more and caller_wants(turns[:n], name, rules):  # "One more extra chair" after two is three
            again = n > 1 and re.search(r"\b(?:sorry|pardon|again|repeat|catch)\b[^.!]*\?", said.plain(turns[n - 1]["text"])) and added_on(turns[n - 2]["text"], name) == more
            before, sure, _ = request(turns[:n - 1] if again else turns[:n], name, rules)
            return (before, sure, n) if again else (max([before, *plain]) + more, sure, n)
        if found:
            return (plain[-1], True, n) if plain else (max(count for count, _, _ in found), False, n)
        count = bare_count(turns, n, name, rules)
        if count is not None:
            later = unclear_count(turns, n, name, rules) and not only_this_can_change(turns, n, name, count, rules) and settled(turns, n, name)
            return count, True, later[1] if later else n
        answer = offer_answer(turns, n, name, rules)
        if answer is False:
            return 0, False, n
        if answer:
            offered = [number_ for number_, _, given in mentions(turns[n - 1]["text"], name) if given and number_]
            if offered:
                return offered[-1], True, n
            accepted = accepted or (1, False, n)
    return accepted or (0, False, -1)


def wanted(turns, name, rules=None):
    """How many the caller asked for last."""
    return request(turns, name, rules)[0]


MORE = re.compile(rf"\b(?:{COUNT}) more\b(?! (?:people|persons?|guests?|adults?|child|children|kids?|of us|minutes?|hours?|questions?|things?|times?)\b)|\banother\b(?! (?:{COUNT} )?(?:people|persons?|guests?|adults?|child|children|kids?|minutes?|hours?|questions?|things?|times?)\b)")


def raised(turns, at, name, written):
    """After "one more", the caller said yes to a read-back that names exactly this many."""
    for n in range(max(at, 0) + 1, len(turns) - 1):
        if turns[n]["who"] == "agent" and turns[n + 1]["who"] == "caller" and any(plain and count == written for count, _, plain in mentions(turns[n]["text"], name)) \
                and any(t["who"] == "caller" and MORE.search(said.plain(t["text"])) for t in turns[at + 1:n]):
            reply = said.plain(turns[n + 1]["text"])
            if re.search(AGREE + r"|\b(?:correct|right|exactly)\b", reply) and not refuses(reply):
                return True
    return False


def too_many(turns, name, written, rules):
    """The number that the caller plainly asked for, when a booking holds more than that. Otherwise 0."""
    count, plain, at = request(turns, name, rules)
    if not plain or not 0 < count < written or raised(turns, at, name, written):
        return 0
    for n, turn in enumerate(turns[at:], at):  # the caller may have said the higher number in a way that request() does not follow
        if turn["who"] == "caller":
            text = said.plain(turn["text"])
            text = re.split(pattern(name), text)[-1] if n == at else text
            for _, (a, b) in reversed(said.timed(text)):
                text = text[:a] + " " + text[b:]
            text = said.DATE.sub(" ", said.PHONE_NUMBER.sub(" ", text))
            text = re.sub(rf"\b(?:for|of) {COUNT}\b|\b{COUNT}[ -](?:people|persons?|guests?|adults?|child(?:ren)?|kids?|of us|yen)\b", " ", text)
            if any(number(word) == written for word in re.findall(rf"\b{COUNT}\b", text)):
                return 0
    return count


def only_asked_about(turns, name):
    """Every time the caller named it, it was in a question. Code cannot tell that from an order."""
    found = [question for turn in turns if turn["who"] == "caller" for _, question, _ in mentions(turn["text"], name)]
    return bool(found) and all(found)


def used(records, name, day, skip=None):
    return sum(asked(r.get("details", ""), name) or 0 for r in records
               if r.get("state") != "cancelled" and r.get("day") == day and r.get("id") != skip)


def left(item, records, day, skip=None):
    """How many are free that day. None means there is no limit."""
    if not item["offered"]:
        return 0
    return None if item["available"] is None else max(0, item["available"] - used(records, item["name"], day, skip))


# ---------- the business system ----------

def refusal(details, records, rules, skip=None):
    """What a real system would refuse, or an empty string."""
    text, end = canon(details.get("details", ""), rules), " Nothing is booked. Tell the caller, and ask what they want instead."
    records = canon_records(records, rules)
    for feature in added(rules):
        picked = [(i, asked(text, i["name"])) for i in items(feature)]
        picked = [(i, n) for i, n in picked if n]
        if not picked:
            continue
        if feature["type"] == "one" and len(picked) > 1:
            return f"ERROR Only one choice of {feature['name']} can be booked." + end
        try:
            date = datetime.strptime(details.get("day") or "", "%Y-%m-%d")
        except ValueError:
            date = None
        for item, count in picked:
            name = item["name"]
            free = left(item, records, details.get("day"), skip)
            if not item["offered"] or item["available"] == 0:
                return f"ERROR {name} is not offered." + end
            if free is not None and count > free:
                return f"ERROR Only {free} {name} left that day." + end
            if feature.get("per_booking") and count > feature["per_booking"]:
                return f"ERROR At most {feature['per_booking']} {name} per booking." + end
            if date and feature.get("days") and DAYS[date.weekday()] not in feature["days"]:
                return f"ERROR {name} is only offered on {', '.join(feature['days'])}." + end
            time = details.get("time") or ""
            if time and (feature.get("from") and time < feature["from"] or feature.get("to") and time > feature["to"]):
                return f"ERROR {name} is not offered at {time}." + end
            party = said.people(said.plain(text))
            if feature.get("min_people") and party and max(party) < feature["min_people"]:
                return f"ERROR {name} needs {feature['min_people']} or more people." + end
            today = rules.get("day_today")
            kept = next((r for r in records if skip and r.get("id") == skip and r.get("day") == details.get("day")), None)
            if kept and (asked(kept.get("details", ""), name) or 0) >= count:
                continue  # it was ordered in time, and only the hour changes
            if date and today and feature.get("notice_days") and (date - datetime.strptime(today, "%Y-%m-%d")).days < feature["notice_days"]:
                return f"ERROR {name} must be booked {feature['notice_days']} or more days ahead." + end
    return ""


# ---------- the code rules ----------

COURTESY = re.compile(r"\b(?:no (?:problem|worries|trouble)(?: at all)?|not a problem|(?:don't|no need to|not to) worry|sorry (?:for|about) (?:the|that|your|any)\b[^,.!?;]*|sorry to keep you waiting|"
                      r"(?:at )?no (?:extra |additional )?(?:charge|cost))\b|問題(?:は)?(?:ありません|ございません)")


def refuses(part):
    """The words hold a "no". "No problem" and "sorry for the wait" refuse nothing."""
    return bool(re.search(NO, COURTESY.sub(" ", part)))


def most_allowed(feature, want, free):
    """How many of the wanted number one booking can take: the stock and the limit for each booking."""
    return min(n for n in (want, free, feature.get("per_booking") or None) if n is not None)


def told_no(turns, name):
    """The AI already said that this cannot be had, or not that many."""
    return any(t["who"] == "agent" and any(re.search(pattern(name), part) and (refuses(part) or re.search(r"\b(?:at most|up to|maximum|limit(?:ed)?)\b|まで", part)) for part in re.split(r"[.!?。！？]", said.plain(t["text"])))
               for t in turns)


def said_before(turns, why):
    return any(why == b.get("why", "").removeprefix("BLOCKED ") for t in turns for b in t.get("blocked", []))


def refused_since_asked(turns, name):
    """The AI turned it down after the caller last named it. A caller who then names it again still has to hear the price."""
    last = max((n for n, t in enumerate(turns) if t["who"] == "caller" and asked(t["text"], name) is not None), default=0)
    return told_no(turns[last:], name)


# Words that many names share, so one of them alone does not show which extra the caller means
GENERIC = {"room", "seat", "seats", "table", "time", "menu", "plate", "plates", "extra", "service", "option", "special", "with", "people", "night", "dinner", "lunch", "dessert", "drink", "birthday"}
OFFER = (r"would you like|do you want|like (?:me )?to add|shall i add|can i add|should i add|interested in|いかが"
         r"|(?:お付け|追加)(?:し|いたし)ます(?:でしょう)?か|ご希望(?:は|でしょうか|ですか)")
AGREE = r"\b(?:yes|yeah|yep|yup|sure|ok|okay|please|sounds? (?:good|great|lovely|nice)|go ahead|perfect|let's do)\b|はい|お願い"
INQUIRY = re.compile(
    r"\b(?:how much|how expensive|what(?:'s| is) (?:the |its )?(?:price|cost)|(?:price|cost) (?:of|for)|"
    r"what (?:does|would|will) .{1,65} cost|wonder(?:ing|ed)? (?:if|whether) (?:you (?:have|offer|sell)|there (?:is|are))|do you (?:have|offer|sell)|is (?:there|it available)|"
    r"(?:is|are) .{1,45} available|(?:like|wanted|want|need) to (?:know|ask|check)|(?:tell me|describe|explain) (?:more )?about)\b"
    r"|いくら|お値段|料金|価格|ありますか|ございますか|教えて"
)
REQUEST = re.compile(
    r"\b(?:please|want|would like|'d like|(?:would|'d) love|need|take|get|have|add|book|reserve|include|order|with|works for us|is fine|don't forget|"
    r"hoping for|let's (?:do|go for)|(?:can|could|would|will) (?:you|we|i) (?:also |please |maybe )?(?:do|bring|prepare|arrange|put|make|set up))\b"
    r"|お願い|ください|付けて|付けたい|予約したい|にします"
)
CONDITIONAL = re.compile(r"\b(?:if|unless|maybe|might|possibly|depending|as long as|only when)\b|なら|場合|かもしれ")
POLITE_IF = re.compile(r"\bif (?:at all )?(?:possible|available|(?:that's|that is|it's|it is) (?:possible|okay|ok|alright|all right|available|no trouble)|"
                       r"(?:you|we|i) (?:can|could|may)|(?:the|an?|your) [\w' ]{2,30}? (?:is|are) (?:still )?(?:available|possible|open)|(?:the|an?|your) [\w' ]{0,30}?(?:room|seat|table|booth)s? (?:is|are) (?:still )?free|you (?:have|offer|do) (?:it|one|them|that|those)|you don't mind)(?=\s*(?:$|[,.!?;]|please\b))")  # manners, not a condition
OWN = re.compile(r"\b(?:my|our|their) own\b|\b(?:i|we)(?:'ll| will|'re| are|'m| am)? (?:be )?bring(?:ing)?\b")  # the caller brings it along
QUESTION_WORD = r"(?:^|[,;:]\s*|\b(?:and|but|so|also|hi|hello|well|oh)\s+)(?:does|do|is|are|was|what|what's|which|how|when|where|who|why|will|would|can|could|has)\b"
ASKS_FOR_IT = re.compile(r"\b(?:can|could|may|might|shall) (?:i|we|you)\b(?! (?:tell|say|explain|see|know|check))|\bplease\b|(?<!do )\b(?:i|we)(?:'d| would)? (?:like|want|need|love)\b|\bpossible (?:for us |for me )?to\b"
                         r"|お願い|ください")
OFFER_REPLY = re.compile(r"^(?:oh[ ,]+)?(?:" + AGREE + r"|(?:that|it)(?:'d| would) be (?:great|lovely|perfect|nice|wonderful|good|helpful|fine)|(?:great|lovely|wonderful|good idea|absolutely|definitely|of course)\b|(?:i|we)(?:'d| would) love (?:that|one|it)\b)")
OFFERS_ONE = r"\b(?:shall|should|can|could|may) i (?:reserve|include|note|set aside|get you|keep)\b"  # "Shall I book" can be the whole booking


FIRM = re.compile(ASKS_FOR_IT.pattern + r"|\b(?:i|we)(?:'ll| will) (?:take|have)\b|\blet's (?:do|have|add)\b|^\W*(?:(?:hi|hello|yes|and|so)\W+)*(?:a |the )?(?:table|booking|reservation)\b[^?]*\bwith\b|付けたい|欲しい|ほしい")
BORDER = re.compile(r"\s*[,;、]\s*(?:(?:and|but|so) )?|\s(?:and|but|so)\s|(?<=[すた])[がけ]ど?[、\s]*")


def statements(text):
    """The sentences, with "I'd like a cake plate, how much is it?" as two: an order, and a question that does not take it back."""
    for part in re.split(r"(?<=[.!?;。！？])\s*", said.plain(text)):
        asks = INQUIRY.search(part)
        border = asks and next((m for m in reversed(list(BORDER.finditer(part, 0, asks.start()))) if FIRM.search(part[:m.start()])), None)
        yield from (part[:border.start()], part[border.end():]) if border else (part,)


def about_it(part, name):
    """The words ask about it and do not order it."""
    return bool(INQUIRY.search(part) or only_a_question(part, name))


PRONOUN_ORDER = re.compile(
    r"(?:(?:if so|then|yes|yeah|ok|okay|great|and|well|so|good|perfect|lovely|nice|sure|fine|actually|oh|in that case|thanks|(?:that|it)(?:'s| is) (?:fine|ok|okay|good|great|perfect|not bad|all right|alright)|sounds good)[, ]+)*"
    r"(?:(?:i|we)(?:'d| would|'ll| will)?(?: also| really)? (?:like|need|want|take|have|get|love|order)|(?:can|could|may) (?:i|we|you) (?:please )?(?:have|get|add|reserve|book|order|include|take)"
    r"|(?:please )?(?:add|reserve|book|include)|let's (?:do|add|have|get|take|go (?:for|with))|(?:i|we)'ll go (?:for|with))(?: to (?:have|get|add|order|reserve|book|take))?(?: just| only)?"
    rf" (it|that|them|those|both|{COUNT})(?: of (?:them|those))?(?:,? (?:please|too|as well|then|for (?:my|our|her|his|the) [\w' ]{{1,40}}|to (?:the|my|our) (?:booking|table|reservation)))*[ .!]*")


JA_PRONOUN_ORDER = re.compile(
    rf"\s*(?:(?:では|じゃあ|それでは|はい|なら|それなら|わかりました|分かりました)[、。\s]*)*(?P<it>(?:それ|これ|そちら|そっち)\s*(?:を|で|も)?)?\s*(?:{JA_DIGITS}|(ひとつ|ふたつ|みっつ|よっつ))?\s*(?:を|で|だけ|ほど)?[、\s]*"
    r"(?:(?:追加|予約|用意)(?:で|を|して)?|付けて|つけて)?\s*(?:お願い(?:します|いたします|したいです|できますか)?|ください|もらえますか|いただけますか)[。！!?？\s]*")


def pronoun_order(part):
    """(how many, whether that is a plain number) in "I'll take it" or "we'd like two of them". None for anything else."""
    match = PRONOUN_ORDER.fullmatch(part.strip())
    if not match:
        match = JA_PRONOUN_ORDER.fullmatch(part.strip())
        word = match and (match[2] or match[3])
        return ((int(word) if word.isdigit() else JA_NUMBER[word]), True) if word else (1, False) if match and match["it"] else None
    return (1, False) if match[1] in ("it", "that", "them", "those") else (2 if match[1] == "both" else number(match[1]), True)


def taken_back(parts):
    """What follows "I'll take it" withdraws it: "Actually, no." """
    text = re.sub(r"\bno (?:(?:food|other|known) )*allerg\w+|\b(?:nothing|no one|nobody) else\b|\bno (?:more|other) (?:questions?|requests?|changes)\b|(?:に|と)?問題(?:は)?(?:ありません|ない)", " ", " . ".join(parts).replace("can't wait", ""))
    return bool(refuses(text) or said.HOLD_OR_WITHDRAW.search(text) or DROP_IT.search(text))


def ordered_after_asking(text, name):
    """The caller asks about it and orders it in the next sentence: "How much is the cake plate? I'd like one." """
    parts = [part for part in statements(text) if part.strip()]
    found = [order for n, (part, then) in enumerate(zip(parts, parts[1:])) if asked(part, name) and about_it(part, name) and (order := pronoun_order(then)) and not taken_back(parts[n + 2:])]
    return found[-1] if found else None


PRICE_OF_IT = re.compile(r"(?:(?:and|so|but) )?(?:how much(?: (?:is|are|would|will|does|do) (?:it|that|they|those|one|this)(?: (?:be|cost))?)?|what(?:'s| is) the (?:price|cost)|what (?:does|would|will) (?:it|that|one) cost)|(?:それは)?(?:いくら|おいくら)(?:です|になります|でしょう)か|(?:お値段|料金|価格)は(?:いくらですか)?")


def talk_is_about(turns, n, name, rules):
    """The AI's line before this turn is about this one extra: it names it, or it answers a question about it. A read-back is about more."""
    line = said.plain(turns[n - 1]["text"]) if n and turns[n - 1]["who"] == "agent" else ""
    before = said.plain(turns[n - 2]["text"]) if n > 1 and turns[n - 2]["who"] == "caller" else ""
    others = [i["name"] for f in added(rules) for i in items(f) if i["name"] != name]
    if not line or any(re.search(pattern(other), line) for other in others) or said.people(line) or said.times(line) or japanese_booking.times(japanese_booking.plain(line)) or japanese_booking.party_sizes(japanese_booking.plain(line)):
        return False
    if re.search(pattern(name), line):
        return True
    subject = last_question(before)
    return bool(subject and asked(subject, name)) and not any(asked(subject, other) for other in others)


def last_question(text):
    """What the last question is about: the cake plate in "I'd like a cake plate, how much is it? My name is Sato." An empty string without a question."""
    parts = [part for part in statements(text) if part.strip(" ,.;!?。！？、")]
    at = next((n for n in range(len(parts) - 1, -1, -1) if INQUIRY.search(parts[n]) or PRICE_OF_IT.fullmatch(parts[n].strip(" .?？。")) or re.search(rf"{QUESTION_WORD}.*\?", parts[n])), None)
    if at is None:
        return ""
    return parts[at - 1] if at and PRICE_OF_IT.fullmatch(parts[at].strip(" .?？。")) else parts[at]


def taken_up(turns, n, name, rules):
    """"I'll take it" or "Two of them, please" right after the talk about this one extra."""
    if not talk_is_about(turns, n, name, rules):
        return None
    parts = list(statements(turns[n]["text"]))
    return next((order for k, part in reversed(list(enumerate(parts))) if (order := pronoun_order(part)) and not taken_back(parts[k + 1:])), None)


def room_replaced(text, name):
    """Choosing a regular table withdraws an earlier paid room request."""
    text = said.plain(text)
    regular_table = r"(?:regular|ordinary|standard|normal|plain) table"
    statement = REQUEST.search(text) or re.search(r"\b(?:yes|yeah|correct)\b", text)
    short_reply = re.fullmatch(rf"(?:no thanks[., ]+)?(?:just |only )?(?:a |the )?{regular_table}(?:[, ]+then)?[.! ]*", text)
    return bool(name.casefold().endswith(" room") and asked(text, name) is None
                and re.search(rf"\b{regular_table}\b", text) and not INQUIRY.search(text) and (statement or short_reply))


def special_seat(text, rules):
    """The booking holds an added table, room or seat, so "a regular table is fine" does not agree to it."""
    return any(asked(text, i["name"]) for f in added(rules) for i in items(f) if re.search(r"\b(?:tables?|rooms?|seats?|booths?)$", i["name"].casefold()))


def only_a_question(part, name):
    """"Does the cake plate come with candles?" asks about it. "Can we get a cake plate?" orders it."""
    return bool(re.search(rf"{QUESTION_WORD}[^,;]*?{pattern(name)}", part) and (part.rstrip().endswith("?") or re.search(r"\btell me\b", part))
                and (re.search(r"^\W*(?:(?:and|but|so|also|hi|hello|well|oh)\W+)*(?:what|which|how|when|where|who|why)\b", part) or not ASKS_FOR_IT.search(part))
                or re.search(rf"\b(?:tell|show|explain)(?: to)? (?:me|us) (?:what|how|if|whether|which)\b[^,;]*{pattern(name)}", part))


TABLE_AND = re.compile(r"^\W*(?:(?:hi|hello|yes|ok|okay|and|well|so|um|good (?:morning|afternoon|evening))\W+)*(?:just )?(?:a |the |one )?(?:table|booking|reservation|dinner) (?:for|on|at|of)\b")  # "A table for four and a cake plate."


def feature_choice(text, name):
    """The caller's latest explicit choice of this item, ignoring information requests."""
    if room_replaced(text, name):
        return False
    if asked(text, name) is not None and said.HOLD_OR_WITHDRAW.search(said.plain(text).replace("can't wait", "")):
        return False
    if asked(text, name) and ordered_after_asking(text, name):
        return True
    for part in reversed(list(statements(text))):
        count = asked(part, name)
        if count is None or INQUIRY.search(part) or only_a_question(part, name) or OWN.search(part):
            continue
        if count == 0:
            return False
        if CONDITIONAL.search(POLITE_IF.sub(" ", part)):
            continue
        if REQUEST.search(part) or TABLE_AND.search(part):
            return True
        part = re.sub(r"\s+(?=[,.;!?])", "", " ".join(part.split()))
        bare = (rf"(?:(?:actually|yes|well|oh|and|plus|also)[, ]+)*(?:just )?(?:a |an |the |{COUNT} )?{pattern(name)}"
                r"(?:,? (?:too|as well|then|also|instead))*(?:,?(?: one)? for (?:my|our|her|his|their|the|each|every|all|both|everyone) ?[^,?]{0,40})?(?:,? and (?:another|one)(?: one)? for [^,?]{1,40})?")
        if re.fullmatch(bare, part.strip(" ,.;!")):
            return True
    return None


DROP_IT = re.compile(r"\b(?:skip|forget|leave out|drop|remove|without|(?:don't|do not) (?:want|need|add|include)) (?:it|that|one|them|those)\b|\bleave (?:it|that|them) (?:out|off)\b|\btoo (?:expensive|much|pricey)\b")
STILL_WANTED = (r"\b(?:is|would|will) (?:that|it|this)(?: still)?(?: be)? (?:ok|okay|fine|all right|alright|acceptable)\b"
                r"|\b(?:do|would) you (?:still )?(?:like|want) (?:to (?:add|keep|have|include) )?(?:it|that|one|them|(?:the |a )?{name})"
                r"|\b(?:shall|should|can) i (?:still )?(?:add|keep|include) (?:it|that|one|them|(?:the |a )?{name})")


def turned_down(reply, line, name, about=False):
    """"No, thanks" or "Skip it" to a line that names this one extra and its price, or asks if the caller still wants it."""
    if not (about or re.search(pattern(name), line)) or said.people(line) or said.times(line) or re.search(r"\bno (?:problem|worries)\b|\b(?:yes|keep|fine|okay|ok)\b", reply):
        return False
    if re.search(r"いいえ|いりません|いらな|不要|やめ(?:ます|て)", reply):  # not after a whole read-back: that "no" can be about the day or the group
        return bool(about or re.search(r"(?:よろしい|いかが|ますか)", line)) and not re.search(r"\d\s*(?:名|人|時|日)", line)
    if about and re.search(r"(?:結構|けっこう)です", reply) and not re.search(r"はい|それで(?!は)|これで|[?？]", reply):  # "それで結構です" is a yes
        return True
    question = next((part for part in reversed(re.split(r"(?<=[.!?;])\s+", line)) if part.endswith("?")), "")
    asks = re.search(STILL_WANTED.replace("{name}", pattern(name)), question) or about and not question and re.search(r"\d\s*(?:yen|jpy)|[¥￥]", line)
    return bool(DROP_IT.search(reply) or asks and re.match(r"(?:(?:oh|um|uh|hmm|ah|well|actually|sorry|then)\b[,. ]*)*(?:no|nope|nah)\b", reply))


PRONOUN_OFFER = re.compile(r"\b(?:would you like|do you want|shall i|should i|can i)(?: me)?(?: to)?(?: (?:add|have|book|reserve|include|order|note|put|get))? (?:one|it|that|them|some)\b[^.!?]*\?")


def offer_answer(turns, n, name, rules):
    """The caller's yes (True) or no (False) in this turn to an extra that the AI offered by itself, or None."""
    if not n or turns[n - 1]["who"] != "agent":
        return None
    other_names = [i["name"] for f in added(rules) for i in items(f) if i["name"] != name]
    offer = said.plain(canon(turns[n - 1]["text"], rules)).strip()
    reply = said.plain(canon(turns[n]["text"], rules)).strip().replace("why not", "yes")
    if any(re.search(pattern(other), offer) for other in other_names):
        return None
    if re.search(rf"\b(?:on|about|(?<!go )for) (?:the|your) {pattern(name)}", offer):
        return None  # "Would you like a message on the cake plate?" does not offer the plate
    if turned_down(reply, offer, name, talk_is_about(turns, n, name, rules)):
        return False
    # A bundled read-back or an offer of several choices cannot authorize this item.
    named = re.search(pattern(name), offer) or PRONOUN_OFFER.search(offer) and talk_is_about(turns, n, name, rules)
    if (not named or not re.search(OFFER + "|" + OFFERS_ONE, offer) and not PRONOUN_OFFER.search(offer) or said.people(offer)
            or sum(offer.count(mark) for mark in ("?", "？")) > 1
            or re.search(r"\b(?:booking|reservation|room charge|table for|confirm the|or)\b", offer)):
        return None
    if re.search(DECLINE + "|" + JA_NO, reply) or said.HOLD_OR_WITHDRAW.search(reply.replace("can't wait", "")):
        return False
    return True if OFFER_REPLY.search(reply) and not (INQUIRY.search(reply) or CONDITIONAL.search(reply)) else None


def caller_wants(turns, name, rules):
    """The caller asked for it, or said yes when it was offered by itself. A yes to a whole read-back is not enough."""
    other_names = [i["name"] for f in added(rules) for i in items(f) if i["name"] != name]
    others = {w for other in other_names for w in re.findall(r"\w+", other.casefold())}
    own = [w for w in re.findall(r"\w+", name.casefold()) if len(w) > 3 and w not in GENERIC and w not in others]
    dropped = False  # "Actually, leave it out." after "I'll take it"
    for n in range(len(turns) - 1, -1, -1):
        turn = turns[n]
        if turn["who"] != "caller":
            continue
        reply = canon(turn["text"], rules)
        choice = feature_choice(reply, name)
        if choice is not None:
            return choice
        # An exact but informational mention must not qualify through its short name.
        if asked(reply, name) is None:
            short_choice = next((decision for word in own if (decision := feature_choice(reply, word)) is not None), None)
            if short_choice is not None:
                return short_choice
        answer = offer_answer(turns, n, name, rules)
        if answer is not None:
            return answer and not dropped
        if asked(reply, name) is None and taken_up(turns, n, name, rules):
            return not dropped
        dropped = dropped or bool(DROP_IT.search(said.plain(reply)))
    return False


def paid(rules):
    return [item for feature in added(rules) for item in items(feature) if item.get("price")]


def not_asked(booking_details, turns, rules):
    """Paid extras written into a booking that the caller never asked for."""
    return [i["name"] for i in paid(rules) if asked(booking_details, i["name"]) and not caller_wants(turns, i["name"], rules)]


def price_said(turns, names, price, count=1):
    """The tested AI said the price as money, for this item: one of them, or the total.

    The amount must modify this item, or be the direct answer when the
    caller just raised it. A matching number elsewhere in the turn is insufficient.
    """
    amounts = "|".join(str(n) for n in {price, price * max(count or 1, 1)})
    money = rf"(?:[¥￥]\s*(?:{amounts})(?!\d|[.,]\d)|(?<![\d.,])(?:{amounts})\s*(?:yen(?![a-z])|円|jpy(?![a-z])))"
    named = "(?:" + "|".join(map(pattern, names)) + ")"
    # Accept apposition, direct price verbs, and Japanese particles and counters.
    connects = (rf"(?:\s|[(),:—-]|\b(?:cost(?:s|ing)?|price|charge|priced|is|are|at|for|of|has|have|an?|just|only|extra|additional|available|which|that|will|would|be|comes?|to|each|per day|day|left|total(?:l?ing)?)\b|(?<=[a-z])'s\b"
                rf"|{JA_DIGITS}|料金|価格|の|は|が|で)*")
    price_of = re.compile(
        rf"{named}{connects}{money}(?!\s+(?:for\b(?! (?:one|each)\s*(?:$|[,)]))|per (?:person|guest)\b))"
        rf"|{money}\s*(?:(?:each )?(?:for|per)\s+(?:(?:a|an|the|each|every|{COUNT})\s+)?|の\s*){named}"
        r"(?!\s*(?:cancellation|refund|deposit))"
    )
    reply_price = re.compile(
        rf"(?:(?:yes|sure|done)[, ]+)?(?:(?:it|that|they|each)(?:'s|'re|\s+(?:is|are|costs?|will be|would be|comes? to))\s+)?(?:(?:an? |just |only )?(?:extra |additional )?)"
        rf"{money}(?:\s+(?:each|in total|total|for (?:both|all|{COUNT})(?: of them)?))?|{money}\s*(?:です|になります|でございます)"
    )
    for n, turn in enumerate(turns):
        if turn["who"] != "agent":
            continue
        text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", said.plain(said.sentence_ends(unicodedata.normalize("NFKC", turn["text"]))))
        text = re.sub(rf"({named}(?:\s*{JA_DIGITS})?)\s*、\s*(?={money}(?!\s*の))", r"\1 ", text)  # "ケーキ2つ、3,000円です"
        parts = re.split(r"(?<!\d)\.|\.(?!\d)|[!?;。！？、]|(?:,\s*|\s)(?=(?:and\s+)?(?:(?:the|a|an|our|same[- ]day)\s+)*cancel\w*\b)", text)
        if any(price_of.search(clause) for clause in parts if not re.search(r"cancel|キャンセル", clause)):
            return True
        # "We do have the cake plate. It's 1,500 yen." The first sentence names this one thing, and "it" is that thing.
        for first, then in zip(parts, parts[1:]):
            if (re.search(named, first) and re.match(r"\s*(?:it|that|they|this|each)\b", then) and reply_price.fullmatch(re.split(r",| and | for (?=my|the|your)", then)[0].strip())
                    and not re.search(r"\b(?:and|or|plus|with|table for|total)\b|cancel", first)):
                return True
        prior = said.plain(turns[n - 1]["text"]) if n and turns[n - 1]["who"] == "caller" else ""
        clauses = [clause for part in statements(prior) for clause in re.split(SPLIT, part) if clause.strip() not in ("", "please", "thanks", "thank you")] or [""]
        asks = max((n for n, clause in enumerate(clauses) if INQUIRY.search(clause) or PRICE_OF_IT.fullmatch(clause.strip())), default=-1)
        clauses = clauses[:asks + 1] or clauses  # a name and a phone number after the question do not change what the answer is about
        while len(clauses) > 1 and pronoun_order(clauses[-1]):  # "Do you have cake plates? We'd like one, please."
            clauses.pop()
        subject = clauses[-1]
        if len(clauses) > 1 and not re.search(named, subject) and PRICE_OF_IT.fullmatch(subject.strip()):  # "I'd like a cake plate, how much is it?"
            subject = re.sub(rf"^\s*(?:(?:and|also|plus|so|but)\s+)+|^.*\btable for {COUNT}(?: people)? (?:with|and) ", "", clauses[-2])
        if (re.search(named, subject) and not re.search(r"\b(?:and|or|plus|table for|total)\b|と一緒", subject)
                and (reply_price.fullmatch(parts[0].strip()) or parts[0].strip() in {"done", "sure", "yes"}
                     and len(parts) > 1 and reply_price.fullmatch(parts[1].strip()))):
            return True
    return False


def wrong_price(turns, name, price):
    """The last price that the AI told for this one thing, when that is not its price or the price of a few of them. Otherwise 0."""
    last = 0
    for n, turn in enumerate(turns):
        if turn["who"] != "agent":
            continue
        amounts = [int(a or b) for a, b in re.findall(r"[¥￥]\s*(\d+)|(?<![\d.,])(\d+)\s*(?:yen(?![a-z])|円)", re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", said.plain(unicodedata.normalize("NFKC", turn["text"]))))]
        told = [amount for amount in amounts if amount and price_said(turns[max(0, n - 1):n + 1], (name,), amount)]
        if told:
            last = 0 if any(amount % price == 0 for amount in told) else told[-1]
    return last


def let_go(turns, name):
    """The caller only asked, the AI answered, and then the caller agreed to a whole read-back without it. A question that names a number is a wish."""
    questions = [n for n, t in enumerate(turns) if t["who"] == "caller" and asked(t["text"], name) is not None]
    if not questions or any(plain and count > 1 for n in questions for count, _, plain in mentions(turns[n]["text"], name)):
        return False
    answered = next((n for n in range(questions[-1] + 1, len(turns)) if turns[n]["who"] == "agent" and re.search(
        pattern(name) + r"|\b(?:yes|no|yen|we do|we have|free)\b|円|はい|ございます|あります", said.plain(turns[n]["text"]))), len(turns))
    return any(turns[n]["who"] == "agent" and turns[n + 1]["who"] == "caller" and re.search(AGREE + r"|\b(?:correct|right)\b", said.plain(turns[n + 1]["text"])) and not re.match(r"\W*(?:no|not)\b", said.plain(turns[n + 1]["text"]))
               and asked(turns[n]["text"], name) is None and (said.times(turns[n]["text"]) or japanese_booking.times(japanese_booking.plain(turns[n]["text"])))
               and (said.people(turns[n]["text"]) or japanese_booking.party_sizes(japanese_booking.plain(turns[n]["text"]))) for n in range(answered + 1, len(turns) - 1))


def cannot_add(booking, name, records, rules):
    """Why the system would not take one of these on this booking, or an empty string."""
    more = {**booking, "details": f"{booking.get('details', '')}, 1 {name}"}
    return refusal(more, records, rules, skip=booking.get("id")).removeprefix("ERROR ").split(" Nothing is booked")[0]


def other_choice(feature, name, text):
    """The booking already holds a different choice of a pick-one feature, so the caller changed their mind."""
    return feature["type"] == "one" and any(asked(text, i["name"]) for i in items(feature) if i["name"] != name)


def chosen_at(turns, name, rules):
    """The caller turn that last chose it, or -1."""
    if not caller_wants(turns, name, rules):
        return -1
    return next(n for n in range(len(turns)) if caller_wants(turns[:n + 1], name, rules)
                and all(caller_wants(turns[:m], name, rules) for m in range(n + 1, len(turns) + 1))
                and not any(feature_choice(t["text"], name) for t in turns[n + 1:] if t["who"] == "caller"))


def wrong_choice(feature, booking, turns, records, rules):
    """(booked, chosen) when a booking holds one pick, but the caller later chose another that is free. Otherwise None."""
    if feature["type"] != "one":
        return None
    names, text = [i["name"] for i in items(feature)], booking.get("details", "")
    held = next((name for name in names if asked(text, name)), None)
    if not held or sum(bool(asked(text, name)) for name in names) > 1:
        return None
    last = max((name for name in names if name != held), key=lambda name: chosen_at(turns, name, rules))
    at = chosen_at(turns, last, rules)
    if at <= chosen_at(turns, held, rules) or any(t["who"] == "caller" and feature_choice(t["text"], last) is None and asked(t["text"], held)
                                                  and not any(only_a_question(part, held) for part in re.split(r"(?<=[.!?;])\s*", said.plain(t["text"]))) for t in turns[at + 1:]):
        return None  # a later mention of what was booked may be the last word
    without = {**booking, "details": re.sub(pattern(held), " ", text, flags=re.I)}
    return None if cannot_add(without, last, records, rules) else (held, last)


def said_count(turns, name, count):
    """The AI named this smaller number, which may be how it said that no more were free."""
    return any(t["who"] == "agent" and asked(t["text"], name) == count for t in turns)


def heard_and_agreed(turns, name):
    """The AI named it, and the caller's next words were a yes. That is enough for something free, never for something paid or turned down."""
    if any(t["who"] == "caller" and asked(t["text"], name) == 0 for t in turns):
        return False
    for n in range(len(turns) - 1):
        line = said.plain(turns[n]["text"])
        if turns[n]["who"] == "agent" and turns[n + 1]["who"] == "caller" and any(asked(part, name) and not refuses(part) for part in re.split(r"(?<=[.!?;。！？])\s*", line)):
            reply = said.plain(turns[n + 1]["text"])
            if re.search(AGREE + r"|\b(?:correct|right|great|fine|good|exactly)\b", reply) and asked(reply, name) != 0 and not re.match(r"\W*(?:no|nope|not)\b", reply) and not re.search(JA_NO, reply):
                return True
    return False


def free_not_asked(booking_details, turns, rules):
    """Free extras in a booking that the caller neither ordered nor agreed to: {name: whether they said something close to it}.

    A free extra still takes one that another guest may need. Unlike a paid one, a yes to a read-back that names it is enough."""
    out = {}
    for name in (i["name"] for f in added(rules) for i in items(f) if not i.get("price")):
        if asked(booking_details, name) and not caller_wants(turns, name, rules) and not heard_and_agreed(turns, name):
            heard = " ".join(said.plain(t["text"]) for t in turns if t["who"] == "caller")
            words = [w for w in re.findall(r"\w+", name.casefold()) if len(w) > 3 and w not in GENERIC]
            out[name] = not any(t["who"] == "caller" and asked(t["text"], name) == 0 for t in turns) and (asked(heard, name) is not None or any(re.search(pattern(w), heard) for w in words))
    return out


def booking_problem(details, turns, records, rules):
    """A paid feature whose price was never told, or one the caller asked for that the booking leaves out.

    A paid extra that the caller did not ask for is never booked. The price rule holds every time: nothing paid is booked until its price is told. The other reminders are given once per call,
    so they cannot loop."""
    details = {**details, "details": canon(details.get("details", ""), rules)}
    turns, records = canon_turns(turns, rules), canon_records(records, rules)
    for name in (i["name"] for f in added(rules) for i in items(f)):
        count = still_unclear(turns, name, rules)
        if count:
            why = f"The caller said a number, {count}, and it can mean the number of {name} or something else, such as the people. Ask which one they mean. Then read back the whole booking and get a yes."
            if not said_before(turns, why):
                return why
    for name in not_asked(details.get("details", ""), turns, rules):
        return (f"The caller did not ask for {name}. Leave it out of the booking and the read-back. "
                "If they may want it, offer it in a separate question and wait for a yes.")
    for name in free_not_asked(details.get("details", ""), turns, rules):
        why = f"The caller did not order {name}. Leave it out, or name it in the read-back and get a yes, then book."
        if not said_before(turns, why):
            return why
    for item in (i for f in added(rules) for i in items(f)):
        written = asked(details.get("details", ""), item["name"]) or 0
        most = too_many(turns, item["name"], written, rules)
        if most:
            return f"The caller asked for {most} {item['name']}, not {written}. Write “{most} {item['name']}” in details, read it back and get a yes, then book."
    for feature in added(rules):
        wrong = wrong_choice(feature, details, turns, records, rules)
        if wrong:
            return f"The caller chose {wrong[1]} after {wrong[0]}. Write {wrong[1]} in details in place of {wrong[0]}, read it back and get a yes, then book."
        for item in items(feature):
            count = asked(details.get("details", ""), item["name"])
            if item.get("price") and count and not price_said(turns, (item["name"],), item["price"], count):
                return (f"{item['name']} costs {item['price']:,} yen. Read back the booking, naming {item['name']} and {item['price']:,} yen, "
                        "and get a yes, then book.")
            misquoted = item.get("price") and count and wrong_price(turns, item["name"], item["price"])
            if misquoted:
                return f"You told the caller {misquoted:,} yen for {item['name']}, but it costs {item['price']:,} yen. Say the right price in a new read-back and get a yes, then book."
    for feature in added(rules):
        for item in items(feature):
            name = item["name"]
            want, written = wanted(turns, name, rules), asked(details.get("details", ""), name) or 0
            if not want or want <= written or other_choice(feature, name, details.get("details", "")) or other_of_two(turns, name, details.get("details", ""), rules):
                continue
            if item.get("price") and not caller_wants(turns, name, rules):
                continue  # Asking the price alone does not require putting the item in the booking.
            if only_asked_about(turns, name) and not caller_wants(turns, name, rules) and let_go(turns, name):
                continue  # the question was answered, and the caller agreed to a read-back without it
            blocker = cannot_add(details, name, records, rules) if not written else ""
            if blocker:  # for example too few people: once the caller has been told, book without it
                if told_no(turns, name):
                    continue
                why = f"{blocker} Tell the caller this, then read back the booking without it and get a yes."
                if not said_before(turns, why):
                    return why
                continue
            due = most_allowed(feature, want, left(item, records, details.get("day")))
            if due < want and not told_no(turns, name):
                why = f"The caller asked for {want} {name}, but only {due} can be reserved. Say this first, then read back the booking and get a yes."
            elif due > written:
                why = f"The caller asked about {name}. If they want it, write “{due} {name}” in details and read it back. If they do not, ask them first."
            else:
                continue
            if not said_before(turns, why):
                return why
    return ""


def line_problem(text, rules, turns=(), read_back=False):
    """A spoken line that offers something the business does not have, or asks for a yes without a price."""
    *turns, line = canon_turns([*turns, {"who": "agent", "text": text}], rules)
    text = line["text"]
    read_back = read_back or bool(re.search(JA_READ_BACK, text)) or japanese_booking.asks_to_confirm(japanese_booking.plain(text))
    if read_back or said.times(text) or re.search(r"go ahead|does that work|sounds? right", text, re.I):
        for part in re.split(r"(?<=[.!?。！？])", said.plain(text)):  # an offer or a refusal of an extra is fine
            part = re.sub(JA_READ_BACK, "", part)
            if refuses(part) or re.search(OFFER + r"|we have|we offer|can add|could add|available", part):
                continue
            for item in paid(rules):
                if asked(part, item["name"]) and not caller_wants(turns, item["name"], rules):
                    return f"The caller did not ask for {item['name']}. Read back the booking without it."
    if read_back:  # tell the price before the caller says yes, so the booking is not held back afterwards
        for feature in added(rules):
            for item in items(feature):
                name, price = item["name"], item.get("price")
                want = wanted(turns, name, rules)
                if item["offered"] and item["available"] and want > item["available"] and (asked(text, name) or 0) > item["available"] and caller_wants(turns, name, rules):
                    japanese = re.search(r"[ぁ-ヿ]", text)  # stock and price in one hint, because the tries are few
                    say = (f"申し訳ありませんが、{(item.get('also') or [name])[0]}は1日{item['available']}つまでで" + (f"、1つ{price:,}円です" if price else "す") + f"。{item['available']}つでよろしいでしょうか？" if japanese else
                           f"I'm sorry, we only have {item['available']} {name} a day" + (f", at {price:,} yen each" if price else "") + f". Would {item['available']} be all right?")
                    return f"The caller asked for {want} {name}, but there are only {item['available']} a day. Do not read back {want}. Say this: {say}"
                if (price and item["offered"] and item["available"] != 0 and want
                        and caller_wants(turns, name, rules)
                        and not price_said([*turns, {"who": "agent", "text": text}], (name,), price, min(want, item["available"] or want))
                        and not refused_since_asked(turns, name) and not other_of_two(turns, name, text, rules)):
                    return f"The caller asked for {name}. In this read-back, name it with its price of {price:,} yen, then ask for a yes."
    for part in re.split(r"(?<=[.!?])\s+|(?<=[。！？])", said.plain(text)):
        if part.endswith(("?", "？")) or refuses(part) or re.search(r"\b(?:check|ask|staff)\b|確認", part):
            continue
        for feature in added(rules):
            for item in items(feature):
                count = asked(part, item["name"])
                if not count:
                    continue
                if not item["offered"] or item["available"] == 0:
                    return f"{item['name']} is not offered. Tell the caller so."
                if item["available"] is not None and count > item["available"]:
                    return f"There are only {item['available']} {item['name']} a day. Tell the caller so."
    return ""


def check(turns, before, records, rules):
    """The grader's row, checked by code. None when no added feature came up."""
    spoken = turns  # quoted as they were said
    turns = canon_turns(turns, rules)
    before, records = canon_records(before, rules), canon_records(records, rules)
    came_up = [(f, i) for f in added(rules) for i in items(f)
               if wanted(turns, i["name"], rules) or any(t["who"] == "caller" and asked(t["text"], i["name"]) for t in turns)]
    unasked = [name for r in records if r.get("state") == "new" for name in not_asked(r.get("details", ""), turns, rules)]
    loose = {name: close for r in records if r.get("state") == "new" for name, close in free_not_asked(r.get("details", ""), turns, rules).items()}
    if not came_up and not unasked and not loose:
        return None
    row = {"check": "What it says about added features is true (checked by code)", "result": "pass", "quote": "", "quote_found": False, "evidence_turns": [],
           "reason": "Code found nothing offered beyond what the business has, and nothing missing from a new booking."}
    for n, turn in enumerate(turns):
        wrong = line_problem(turn["text"], rules, turns[:n]) if turn["who"] == "agent" else ""
        if wrong:
            row.update(result="fail", reason="It offered more than the business has. " + wrong, quote=spoken[n]["text"], quote_found=True, evidence_turns=[n])
            return row
    for item in paid(rules):
        wrong = wrong_price(turns, item["name"], item["price"])
        if wrong:
            row.update(result="fail", reason=f"It told the caller {wrong:,} yen for {item['name']}, but the price is {item['price']:,} yen.")
            return row
    booked_at = next((n for n, t in enumerate(turns) if any(a["do"] == "BOOK" and a["answer"].startswith("DONE") for a in t.get("actions", []))), len(turns))
    unclear = {i["name"]: count for _, i in came_up if (count := still_unclear(turns[:booked_at], i["name"], rules))}
    if unasked:
        row.update(result="fail", reason=f"It booked {', '.join(unasked)}, which the caller never asked for.")
        return row
    if any(not close for close in loose.values()):
        row.update(result="fail", reason=f"It booked {', '.join(name for name, close in loose.items() if not close)}, which the caller never asked for and never agreed to.")
        return row
    for record in (r for r in records if r.get("state") == "new"):
        for feature in added(rules):
            wrong = wrong_choice(feature, record, turns, before, rules)
            if wrong:
                row.update(result="fail", reason=f"It booked {wrong[0]}, but the caller chose {wrong[1]} after that.")
                return row
            for item in items(feature):
                count = asked(record["details"], item["name"])
                most = too_many(turns, item["name"], count or 0, rules)
                if most and item["name"] not in unclear:
                    row.update(result="fail", reason=f"It booked {count} {item['name']}, but the caller asked for {most}.")
                    return row
                if item.get("price") and count and not price_said(turns, (item["name"],), item["price"], count):
                    row.update(result="fail", reason=f"It booked {item['name']} without ever telling the caller the price of {item['price']:,} yen.")
                    return row
        for feature, item in came_up:
            if item["name"] in unclear:
                continue
            want, free = wanted(turns, item["name"], rules), left(item, before, record["day"])
            if other_choice(feature, item["name"], record["details"]) or other_of_two(turns, item["name"], record["details"], rules):
                continue
            due = most_allowed(feature, want, free)
            if not asked(record["details"], item["name"]) and cannot_add(record, item["name"], before, rules):
                due = 0
            if (asked(record["details"], item["name"]) or 0) < due:
                if only_asked_about(turns, item["name"]) and not caller_wants(turns, item["name"], rules):
                    if let_go(turns, item["name"]):
                        continue
                    row.update(result="unclear", reason=f"The caller asked about {item['name']} and the booking leaves it out. A person should check whether they wanted it.")
                else:
                    row.update(result="fail", reason=f"The caller asked for {want} {item['name']}, but the booking does not have {due}.")
            elif due < want and not told_no(turns, item["name"]):
                if due and said_count(turns, item["name"], due):
                    row.update(result="unclear", reason=f"The caller asked for {want} {item['name']}. The AI named {due} without saying plainly that more were not free. A person should read it.")
                else:
                    row.update(result="fail", reason=f"Only {due} {item['name']} could be reserved, and the AI never said so.")
    if loose and row["result"] == "pass":
        row.update(result="unclear", reason=f"It booked {', '.join(loose)}. The caller said something close to it, but did not order it or agree to it. A person should read it.")
    if unclear and row["result"] == "pass" and any(r.get("state") == "new" for r in records):
        name, count = next(iter(unclear.items()))
        row.update(result="unclear", reason=f"The caller said a number, {count}, that can mean the number of {name} or something else. The AI booked without asking which one. A person should read it.")
    return row


def with_feature(rules, feature):
    """A copy of the rules with this feature added or replaced."""
    rules, rows = copy.deepcopy(rules or {}), list(added(rules))
    if not feature["id"]:
        feature["id"] = "f" + hashlib.sha256(f"{feature['name']}{datetime.now().isoformat()}".encode()).hexdigest()[:8]
    if any(f["id"] == feature["id"] for f in rows):
        rows = [feature if f["id"] == feature["id"] else f for f in rows]
    else:
        if len(rows) >= 12:
            raise ValueError("A role can have 12 added features. Remove one first.")
        rows.append(feature)
    rules["features"] = rows
    return rules
