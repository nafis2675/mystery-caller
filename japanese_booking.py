"""Read dates, times and explicit confirmations for Japanese table bookings."""

from datetime import date, timedelta
import re
import unicodedata

import said


KANJI = {char: n for n, char in enumerate("〇一二三四五六七八九")}
NUMBER = r"(?:[0-9]{1,4}|[〇一二三四五六七八九十]{1,4})"
DATE = re.compile(
    rf"(?:(?P<year>{NUMBER})年\s*)?(?:(?P<month>{NUMBER})月\s*)?(?P<day>{NUMBER})日"
    r"(?:\s*\(\s*(?P<weekday>[月火水木金土日])(?:曜(?:日)?)?\s*\))?(?![分間曜市目後]|前(?!後)|以[内降])"
)
ISO = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b", re.ASCII)
WEEKDAY = re.compile(r"([月火水木金土日])曜(?:日)?")
WEEK = {"先週": -1, "今週": 0, "来週": 1, "再来週": 2}
RELATIVE = {"明々後日": 3, "明明後日": 3, "しあさって": 3, "明後日": 2, "あさって": 2,
            "昨日": -1, "今日": 0, "本日": 0, "明日": 1, "あした": 1, "あす": 1}
SPOKEN_DAY = re.compile("(?:" + "|".join(RELATIVE) + ")(?![香美菜奈加華架]|子(?!ど|供)|か(?:様|さ|で|と申))")  # Asuka and Kyoko are names
DAYS_LATER = re.compile(rf"(?<![0-9〇一二三四五六七八九十])({NUMBER})日後")
TOPIC = re.compile(r"(?:今日|本日)は?(?=[、\s]*(?:お電話|お忙しい|ご利用|ご予約(?:の|いただ)|どうも|誠に|ありがとう))")  # "thank you for calling today"
TIME = re.compile(
    rf"(?<![0-9〇一二三四五六七八九十])(?:(?P<period>午前|午後|朝|昼|夕方|夜|晩)の?)?\s*(?P<hour>{NUMBER})\s*"
    rf"(?:時(?!間)\s*(?:(?P<minute>{NUMBER})分|(?P<half>半))?|:(?P<clock_minute>[0-9]{{2}})(?![0-9]))"
)
NOT_START = re.compile(r"\s*(?:まで|以降|以後|以外|前(?!後))")  # a limit such as "until 8 p.m." is not the booking time
PEOPLE = re.compile(rf"(?<![0-9〇一二三四五六七八九十])({NUMBER})\s*(?:名(?:様)?|人)(?!分|前|(?:様|さま)?\s*(?:につき|あたり|当たり|ごと))")
EACH_PRICE = re.compile(r"(?:様|さま)?\s*(?:は|:)?\s*[¥]?\s*[0-9][0-9,]*\s*円")  # "1,000 yen a person" is a price
DAY = re.compile(rf"{DATE.pattern}(?:の?[月火水木金土日]曜日?)?|(?:(?:{'|'.join(sorted(WEEK, key=len, reverse=True))})の?)?{WEEKDAY.pattern}|{SPOKEN_DAY.pattern}|{DAYS_LATER.pattern}")
REPLACED = re.compile(r"\s*(?:ではなく|じゃなく|でなく|(?:を|は)?(?:やめて|キャンセルして))て?")
MOVED = re.compile(r"\s*から\s*")
CHANGED = re.compile(r"[^。!?]*?(?:変更|変え|修正|増や|減ら|ずらし)")
CORRECTS = re.compile(r"やっぱり|やはり|いや|いえ|間違|訂正|変更|変え|無理|だめ|ダメ|やめ|じゃな|ではな|でな[くい]|すみません|あっ")
HEADS = rf"{NUMBER}\s*(?:名|人)(?:様|さま)?"
ADULTS = rf"大人\s*(?:が|は)?\s*{HEADS}"
CHILDREN = rf"(?:お?子(?:様|さま|さん|ども|供)(?:さん|さま|様)?|小人|小学生|中学生|幼児|未就学児|赤ちゃん|乳児)\s*(?:が|は)?\s*{HEADS}"
WITH = r"\s*(?:[、,・+]|と|に)?\s*(?:それと|あと)?\s*"
FAMILY = re.compile(rf"{ADULTS}(?:{WITH}{CHILDREN})+|{CHILDREN}{WITH}{ADULTS}")
INCLUDED = re.compile(rf"うち\s*(?:{FAMILY.pattern}|{ADULTS}|{CHILDREN})|{CHILDREN}\s*(?:を|も)?\s*(?:含|入れ)")  # already in the total
PHONE = re.compile(said.PHONE_NUMBER.pattern, re.ASCII)
CONFIRM = re.compile(
    r"(?:よろしい|よろしかった|大丈夫|問題ない|正しい)(?:ですか|でしょうか|でございますか)"
    r"|(?:問題|お?間違い|相違)(?:は|など)?(?:ありませんか|ございませんか|(?:ない|ありません|ございません)(?:です|でしょう)か)"
    r"|合って(?:い|お)?(?:ます|ります)(?:でしょう)?か"
    r"|(?:ご?予約を)?(?:確定|お取り|お進め)(?:し|いたし)ますか"
    r"|(?:ご?予約を)?(?:確定|お取り|お進め)(?:し|いたし)(?:てよろしいでしょうか|ましょうか)"
    r"|(?:よろしい|間違いない|確定し(?:ます|てよい))[?？]"
    r"|「はい」と(?:お答え|おっしゃ|お伝え)"
)
THIS = r"(?:(?:それ|これ|こちら|[こそ]の(?:内容|お?時間|日時|日程?)|そちら|以上|このまま|そのまま)で)"
PLEASE = r"(?:(?:よろしく|宜しく)?お願い(?:します|いたします|致します|したいです|でき(?:ます|ますでしょう|ないでしょう)か\??))"
BOOK_IT = r"(?:ご?予約(?:の|を)?(?:確定(?:して|で|を)?)?|確定(?:して|で|を)?|そのまま)?"
FINE = (r"(?:問題(?:ない|ありません|ございません)|合って(?:い)?ます|(?:その|仰る|おっしゃる)(?:通|とお)り"
        r"|(?:お)?間違い(?:ない|ありません|ございません))(?:です)?")
