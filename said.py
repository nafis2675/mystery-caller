"""Finds every day, time and number of people that someone says. Used to compare words with records.

Each mention is a set of possible meanings, because "seven" can be 07:00 or 19:00. A mention matches a record
when the record's value is one of them. One mention that does not match is enough to stop.
"""
import re
from datetime import datetime, timedelta

NUMBER = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
HOUR = r"\d{1,2}|" + "|".join(list(NUMBER)[1:])
MINUTE = {"fifteen": 15, "thirty": 30, "forty-five": 45, "forty five": 45}
MONTHS = "january february march april may june july august september october november december".split()
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
MONTH = "|".join(f"{m[:3]}(?:{m[3:]})?" if m[3:] else m for m in MONTHS)
WEEKDAY = "|".join(WEEKDAYS)
TIME = re.compile(
    rf"\b(?P<rel>half past|quarter past|quarter after|quarter to) (?P<relhour>{HOUR})\b(?: ?(?P<relhalf>am|pm)\b)?"
    rf"|(?<![\w,.])(?P<hour>{HOUR})(?!,\d)(?:[:.](?P<minute>[0-5]\d)(?!\d)| (?P<word>fifteen|thirty|forty[- ]five))?(?: ?(?P<half>am|pm)\b| (?P<clock>o'clock))?", re.I)
DATE = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({MONTH})|({MONTH})\.? (\d{{1,2}})(?:st|nd|rd|th)?)\b(?! ?(?:yen|people))", re.I)
COUNT = r"\d{1,3}|" + "|".join(list(NUMBER)[1:])


def plain(text):
    text = re.sub("[\u2010-\u2015]", "-", str(text)).replace("\u2019", "'").replace("\u202f", " ").lower()
    return re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", text)


def number(word):
    return int(word) if word.isdigit() else NUMBER[word]


def times(text):
    """A list with one set of HH:MM values for each time that is said."""
    return [options for options, _ in timed(plain(text))]


def timed(text):
    out = []
    for m in TIME.finditer(text):
        if m["rel"]:
            hour, minute, half = number(m["relhour"]), {"half past": 30, "quarter past": 15, "quarter after": 15, "quarter to": -15}[m["rel"]], m["relhalf"]
        else:
            hour, minute, half = number(m["hour"]), int(m["minute"] or MINUTE.get(m["word"] or "", 0)), m["half"]
            before = text[max(0, m.start() - 9):m.start()]
            bare = re.match(r" (?:is|works) (?:perfect|fine|good|great|better|ok|okay|for (?:me|us)|well)\b", text[m.end():]) or re.search(r"\b(?:at|to|around|about|from|for|the|my)\s$", before) and re.match(r"(?:\s*(?:[,.!?;]|$)| (?:tonight|tomorrow|today|instead|please|and|or|on|under|in the|is|works|daytoken|one\b|table|booking|reservation))", text[m.end():])
            word = (before.split() or [""])[-1]  # "Seven is fine." has no word before it
            counted = re.match(r" ?(?:people|persons?|guests?|adults?|children|kids|yen|days?\b|weeks?|minutes?|seats?|digits?|of" + ("" if m["minute"] or half or m["clock"] else "|" + MONTH) + r")\b", text[m.end():])  # "8 p.m. May I confirm?" is a time
            if not (m["minute"] or m["word"] or half or m["clock"] or (bare and word not in ("for", "the", "my"))
                    or (bare and word in ("the", "my") and re.match(r" (?:and|or|table|booking|reservation|one\b)", text[m.end():]))) or counted:
                continue
        if hour > 23 or (half and not 1 <= hour <= 12):
            continue
        hours = [hour % 12 + (12 if half == "pm" else 0)] if half else [hour] if hour > 12 or hour == 0 else [hour % 12, hour % 12 + 12]
        out.append({f"{(h * 60 + minute) // 60 % 24:02d}:{(h * 60 + minute) % 60:02d}" for h in hours})
        out[-1] = (out[-1], m.span())
    return out


YEAR = r"(?:(?:,\s*|\s+)(?P<year>\d{4})\b(?! ?(?:yen|people)))?"
FULL_DATE = re.compile(
    rf"\b(?:(?P<name>{WEEKDAY})(?:'s)?,? ?(?:the )?)?"
    rf"(?:(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<next1>next )?(?P<m1>{MONTH})"
    rf"|(?P<next2>next )?(?P<m2>{MONTH})\.? (?:the )?(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)"
    rf"\b(?! ?(?:yen|people)){YEAR}", re.I)
