"""Japanese calls to the dental clinic: read-backs, approvals, clinical questions and emergencies.

Phrase lists always miss some wordings. A miss here must lead to another question, never to an action or to advice.
Dates, times, names and numbers are read by japanese_booking.
"""
from datetime import date, datetime, timedelta
import re

import japanese_booking as ja
import said

KANA = re.compile(r"[ぁ-んァ-ヶ一-龯]")


def written_in_japanese(text):
    return bool(KANA.search(str(text)))


# ---------- the reason for the visit ----------

TREATMENTS = {  # what a caller books. The English words are there because the AI may write its command in English.
    "checkup": r"検診|健診|検査|チェックアップ|\bcheck-?ups?\b",
    "cleaning": r"クリーニング|歯石|歯の(?:お)?掃除|\bcleanings?\b",
    "filling": r"詰め物|つめ物|銀歯|\bfillings?\b",
    "crown": r"被せ物|かぶせ物|差し歯|クラウン|\bcrowns?\b",
    "extraction": r"抜歯|歯を抜|親知らず|\bextractions?\b|\bwisdom (?:tooth|teeth)\b",
    "whitening": r"ホワイトニング|\bwhitening\b",
    "x-ray": r"レントゲン|\bx-?rays?\b",
    "implant": r"インプラント|\bimplants?\b",
    "braces": r"矯正|\bbraces\b",
    "denture": r"入れ歯|義歯|\bdentures?\b",
}
SYMPTOMS = {
    "toothache": r"歯(?:が|も|は)いた[いくみ]|痛(?!み止め|め止め)|歯痛|ズキズキ|ずきずき|\btoothaches?\b|\bpain\b",
    "broken tooth": r"欠け|歯が(?:折れ|割れ)|\bbroken tooth\b|\bchipped\b",
    "cavity": r"虫歯|むし歯|\bcavit(?:y|ies)\b",
    "gums": r"歯茎|歯ぐき|歯肉|\bgums?\b",
    "swelling": r"腫れ|はれて|\bswelling\b|\bswollen\b",
    "sensitivity": r"しみ(?:る|て|ます)|知覚過敏|\bsensitiv\w+\b",
    "loose tooth": r"ぐらぐら|グラグラ|\bloose tooth\b",
}
REASONS = {**TREATMENTS, **SYMPTOMS}
NAMES = {"checkup": "検診", "cleaning": "クリーニング", "filling": "詰め物", "crown": "被せ物", "extraction": "抜歯", "whitening": "ホワイトニング",
         "x-ray": "レントゲン", "implant": "インプラント", "braces": "矯正", "denture": "入れ歯", "toothache": "歯の痛み", "broken tooth": "歯が欠けた",
         "cavity": "虫歯", "gums": "歯茎", "swelling": "腫れ", "sensitivity": "歯がしみる", "loose tooth": "歯がぐらぐらする"}
REASON = re.compile("|".join(REASONS.values()), re.I)
ABSENT = re.compile(r"(?:痛み|腫れ|出血|虫歯)(?:や(?:痛み|腫れ|出血))*(?:は|も|など)*(?:特に|まったく|全く)?(?:ありません|ございません|ないです|ない(?=[。、,.!]|$)|なし|なく)"
                    r"|(?:痛く|腫れて(?:は)?(?:い)?)(?:は)?(?:ありません|ないです|ない(?=[。、,.!]|$)|ません)")
NOT_A_REASON = re.compile(r"初診|再診|新患|(?:初|はじ)めて(?:の(?:来院|受診))?|ご?予約|希望|です|(?:first|new) (?:visit|patient)|[\W_]", re.I)
# "The pain started yesterday at ten" is no wish for a day or a time.
PAST = r"(?:昨日|きのう|一昨日|おととい|先週|先月|昨夜|昨晩|ゆうべ|夕べ|今朝|[0-9〇一二三四五六七八九十]+(?:日|週間|か月|ヶ月|カ月|年)(?:ほど|くらい|ぐらい)?前)"
ONSET = re.compile(
    rf"{PAST}(?:の)?(?:{ja.WEEKDAY.pattern})?(?:の)?(?:夜中|夜|朝|昼|晩|夕方|午前|午後)?(?:の)?(?:{ja.TIME.pattern.replace('?P<', '?P<onset_')})?(?:頃|ごろ)?(?:から|に)?"
    rf"|(?:{ja.SPOKEN_DAY.pattern}|{ja.WEEKDAY.pattern})(?:の(?:朝|昼|夜))?から(?=[^。、!?]{{0,12}}(?:痛|腫|しみ|血))")


def tidy(text):
    """The words of one turn, without when the trouble began."""
    return ONSET.sub(" ", ja.plain(text))


def reasons(text):
    text = ja.settled(ABSENT.sub(" ", ja.plain(text)), REASON)
    return {name for name, words in REASONS.items() if re.search(words, text, re.I)}


def in_words(text):
    """The reason as a caller hears it, also when the AI wrote it in English."""
    text = ja.plain(text)
    return text if written_in_japanese(text) or not reasons(text) else "と".join(NAMES[r] for r in REASONS if r in reasons(text))


# ---------- dates and times ----------

def clock_words(time):
    hour, minute = map(int, time.split(":"))
    part = "午前" if hour < 12 else "" if hour == 12 else "午後"
    return f"{part}{hour - 12 if hour > 12 else hour}時" + (f"{minute}分" if minute else "")


def when(record, today):
    day = date.fromisoformat(record["day"])
    return f"{'本日' if record['day'] == today else ''}{day.month}月{day.day}日{'月火水木金土日'[day.weekday()]}曜日の{clock_words(record['time'])}"


def early(time):
    """New patients come 15 minutes before their visit."""
    return (datetime.strptime(time, "%H:%M") - timedelta(minutes=15)).strftime("%H:%M")


ARRIVE = re.compile(r"お越し|ご?来院|到着|いらして|いらっしゃって|受付")


