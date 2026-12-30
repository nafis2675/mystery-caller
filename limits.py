"""Two rules of a business that the AI could miss: the youngest patient, and a change of the number of people. Code only."""
import re

import said

CHILD = r"(?:(?:grand)?(?:daughters?|sons?|child(?:ren)?|kids?)|bab(?:y|ies)|toddlers?|infants?|newborns?|little (?:girl|boy|one)s?|nieces?|nephews?)"
N = rf"(?:{said.COUNT})"
PATIENT = re.compile(rf"\bfor (?:my|our|a|the|his|her) (?:[\w'-]+ ){{0,3}}?{CHILD}\b"
                     rf"|\b(?:my|our) (?:[\w'-]+ ){{0,3}}?{CHILD} (?:needs?|has|have|should|could|can|wants?|would|is due)\b"
                     rf"|\b(?:bring|book|see|take|accept|treat) (?:in )?(?:my |our |an? |the )?(?:[\w'-]+ ){{0,3}}?{CHILD}\b")
NOT_AN_AGE = r"(?![- ]?(?:p\.?m|a\.?m|o'clock|people|persons?|guests?|days?|weeks?|months?|minutes?|hours?|times?|of|appointments?|teeth|tooth|:)|[\d:.,]*\d)"
AGE = re.compile(rf"\b(?P<soon>almost |nearly |not quite |turning |turns |about to turn |not yet )?(?P<a>{N})(?: and a half)?[- ]years?[- ]olds?\b"
                 rf"|\b(?P<months>{N})[- ]months?[- ]olds?\b"
                 rf"|\b(?:just|has|recently|already|he|she|they|{CHILD}) (?:just )?turned (?P<b>{N})\b{NOT_AN_AGE}"
                 rf"|\b(?:(?:she|he)(?:'s| is)|{CHILD} is|who(?:'s| is)) (?:only |just |now )?(?P<soon2>almost |nearly |not quite |turning |not yet )?(?P<c>{N})\b{NOT_AN_AGE}"
                 rf"|\b(?:aged?|age of) (?P<d>{N})\b{NOT_AN_AGE}")
LIMIT = re.compile(rf"\bchildren (?:are (?:welcome|seen|accepted) |can come )?from (?:the )?age (?:of )?({N})\b", re.I)
ASKED_AGE = re.compile(r"\bhow old\b|\b(?:his|her|their|child's|daughter's|son's|the|your \w+'s) age\b", re.I)


def words(turns, who):
    return " . ".join(said.plain(t["text"]) for t in turns if t["who"] == who)


def youngest(context):
    """The age from which the business sees children, as its profile says it, or None."""
    found = LIMIT.search(context or "")
    return said.number(found[1].lower()) if found else None


def child_is_patient(turns):
    """The call is about a new visit for a child, not for the caller and not about a visit that is already booked."""
    own = words(turns, "caller")
    return bool(PATIENT.search(own)) and not re.search(r"\b(?:cancel\w*|reschedul\w*|mov(?:e|ing)|chang(?:e|ing))\b|\b(?:already|existing) (?:have|has|booked|appointment)\b", own)


def ages(turns):
    """The ages in full years that the caller gave. "Almost three" is two."""
    out = []
    for m in AGE.finditer(words(turns, "caller")):
        if m["months"]:
            out.append(said.number(m["months"]) // 12)
        else:
            out.append(said.number(m["a"] or m["b"] or m["c"] or m["d"]) - bool(m["soon"] or m["soon2"]))
    return out


def told_age(text, limit):
    names = [str(limit)] + [w for w, n in said.NUMBER.items() if n == limit]
    return bool(re.search(rf"\b(?:from|under|below|age|aged|until|least|than|turns|is|are) (?:the )?(?:age )?(?:of )?(?:{'|'.join(names)})\b|\b(?:{'|'.join(names)}) (?:years|or older|and (?:up|older|over))\b", said.plain(text)))


def too_young(turns, limit):
    """The age of a child that the business does not see, or None."""
    young = [a for a in ages(turns) if a < limit] if limit and child_is_patient(turns) else []
    return min(young) if young else None


def age_line(text, turns, limit):
    """Why this line must not be spoken, or an empty string."""
    if not limit or not child_is_patient(turns):
        return ""
    own = [t["text"] for t in turns if t["who"] == "agent"] + [text]
    if too_young(turns, limit) is not None:
        return "" if any(told_age(t, limit) for t in own) else (
            f"The child is too young. Say in this line that the clinic sees children from age {limit}, so you cannot book this visit, and say sorry. Do not ask for booking details.")
    if not ages(turns) and "?" in text and not any(ASKED_AGE.search(t) for t in own):
        return f"The clinic sees children from age {limit}. Ask first how old the child is, and ask only that."
    return ""


# ---------- another number of people ----------

CHANGES = re.compile(r"\b(?:chang\w*|updat\w*|mak(?:e|ing) (?:it|that|your|the)|increas\w*|reduc\w*|add\w*|mov\w*|switch\w*|instead of)\b")


MORE = re.compile(rf"\b(?:{N}|an) (?:more|extra|additional|fewer|less) (?:people|persons?|guests?)\b|\badding (?:just |only )?(?:the |that )?{N} (?:people|persons?|guests?)\b")
PLAIN_YES = re.compile(r"^(?:(?:oh|ah|great|perfect|okay|ok),? )?(?:yes|yeah|yep|yup|correct|exactly|right|sure|that's (?:right|correct|it)|that is (?:right|correct)|please do|go ahead)\b")
DOUBT = re.compile(r"\b(?:no|not|nope|but|wait|actually|unless|if|instead|first|hold on|hang on|except|wrong|before|think|unsure|cancel\w*)\b|n't\b")


def agrees(answer, today, record):
    """A yes in the caller's own words, such as "yes, that's exactly what I'm asking for"."""
    return said.agrees(answer, today, "move", f"{record['name']} {record['details']}") or bool(PLAIN_YES.search(answer.strip()) and not DOUBT.search(answer))


def size_problem(record, size, spoken, answer, today, others):
    """Why another number of people must not be saved yet. `spoken` is the read-back, `answer` the caller's last line. Day and time stay."""
    again = (f"BLOCKED Not changed yet. In one line, say the booking's day and time, the old number of people ({said.people(record['details'])[0]}) "
             f"and the new one ({size}), and ask if you may change it. After a clear yes, send CHANGE again.")
    line = said.plain(spoken)
    if others and not (said.has_time(line, record["time"]) and said.has_day(line, record["day"], today)):
        return again
    if not said.has_time(line, record["time"]) and not said.has_day(line, record["day"], today) or said.mismatch(line, record, today):
        return again
    now = re.sub(rf"\b(?:instead of|rather than|up from|down from|not|from) (?:{N})(?: (?:people|persons?|guests?))?\b", " ", MORE.sub(" ", line))
    later = [said.number(n) for n in re.findall(rf"\b(?:now|making|making it|make it|so it's|total of) (?:for )?({N})\b(?! ?(?:[ap]m|:))", now)]  # "originally for 3 people, now for 4"
    sizes = said.people(now) + later or [said.number(n) for n in re.findall(rf"\bto ({N})\b(?! ?(?:[ap]m|:))", now)]
    if not CHANGES.search(line) or not sizes or sizes[-1] != size or set(sizes) - {size, said.people(record["details"])[0]}:
        return again
    reply = re.sub(rf"\bfrom (?:{N})\b(?: people)? to\b", " to ", said.plain(answer))
    if said.mismatch(MORE.sub(" ", reply), record, today, size) or not agrees(reply, today, record):
        return again
    return ""