# "結構です" and "大丈夫です" alone can also mean "no, thank you", so they count only after "はい" or "それで".
HEARD = r"(?:(?:そうですね|わかりました|分かりました|承知しました|了解(?:です|しました)|確認(?:でき|し)ました|それでは|では|じゃあ|それなら)[、,。.!\s]*)"  # said before the yes, never a yes itself
CONSENT = re.compile(
    rf"{HEARD}?(?:"
    rf"(?:はい|ええ|うん)[、,。.!~\s]*(?:はい[、,。.!\s]*)?{HEARD}?(?:ぜひ|{THIS})?(?:{BOOK_IT}(?:{PLEASE}|ください)|{FINE}|大丈夫(?:です)?"
    r"|そうです|承知しました|了解しました|(?:OK|オッケー|オーケー)です|お願い|そうしてください|(?:お進め|進めて)ください)?"
    rf"|(?:(?:はい|ええ|うん)[、,。.!\s]*)*{THIS}(?:(?:大丈夫|結構|問題ない|いい)です|いいよ)"
    r"|(?:OK|オッケー|オーケー)です"
    rf"|{THIS}?{BOOK_IT}{PLEASE}|{THIS}?{FINE}"
    r")(?:ね)?"
    r"(?:[、,。.!\s]*(?:ありがとうございます|ありがとうございました|どうも|(?:当日は)?" + PLEASE +
    r"|楽しみにしています|(?:それでは|では)?(?:失礼します|失礼いたします|さようなら)))*[、,。.!\s]*"
)
REQUESTS = {
    "window": r"窓側|窓際", "terrace": r"テラス", "outside": r"屋外|外の席", "private room": r"個室",
    "birthday": r"誕生日|バースデー", "cake": r"ケーキ", "wheelchair": r"車[いイ]す|車椅子",
    "counter": r"カウンター",
}
ALLERGY = r"(?:アレルギー|アレルゲン)"
CHILD_SEAT = (r"(?:(?:お?子(?:様|さま|さん|ども|供)(?:さん|さま|様)?|キッズ|幼児|赤ちゃん|ベビー)(?:用|向け)?の?\s*(?:椅子|いす|イス|座席|チェアー?|シート)"
              r"|チャイルド(?:シート|チェアー?)|ハイチェアー?)")