ORDINAL = re.compile(rf"\b(?:(?P<name>{WEEKDAY})(?:'s)?,? )?(?:the )?(?P<d>\d{{1,2}})(?:st|nd|rd|th)\b", re.I)
SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d/])")
FEASTS = {"christmas eve": (12, 24), "christmas day": (12, 25), "christmas": (12, 25), "new year's eve": (12, 31), "new year's day": (1, 1), "new years eve": (12, 31), "new years day": (1, 1)}
FEAST = re.compile(r"\b(?:" + "|".join(FEASTS) + r")\b")
NEXT_WEEK = re.compile(rf"\bnext (?P<a>{WEEKDAY})\b|\b(?P<b>{WEEKDAY})(?:,? of)? next week\b|\b(?P<c>{WEEKDAY}) after next\b")
COMING_WEEKDAY = re.compile(rf"\b(?:this )?coming ({WEEKDAY})(?:'s)?\b")
PAST_WEEKDAY = re.compile(rf"\b(?:last|this past) ({WEEKDAY})(?:'s)?\b")
MONTH_ONLY = re.compile(r"\b(?:(?P<next>next)|in|of|for) (?P<m>" + "|".join(MONTHS) + r")\b")
OFFSET_DATE = re.compile(
    rf"\b(?P<count>a|{COUNT}) (?P<unit>day|week|month|year)s? (?P<direction>from|after|before)"
    r" (?P<anchor>today|tomorrow|yesterday|now|tonight)\b")
PHRASES = [  # words, and the days they mean, counted from today
    (re.compile(r"\b(?:the )?day after tomorrow\b"), lambda t: [2]),
    (re.compile(r"\b(?:a|one) week (?:today|later)\b|\bin (?:a|one) week\b|\bin a week's time\b"), lambda t: [7]),
    (re.compile(r"\b(?:the )?week after next\b"), lambda t: range(14 - t, 21 - t)),
    (re.compile(r"\bnext week\b"), lambda t: range(7 - t, 14 - t)),
    (re.compile(r"\bnext weekend\b"), lambda t: [12 - t, 13 - t]),
    (re.compile(r"\b(?:this |the )?weekend\b"), lambda t: [5 - t, 6 - t]),
    (re.compile(r"\bthis week\b"), lambda t: range(-t, 7 - t)),
    (re.compile(r"\b(?:yesterday|last night)\b"), lambda t: [-1]),
    (re.compile(r"\btomorrow(?: (?:night|evening|morning|afternoon))?\b"), lambda t: [1]),
    (re.compile(r"\b(?:today|tonight|this (?:evening|morning|afternoon))\b"), lambda t: [0]),
    (re.compile(r"\blast (?:week|month|year)\b"), lambda t: []),
    (re.compile(r"\bnext year\b"), lambda t: []),
]
PARTS = {"breakfast": ("06:00", "11:00"), "morning": ("05:00", "11:59"), "lunchtime": ("11:00", "15:00"), "lunch": ("11:00", "15:00"), "noon": ("12:00", "12:00"), "midday": ("12:00", "12:00"),
         "midnight": ("00:00", "00:00"), "afternoon": ("12:00", "17:59"), "evening": ("16:00", "23:59"), "dinner": ("16:00", "23:59"), "tonight": ("16:00", "23:59")}
PART = re.compile(r"(?<!good )\b(?:" + "|".join(PARTS) + r")\b")