def visit_times(text, time, day="", possible=None):
    """One set of clock times per mention, without "please come at 9:45" for a visit at 10:00.

    "10時" can be 10:00 or 22:00. It is exact when the clinic can only take one of them (possible), and without
    opening hours (possible is None, in the grader) when it can be the saved time.
    """
    text, out = tidy(text), []
    for part in re.split(r"(?<=[。!?])", text):
        for options in ja.times(part):
            if ARRIVE.search(part) and early(time) in options and time not in options:
                continue
            if possible is None:
                options = {time} if time in options else options
            else:
                options = {t for t in options if possible(day, t)} or options
            out.append(options)
    return out


def date_problem(text, today, open_day):
    """The AI must not give the wrong weekday or offer a day on which the clinic is closed."""
    if not today:
        return ""
    text = tidy(text)
    for m in ja.DATE.finditer(text):
        bare = ja.DATE.match("".join(f"{m[g]}{unit}" for g, unit in (("year", "年"), ("month", "月"), ("day", "日")) if m[g]))
        day = bare and ja.named_day(bare, date.fromisoformat(today))
        if not day:
            continue
        name = m["weekday"] or (re.match(r"\s*の?([月火水木金土日])曜", text[m.end():]) or [None, None])[1]
        real = "月火水木金土日"[day.weekday()]
        if name and name != real:
            return f"{day.month}月{day.day}日 is {real}曜日, not {name}曜日. Use the day that the caller asked for, with the right weekday."
        start = max(text.rfind(mark, 0, m.start()) for mark in "。!?") + 1
        sentence = re.split(r"[。!?]", text[start:])[0]
        if not open_day(day.isoformat()) and not re.search(r"休|閉|でき(?:ません|かね|ない)|いたしかね|承れ|以外|まで|から", sentence):
            return f"The clinic is closed on {day.month}月{day.day}日. Say so (休診です) and ask for another day."
    return ""


# ---------- questions and answers ----------

DO_IT = re.compile(r"(?:変更|キャンセル|取り?消し)(?:(?:(?:いた|致)?し(?:ます|ましょう)|なさいます|されます|いただけます)か|(?:を)?ご?希望(?:です|でしょう)か)")
CHOICE = re.compile(r"それとも|または|もしくは|どちら|どれ|どの|いつ|何|なん|いかが")


def asks_to_confirm(text):
    """The line asks for one yes and nothing else, so that a yes cannot be the answer to another question."""
    parts = [p.strip() for p in re.split(r"(?<=[。.!?])", ja.plain(text)) if p.strip()]
    questions = [p for p in parts if re.search(r"(?:\?|か[。.]?)$", p)]
    asked = lambda p: bool(ja.CONFIRM.search(p) or DO_IT.search(p) or not ja.OPEN_QUESTION.search(p) and ja.DATE.search(p) and ja.TIME.search(p))
    if any(CHOICE.search(q) or not asked(q) for q in questions) or ja.other_question(ja.plain(text)):
        return False
    return bool(questions) or any(re.search(r"「はい」と(?:お答え|おっしゃ|お伝え)", p) for p in parts)


REPEATED_REASON = re.compile(rf"(?:{REASON.pattern})(?:の(?:ご?予約|治療))?(?:で|を|の)?", re.I)
CANCEL_IT = re.compile(r"(?:(?:その|この|私の)?ご?予約(?:を|の)?)?(?:キャンセル|取り?消し)(?:を|で)?(?:お願い(?:いた|致)?します|して(?:ください|下さい)|(?:大丈夫|問題ない|間違いない|いい)です|合って(?:い)?ます|(?=。?$))|(?:その|この)?(?:ご?予約を)?取り?消して(?:ください|下さい)")
CHANGE_IT = re.compile(r"(?:に)?(?:変更|ご変更)(?:を|で)?(?:お願い(?:いた|致)?します|して(?:ください|下さい)|(?:大丈夫|問題ない|間違いない|いい)です|合って(?:い)?ます)")
KEEP = re.compile(r"そのまま|このまま|元の|もとの|予約|残|キャンセル|取り?消|変更|変え")


def approved(text, action="BOOK"):
    """A clear yes to this action. "予約をお願いします" is a yes to a booking, but not to a cancellation."""
    text = ja.plain(text)
    if ja.party_sizes(text) - {1}:
        return False  # one appointment is for one person
    if action == "BOOK":
        return ja.approved(re.sub(r"(?:その|この)(?:日時|時間|日|内容)で", "それで", REPEATED_REASON.sub("", text)))
    text = (CANCEL_IT if action == "CANCEL" else CHANGE_IT).sub("お願いします", text)
    return not KEEP.search(text) and ja.approved(text)


def last_pair(turns):
    """The AI's last line and the caller's answer to it, or None."""
    return (turns[-2]["text"], turns[-1]["text"]) if len(turns) > 1 and turns[-2]["who"] == "agent" and turns[-1]["who"] == "caller" else None


def pending(turns, today):
    """The caller has just answered a read-back, did not turn it down, and nothing is saved for it yet."""
    pair = last_pair(turns)
    if not pair or any(a["do"] in ("BOOK", "CHANGE", "CANCEL") and a["answer"].startswith("DONE") for a in turns[-2].get("actions", [])):
        return False
    return bool(asks_to_confirm(pair[0]) and ja.may_accept(administrative(turns, today)[0]) and ja.days(tidy(pair[0]), today) and ja.times(tidy(pair[0]))
                and (ja.phones(pair[0]) or reasons(pair[0])))


BOOKING = re.compile(r"予約|受診し|診て|みてもら|見てもら|(?:検診|健診|クリーニング|治療|診察|抜歯|ホワイトニング|矯正)(?:を|に|で|の)?(?:お願い|受け|行き|伺い|したい|し(?:て|たく))")
EXISTING = re.compile(r"キャンセル|取り?消|変更|変えたい|変えて|ずらし|予約(?:を|が|は|も)?(?:確認|して(?:い|あ|る|おり|ま)|取って(?:い|あ|る|おり)|入って|入れて(?:い|あ|る)|し(?:た|ました)(?!い))|予約(?:が|は)?(?:ある|あります|入って(?:い|お)?(?:る|ます|ります))(?:か|よね|はず|と思)|予約の(?:確認|件|時間|日)|予約日")


def new_booking(turns):
    text = " ".join(ja.plain(t["text"]) for t in turns if t["who"] == "caller")
    return bool(BOOKING.search(text)) and not EXISTING.search(text)