NOT_NEEDED = (r"(?:など|等)?(?:の(?:ある)?(?:者|人|方))?(?:は|も|が|の?ほう?は)?[、\s]*(?:特に|とくに|誰も|全員)?[、\s]*"
              r"(?:ありません|ございません|ないです|なし|なくて|いません|いりません|いらない|不要|必要(?:は)?(?:ありません|ない)|結構です|大丈夫です)(?!か)")
# "I have none, but my wife can't eat wheat"
BUT = r"が[、,\s]|けど|けれど|でも|ただ|しかし"
CANNOT_EAT = (r"だめ|ダメ|駄目|食べられ|食べれ|苦手|控え|避け|抜き"
              r"|(?:妻|夫|主人|家内|息子|娘|子(?:ども|供)|友人|友達|母|父|連れ)(?:に|は|が)[^。、!?]{0,6}(?:あり|ある|持って)")


SPOKEN_PHONE = re.compile(r"(?<!\d)(0\d{1,3})\s*[のー・、,]\s*(\d{2,4})\s*[のー・、,]\s*(\d{3,4})(?!\d)", re.ASCII)
TITLE = re.compile(r"\s*(?:様|さま|さん)$")
BEFORE_NAME = (r"(?:^|[^\w]|(?:お?名前|氏名|名義|(?:ご?予約(?:者|名)|代表者)(?:様|名)?|苗字|名字|ふるねーむ)(?:は|が|を)?"
               r"|(?:私|わたし|わたくし|僕|ぼく)は|予約は|予約を?(?:して(?:い|お)?(?:る|た|ります|りました)|した|しました|いたしました)|はい|では|名様?で|ません|えっと|ええと|(?:です|ます)ね?)")
AFTER_NAME = (r"(?=$|[^\w]|[0-9]|様|さま|さん|です|でございます|でよろしい|で(?:[^\w]|お願い|ご?予約)|と(?:申|もう|言い|いい|いう)|って(?:言い|いい)"
              r"|にて|になります|の(?:お?名前|名義)で|名義)")


def plain(text):
    text = unicodedata.normalize("NFKC", str(text or "")).replace("−", "-").strip()
    return SPOKEN_PHONE.sub(r"\1-\2-\3", text)


def same_sound(text):
    """Katakana and hiragana are two ways to write one spoken name."""
    text = re.sub(r"\s+", "", plain(text)).casefold()
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def person(name):
    """A name without the polite title that the AI may have written with it."""
    name = plain(name)
    return TITLE.sub("", name) or name


def number(value):
    if value.isascii() and value.isdigit():
        return int(value)
    if value in KANJI:
        return KANJI[value]
    tens, sep, units = value.partition("十")
    if sep and (not tens or tens in KANJI) and (not units or units in KANJI):
        return KANJI.get(tens, 1) * 10 + KANJI.get(units, 0)
    if all(char in KANJI for char in value):
        return int("".join(str(KANJI[char]) for char in value))
    return -1


def settled(text, item):
    """Leave out a value that the same sentence replaces: "not 6 but 7", "change it from 6 to 7"."""
    for match in reversed(list(item.finditer(text))):
        end = match.end()
        gone = REPLACED.match(text, end)
        if not gone and (moved := MOVED.match(text, end)) and item.match(text, moved.end()) and CHANGED.match(text, moved.end()):
            gone = moved
        if gone:
            text = text[:match.start()] + " " + text[gone.end():]
    return text


def named_day(match, today):
    year, month, day = match["year"], match["month"], number(match["day"])
    if year:
        candidates = [(number(year), number(month))] if month else []
    elif month:
        month = number(month)
        candidates = [(today.year + (month < today.month), month)]
    else:
        candidates = [((today.year * 12 + today.month - 1 + n) // 12,
                       (today.month - 1 + n) % 12 + 1) for n in range(2)]
    for year, month in candidates:
        try:
            value = date(year, month, day)
        except ValueError:
            if len(candidates) == 1:
                return None
            continue
        if match["weekday"] and value.weekday() != "月火水木金土日".index(match["weekday"]):
            return None
        if match["year"] or match["month"] or value >= today:
            return value
    return None