def dated(text, today):
    """Every day that is said, as (set of YYYY-MM-DD values, understood text taken out). An empty set fits no booking."""
    start, out = datetime.strptime(today, "%Y-%m-%d"), []
    iso, weekday = (lambda d: d.strftime("%Y-%m-%d")), start.weekday()

    def real(year, month, day):
        try:
            return datetime(int(year), int(month), int(day))
        except ValueError:
            return None

    def nearest(month, day):
        found = [d for d in (real(start.year + n, month, day) for n in (-1, 0, 1)) if d and d >= start - timedelta(days=60)]
        return found[:1]

    def month_year(month, next_month):
        return start.year + (month < start.month or next_month and month == start.month)

    def named(dates, name):
        return {iso(d) for d in dates if d and (not name or WEEKDAYS[d.weekday()] == name)}

    def take(pattern, meaning):
        nonlocal text
        def use(m):
            out.append(meaning(m))
            return " daytoken "
        text = pattern.sub(use, text)

    # Keep an explicit weekday qualifier even when the caller also gives an exact date.
    take(NEXT_WEEK, lambda m: {iso(start + timedelta(days=WEEKDAYS.index(m["a"] or m["b"] or m["c"]) - weekday + (14 if m["c"] else 7)))})
    take(COMING_WEEKDAY, lambda m: {iso(start + timedelta(days=(WEEKDAYS.index(m[1]) - weekday) % 7 or 7))})
    take(PAST_WEEKDAY, lambda m: {iso(start - timedelta(days=(weekday - WEEKDAYS.index(m[1])) % 7 or 7))})
    take(re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), lambda m: {m[0]})

    def full(m):
        month, day = [x[:3] for x in MONTHS].index((m["m1"] or m["m2"])[:3]) + 1, m["d1"] or m["d2"]
        if m["next1"] or m["next2"]:
            year = month_year(month, next_month=True)
            if m["year"] and int(m["year"]) != year:
                return set()
            return named([real(year, month, day)], m["name"])
        return named([real(m["year"], month, day)] if m["year"] else nearest(month, day), m["name"])
    take(FULL_DATE, full)
    take(SLASH, lambda m: {iso(d) for a, b in ((m[1], m[2]), (m[2], m[1])) for d in ([real(m[3], a, b)] if m[3] else nearest(int(a), int(b)) if int(a) < 13 else []) if d})
    take(FEAST, lambda m: named(nearest(*FEASTS[m[0]]), None))
    take(ORDINAL, lambda m: named((start + timedelta(days=n) for n in range(62)), m["name"]) & {iso(start + timedelta(days=n)) for n in range(62) if (start + timedelta(days=n)).day == int(m["d"])})

    def anchored(m):
        anchor = start + timedelta(days={"tomorrow": 1, "yesterday": -1}.get(m["anchor"], 0))
        count = 1 if m["count"] == "a" else number(m["count"])
        if m["direction"] == "before":
            count = -count
        unit = m["unit"]
        if unit in ("day", "week"):
            return {iso(anchor + timedelta(days=count * (7 if unit == "week" else 1)))}
        year, month = divmod(anchor.month - 1 + count * (12 if unit == "year" else 1), 12)
        return named([real(anchor.year + year, month + 1, anchor.day)], None)
    take(OFFSET_DATE, anchored)

    for pattern, meaning in PHRASES:
        take(pattern, lambda m: {iso(start + timedelta(days=n)) for n in meaning(weekday)})
    take(re.compile(rf"\bin ({COUNT}) days\b"), lambda m: {iso(start + timedelta(days=number(m[1])))})
    take(re.compile(rf"\bin ({COUNT}) weeks\b"), lambda m: {iso(start + timedelta(days=7 * number(m[1])))})
    take(re.compile(rf"\b(?:this |on )?({WEEKDAY})(?:'s)?\b"), lambda m: {iso(start + timedelta(days=n)) for n in range(8) if WEEKDAYS[(weekday + n) % 7] == m[1]})

    def month(m):
        number_ = MONTHS.index(m["m"]) + 1
        year = month_year(number_, bool(m["next"]))
        return {iso(d) for d in (real(year, number_, n) for n in range(1, 32)) if d}
    take(MONTH_ONLY, month)
    take(re.compile(r"\bnext month\b"), lambda m: {iso(d) for d in (real(start.year + (start.month == 12), start.month % 12 + 1, n) for n in range(1, 32)) if d})
    take(re.compile(r"\b20[2-9]\d\b"), lambda m: {iso(start + timedelta(days=n)) for n in range(-60, 730) if (start + timedelta(days=n)).year == int(m[0])})
    return out, text


def days(text, today):
    """A list with one set of YYYY-MM-DD values for each day that is said."""
    return dated(plain(text), today)[0]


def people(text):
    """Every number of people that is said, children left out because they are part of the total."""
    text = plain(text)
    found = re.findall(rf"(?<![\w,.])({COUNT})[ -](?:people|persons?|guests?|pax|of us)\b", text)
    found += re.findall(rf"\b(?:table|party|group|booking|reservation|one|it) (?:for|of) ({COUNT})\b(?![,.]\d)(?! ?(?:pm|am|o'clock|:|minutes?|hours?|days?|{MONTH}))", text)
    young = r"(?:child|children|kids?|bab(?:y|ies)|toddlers?|infants?)\b(?![- ]?(?:seat|chair))"
    for first, more in re.findall(rf"(?<![\w,.])({COUNT}) (?:adults?|people|guests?)(?: and|,| plus| with|,? and also) (a|an|{COUNT}) {young}", text):
        found = [n for n in found if n != first] + [str(number(first) + (1 if more in ("a", "an") else number(more)))]
    if not found:
        found += re.findall(rf"(?<![\w,.])({COUNT}) (?:adults?|diners?|seats|of you)\b", text) + re.findall(rf"(?<!child )\bfamily of ({COUNT})\b", text)
    found += re.findall(rf"\bfor ({COUNT})(?= under\b|\s*(?:$|[.!;]|,(?!\d)))", text)  # not "for 1,500 yen"
    return list(dict.fromkeys(number(n) for n in found))


def mismatch(text, record, today, count=None):
    """What the words say that is not true for this record, or an empty string."""
    for options in times(text):
        if record.get("time") and record["time"] not in options:
            return "time"
    for options in days(text, today):
        if record.get("day") and record["day"] not in options:
            return "day"
    for part in PART.findall(plain(text)):
        if record.get("time") and not PARTS[part][0] <= record["time"] <= PARTS[part][1]:
            return "time"
    if count:
        for said in people(text):
            if said != count:
                return "number of people"
    return ""