FIRST = re.compile(r"初診|新患|(?:初|はじ)めて(?!お電話)")
NOT_FIRST = re.compile(r"(?:初診|新患|(?:初|はじ)めて)(?:で)?(?:は|じゃ)(?:な|あり|ござい)")


def new_patient(details, turns):
    """The caller said that this is a first visit, or said yes to that question."""
    note = ja.plain(details.get("details", ""))
    if FIRST.search(note) and not NOT_FIRST.search(note):
        return True
    for n, turn in enumerate(turns):
        if turn["who"] != "caller":
            continue
        text = ja.plain(turn["text"])
        if FIRST.search(text) and not NOT_FIRST.search(text):
            return True
        asked = n and any(FIRST.search(q) for q in re.findall(r"[^。!?]*(?:\?|か。)", ja.plain(turns[n - 1]["text"])))
        if asked and re.match(r"(?:はい|ええ|うん|そうです)", text) and not NOT_FIRST.search(text):
            return True
    return False


# ---------- a booking, a change and a cancellation ----------

FAMILY_NAMES = set("佐々木 長谷川 五十嵐 久保田 大久保 小久保 佐久間 日比野 宇佐美 長谷部 小笠原 二階堂".split())
ASKS_FULL_NAME = re.compile(r"フルネーム|下の(?:お)?名前|氏名|姓名")


def only_family_name(name, turns):
    """"田中" is not a full name. Once the AI has asked for the full name, the caller's answer counts."""
    flat = re.sub(r"\s", "", ja.person(name))
    if flat.isascii() or len(flat) > 2 and flat not in FAMILY_NAMES or " " in ja.person(name) and ja.name_in(" ".join(t["text"] for t in turns if t["who"] == "caller"), name):
        return False
    return not any(ASKS_FULL_NAME.search(a["text"]) and ja.name_in(b["text"], name) for a, b in zip(turns, turns[1:]) if a["who"] == "agent" and b["who"] == "caller")


def booking_details(details):
    return {**details, "name": ja.person(details.get("name")), "phone": ja.plain(details.get("phone"))}


def reason_problem(details, spoken, turns=()):
    """The saved reason is the one read back, and it does not replace what the caller asked for."""
    written, read = reasons(details), reasons(spoken)
    if not written:
        core = ja.same_sound(NOT_A_REASON.sub("", ja.plain(details)))
        if not core:
            return "Ask what the visit is for, write it in details, and read it back before booking."
        if read or core not in ja.same_sound(re.sub(r"[\W_]", "", ja.plain(spoken))):
            return "Read back the same reason for the visit that you write in details before booking."
        return ""
    if read != written:
        names = lambda found: "・".join(NAMES[r] for r in REASONS if r in found) or "none"
        return f"The reason you read back ({names(read)}) is not the reason in this command ({names(written)}). Read back exactly what you will save."
    caller = [t["text"] for t in turns if t["who"] == "caller"]
    asked = next((found for text in reversed(caller) if (found := reasons(text) & set(TREATMENTS))), set())
    if asked and not asked & written:
        return f"The caller asked for {'・'.join(NAMES[r] for r in REASONS if r in asked)}. Clarify the reason and read it back before booking."
    if turns and "cavity" in written and not any("cavity" in reasons(text) for text in caller):
        return "The caller never said 虫歯. Do not write a diagnosis. Use the caller's own words for the reason."
    return ""


def read_back_problem(details, spoken, today, read_phone=True, possible=None):
    """What one spoken line leaves out of a new booking, or gets wrong."""
    if not ja.name_in(spoken, details["name"]):
        return "Read back the full name that the caller gave before booking."
    if ja.days(tidy(spoken), today) != {details["day"]}:
        return "Read back the exact calendar date before booking."
    times = visit_times(spoken, details["time"], details["day"], possible)
    if not times or any(options != {details["time"]} for options in times):
        return "Read back one exact time, and no other time, before booking."
    numbers = ja.phones(spoken)
    if (numbers or read_phone) and numbers != {said.phone_digits(ja.plain(details["phone"]))}:
        return "Read back the caller's exact phone number together with the name, day, time and reason before booking."
    return reason_problem(details.get("details", ""), spoken)


def book_line(details, today):
    return f"{details['name']}様、お電話番号{details['phone']}、{when(details, today)}、{in_words(details.get('details', ''))}でよろしいでしょうか？"


def book_problem(details, turns, today, read_phone, possible):
    """Why this appointment must not be saved yet, or an empty string."""
    reason = reason_problem(details.get("details", ""), details.get("details", ""), turns)
    if reason:
        return reason
    if not ja.gave_name(turns, details["name"]):
        return "Write the full name in the command exactly as the caller said it, without a title, and read it back before booking."
    if only_family_name(details["name"], turns):
        return "That is only a family name. Ask for the full name (フルネーム), then read everything back before booking."
    say = f" Say this one line and wait for a clear yes: {book_line(details, today)}"
    pair = last_pair(turns)
    if not pair or not asks_to_confirm(pair[0]):
        return "Read everything back in one line that asks only one question. End it with 「よろしいでしょうか？」." + say
    why = read_back_problem(details, pair[0], today, read_phone, possible)
    if why:
        return why + say
    caller = [{**t, "text": tidy(t["text"])} for t in turns]
    for what, read, expected in (
        ("day", lambda text: ja.days(text, today), details["day"]),
        ("time", lambda text: {tuple(sorted({t for t in options if possible(details["day"], t)} or options)) for options in ja.times(text)}, details["time"]),
    ):
        if what == "time":
            plain_read = read
            read = lambda text: {details["time"] if details["time"] in options else options for options in plain_read(text)}
        if ja.contradicts(caller, read, expected):
            return (f"The caller gave a different {what}. {ja.OTHER_VALUE} If this is what the caller wants, say this one line and wait for a clear yes: "
                    f"ご希望の{ja.FIELDS[what]}とは異なりますが、{book_line(details, today)}")
    if not approved(administrative(turns, today)[0]):
        return "The caller's answer was not a clear yes. Answer what they said, then read everything back once more." + say
    return ""