def days(text, today):
    """All date mentions, with None for a conflicting or invalid date."""
    today, text = date.fromisoformat(today), settled(text, DAY)
    seen = {named_day(m, today) for m in DATE.finditer(text)}
    for match in ISO.finditer(text):
        try:
            seen.add(date.fromisoformat(match[0]))
        except ValueError:
            seen.add(None)
    remainder = TOPIC.sub(" ", DATE.sub(" ", ISO.sub(" ", text)))
    relative = {RELATIVE[m[0]] for m in SPOKEN_DAY.finditer(remainder)} | {number(m[1]) for m in DAYS_LATER.finditer(remainder)}
    if (seen or len(relative) > 1) and re.search(r"(?:今日|本日)は", remainder):
        relative.discard(0)  # "today I am calling to book the 27th"
    seen.update(today + timedelta(days=offset) for offset in relative)
    weekdays = {"月火水木金土日".index(m[1]) for m in WEEKDAY.finditer(remainder)}
    weeks = {offset for word, offset in WEEK.items() if re.search(rf"(?<!再){word}", remainder)}
    if len(weekdays) > 1 or len(weeks) > 1:
        return {None}
    monday = today - timedelta(days=today.weekday())
    if not seen and weekdays:
        weekday = next(iter(weekdays))
        if weeks:
            seen.add(monday + timedelta(days=next(iter(weeks)) * 7 + weekday))
        else:
            seen.add(today + timedelta(days=(weekday - today.weekday()) % 7))
    if seen and weekdays and any(d and d.weekday() not in weekdays for d in seen):
        return {None}
    if weeks and (not seen or any(d and (d - monday).days // 7 not in weeks for d in seen)):
        return {None}
    return {d.isoformat() if d else None for d in seen}


def times(text):
    """One set of possible clock times per Japanese mention."""
    found, text = [], settled(text, TIME)
    for match in TIME.finditer(text):
        if NOT_START.match(text, match.end()):
            continue
        hour = number(match["hour"])
        minute = number(match["minute"] or match["clock_minute"] or "0") if not match["half"] else 30
        period = match["period"]
        if not (0 <= hour <= 23 and 0 <= minute <= 59) or period in ("午前", "朝") and hour > 12:
            found.append(set())
            continue
        if hour > 12 or period == "昼" and hour > 10:
            hours = {hour}
        elif period in ("夜", "晩") and hour % 12 < 5:  # 12 at night is midnight
            hours = {hour % 12}
        elif period in ("午後", "昼", "夕方", "夜", "晩"):
            hours = {hour % 12 + 12}
        elif period in ("午前", "朝"):
            hours = {hour % 12}
        else:
            hours = {hour, hour + 12} if 0 < hour < 12 else {hour}
        found.append({f"{h:02d}:{minute:02d}" for h in hours})
    return found


def family_size(match):
    return sum(number(m[1]) for m in PEOPLE.finditer(match[0]))


def party_sizes(text):
    """Every party size in a line. Two adults and one child are one party of three."""
    text = FAMILY.sub(lambda m: f" {family_size(m)}名 ", INCLUDED.sub(" ", text))
    text = settled(text, PEOPLE)
    return {n for m in PEOPLE.finditer(text) if (n := number(m[1])) != 1 or not EACH_PRICE.match(text, m.end())}


def phones(text):
    return {said.phone_digits(m[0]) for m in PHONE.finditer(said.plain(plain(text)))}


def booking_details(details):
    """Use the standard party-size notation in Japanese BOOK commands."""
    details = {**details, "name": person(details.get("name"))}
    text = plain(details.get("details", ""))
    if FAMILY.search(text) or INCLUDED.search(text):  # keep who is coming, after the total that the system counts
        total = party_sizes(text)
        text = f"{next(iter(total))}名 ({text})" if len(total) == 1 else text
        return {**details, "phone": plain(details.get("phone")), "details": re.sub(r"^(\d+)名 ", r"\1 people ", text)}
    text = PEOPLE.sub(lambda m: f" {number(m[1])} people " if number(m[1]) > 0 else m[0], text)
    return {**details, "phone": plain(details.get("phone")), "details": re.sub(r"\s+([、,。])", r"\1", text).strip()}


def needs_staff(turns, saved=""):
    """An allergy, or a child seat that the caller still wants. "No allergies" is neither. What the saved booking already holds is no new wish."""
    allergy_saved, seat_saved = "allerg" in saved.lower() or bool(re.search(ALLERGY, saved)), "child seat" in saved.lower() or bool(re.search(CHILD_SEAT, saved))
    said_by_caller = [plain(turn["text"]) for turn in turns if turn["who"] == "caller"]
    none = ALLERGY + NOT_NEEDED + "(?!の)"  # "アレルギーなしの料理" asks for a dish without allergens
    for text in () if allergy_saved else said_by_caller:
        denied = re.search(none, text)
        but = denied and re.search(BUT, text[denied.end():])
        if but and re.search(CANNOT_EAT, text[denied.end() + but.end():]):
            return True
    if not allergy_saved and any(re.search(ALLERGY, re.sub(none, " ", text)) for text in said_by_caller):
        return True
    seats = next((text for text in reversed(said_by_caller) if re.search(CHILD_SEAT, text)), "")
    return not seat_saved and bool(re.search(CHILD_SEAT, re.sub(CHILD_SEAT + NOT_NEEDED, " ", seats)))


def requests(text):
    text = plain(text).casefold()
    return {name for name, pattern in REQUESTS.items() if re.search(pattern + rf"|\b{name}\b", text)}


def name_in(text, name):
    name = same_sound(person(name))
    return bool(name and re.search(BEFORE_NAME + re.escape(name) + AFTER_NAME, same_sound(text)))


def gave_name(turns, name):
    return any(turn["who"] == "caller" and name_in(turn["text"], name) for turn in turns)


def same_person(record_name, name):
    """The name on a record, or its family name. The caller must also give the full phone number."""
    words, record_words = (set(re.findall(r"\w+", plain(text).casefold())) for text in (person(name), record_name))
    if plain(name).isascii():
        return bool(words) and words <= record_words
    name = same_sound(person(name))
    return bool(name) and same_sound(record_name).startswith(name)


def approved(text):
    """Require an explicit affirmative without qualifications, changes or questions.

    Repeating the day, time or party size is part of a yes. The caller's own values are compared with the booking separately.
    """
    text = TOPIC.sub("", plain(text))
    repeated = [m for item in (DAY, TIME, PEOPLE) for m in item.finditer(text) if not NOT_START.match(text, m.end())]
    if any(re.match(r"\s*(?:以上|以下|以内|未満)", text[m.end():]) for m in repeated):
        return False  # "four or more" is not a yes to four
    if repeated:
        for match in sorted(repeated, key=lambda m: -m.start()):
            text = text[:match.start()] + "\0" + text[match.end():]
        text = re.sub(r"(?:\0(?:の|に|から|で|、|,|\s)*)+", "", text)
    return bool(CONSENT.fullmatch(text))


def may_accept(text):
    """A yes, or an answer such as "大丈夫です" that may be one."""
    text = plain(text)
    return approved(text) or bool(re.search(r"はい|ええ|うん|お願い|大丈夫です|結構です", text)
                                  and not re.search(r"いいえ|いえ|いや|やめ|キャンセル|しない|なしで|また(?:今度|後|あと|かけ|改め)", text))


OPEN_QUESTION = re.compile(r"何|なん|いつ|どの|どちら|どう|どれ|いくつ|それとも|または|もしくは|教えて|空いて|変更|他に|ほかに")


OTHER_QUESTION = re.compile(  # "may I ask for your number?", "may staff call you back?": a yes to this is no yes to the booking
    r"待(?:ち|って)|伺(?:い|って|え)|教え|折り?返|伝言|録音|担当|係の?者|スタッフ|お?調べ|お?繋ぎ|おつなぎ|代わ|(?:ご?確認|相談)(?:を)?(?:し|いたし|させ|取)(?!ます。)|別の|他の|ほか")
TURNED_AWAY = re.compile(  # "that day at 18:00 is full": the line refuses the values it names
    r"(?:時|分|半|名様?|人|日|曜|\))(?:から|の|で|は|に|を|も)*[、\s]*(?:(?:ご?予約|お席|お取り|お受け|ご案内|ご用意)(?:は|が|を|も)?){0,3}\s*(?:あいにく)?"
    r"(?:満席|埋まって|いっぱい|でき(?:ません|かね)|いたしかね|承れません|承りかね|空(?:き|いて)[^。、]{0,4}(?:ません|ない))")


def questions(text):
    return [p.strip() for p in re.split(r"(?<=[。.!?])", text) if re.search(r"(?:\?|か[。.]?)$", p.strip())]


def other_question(text):
    """The line asks something beside the booking details, or refuses the values it names, so its yes is no yes to them."""
    asked = questions(text)
    detail = lambda q: bool(DATE.search(q) or TIME.search(q) or party_sizes(q) or PHONE.search(q))
    return bool(TURNED_AWAY.search(text) or len(asked) > 1 and any(not CONFIRM.search(q) and not detail(q) for q in asked)
                or any(OTHER_QUESTION.search(q) and not detail(q) for q in asked))


def asks_to_confirm(text):
    """A usual confirmation phrase, or one closed question that holds the day, the time and the party size itself."""
    text = plain(text)
    if other_question(text):
        return False
    if CONFIRM.search(text):
        return True
    last = (questions(text) or [""])[-1]  # a note about the cancellation fee may follow it
    return bool(last and not OPEN_QUESTION.search(last) and DATE.search(last) and TIME.search(last) and party_sizes(last))


def latest(turns, read):
    """The most recent caller reply containing a value from this parser."""
    for turn in reversed(turns):
        if turn["who"] == "caller" and (found := read(plain(turn["text"]))):
            return found
    return None


FULL = r"満席|いっぱい|埋まって|でき(?:ません|かね)|いたしかね|承れません|時間外|休み|休診|休業|ではなく|じゃなく|代わりに|とは(?:異なり|違い)"
TOLD_FULL = re.compile(FULL)
OFFERS = re.compile(FULL + r"|空い|空き|でしたら|であれば|なら|ですと|いかが|最短")


def accepted_offer(turns, n, read, expected):
    """The AI openly offered this value in place of the one asked for, and the caller's answer in turn n is a clear yes.

    The read-back itself counts only when it says that the other value is not possible: a misheard value sounds the same as an offer.
    """
    if not n or turns[n - 1]["who"] != "agent":
        return False
    line, answer = plain(turns[n - 1]["text"]), [p for p in re.split(r"(?<=[。!?])", plain(turns[n]["text"])) if p.strip()]
    if not (TOLD_FULL if n == len(turns) - 1 else OFFERS).search(line) or "キャンセル待ち" in line or any(OTHER_QUESTION.search(q) for q in questions(line)) \
            or not answer or not approved(answer[0]) \
            or any(re.search(CORRECTS.pattern + "|" + BUT + r"|\?|待|考え|また", p) for p in answer[1:]):
        return False
    options = lambda value: set(value) if isinstance(value, tuple) else {value}
    asked = {o for t in turns[:n] if t["who"] == "caller" for value in read(plain(t["text"])) for o in options(value)}
    given = {value for part in re.split(r"(?<=[。!?])", line) for value in read(part)}  # "the 30th is a Wednesday" is not about the 27th
    return expected in given and all(value == expected or options(value) & asked for value in given)


def contradicts(turns, read, expected):
    """The caller's newest line with such a value does not allow the expected one.

    A line that names several, such as "6 or 7 p.m.", leaves the choice to the read-back that the caller then accepts.
    A correction that could not be resolved, or a second value in the approval itself, still needs a new answer.
    """
    for n in range(len(turns) - 1, -1, -1):
        turn = turns[n]
        text = plain(turn["text"])
        if turn["who"] == "caller" and (found := read(text)):
            if turn is turns[-1] or CORRECTS.search(text):
                return found != {expected}
            return expected not in found
        if turn["who"] == "caller" and accepted_offer(turns, n, read, expected):
            return False
    return False


def clock(text):
    """The times in a line as one set. A time without morning or evening allows both; an impossible one allows none."""
    return {tuple(sorted(options)) for options in times(text)}


def mismatch(text, details, today):
    """The first Japanese date, time or party size inconsistent with a saved record."""
    text = " ".join(part for part in re.split(r"[。!?]", plain(text)) if not re.search(r"最終注文|ラストオーダー|閉店|営業", part))
    if (given := days(text, today)) and details.get("day") and given != {details["day"]}:
        return "day"
    if details.get("time") and any(details["time"] not in options for options in times(text)):
        return "time"
    expected = said.people(details.get("details", ""))
    if (given := party_sizes(text)) and expected and given != set(expected):
        return "number of people"
    return ""


OTHER_VALUE = "Use what the caller asked for. If that is not possible, or the caller now wants the new one, tell the caller that it is different and get a clear yes before booking."
FIELDS = {"day": "お日にち", "number of people": "人数", "time": "お時間"}


def book_line(details, size, read_phone=False):
    """The read-back as one ready line, or "" when the booking holds more than the party size, such as a paid extra."""
    if re.sub(r"\d+\s*(?:people|persons?|guests?)|[\s、,。.]", "", PEOPLE.sub("", plain(details.get("details", "")))):
        return ""
    day, (hour, minute) = date.fromisoformat(details["day"]), map(int, details["time"].split(":"))
    return (f"{details['name']}様、" + (f"お電話番号{details['phone']}、" if read_phone else "") + f"{day.month}月{day.day}日{'月火水木金土日'[day.weekday()]}曜日の{hour}時"
            + (f"{minute}分" if minute else "") + f"、{size}名様でよろしいでしょうか？")


def problem(details, turns, today, size, read_phone=False):
    """Why this booking must wait, with one line that will be understood once the caller has said yes to it."""
    why, field = unread(details, turns, today, size, read_phone)
    if not why or not gave_name(turns, details["name"]) or not (line := book_line(details, size, read_phone)):
        return why
    return why + f" If this is what the caller wants, say this one line and wait for a clear yes: 「{f'ご希望の{FIELDS[field]}とは異なりますが、' if field else ''}{line}」"


def unread(details, turns, today, size, read_phone=False):
    """Require the written booking to match the Japanese request and read-back. Returns the reason and the value that differs from the request."""
    if len(turns) < 2 or turns[-2]["who"] != "agent" or turns[-1]["who"] != "caller":
        return "Read back the reservation details and get a clear yes before booking.", ""
    spoken = plain(turns[-2]["text"])
    if not asks_to_confirm(spoken) or not approved(turns[-1]["text"]):
        return ("Read back the reservation details in one line that asks only that one question, and get a clear yes before booking. "
                "End that line with 「よろしいでしょうか？」."), ""
    if not gave_name(turns, details["name"]):
        return "Write the full name in the command exactly as the caller said it, without a title, and read it back before booking.", ""
    if not name_in(spoken, details["name"]):
        return "Read back the full name that the caller gave before booking.", ""
    if days(spoken, today) != {details["day"]}:
        return "Read back the exact calendar date and ask for a yes before booking.", ""
    spoken_times = times(spoken)
    if not spoken_times or any(options != {details["time"]} for options in spoken_times):
        return "Read back one exact time using 24-hour time or AM/PM before booking.", ""
    if party_sizes(spoken) != {size}:
        return "Read back the correct number of people and ask for a yes before booking.", ""
    if (written := party_sizes(plain(details.get("details", "")))) and written != {size}:
        return "Write one positive number of people in details before booking.", ""
    for field, read, expected in (
        ("day", lambda text: days(text, today), details["day"]),
        ("number of people", party_sizes, size),
        ("time", lambda text: {details["time"] if details["time"] in options else options for options in clock(text)}, details["time"]),
    ):
        if contradicts(turns, read, expected):
            return f"The caller gave a different {field}. " + OTHER_VALUE, field
    phone = said.phone_digits(plain(details["phone"]))
    numbers = phones(spoken)
    if (numbers or read_phone) and numbers != {phone}:
        return "Read back the caller's exact phone number before booking.", ""
    return "", ""