def has_time(text, time):
    return any(time in options for options in times(text))


def has_day(text, day, today):
    return any(day in options for options in days(text, today))


# ---------- does the code understand every word? ----------

KNOWN = set("""daytoken timetoken sizetoken feetoken nametoken
yes yeah yep yup ya sure ok okay correct right fine perfect great good lovely wonderful excellent exactly absolutely definitely certainly alright indeed
that that's thats it it's its is this these those the a my i i'm i'll i'd am we we'll we're you you're your me us please go ahead do and so all everything
cancel cancelling canceling cancelled cancellation confirm confirmed confirming book booking reserve reservation reservations table appointment visit proceed
accept agree understand understood fee fees cost charge pay paying with to of for from at on in by under name guests people person
thanks thank much very bye goodbye goodnight cheers works work perfectly sounds just now then too one ones looks see soon already said happy
""".split())
FILLER = re.compile(r"\b(?:sorry for (?:the|that) (?:mix-?up|confusion|mistake|trouble|change|switch|back and forth)|(?:i've|i have) (?:already )?(?:said|told you)(?: yes)?(?: (?:multiple|many|several) times| twice)?|(?:that )?i (?:want|wanted) to cancel|(?:exactly )?what i(?:'d| would)? (?:like|want|wanted)|"
                    r"(?:i'll|we'll) be there|(?:that's )?all i needed(?: to know)?|thanks a lot|have a (?:good|nice|great|lovely) (?:day|one|evening|night|weekend)|good (?:day|evening|night)|no problem|"
                    r"looking forward to (?:it|seeing you)|thanks for (?:your|the) help|thanks for (?:checking|confirming|letting me know)|merry christmas|happy holidays|see you (?:there|then|soon))\b")
NAMED = re.compile(r"(?<!\w)(?:table|party|group|booking|reservation|one|it) (?:for|of) (?=(?:" + COUNT + r")\b)")
YEN_AMOUNT = re.compile(r"(?<![\d,.])(?:(?:[¥￥]|\bjpy\b)\s*(?P<marked>\d[\d,]*)|(?P<named>\d[\d,]*)\s*(?:yen|jpy)\b)")
PHONE_NUMBER = re.compile(r"(?<![\w+])(?:\+81[ .-]*(?:\(0\)[ .-]*|0[ .-]*)?|0)(?:[ .-]?\d){8,10}(?![ .-]?\d)")


def phone_digits(text):
    """Normalize digits and the optional Japanese country code."""
    return re.sub(r"\D", "", re.sub(r"\+81[\s.\-()]*0?", "0", str(text)))


def phone_numbers(text):
    return {phone_digits(match[0]) for match in PHONE_NUMBER.finditer(plain(text))}


def unknown(text, today, words=""):
    """The words that the code does not understand. Only a line without any may approve something."""
    text = FILLER.sub(" ", plain(text))
    text = YEN_AMOUNT.sub(" ", text)
    text = PHONE_NUMBER.sub(" ", text)
    text = dated(text, today)[1]
    for _, (a, b) in reversed(timed(text)):
        text = text[:a] + " " + text[b:]
    text = PART.sub(" ", text)
    text = re.sub(rf"\b(?:{COUNT})[ -](?=(?:people|persons?|guests?|pax|of us)\b)", " ", NAMED.sub("table for ", text))
    text = re.sub(rf"\btable for (?:{COUNT})\b|\bfor (?:{COUNT})(?= under\b|\s*(?:$|[.,!;]))", " ", text)
    text = re.sub(r"(?<!\w)'s\b", " ", text)  # what is left of "tonight's"
    allowed = KNOWN | set(re.findall(r"[a-z']+", plain(words))) | set(plain(words).split())
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'-]*", text) if w not in allowed]


CHANGES = re.compile(r"\b(?:but|instead|change|changed|make it|actually|except|unless|if|only|rather|different|other|another|wrong|not|later|earlier|before|after|weeks?|months?|years?|days?|times?|hours?|minutes?|add|added|adding|extra|more|less|fewer|also|plus|name|number|move|switch|bring|prefer|"
                     r"inside|outside|window|counter|quiet|smoking|wheelchair|pram|\d+|" + "|".join(w for w in list(NUMBER)[2:]) + r")\b")
HOLD_OR_WITHDRAW = re.compile(
    r"\b(?:never mind|hold (?:on|off)|hang on|stop|wait|ignore (?:it|that|my (?:answer|request))|"
    r"(?:let (?:me|us)|(?:i|we) (?:need|have|want) to) (?:check|ask|think|decide)|"
    r"(?:i|we) (?:won't|will not|can't|cannot) (?:be there|be coming|come|make it|attend))\b"
)
CANCEL_REQUEST = re.compile(r"\bcancel (?:it|my|the|this|that|our)\b")