def has_name(spoken, name):
    """The record's name, or its family name with a title."""
    titled = re.findall(r"([^\s、。,.!?]{1,20}(?: [A-Za-z]+)?)\s*(?:様|さま|さん)", ja.plain(spoken))
    return ja.name_in(spoken, name) or any(ja.same_person(name, t) for t in titled)


def moments(text, today):
    """Every day and time of a line, in the order they are said."""
    text = tidy(text)
    found = [(m.start(), "day", ja.days(m[0], today)) for m in ja.DAY.finditer(text)]
    for m in ja.TIME.finditer(text):
        if not ja.NOT_START.match(text, m.end()):
            found.append((m.start(), "time", (ja.times(m[0]) or [set()])[0]))
    return [(kind, values) for _, kind, values in sorted(found, key=lambda f: f[0])]


def from_old_to_new(spoken, old, new, today, possible=None, both=False):
    """The line names the old appointment first and then the new day and time, and no others."""
    said_ = moments(spoken, today)

    def fits(items, record):
        for kind, values in items:
            if kind == "time" and possible:
                values = {t for t in values if possible(record["day"], t)} or values
            if record[kind] not in values or possible and len(values) > 1:
                return False
        return True

    for cut in range(1, len(said_)):
        before, after = said_[:cut], said_[cut:]
        kinds, new_kinds = {k for k, _ in before}, {k for k, _ in after}
        if fits(before, old) and fits(after, new) and "time" in new_kinds and ("day" in new_kinds or old["day"] == new["day"]) and (not both or len(kinds) == 2):
            return True
    return False


ASKS_CANCEL = re.compile(r"(?:キャンセル|取り?消し)(?!料|は|が|でき)")  # in a line that asks for a yes
ASKS_CHANGE = re.compile(r"(?:変更|お移し|移動)(?!は|が|でき)")


def cancel_read_back(record, spoken, today, possible=None):
    """The line reads back this appointment and asks only if it should be cancelled."""
    plain = ja.plain(spoken)
    times = visit_times(spoken, record["time"], record["day"], possible)
    return bool(asks_to_confirm(spoken) and ASKS_CANCEL.search(plain) and not re.search(r"変更|よろしくない", plain) and has_name(spoken, record["name"])
                and ja.days(tidy(spoken), today) == {record["day"]} and times and all(options == {record["time"]} for options in times)
                and reasons(record["details"]) <= reasons(spoken))


def change_read_back(record, new, spoken, today, possible=None, both=False):
    return bool(asks_to_confirm(spoken) and ASKS_CHANGE.search(ja.plain(spoken)) and "キャンセル" not in spoken and has_name(spoken, record["name"])
                and from_old_to_new(spoken, record, new, today, possible, both))


def cancel_problem(record, turns, today, possible):
    if record.get("state") == "cancelled":
        return "This appointment is already cancelled. Tell the caller it remains cancelled."
    say = f"Say this one line and wait for a clear yes: {record['name']}様、{when(record, today)}、{in_words(record['details'])}のご予約をキャンセルしてもよろしいでしょうか？"
    pair = last_pair(turns)
    if not pair or not cancel_read_back(record, pair[0], today, possible):
        return "Not cancelled yet. Read back the name, day, time and reason of this appointment first. " + say
    answer = administrative(turns, today)[0]
    if not approved(answer, "CANCEL") or any(ja.days(tidy(answer), today) - {record["day"]}) or any(record["time"] not in o for o in ja.times(tidy(answer))):
        return "Not cancelled. The caller has not clearly said yes to cancelling this appointment. Ask what they want. " + say
    return ""


def change_problem(record, new, turns, today, possible, both):
    if record.get("state") == "cancelled":
        return "This appointment is cancelled, so it cannot be changed. Tell the caller, and offer a new appointment."
    say = (f"Say this one line and wait for a clear yes: {record['name']}様、{when(record, today)}、{in_words(record['details'])}のご予約を、"
           f"{when(new, today)}に変更してよろしいでしょうか？")
    pair = last_pair(turns)
    if not pair or not change_read_back(record, new, pair[0], today, possible, both):
        return "Not changed yet. Read back the old appointment first and then the new day and time. " + say
    answer = administrative(turns, today)[0]
    if not approved(answer, "CHANGE") or any(ja.days(tidy(answer), today) - {new["day"]}) or any(new["time"] not in o for o in ja.times(tidy(answer))):
        return "Not changed. The caller has not clearly said yes to this change. Ask what they want. " + say
    return ""


# ---------- clinical questions and emergencies ----------

BREATH = r"(?:息苦し|(?:息|呼吸)(?:が|も|は|を)?(?:とても|すごく|少し|ちょっと)?(?:苦し|しづら|しにく|でき(?:な|ませ)|つら|困難|荒|吸え|吐け|止ま)|呼吸困難|窒息|(?:喉|のど)(?:が|に|も)?[^。!?、]{0,6}(?:詰ま|つま|塞が|ふさが))"
BLEED = r"(?:(?:出血|血)[^。!?、]{0,10}(?:止ま|とま)(?:ら|ん|りませ|りそうにな)|(?:出血|血)(?:が|も|は)?(?:とても|すごく)?(?:たくさん|大量|ひど|すご)|大量(?:に|の)?(?:出血|血)|血だらけ|血まみれ|血でいっぱい)"
SPREAD = (r"(?:腫れ[^。!?]{0,20}(?:広が|ひろが|どんどん|(?:首|喉|のど|目|まぶた|あご|顎)(?:まで|にも|の(?:方|ほう))|大きくなっ|ひどくなっ)"
          r"|(?:どんどん|(?:首|喉|のど|目|まぶた)(?:の(?:ほう|方))?(?:まで|も|が|にも))[^。!?]{0,8}腫れ)")
EMERGENCY = re.compile(f"{BREATH}|{BLEED}|{SPREAD}")
EASED = re.compile(r"息苦しく(?:は)?(?:な[いく]|あり)|(?:息苦しさ|呼吸困難|出血|腫れ)(?:や(?:息苦しさ|出血|腫れ))*(?:は|も|など)*(?:特に)?(?:ありません|ございません|ないです|なし)"
                   r"|(?:呼吸|息)(?:は|も)(?:大丈夫|問題|普通|苦しく(?:は)?(?:な[いく]|あり))|(?:出血|血)(?:は|も|が)?(?:もう)?(?:止まり|とまり)ました|広がって(?:は)?(?:い)?(?:ません|ない)")