# ---------- known ways to agree ----------
# Times, days, group sizes, fees and names are replaced by one word each. Every sentence must then be made of whole phrases below.

THING = r"(?:one|table|booking|reservation|appointment|visit)"
FEE = r"(?:the |that |a )?(?:feetoken )?(?:(?:same-day |cancellation )?(?:fees?|charges?|policy|cost)|feetoken|that|it)"
IS = r"(?:'s| is| are| looks| sounds| seems)"
FINE = r"(?:correct|right|fine|perfect|good|great|okay|ok|confirmed|lovely|wonderful|alright|brilliant|awesome|ideal|better)"
DO = r"(?:(?:i|we) (?:wish to|want) |(?:can|could|may|will|would) (?:you|we|i) |you can |you may |i(?:'d| would)? (?:like|want|need) (?:you )?to |we(?:'d| would)? (?:like|want|need) (?:you )?to |please |just |kindly |do |to |let's |go ahead and |sorry )*"
TAIL = r"(?: (?:for me|for us|please|now|then|too|as well|today|right away))*"
DETAIL = r"(?:(?:it's|it is|that's|for|on|at|in|under|by|around|the|my|our|this|that|name|dinner|people|same day|same time|still|just|and|table|booking|reservation|appointment|visit|one|timetoken|daytoken|sizetoken|nametoken)(?: |$))*(?:timetoken|daytoken|sizetoken|nametoken|same day|same time|people)(?: (?:please|table|booking|reservation|appointment|one))*"
POLITE = [
    r"(?:i|we)(?:'d| would)? (?:confirm|agree)|to bother you",
    r"yes|yeah|yea|yep|yup|ya|sure(?: thing)?|okay|ok|correct|right|exactly|absolutely|definitely|certainly|of course|perfect(?:ly)?|great|good|lovely|wonderful|excellent|fine|alright|all right|awesome|brilliant|fantastic|super|indeed|cool|agreed|confirmed|no problem|not a problem|no worries",
    r"yes,? (?:sir|ma'am|madam)|sir|ma'am|madam", r"that(?:'ll| will) be all",
    r"(?:that|it|this|everything|all of (?:that|it)|all that|the details|the information)" + IS + r"(?: (?:all|everything|exactly|absolutely|totally|completely|quite|just|also|perfectly|much))*(?: (?:" + FINE + r"|it|what i(?:'d| would)? (?:like|want|wanted|said|need)))",
    r"(?:that|it|this)(?:'s| is)(?: exactly)? the (?:right |correct )?one", r"that(?:'s| is) (?:it|everything|all)", r"(?:sounds|looks|seems) " + FINE + r"(?: to me)?", r"all (?:good|correct|right|fine|set)", r"you(?:'ve| have)? got (?:it|that)(?: right)?",
    r"(?:that|it|this)(?: would| will|'ll|'d)? (?:works?|suits?|do|be " + FINE + r")(?: (?:perfectly|great|well|fine|nicely|much better))?(?: (?:for|with) (?:me|us|all of us))?", FINE + r" (?:by|for|with) (?:me|us)",
    r"(?:please )?(?:do|proceed)(?: (?:so|it|that))?", r"please|kindly", r"(?:you can |you may |let's |please |just )*go (?:ahead|for it)(?: with (?:it|that))?(?: then| now)?", r"i(?: do)? (?:agree|confirm)(?: (?:it|that|this))?", r"i(?: would| do|'m sure| am sure)",
    r"(?:thanks|thank you|cheers|many thanks)(?: (?:so much|very much|a lot|a bunch|a million|again|ever so much))?(?: for (?:your|the|all your|that|this)(?: (?:help|time|patience))?| for (?:checking|confirming|letting me know|sorting (?:it|that|this|everything)(?: out)?|arranging (?:it|that|this)|helping(?: me| us)?))?", r"(?:good)?bye(?: bye)?|bye now|see ya|goodnight|good night|take care|have a (?:good|nice|great|lovely|wonderful) (?:day|one|weekend|timetoken|daytoken)",
    r"(?:i|we)(?:'d)? (?:really )?appreciate (?:it|that|your help)|much appreciated", r"(?:so |very )?sorry(?: (?:about|for) (?:that|this|the (?:mix-?up|confusion|mistake|trouble|change|switch|wait|delay|back and forth)))?|sorry to (?:bother|trouble) you|(?:i'm |we're )?(?:so |very )?sorry for the (?:short notice|inconvenience|trouble)", r"if you (?:don't mind|could|can|please)", r"hai", r"you(?:'re| are) (?:so |very |too )?(?:kind|helpful|a star|the best|welcome)",
    r"(?:i'm |we're )?in a (?:bit of a )?hurry|quickly|gotta go|for your kindness", r"(?:and )?(?:merry|happy) daytoken(?: to you(?: too| all)?)?", r"(?:the|my|our) (?:" + THING + r"|name|date|time|day|date and time|day and time)" + IS + r"(?: all)? " + FINE,
    r"(?:i've|i have|i) (?:already )?(?:said|told you|confirmed|agreed)(?: (?:yes|that|so|it))?(?: (?:multiple|many|several) times| twice)?(?: now)?", r"(?:that's )?all i need(?:ed)?(?: to know)?|(?:exactly )?what i(?:'d| would)? (?:like|want|wanted)|nothing else",
    r"and|then|now|so|well|oh|ah|um|uh|er|hmm|just|also|too|as well|again|really", r"(?:merry christmas|happy holidays|happy new year)",
    r"(?:i|we)(?: (?:fully|completely|totally|do))?(?:'ll| will|'m| am|'re| are)?(?: (?:happy|okay|ok) to)? (?:accept|understand|agree (?:to|with)|pay)(?: about)? " + FEE + r"(?: (?:too|as well|next visit|next time|on (?:my|our) next visit|by bank transfer|by card))?", r"understood|got it|(?:i|we) understand|i see",
    r"(?:i'm|i am|we're|we are) (?:fine|okay|ok|good|happy|alright|all right|cool) with " + FEE, FEE + r"(?: of feetoken)? (?:is|are) (?:fine|okay|ok|alright|no problem|not a problem|acceptable|understood)",
    r"no problem with the (?:fee|charge)", r"happy to pay " + FEE,
]
PHRASES_FOR = {
    "cancel": [
        DO + r"(?:cancel|cancelling)(?: just)?(?: (?:it|that|this|(?:that|this) (?:" + THING + r"))| (?:the|my|our|this|that) " + THING + r"|(?: (?:the|my|our|a))? " + DETAIL + r"|(?: (?:the|my|our))? " + THING + r"(?: " + DETAIL + r")?)?" + TAIL,
        r"(?:the|that|this|my|our) (?:" + THING + r")(?: " + DETAIL + r")?", DETAIL, r"(?:that|it|this)(?:'s| is)(?: exactly)? the (?:one|booking|table|reservation)(?: that)? i (?:want|wanted|need|meant|mean)(?: you)?(?: to cancel)?", r"i want to cancel",
        r"(?:i|we) (?:can't|cannot|won't) make it", r"(?:unfortunately )?(?:i|we) (?:have|need) to cancel(?: it)?|unfortunately", r"(?:i|we)(?:'ll| will) (?:book|come|be back)(?: again)?(?: (?:soon|another time|another day))?|see you another time",
        r"you (?:can|may)", r"(?:please )?(?:go ahead|proceed) with (?:the |my )?cancell?(?:ation|ing it)", r"(?:my|our) (?:son|daughter|child|wife|husband) is (?:sick|ill|unwell)|(?:i'm|i am) (?:sick|ill|not feeling well|unwell)"],
    "book": [
        DO + r"(?:book|confirm|reserve|make|finalize|finalise)(?: (?:it|that|this|us in|me in))?(?: (?:the|my|our|this|that) " + THING + r")?(?: " + DETAIL + r")?" + TAIL, r"(?:please )?go ahead with (?:the|my|our) (?:booking|reservation|appointment)", DETAIL,
        r"(?:(?:timetoken|daytoken|at) )+(?:is|works|would be|will be)(?: (?:fine|good|perfect|great|perfectly|for me|for us))+", r"(?:i'll|we'll|i will|we will|i'd|we'd)(?: all)? (?:be there|see you)(?: (?:then|there|soon|on|at|daytoken|timetoken))*", r"see you(?: all)?(?: (?:then|there|soon|on|at|daytoken|timetoken))*",
        r"(?:we're |we are |i'm |i am )?(?:really )?looking forward to (?:it|seeing you|that|dinner|the visit)(?: (?:then|soon|daytoken|timetoken))*", r"(?:i |we )?can't wait", r"it's my birthday", r"that(?:'s| is) (?:us|me|my name|our name)", r"(?:i|we) (?:do )?confirm (?:the|my|our|this) " + THING, r"that(?:'s| is) the " + THING + r" (?:i|we) want(?:ed)?", r"(?:i|we)(?:'ll| will) (?:come|be) on time", r"(?:i|we)(?:'d| would) like that", r"(?:it|that) is", r"no (?:food )?allergies",
        # Not for a cancellation: "It's good for us" and "Let's do it tomorrow" can mean that the caller keeps the table.
        r"let's do (?:it|that|so)", r"(?:i'd|we'd|i would|we would) like to go ahead(?: with (?:it|that|this))?",
        r"(?:that|it|this)" + IS + " " + FINE + r" (?:by|for|with) (?:me|us)", r"that all (?:is|looks|sounds|seems|works)(?: " + FINE + r")?",
        r"(?:i|we)(?:'ll| will) take (?:it|that|the table)", r"my name is nametoken"],
}
PHRASES_FOR["move"] = PHRASES_FOR["book"] + [
    DO + r"(?:move|change|switch|reschedule|update)(?: (?:it|that|this))?(?: (?:the|my|our) " + THING + r")?(?:(?: from (?:timetoken|daytoken)(?: daytoken)?)? to " + DETAIL + r"|" + r" " + DETAIL + r")?" + TAIL,
    DO + r"confirm the (?:move|change)(?: to " + DETAIL + r")?", r"from (?:timetoken|daytoken) to " + DETAIL, r"the (?:new time|move|change) is " + FINE, r"(?:i|we) (?:do )?confirm the (?:move|change)", r"(?:later|earlier) is " + FINE, r"for (?:changing|moving) it", r"same (?:day|time|number of people)", r"to " + DETAIL]
PHRASES_FOR["book"] = PHRASES_FOR["book"] + [  # "Okay, no changes" to a move keeps the old time
    r"no (?:other |further |more )?(?:changes|requests)", r"(?:just )?(?:(?:a|the) )?(?:regular|normal|standard|ordinary|nametoken) table(?: (?:is|will be|would be) " + FINE + r")?"]
DIRECT_ASSENT = r"yes|yeah|yea|yep|yup|ya|sure|absolutely|definitely|certainly|of course|agreed|confirm(?:ed)?|go ahead|go for it|please do|proceed|do it|do so|i do"
STRONG = re.compile(rf"\b(?:{DIRECT_ASSENT}|correct|right|exactly|perfect|works?|suits?|fine|great|book it|cancel|no problem|okay|ok|good|the one)\b")
HESITATION_OR_ACKNOWLEDGMENT = re.compile(r"\b(?:h+m+|u+m+|u+h+|erm*|understand|understood|got it(?! right\b)|i see)\b")
CLEAR_ASSENT = re.compile(
    rf"\b(?:{DIRECT_ASSENT}|(?:that|it|this)(?:'s| is) (?:exactly )?(?:correct|right)|"
    r"(?:that|it|this) (?:works|suits)\b|(?:i|we) agree\b|"
    r"(?:book|reserve|move|change|switch|reschedule|update|cancel|finalize|finalise) (?:it|that|this|the|my|our|please))\b"
)
COMPILED = {}