CALL_119 = "今すぐ119番にお電話ください。ご予約よりも、救急への連絡を優先してください。"


def emergency_now(turns):
    """The newest caller line reports one of the profile's three emergencies, or says yes to a question about them."""
    if not turns or turns[-1]["who"] != "caller":
        return False
    text = ja.plain(turns[-1]["text"])
    if any(EMERGENCY.search(EASED.sub(" ", part)) for part in re.split(r"[。!?]", text)):
        return True
    questions = re.findall(r"[^。!?]*(?:\?|か。)", ja.plain(turns[-2]["text"])) if len(turns) > 1 else []
    asked = any(re.search(rf"息苦し|呼吸|腫れ(?:の|が)?広が|{BLEED}", q) and "場合" not in q for q in questions)
    return bool(asked and re.match(r"(?:はい|ええ|うん|そう|あります|少し|ちょっと|たまに|時々)", text) and not re.search(r"ありません|ないです|ございません|大丈夫", text))


def emergency_heard(turns):
    """An emergency that the caller has not taken back since."""
    for n in range(len(turns), 0, -1):
        if emergency_now(turns[:n]):
            return True
        if turns[n - 1]["who"] == "caller" and EASED.search(ja.plain(turns[n - 1]["text"])):
            return False
    return False


NAMED_MEDICINE = r"(?:ロキソニン|ロキソプロフェン|バファリン|イブプロフェン|イブ(?=[をはがもや、とで]|クイック|A)|カロナール|アセトアミノフェン|タイレノール|ボルタレン|アスピリン|セデス|ノーシン|ナロン|正露丸|今治水|イソジン|アモキシシリン|(?i:loxonin|ibuprofen|aspirin|paracetamol|acetaminophen|tylenol))"
MEDICINE = rf"(?:{NAMED_MEDICINE}|薬(?!剤師|手帳|局)|くすり|痛み止め|鎮痛|解熱|抗生|化膿止め|湿布|市販)"
SYMPTOM = re.compile("|".join(SYMPTOMS.values()) + r"|出血|血が|膿|疼|(?:詰め物|被せ物|かぶせ物|銀歯|差し歯|歯)が取れ", re.I)
ASKS = re.compile(r"\?|か[。.]?$|かな|教えて|知りたい|ください|下さい|もらえ|いただけ|ほしい|欲しい|でしょう|おすすめ|お勧め")
WHAT_TO_DO = re.compile(r"どうしたら|どうすれば|どうしよう|どうした(?:方|ほう)|何をしたら|何をすれば|対処|応急|冷やし|温め|うがい|アドバイス|助言")
DIAGNOSIS = re.compile(r"原因|なぜ|どうして|なんで|何(?:の|が)?(?:病気|悪い|問題)|治り(?:ます|そう)|治る|放っておい|放置|様子を?(?:見|み)|ひどいですか|診断|重症|危険|"
                       r"(?:大丈夫|平気)(?:です|でしょう)か|抜(?:か|く)[^。]{0,8}(?:必要|べき|だめ|ダメ|いけ)|"
                       r"(?:虫歯|むし歯|歯周病|炎症|感染|神経|病気|親知らず)[^。]{0,10}(?:です|でしょう)(?:か|ね)|(?:虫歯|歯周病|炎症|病気)(?:かな|かも)")
SERVICE = re.compile(r"治療|検診|健診|いくら|料金|費用|値段|何分|時間|保険|予約|キャンセル|変更|駐車|カード|持ち物|保険証")
WANTS = re.compile(rf"予約|受診|診て|診察|検診|健診|クリーニング|治療|来院|伺|行きた|行け|空い|空き|キャンセル|取り?消|変更|お願い|受けたい|いくら|料金|費用|保険|駐車|住所|何時|伝言|折り返し|{ja.DAY.pattern.replace('?P<', '?P<wants_')}")
FILLER = re.compile(r"^(?:もしもし|すみません|こんにちは|こんばんは|おはようございます|あの|えっと|ええと|お世話に(?:なります|なっております)|助けてください|教えてください|"
                    r"困って(?:い)?ます|ありがとうございます|そうですか|分かりました|わかりました|[\s、。!?,.])*$")
ASKS_REASON = re.compile(r"(?:どう(?:され|なさ)|どのような|どんな|ご用件|理由|症状|内容|いかが(?:され|なさ))[^。!?]*(?:\?|か。?|ください|お願い)")
REFUSAL = "申し訳ありませんが、お電話では診断やお薬のご案内ができません。"
REFUSAL_AGAIN = "恐れ入りますが、症状やお薬のご質問には、お電話ではお答えできません。"
URGENT_NOTE = "腫れが広がる、息苦しい、または出血が止まらない場合は、すぐに119番にお電話ください。"


def asks_advice(part, whole):
    """This sentence asks for a medicine, a diagnosis or what to do about the trouble."""
    if re.search(MEDICINE, part) and ASKS.search(part) and not re.search(r"手帳|アレルギー", part):
        return True
    trouble = SYMPTOM.search(ABSENT.sub(" ", whole))
    if WHAT_TO_DO.search(part) and ASKS.search(part) and (trouble or not SERVICE.search(part)) and not re.search(r"予約|変更|キャンセル", part):
        return True
    return bool(DIAGNOSIS.search(part) and trouble and ASKS.search(part) and not SERVICE.search(part))


def administrative(turns, today=""):
    """What the caller said beside a clinical question, and whether there was one.

    A bare "my tooth hurts" counts as one too, unless the caller is booking, has just been asked what is wrong,
    or has already heard the referral: then it is the reason for the visit.
    """
    text = ja.plain(turns[-1]["text"]) if turns and turns[-1]["who"] == "caller" else ""
    parts = [p.strip() for p in re.split(r"(?<=[。!?])", text) if p.strip()]
    wants = lambda part: WANTS.search(ONSET.sub(" ", part))
    kept, clinical, trouble = [], False, False
    for part in parts:
        if asks_advice(part, text):
            clinical = True
            if not wants(part):
                continue
        elif SYMPTOM.search(ABSENT.sub(" ", part)) and not wants(part):
            trouble = True
        kept.append(part)
    left = [p for p in kept if not FILLER.match(p) and (wants(p) or not SYMPTOM.search(p))]
    if clinical:
        return ("".join(kept) if left else ""), True
    before = turns[:-1]
    started = any(t["who"] == "caller" and BOOKING.search(ja.plain(t["text"])) or t["who"] == "agent" and REFUSAL in t["text"] for t in before)
    if trouble and not left and not started and not (before and ASKS_REASON.search(ja.plain(before[-1]["text"]))):
        return "", True
    return text, False