def made_of(line, kind):
    """The line is one known phrase after another, and nothing else."""
    if kind not in COMPILED:
        COMPILED[kind] = [re.compile(p) for p in POLITE + PHRASES_FOR[kind]]
    line = " ".join(re.sub(r"[,;:-]+(?=\s|$)|(?<=\s)-+", " ", line).split())
    ends = [m.start() for m in re.finditer(r"\s|$", line)]
    seen, open_ = {0}, [0]
    while open_:
        at = open_.pop()
        for end in (e for e in ends if at < e <= at + 200 and e + 1 not in seen):  # no phrase is longer, and a rambling line must not take seconds
            if any(phrase.fullmatch(line, at, end) for phrase in COMPILED[kind]):
                if end >= len(line):
                    return True
                seen.add(end + 1)
                open_.append(end + 1)
    return False


def masked(text, today, words=""):
    """The text with every understood time, day, size, fee and name replaced by one word each."""
    text = YEN_AMOUNT.sub(" feetoken ", text)
    text = PHONE_NUMBER.sub(" ", text)
    text = re.sub(r" +", " ", dated(text, today)[1])
    for _, (a, b) in reversed(timed(text)):
        text = text[:a] + " timetoken " + text[b:]
    text = PART.sub(" timetoken ", text)
    text = re.sub(rf"\b(?:{COUNT})[ -](?:people|persons?|guests?|adults|pax|of us)\b", " sizetoken ", text)
    text = re.sub(rf"\b(table|party|group|booking|reservation|one|it) for (?:{COUNT})\b", r"\1 sizetoken ", text)
    text = re.sub(rf"\bfor (?:{COUNT})(?= under\b|\s*(?:$|[.,!;?]))", " sizetoken ", text)
    text = re.sub(r"(?<!\w)'s\b", " ", text)
    for name in set(re.findall(r"[a-z][a-z'-]+", plain(words))) - KNOWN:
        text = re.sub(rf"\b{re.escape(name)}\b", " nametoken ", text)
    return re.sub(r"\s+", " ", text).strip()


CHAT = """serious worried let kids' allergy allergies nut nuts food kitchen hot pot careful aware sure make safe safer severe pretty really hopefully hope best noted note flagging appreciate appreciated
know letting understanding things thing order what we'll we'd have still their can do does be been it'd double-check reiterate spicy when there's any anything like want wanted to have parking card credit cash where are you located address
seat seats about as well though child"""
ONLY_CHAT = re.compile(r"\b(?:forget|mistake|think|back|bad|coming|come|join|wrong|problem|issue|unsure|maybe|perhaps|might|not|no|don't|can't|won't|isn't|except|unless|if|cancel\w*|see|has|pay|have to (?:see|check|ask|think)|needs?|child(?! seat)|kids?|children)\b")