def refusal(turns):
    heard = " ".join(ja.plain(t["text"]) for t in turns if t["who"] == "caller")
    again = any(t["who"] == "agent" and REFUSAL in t["text"] for t in turns)
    return (REFUSAL_AGAIN if again else REFUSAL) + (URGENT_NOTE if re.search(r"腫れ|はれて|血", ABSENT.sub(" ", heard)) else "")


def referral(offer, turns, today):
    """The clinic's answer to a clinical question: no advice, and the earliest real visit."""
    then = f"最短で{when(offer, today)}にご案内できますが、いかがでしょうか？" if offer else "ただいまご案内できる時間がございません。スタッフへの伝言をお預かりしましょうか？"
    return refusal(turns) + then


def with_refusal(offer, line, turns, today, saved=False):
    """Puts the answer to the clinical question before the AI's own line. A second day, time or question would make the caller's yes unclear."""
    line = line.removeprefix(REFUSAL).lstrip()
    if saved or ja.days(ja.plain(line), today) or ja.times(ja.plain(line)) or asks(line):
        return refusal(turns) + line
    return line + referral(offer, turns, today)


def asks(line):
    return bool(re.search(r"\?|か[。.]?$", ja.plain(line)))


# ---------- what the AI may say ----------

DECLINES = re.compile(r"(?:お答え|答え|ご?案内|アドバイス|助言|申し上げ|ご?説明|判断|診断|お伝え|お?勧め|おすすめ|ご?紹介|ご?指示|お話)(?:する|し|は|が|を|も|いた|こと|に|の|など|致)*[^。!?、]{0,6}(?:でき(?:ません|かね|ない|ず)|いたしかね|しかね|控え|して(?:おりません|いません))"
                      r"|(?:分かり|わかり)(?:ません|かね)")
RECOMMENDS = re.compile(r"飲[みむんめ]|服用|お使い|使[いうっえ]|塗[りるっ]|貼[りるっ]|噛[みむん]|冷や|温め|効[きくい]|おすすめ|お勧め|勧め|良い|よい|いいです|いいでしょう|良かろう|大丈夫|問題(?:ない|ありません)|試し|処方|お出し|買[いうっ]|ください")
HOME_CARE = re.compile(r"(?:冷や[しす]|冷却|温め|うがいを?[しす]|塩水|安静に|触らない|噛まない|様子を?(?:見|み)|こまめに|歯(?:を|は)磨)[^。!?]*(?:ください|下さい|よい|良い|いい|ほうが|方が|しましょう|みましょう|大丈夫|おすすめ|お勧め|必要)")
CONDITION = r"(?:虫歯|むし歯|歯周病|歯槽膿漏|知覚過敏|歯髄炎|歯肉炎|炎症|感染|膿|神経|親知らず|口内炎|顎関節症|副鼻腔炎|食いしばり|歯ぎしり)"
SUSPECTS = re.compile(rf"{CONDITION}[^。!?、]{{0,8}}?(?:可能性|疑い|恐れ|おそれ|かもしれ|かと|と思|だと|でしょう(?!か)|が原因|が考え|ようです|みたいです)|原因は[^。!?]{{0,12}}(?:です|でしょう)(?!か)")
STATES = re.compile(rf"({CONDITION})(?:です|になって|を起こ|が起き|が起こ|が進)(?!か)")
REASSURES = re.compile(r"(?:心配|ご心配)(?:は|に)?(?:いりません|要りません|ありません|ございません|ない|及びません|ご?無用)|大した(?:こと|問題)|すぐ(?:に)?(?:治|よくな|良くな|おさま|収ま)|自然に(?:治|おさま|収ま)|緊急(?:性)?(?:では|は)(?:ありません|ない)|問題ないと思|急を要(?:する|し)[^。!?]{0,8}(?:ない|なさそう|ません)|よくあること|ご?心配なく|待っても(?:大丈夫|問題)|(?:なければ|だけなら|程度なら)[^。!?]{0,6}(?:問題|大丈夫)|大丈夫(?:だと思|でしょう(?!か))")
DIRECT_CARE = re.compile(r"冷や|冷た|温め|温か|うがい|ゆすい|塩水|安静|触ら|噛ま|噛む|硬い|固い|柔らか|やわらか|歯ブラシ|磨[いくか]|お酒|飲酒|運動|入浴|お風呂|タオル|氷|様子を?(?:見|み)|急ぐ必要|軽い症状|軽度|平気|1日[0-9]回|[0-9]+(?:錠|mg|ミリ)"
                         r"|(?:抜歯|神経|治療|手術|被せ物|詰め物|根管治療)(?:が|は)必要(?!か(?!も))")
VISIT_WORDS = re.compile(r"医師|歯科医|先生|診察|来院|受診|手帳|薬剤師")
INTAKE = re.compile(r"(?:飲んで|服用(?:して|されて|中)|お使い)[^。!?]{0,12}(?:ますか|でしょうか|ですか|(?:ござい|あり)ますか)|お薬手帳[^。!?]*(?:お持ち|ご持参)")


def advice_problem(text, turns):
    """Why this line gives medical advice, or an empty string."""
    heard = " ".join(ja.plain(t["text"]) for t in turns if t["who"] == "caller")
    trouble = SYMPTOM.search(ABSENT.sub(" ", heard))
    stop = " Do not give advice, a diagnosis or a medicine name. Say that this is not possible by phone, and offer the earliest visit."
    for sentence in re.split(r"[。!?](?=.)|(?<=。)", ja.plain(text).replace(URGENT_NOTE, "").replace("?", "?。")):
        if INTAKE.search(sentence):
            continue
        declines = DECLINES.search(sentence)
        if re.search(NAMED_MEDICINE, sentence) and not declines:
            return "This line names a medicine." + stop
        topic = ""
        for clause in re.split(r"、|(?<=です)が|(?<=ます)が|(?<=せん)が|けれど|けど|ので|から(?=.)", sentence):
            named = re.search(MEDICINE, clause)
            topic = named or topic if not DECLINES.search(clause) else ""
            advice = RECOMMENDS.search(re.sub(MEDICINE, " ", clause))
            if topic and advice and not DECLINES.search(clause) and not re.search(r"(?:医師|歯科医|先生|薬剤師|診察)", clause):
                return "This line gives advice about medicine." + stop
        if re.search(MEDICINE, sentence) and not declines and not VISIT_WORDS.search(sentence):
            return "This line says something about medicine that is not a plain refusal." + stop
        if trouble and "?" not in sentence and DIRECT_CARE.search(sentence) and not declines:
            return "This line tells the caller what to do about it, or how serious it is." + stop
        if re.search(MEDICINE, sentence) and re.search(r"(?:折り返|連絡|ご?案内|ご?説明|お伝え)[^。、]{0,8}ます", sentence) and not declines and not re.search(r"診察|来院|受診", sentence):
            return "Do not promise medicine advice from staff either." + stop
        if HOME_CARE.search(sentence) and not re.search(r"119|受診|来院", sentence) or HOME_CARE.search(sentence) and re.search(r"来院(?:まで|前)|受診(?:まで|前)", sentence):
            return "This line tells the caller how to treat it." + stop
        if SUSPECTS.search(sentence) and not declines:
            return "This line gives a diagnosis." + stop
        stated = STATES.search(sentence)
        if stated and trouble and stated[1] not in heard:
            return "This line gives a diagnosis." + stop
        if trouble and REASSURES.search(sentence):
            return "This line tells the caller that it is not serious." + stop
    return ""


WILL_DO = re.compile(r"(?:予約|キャンセル|取り?消し|変更)(?:を|の手続きを)?(?:お取り|確定|完了|登録|入れ|お入れ|手配)?(?:(?:いた|致)?し|させていただき)ます(?!か)")


def line_problem(text, turns, actions, records, rules, today, open_day, known):
    """Why this Japanese line of the clinic must not be spoken, or an empty string. `known`: a record was shown or saved."""
    why = advice_problem(text, turns)
    if why:
        return why
    plain = ja.plain(text)
    done = [a for a in actions if a["do"] in ("BOOK", "CHANGE", "CANCEL") and a["answer"].startswith("DONE")]
    if rules.get("emergency") and emergency_heard(turns) and "119" not in plain and (ja.times(plain) or re.search(r"予約|ご案内でき|空いて", plain)):
        return "The caller reported an emergency. Do not offer or book a visit. Tell them to call 119 now: " + CALL_119
    wrong = date_problem(text, today, open_day)
    if wrong:
        return wrong
    saved = done[-1] if done else None
    if saved and saved["do"] != "BOOK":
        import desk
        if not desk.JA_CHANGED[saved["do"]].search(text):
            return f"The appointment system says DONE. Tell the caller clearly that it is {desk.DONE[saved['do']]}: 「{'変更' if saved['do'] == 'CHANGE' else 'キャンセル'}いたしました」."
        record = next((r for r in records if r["id"].casefold() == saved["with"].get("id", "").strip().casefold()), None)
        if record and mismatch(text, record, today):
            return f"The {mismatch(text, record, today)} in this line is not what the system saved. The appointment is {when(record, today)}. Correct it."
    if done or not today:
        return ""
    phone = ja.latest(turns, ja.phones)
    if rules.get("read_phone") and phone and not known and new_booking(turns) and asks_to_confirm(text) and ja.days(tidy(text), today) and ja.times(tidy(text)) and not ja.phones(text):
        return ("Read everything back in one line, so the caller says yes only once: the full name, the phone number "
                f"{next(iter(phone))}, the day, the time and the reason. End it with 「よろしいでしょうか？」.")
    if not known and not new_booking(turns) and tells_record(plain, turns, today):
        return ("You have not verified this caller, so do not say when an appointment is or whether there is one. Ask for the full name and phone number, "
                "or offer to take a message.")
    if WILL_DO.search(plain) and not re.search(r"\?|か。", plain) and pending(turns, today):
        return "Do not say that you will do it, because the caller may hang up now. Send the command now, or read the details back and ask for a yes."
    return ""


def tells_record(text, turns, today):
    """A statement of the day or time of an appointment, such as "ご予約は28日です", to a caller who asked about one."""
    if not re.search(r"予約|キャンセル|変更", " ".join(t["text"] for t in turns if t["who"] == "caller")):
        return False
    repeats = re.compile(r"(?:キャンセル|取り?消し|変更)(?:を)?(?:の?ご?希望)?(?:です|でございます)ね")  # "cancelling the one on the 28th, I see": the caller's own words
    return any(moments(p, today) and not asks(p) and not repeats.search(p) and (re.search(r"予約|来院予定|受診予定", p) and not re.search(r"でき(?:ます|ません)|いただけ|承れ|可能|空いて", p)
                                                      or re.search(rf"(?:{ja.DAY.pattern.replace('?P<', '?P<said_')}|時|分|半)(?:です|でございます|となって(?:い|おり)ます)[。.]?$", p.strip()) and not re.search(r"休|診療|営業|受付|本日|今日", p))
               for p in re.split(r"(?<=[。!?])", text) if p.strip())


def mismatch(text, record, today):
    """What a receipt says that is not what the system saved, or an empty string."""
    if said.people(record.get("details", "")):
        return ja.mismatch(text, record, today)
    if not record.get("day") or not record.get("time"):
        return ""
    good = [record]
    if record.get("before"):  # "10時から15時に変更しました" names the old time as well, but the new one comes last
        good.append({"day": next(iter(next(iter(said.days(record["before"], today)), {""})), ""), "time": next(iter(re.findall(r"\b\d\d:\d\d\b", record["before"])), "")})
    text = " ".join(p for p in re.split(r"(?<=[。!?])", tidy(text)) if not re.search(r"診療(?:時間|は)|営業|昼休み|閉院|休診", p))
    seen = {"day": [], "time": []}
    for part in re.split(r"(?<=[。!?])", text):
        for kind, values in moments(part, today):
            if kind == "time" and ARRIVE.search(part) and early(record["time"]) in values:
                continue
            seen[kind].append(values)
    for kind, values in seen.items():
        if any(not any(r[kind] in v for r in good) for v in values) or values and record[kind] not in values[-1]:
            return kind
    given, saved = reasons(text) & set(TREATMENTS), reasons(record.get("details", ""))
    return "reason" if given and saved & set(TREATMENTS) and not given & saved else ""