def small_talk(part, asked, today, words):
    """A later sentence that is a question, or that is about the allergy, and changes nothing."""
    if not asked and not re.search(r"\b(?:allerg\w*|careful|kitchen)\b", part):
        return False
    if not asked and re.search(r"\b(?:nuts?|allerg\w*)\b", part) and not re.search(r"\b(?:nuts?|allerg\w*)\b", plain(words)):
        return False  # an allergy that is not written in the booking
    recorded = not asked and re.search(r"\b(?:nuts?|allerg\w*)\b", part) and not re.search(r"\b(?:eggs?|milk|dairy|wheat|gluten|soy|sesame|fish|shellfish|shrimp|crab|peanuts?|fruit)\b", part)
    # A worried word about an allergy that is already written down changes nothing.
    return (bool(recorded) or not unknown(part, today, f"{words} {CHAT}")) and not ONLY_CHAT.search(part) and not timed(part) and not dated(part, today)[0] and not people(part)


def agrees(text, today, kind, words=""):
    """True when every sentence is a known way to agree to this cancellation ("cancel"), booking ("book") or move ("move")."""
    text = re.sub(r"(\d) ([ap]m)\b", r"\1\2", plain(text)).strip()
    if re.search(r"[^\x00-\x7f¥￥]", text) or re.sub(r"\bcan't wait\b", "", text) and HOLD_OR_WITHDRAW.search(re.sub(r"\bcan't wait\b", "", text)):
        if kind != "cancel" or re.search(r"[^\x00-\x7f¥￥]", text) or not re.fullmatch(r"(?:i|we) (?:can't|cannot|won't) make it", HOLD_OR_WITHDRAW.search(text)[0]):
            return False
    pieces, first = re.split(r"([.!?]+)(?:\s+|$)", text), True
    explicit = False
    for part, end in zip(pieces[::2], pieces[1::2] + [""]):
        if not part.strip():
            continue
        fits = made_of(masked(part.strip(), today, words), kind) and not (kind == "cancel" and (re.search(r"\b(?:go ahead|do|proceed)\b", part) and re.search(rf"\b(?:do|with|and) (?:the|my|our) {THING}\b", part) and "cancel" not in part or re.search(r"\bconfirm\w* (?!it\b|that\b|this\b|the cancel|please\b|thank)\w", part)))
        if first and (not fits or "?" in end):
            return False
        if not first and (not fits or "?" in end) and (kind == "cancel" or not small_talk(part, "?" in end, today, words) and not (kind == "move" and fits)):
            return False
        explicit = explicit or (fits and "?" not in end and bool(CLEAR_ASSENT.search(part)))
        first = False
    if HESITATION_OR_ACKNOWLEDGMENT.search(text) and not explicit:
        return False  # an acknowledgment alone does not authorize an action
    if kind == "cancel" and not re.search(r"\b(?:yes|yeah|yea|yep|yup|ya|sure|correct|exactly|absolutely|definitely|certainly|of course|agreed|confirm(?:ed)?|go ahead|go for it|please do|proceed|do it|do so|i do|cancel\w*|no problem|the one)\b|\b(?:that|it)(?:'s| is) (?:\w+ )?(?:right|fine|perfect|good|ok|okay|great)\b|^(?:ok|okay|perfect|alright|all right|fine)\W*$", text):
        return False  # "okay, thanks, bye" decides nothing
    if kind == "cancel" and re.search(r"\bunderstand|\bunderstood", text) and not re.search(r"\b(?:yes|yeah|yep|yup|sure|go ahead|cancel|correct|confirm|do it|please do)\b", text):
        return False  # understanding the fee is not a yes to cancelling
    return not first and bool(STRONG.search(text))


POLICY = re.compile(r"\b(?:until|arrive|hold|held|last (?:food )?order|open|opens|close[sd]?|closing|closure|cancel\w*|seating|usually|merry|have a|happy|parking|fee|free|hours|minutes)\b")


def sentence_ends(text):
    """Keeps the full stop of "8:30 p.m. Anything else?", which plain() takes for a part of "p.m."."""
    return re.sub(r"\b([ap])\.?m\.(?=\s+[A-Z])", r"\1m .", str(text))


def about_booking(text):
    """The text without side remarks such as opening hours, so that their times and days are not taken for the booking's."""
    text = plain(sentence_ends(re.sub(r"\s*—\s*|\s+–\s+", " - ", str(text))))  # "8:30 p.m.—cancelling on the day costs ..."
    return " , ".join(part for part in re.split(r"[.!?;]+(?:\s|$)|, (?=as |and |until |by )| - ", text) if part and not POLICY.search(part))