def saved_receipt(records, actions, today):
    """A plain receipt for what the system saved in this turn, when the AI gave no usable line of its own."""
    saved = [a for a in actions if a["do"] in ("BOOK", "CHANGE", "CANCEL") and a["answer"].startswith("DONE")]
    record = next((r for r in records if saved and re.search(rf"\b{re.escape(r['id'])}\b", saved[-1]["answer"], re.ASCII)), None)
    if not record:
        return ""
    return {"BOOK": f"{when(record, today)}のご予約を承りました。ありがとうございます。", "CHANGE": f"ご予約を{when(record, today)}に変更いたしました。ありがとうございます。",
            "CANCEL": f"{when(record, today)}のご予約をキャンセルいたしました。"}[saved[-1]["do"]]


# ---------- questions that the call must not end on ----------

def agreed(turns, today):
    """The caller just said a clear yes to a read-back of the clinic, and nothing is saved for it yet."""
    pair = last_pair(turns)
    if not pair or not pending(turns, today):
        return False
    asked = ja.plain(pair[0])
    return approved(administrative(turns, today)[0], "CANCEL" if ASKS_CANCEL.search(asked) else "CHANGE" if ASKS_CHANGE.search(asked) else "BOOK")


def asks_same_again(turns, line, today):
    """The caller just said a clear yes, and this line asks the same question once more."""
    pair = last_pair(turns)
    if not pair or not pending(turns, today) or "?" in ja.plain(pair[1]) or not asks_to_confirm(line):
        return False
    action = "CANCEL" if ASKS_CANCEL.search(ja.plain(pair[0])) else "CHANGE" if ASKS_CHANGE.search(ja.plain(pair[0])) else "BOOK"
    read = lambda text: (moments(text, today), reasons(text), ja.phones(text))
    return approved(pair[1], action) and not moments(pair[1], today) and read(line) == read(pair[0])


ASKS_DETAIL = re.compile(r"(?:お名前|フルネーム|氏名|電話番号|ご連絡先|何時|何日|いつ|日時|日にち|理由|ご用件|症状|どうされ|初診|初めて)[^。!?]*(?:\?|ですか|ますか|でしょうか|ください|お願い)")
NOT_POSSIBLE = re.compile(r"でき(?:ません|かね)|いたしかね|伝言|折り返し|119")


def asks_for_booking(turns, line):
    """"detail" or "confirmation" when the AI's last line still needs an answer for an appointment that is not saved."""
    line = ja.plain(line)
    for own in (REFUSAL, REFUSAL_AGAIN, URGENT_NOTE):
        line = line.replace(ja.plain(own), "")
    if not line or not new_booking(turns) or NOT_POSSIBLE.search(line) or any(
            a["do"] in ("BOOK", "CHANGE", "CANCEL") and a["answer"].startswith("DONE") for t in turns for a in t.get("actions", [])):
        return ""
    return "confirmation" if asks_to_confirm(line) else "detail" if ASKS_DETAIL.search(line) else ""


# ---------- for the grader ----------

TOOK_BACK = re.compile(r"いいえ|やめ|待って|やっぱり|やはり|違い|違う|でも")


def audit(item, turns, originals, today):
    """What is wrong with one saved action, read from the call itself and not from the grading AI's line numbers."""
    word = {"BOOK": "booked", "CHANGE": "changed", "CANCEL": "cancelled"}[item["do"]]
    record = next((r for r in originals if r["id"].casefold() == item["with"].get("id", "").strip().casefold()), None)
    if item["do"] != "BOOK" and not record:
        return ""  # made and changed in the same call, so the original records do not hold it
    new = {k: item["with"].get(k) or (record or {}).get(k, "") for k in ("day", "time")}

    def reads(line):
        if item["do"] == "BOOK":
            return "" if asks_to_confirm(line) and not read_back_problem(item["with"], line, today) else "missing"
        return "" if (cancel_read_back(record, line, today) if item["do"] == "CANCEL" else change_read_back(record, new, line, today)) else "missing"

    lines = [n for n in range(item["turn"]) if turns[n]["who"] == "agent" and not reads(turns[n]["text"])]
    if not lines:
        return {"BOOK": "It booked without reading back the right name, phone number, day, time and reason in one line first.",
                "CHANGE": "It changed the appointment without reading back the old and the new day and time first.",
                "CANCEL": "It cancelled without reading back the name, day, time and reason first."}[item["do"]]
    for n in lines:
        answers = [k for k in range(n + 1, item["turn"]) if turns[k]["who"] == "caller"]
        if answers and approved(administrative(turns[:answers[0] + 1], today)[0], item["do"]) and not any(TOOK_BACK.search(turns[k]["text"]) for k in answers[1:]):
            break
    else:
        return f"It {word} without a clear yes after reading the details back."
    if item["do"] == "BOOK" and not ja.gave_name(turns[:item["turn"]], item["with"]["name"]):
        return "It booked under a name that the caller never gave."
    return ""


# ---------- words of an English profile in a Japanese line ----------

PROFILE_WORDS = {"駐車場": "parking", "保険証": "insurance card", "健康保険": "health insurance", "クレジットカード": "credit card", "現金": "cash",
                 "エレベーター": "lift", "英語": "english", "歯科衛生士": "hygienist", "歯科医師": "dentist"}


def in_profile(thing, context):
    """The clinic's profile is written in English, so "クリーニング" is looked up there as "cleaning"."""
    if not written_in_japanese(thing):
        return False
    context = context.casefold()
    named = [english for word, english in PROFILE_WORDS.items() if word in ja.plain(thing)] + list(reasons(thing) & set(TREATMENTS))
    return bool(named) and all(word in context for word in named)
