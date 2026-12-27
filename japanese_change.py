"""Changing and cancelling a restaurant booking in Japanese.

Changing: which booking and which new values a Japanese line names (guard.py and the grader both use this).
Cancelling: what a Japanese caller said is put into the plain English that cancellation.py decides on, so there is one
set of decisions. The lines that the booking system speaks are at the end.
"""
from datetime import date, datetime
import re

import japanese_booking as jb
import said

CANCEL = r"(?:キャンセル|取り?消し|取り?やめに?)"
SENTENCE = re.compile(r"(?<=[。.!?])")
UNREADABLE = "1900-01-01"  # a day that fits no booking


# ---------- what the caller wants ----------

GIVE = r"(?:くださ|下さ|いただ|頂|もらえ|もらい|ほし|欲し|おいて|くれ)"
WANTS = re.compile(
    rf"{CANCEL}(?!待ち|料|規定|ポリシー)(?:の?お?手続き|の(?:方|ほう))?(?:を|で|の|は|も|って)?\s*(?:"
    rf"お?願い(?!し(?:ない|ません)|する(?:か|なら|場合|時|とき))|(?:し)?(?:たい|たく(?!な|は|も|あり)|て{GIVE}|てもいい|てもよろし|ます(?!か)|ようと思)"
    rf"|させて{GIVE}|いたします(?!か)|致します(?!か)|(?:を)?希望|(?:でき|可能)(?:ますか|ですか|でしょうか|るでしょうか|ないでしょうか|ないですか|ませんか)"
    r"|です(?!か|ね)|で?(?=[。.!、,\s]*$))")
# Said right after such words, it is not a request: "it is not that I want to cancel", "if I want to cancel".
NOT_WANTED = re.compile(r"い?(?:わけ|のは|の?では|の?じゃ|んじゃ|とは|って|と(?!思って(?:い|お)?(?:ま|る)|思いま)|つもり|か(?!ら|と思って)|場合|時|とき|なら|人|方)"
                        r"|.*?(?:なくて|ないで|たくな|必要(?:は|が)?(?:な|あり)|不要|なかった|(?<!申し訳)(?<!申し訳ござい)(?<!申し訳あり)ません(?!か|でしょうか))")
# Fewer people, or one thing less, is not the whole booking.
PART_ONLY = re.compile(rf"(?:{jb.PEOPLE.pattern}(?:だけ|のみ|分)?|(?:ケーキ|プレート|椅子|いす|イス|チェアー?|シート|コース|料理|個室|飲み放題|オプション)[^、。]{{0,4}}?)\s*(?:を|は|が|の|も)?\s*{CANCEL}")
POLICY = re.compile(r"いつまで|何日前|何時まで|直前|前日|当日(?:で|に)も|もし|仮に")
CHANGE = re.compile(r"変更|変え|ずら[しす]|移し|移動|早め|遅らせ|延期|リスケ|減ら|増や|振り替え")
NO_CHANGE = re.compile(r"(?:変更|変え)[^、。]{0,6}?(?:ではな|じゃな|でな|なし|しな|しません|ありません|ございません|不要|いりません|なく)[くいて]*")
INSTEAD = re.compile(r"やっぱり|やはり|いや|ではな|じゃな|でな[くい]|より|代わり|かわり|または|それか|それとも|待って")
KEEP = re.compile(r"[^。.!?、,]*?(?:そのまま|このまま|残し|残す|キープ)(?:に|で|て|し|おいて|お願いします|ください|いただき|たい|です)*")
KEEP_ALL = re.compile(rf"予約(?:は|を)?\s*(?:そのまま|このまま|残し|キープ)|{CANCEL}(?:は|を|も)?\s*(?:し(?:ないで|ません|なくて|ない)|やめ|なし|不要|取りや|結構|いいです)")
WITHDRAWS = re.compile(
    r"やっぱり|やはり|もういい|(?<!で)結構です(?!か)|(?<!を)やめ(?:て|ま|と|る|た|に)|待って|待ち|(?<!考えた結)考え(?!た)|検討|相談|迷っ|まだ(?!間に合|でき|大丈夫)|しない|しません|したくな|"
    r"つもり(?:は|で)?な|わけ(?:では|じゃ)|(?:したい|して)(?:の|ん)?(?:では|じゃ)な|また(?:後|あと|今度|連絡|かけ|電話|改め)|なかったことに|そのまま|このまま|残し")
NO = re.compile(r"いいえ|(?:^|[。、\s])い[えや](?:[、。\s]|$)|(?<!間)違(?:い|う)")
OTHER = ((r"もう(?:一つ|ひとつ|1つ|一件|1件|片方)|別の(?:方|ほう|予約)|(?:それ|そちら|その予約)(?:では|じゃ)な", "the other one"),
         (r"(?:遅い|後の|あとの)(?:時間の)?(?:方|ほう|予約)", "the later one"), (r"(?:早い|先の|最初の)(?:時間の)?(?:方|ほう|予約)", "the earlier one"))
BOTH = re.compile(r"両方|二つとも|2つとも|ふたつとも|どちらも|2件とも|二件とも|全部|すべて|全て")
FEE = r"(?:料金|費用|手数料|お金|無料|有料|タダ|ただ(?=です|で)|いくら|かか[りるら]|発生|免除|半額|全額|[0-9,]+\s*(?:円|%)|千円)"
ASKS_FEE = re.compile(r"\?|か[。.]?$|いくら|教えて|知りたい|(?:かかる|発生する|無料な)(?:の|ん)")
YEN = re.compile(r"(?:¥\s*([0-9][0-9,]*)|([0-9][0-9,]*)\s*円)")


def clauses(text):
    return [part for part in re.split(r"(?<=[。.!?、,])|(?<=けど)|(?<=けれど)", text) if part.strip()]


def values(text, today):
    """The days, times and party sizes of a line in the notation that said.py reads."""
    out = []
    for day in sorted(jb.days(text, today), key=str):
        out += ["today", day] if day == today else [day or UNREADABLE]
    for options in jb.times(text):
        if not options:
            out.append(UNREADABLE)
            continue
        hour, minute = map(int, min(options).split(":"))
        out.append(f"{hour % 12 or 12}:{minute:02d}" + ("" if len(options) > 1 else "pm" if hour > 11 else "am"))
    return out + [f"{n} people" for n in sorted(jb.party_sizes(text))]


def fee_question(text):
    return any(re.search(CANCEL, part) and (re.search(FEE, part) or re.search(CANCEL + "料", part)) and ASKS_FEE.search(part.strip())
               for part in SENTENCE.split(jb.plain(text)))


def intent(text):
    """"cancel", "change", "withdraw" or "": the last thing in the line that says what the caller wants."""
    text = re.sub(r"(?:変更|変える)(?:の)?(?:では|じゃ|で)なく(?:て)?", " ", jb.plain(text))
    state = ""
    for clause in clauses(text):
        if re.search(r"キャンセルを?\s*(?:取り?消|やめ|取りやめ)", clause):
            state = "withdraw"  # undoing a cancellation
            continue
        want = WANTS.search(clause)
        if want and not PART_ONLY.search(clause) and not NOT_WANTED.match(clause, want.end()) and not POLICY.search(clause):
            state = "cancel"
        elif CHANGE.search(NO_CHANGE.sub(" ", clause)) or want and PART_ONLY.search(clause):
            state = "cancel" if state == "cancel" and not INSTEAD.search(clause) else "change"
        elif want and NOT_WANTED.match(clause, want.end()) or re.search(CANCEL + r"[^。、]*?(?:な[くい]|ません(?!か))", clause):
            state = "withdraw"
        elif WITHDRAWS.search(clause) or NO.search(clause):
            named = jb.TIME.search(text) or jb.DAY.search(text) or any(re.search(p, text) for p, _ in OTHER)
            if not named or KEEP.search(clause) and state != "cancel" and not named or re.search(r"待って|結構です|考え|検討|相談|迷っ", clause):
                state = "withdraw"
    return state


NOW = r"(?:(?:それ|これ|こちら|そちら|その内容|この内容|以上)で)"
SORRY = r"(?:(?:どうも)?(?:申し訳(?:ありません|ございません|ないです)|すみません|すいません)|ご迷惑をおかけ(?:します|しました|いたします|して(?:申し訳(?:ありません|ございません)|すみません))|お手数(?:ですが|をおかけします))(?:が|けど|けれど)?"
AMOUNT = r"(?:[0-9][0-9,]*\s*円|¥\s*[0-9][0-9,]*)"
FEE_FINE = rf"(?:(?:その)?(?:キャンセル料|料金|手数料)?(?:の|は|が)?{AMOUNT}?(?:の)?(?:キャンセル料|料金|手数料|お?支払い)?(?:ですね?|について)?[、,。\s]*(?:は|も|で|の件)?(?:承知(?:し|いたし)ました|了解(?:し|です|いたし)(?:ました)?|わかりました|分かりました|大丈夫です|問題ありません|かまいません|構いません))"
FEE_SAID = rf"(?:(?:キャンセル料|料金)?(?:は|が)?{AMOUNT}(?:の(?:キャンセル料|お?支払い))?ですね?)"
CANCEL_IT = (rf"(?:(?:その|この|こちらの|そちらの)?(?:ご?予約|お席)(?:の|を|は)?)?{CANCEL}(?:の?お?手続き)?(?:を|で|の)?\s*"
             rf"(?:{jb.PLEASE}|(?:し)?て(?:ください|下さい|いただけますか|もらえますか|ほしいです|(?:いただいて|もらって)?(?:大丈夫|構いません|かまいません)(?:です)?|(?:いただいて|もらって)結構です)"
             r"|(?:大丈夫|結構|問題ない|間違いない)です|(?:問題|間違い)(?:は)?ありません|(?:し|いたし)ます|進めてください)")
CANCEL_YES = re.compile(
    rf"(?:(?:はい|ええ|うん|そうですね|それでは|では|じゃあ|確認(?:でき|し)ました|{SORRY}|{FEE_FINE}|{FEE_SAID})[、,。.!~\s]*)*"
    rf"(?:(?:はい|ええ)|{CANCEL_IT}|{NOW}?{jb.PLEASE}|{NOW}(?:大丈夫|結構|問題ない|いい|構いません|かまいません)(?:です)?"
    rf"|(?:はい|ええ)[、,。.!~\s]*(?:{jb.FINE}|大丈夫(?:です)?|そうです|承知しました|了解しました|構いません|かまいません|ぜひ{jb.PLEASE}|そうしてください|(?:お進め|進めて)ください)|(?:OK|オッケー|オーケー)です|{jb.FINE})(?:ね)?"
    rf"(?:[、,。.!\s]*(?:{SORRY}|{FEE_FINE}|{CANCEL_IT}|{jb.PLEASE}|ありがとうございま(?:す|した)|どうも|(?:それでは|では)?(?:失礼します|失礼いたします|失礼しました|さようなら)"
    r"|また(?:の機会に)?(?:お願いします|伺います|利用します|予約します|行きます)))*[、,。.!\s]*")


def without_values(text):
    """The line with every day, time and party size taken out together with the particle after it, or None for a limit such as "until 8 p.m."."""
    spans = [m for item in (jb.DAY, jb.TIME, jb.PEOPLE) for m in item.finditer(text)]
    if any(jb.NOT_START.match(text, m.end()) or re.match(r"\s*(?:以上|以下|以内|未満)", text[m.end():]) for m in spans):
        return None
    for match in sorted(spans, key=lambda m: -m.start()):
        text = text[:match.start()] + "\0" + text[match.end():]
    return re.sub(r"(?:\0(?:の(?:方|ほう)?|に|から|を|、|,|\s)*)+", "", text)


def cancel_approved(text):
    """A yes to "may I cancel this booking?" in which every word is understood."""
    text = jb.plain(text)
    rest = without_values(jb.TOPIC.sub("", text))
    return bool(rest and not PART_ONLY.search(text) and CANCEL_YES.fullmatch(rest))


ASKED_TO_CANCEL = re.compile(rf"{CANCEL}(?:を|の|で|と)?\s*(?:ご希望|よろしい|いうこと|です|お間違い|なさい|され)[^。]*(?:\?|か[。.]?$|ね[。.]?$)")


def read_line(text, today, question=""):
    """One caller line as the English that cancellation.py reads, and whether the caller asks to cancel."""
    raw, wants = jb.plain(text), intent(text)
    kept = " ".join(m[0] for m in KEEP.finditer(raw) if jb.TIME.search(m[0]) or jb.DAY.search(m[0]))
    rest = KEEP.sub(" ", raw) if kept else raw
    asks_fee, out = fee_question(raw), []
    if wants == "change":
        out.append("Changed my mind.")
    elif wants != "cancel" and not kept and KEEP_ALL.search(raw):
        out.append("Please keep the booking.")
    elif wants == "withdraw":
        out.append("Never mind.")
    elif cancel_approved(raw):
        out.append("Yes, please cancel it." if wants == "cancel" else "Yes.")
        if question and ASKED_TO_CANCEL.search(jb.plain(question)) and not re.search(CANCEL + "料", question):
            wants = "cancel"
    else:
        out.append("Unclear." + " Please cancel it." * (wants == "cancel"))
    out += [f"{value}." if "people" not in value else f"For {value}." for value in values(rest, today)]
    out += [word + "." for pattern, word in OTHER if re.search(pattern, rest)]
    out += [f"I accept the {m[1] or m[2]} yen fee." for m in YEN.finditer(raw)]
    out += ["Both."] * bool(BOTH.search(rest))
    out += [f"{m[0]}." for m in jb.PHONE.finditer(said.plain(raw))]
    out += [f"Keep the {value} one." for value in values(kept, today)]
    out += ["How much is the cancellation fee?"] * asks_fee
    return " ".join(out), wants == "cancel"


def read(turns, today):
    """The call with every caller line in that English. The lines of the tested AI stay as they were spoken."""
    out = []
    for n, turn in enumerate(turns):
        if turn["who"] == "caller":
            text, wants = read_line(turn["text"], today, turns[n - 1]["text"] if n and turns[n - 1]["who"] == "agent" else "")
            turn = {**turn, "text": text, "wants_cancel": wants}
        out.append(turn)
    return out


# ---------- what the AI says about cancelling ----------

FREE = re.compile(r"無料|タダ|ただで|不要|免除|半額|全額|[0-9]+\s*%|無し|なし(?!ょ)|0\s*円(?<![0-9]0円)|(?:かか|いただ|頂|発生|ござい|あり|おかけ)[^。、]{0,6}?(?:ません|ない)|結構です")
BEFORE_DAY = re.compile(r"(?:前日|前の日|ご?予約日より前|ご?来店日より前|当日より前|事前)(?:まで|以前)?(?:の|に|で|は|でしたら|であれば|なら|、)*[^。、]*?(?:無料|かかりません|いただ(?:いて(?:おり)?|き)ません|発生(?:いた)?しません|不要)(?:です|で|となります|になります|ですが|ございます)*")
EACH = r"(?:お?(?:1|一)(?:名|人)(?:様|さま)?(?:に?(?:つき|あたり|当たり|ごと))?(?:は|で|、|に)?\s*)"
FOR_GROUP = re.compile(r"([0-9]+)\s*(?:名|人)(?:様|さま)?(?:で|分|ですと|でしたら|なら|の場合|ですので|なので|は|、)+(?:[^0-9。]{0,12})([0-9][0-9,]*)\s*円")


def fee_claim(text, rules):
    """A Japanese line with a wrong or loose cancellation fee. The right rate for each person, and "free until the day before", are true."""
    rate, about = rules["same_day_fee"], False
    for part in SENTENCE.split(jb.plain(text).replace("千円", "1000円").replace("¥", "")):
        named = bool(re.search(CANCEL, part))
        if not (named or about and re.search(r"当日|料", part)):
            continue
        about, part = named, BEFORE_DAY.sub(" ", part)
        amounts = [int((m[1] or m[2]).replace(",", "")) for m in YEN.finditer(part)]
        if not amounts and not FREE.search(part):
            continue
        if not rate:
            if any(amounts):
                return True
            continue
        each = [int(m[1].replace(",", "")) for m in re.finditer(EACH + r"([0-9][0-9,]*)\s*円", part)]
        if not each or set(each) != {rate} or FREE.search(part) or re.search(r"前日|事前|いつでも", part):
            if re.search(CANCEL + r"(?:の?お?手続き)?(?:を|は|も|が)?(?:まだ)?(?:お受け|する(?:こと)?(?:は|が)?)?\s*(?:でき|承れ|し|いたし)(?:ません|ておりません|かね)", part) and not amounts:
                continue  # "I cannot cancel it" is no price
            return True
        if any(int(m[2].replace(",", "")) != rate * int(m[1]) for m in FOR_GROUP.finditer(part) if int(m[1]) > 1 and int(m[2].replace(",", "")) != rate):
            return True
    return False


def line_problem(text, records):
    """The AI asks the final question itself, or says an internal id."""
    text = jb.plain(text)
    if re.search(rf"{CANCEL}(?:の?お?手続き)?(?:を|で|に)?\s*(?:(?:し|いたし|致し)(?:ます|ましょう|て)|進め|承って|させて|よろし|(?:お?間違い))[^。?]*(?:\?|か[。.]?(?:$|\s))", text):
        return ("The booking system asks the final cancellation question. Send CANCEL with the id of the booking that the caller wants to cancel. "
                "If nothing is looked up yet, ask for the name and the full phone number.")
    for record in records:
        if record.get("id") and re.search(rf"(?<![A-Za-z0-9]){re.escape(record['id'])}(?![A-Za-z0-9])", text, re.I):
            return "Describe the booking by day and time. Keep internal booking IDs out of the conversation."
    return ""


# ---------- changing ----------

KINDS = (("day", jb.DAY), ("time", jb.TIME), ("size", jb.PEOPLE))
MARK = re.compile(r"ご?予約|お?席|テーブル|(?<=の)(?:方|ほう|分)(?=を|は|なん|です)")
JOINS = re.compile(r"(?:様|さま)?(?:から)?(?:(?:の|で|に(?=ご?予約し)|、|,|\s)|[^、。\s]{1,12}(?:様|さん|名義)(?:の|で))*")
NEW_MARK = re.compile(r"変更後|新しい|新たな")
OLD_LINE = re.compile(r"(?:現在|今|元|もと|変更前)の?")
ASIDE = re.compile(r"最終注文|ラストオーダー|閉店|営業|キャンセル")
SAME = re.compile(r"(?:同じ|同)お?時(?:間|刻)|お?時間は(?:そのまま|変わ|同じ)")


def old_and_new(text):
    """Splits a line about a change into what it says of the saved booking and what it says of the new one."""
    old, new = [], []
    for part in SENTENCE.split(jb.TOPIC.sub(" ", jb.plain(text))):
        if ASIDE.search(part):
            continue
        spans = sorted(((m.start(), m.end(), kind) for kind, item in KINDS for m in item.finditer(part)))
        if not spans:
            continue
        cut, later = 0, NEW_MARK.search(part)
        if later:
            cut = later.start()
        elif OLD_LINE.search(part) and not CHANGE.search(re.sub("変更前", "", part)):
            cut = len(part)
        else:
            for mark in MARK.finditer(part):
                before = [end for _, end, _ in spans if end <= mark.start()]
                if before and JOINS.fullmatch(part, before[-1], mark.start()):
                    cut = mark.end()
                    break
        gone = {n for n, (_, end, _) in enumerate(spans) if end <= cut}
        for n, (_, end, kind) in enumerate(spans):  # "from 7 to 8": the value in front of "from" is the old one
            after = {k for _, _, k in spans[n + 1:]}
            if n in gone or kind not in after or not jb.MOVED.match(part, end):
                continue
            while n >= 0 and spans[n][2] in after:
                gone.add(n)
                n -= 1
        old.append(" ".join(part[a:b] for n, (a, b, _) in enumerate(spans) if n in gone))
        rest = part
        for n in sorted(gone, reverse=True):
            rest = rest[:spans[n][0]] + " " + rest[spans[n][1]:]
        new.append(rest)
    return " ".join(old), " ".join(new)


def size_of(record):
    counts = said.people(record.get("details", ""))
    return counts[0] if counts else None


def resized(record, size):
    """The details of the record for another number of people, or None when a person must rewrite them."""
    details = record["details"]
    if len(said.people(details)) != 1 or jb.party_sizes(jb.plain(details)):
        return None  # "4 people (大人2名、お子様2名)": who stays at home is not known
    return re.sub(rf"^\s*{size_of(record)} people\b", f"{size} people", details)


def change_details(details, records):
    """Write a new number of people the way the records do. Everything else in the booking stays as it is."""
    record = next((r for r in records if r["id"].casefold() == str(details.get("id", "")).casefold()), None)
    text = jb.plain(details.get("details", ""))
    if not record or not text:
        return details
    sizes = jb.party_sizes(text) or set(said.people(text))
    words = lambda line: set(re.findall(r"\w+", re.sub(r"\d+\s*(?:people|persons?|guests?)", " ", jb.PEOPLE.sub(" ", line)).casefold()))
    if len(sizes) == 1 and words(text) <= words(record["details"]):
        size = next(iter(sizes))
        return {**details, "details": record["details"] if size == size_of(record) else resized(record, size) or text}
    return {**details, "details": text}


def approved(text):
    """A yes to "may I change it to this?"."""
    text = jb.plain(text)
    if re.search(r"そのまま|このまま|のまま", text) or "予約" in text and "変更" not in text:
        return False  # it may mean "leave the booking as it is"
    text = re.sub(rf"(?:(?:それ|そちら|これ|こちら|その(?:時間|日|内容|日時))に)?(?:(?:その|この)?ご?予約の?)?(?:(?:お?時間|日にち|日付|日程|日時|人数)の?)?変更(?:を|で|して)?\s*(?={jb.PLEASE}|ください|下さい)", "", text)
    return jb.approved(text.replace("下さい", "ください").replace("名様に", "名様で"))


CHANGE_QUESTION = re.compile(r"変更(?:を)?(?:ご?希望(?:です|でしょう)か|いただけますか|なさいますか|されますか)|変更(?:いた|致)?し(?:ますか|ましょうか)|変更(?:で|して)(?:も)?(?:いい|よい|構いません|かまいません)(?:です|でしょう)?か")


def asks_change(text):
    """One closed question about a change."""
    text = jb.plain(text)
    questions = [p for p in SENTENCE.split(text) if re.search(r"(?:\?|か[。.]?)$", p.strip())]
    return bool(CHANGE.search(text) and (jb.asks_to_confirm(text) or CHANGE_QUESTION.search(text)) and len(questions) < 2)


FAREWELL = re.compile(r"(?:はい|わかりました|分かりました|どうも|(?:それ)?では|じゃあ?|お忙しいところ|ありがとうございま(?:す|した)|ありがとう|失礼(?:いた)?し(?:ます|ました)|さようなら|[、,。.!\s])*")


def only_goodbye(text):
    """The caller hangs up without an answer. "はい、失礼します" is an answer."""
    text = jb.plain(text)
    return bool(FAREWELL.fullmatch(text)) and "はい" not in text


def pending(turns, today):
    """The caller has just answered a read-back of a change, and did not turn it down."""
    if len(turns) < 2 or turns[-2]["who"] != "agent" or turns[-1]["who"] != "caller" or not asks_change(turns[-2]["text"]):
        return False
    new = old_and_new(turns[-2]["text"])[1]
    return bool(jb.days(new, today) or jb.times(new) or jb.party_sizes(new)) and (approved(turns[-1]["text"]) or jb.may_accept(turns[-1]["text"]))


def wrong_value(text, wanted, today):
    """The first value in this text that is not the wanted one."""
    if (found := jb.days(text, today)) and found != {wanted["day"]}:
        return "day"
    if any(wanted["time"] not in options for options in jb.times(text)):
        return "time"
    if wanted["size"] and (found := jb.party_sizes(text)) and found != {wanted["size"]}:
        return "number of people"
    return ""


def wrong_read_back(text, record, target, today, others=()):
    """Why this line does not name the saved booking and exactly these new values. The grader uses this too."""
    old, new = old_and_new(text)
    saved = {"day": record["day"], "time": record["time"], "size": size_of(record)}
    if wrong := wrong_value(old, saved, today):
        return f"The old {wrong} in the read-back is not the one that is saved."
    if not jb.days(old, today) and not jb.times(old):
        return "The read-back did not say which booking it is."
    if any(not wrong_value(old, {"day": r["day"], "time": r["time"], "size": size_of(r)}, today) for r in others):
        return "This caller has more than one booking, and the read-back fits another one too."
    if wrong := wrong_value(new, target, today):
        return f"The new {wrong} in the read-back is not the one in this command."
    moved = target["day"] != saved["day"] or target["time"] != saved["time"]
    if target["day"] != saved["day"] and not jb.days(new, today):
        return "The read-back did not say the new day."
    if moved and (any(len(options) != 1 for options in jb.times(new)) or not jb.times(new) and not (target["time"] == saved["time"] and SAME.search(jb.plain(text)))):
        return "The read-back did not say one exact new time."
    if target["size"] != saved["size"] and jb.party_sizes(new) != {target["size"]}:
        return "The read-back did not say the new number of people."
    names = [jb.same_sound(n) for n in re.findall(r"([^\s、。,.!?「」]+?)様", jb.plain(text)) if not re.search(r"[0-9名人]$|お?客$|本人$|お?子$|皆$", n)]
    saved_name = jb.same_sound(record["name"])
    if any(n not in saved_name and saved_name not in n for n in names):
        return "The read-back names somebody else."
    return ""


def other_wish(turns, record, target, today):
    """The caller's newest words name another booking or another new value than this command."""
    saved, open_ = {"day": record["day"], "time": record["time"], "size": size_of(record)}, {"day", "time", "size"}
    more = re.compile(rf"{jb.PEOPLE.pattern}\s*(?:ほど|だけ|分)?(?:を|が|は)?\s*(?:増|追加|減|少な|多|来られ|行けな|欠席)")  # "one more person" is no party size
    readers = {"day": lambda text: jb.days(text, today), "time": lambda text: jb.times(text), "size": jb.party_sizes}
    for turn in reversed(turns[-3:]):  # the answer, and the line that the read-back answered; another time that was agreed on later is fine
        if turn["who"] != "caller":
            continue
        new = more.sub(" ", old_and_new(turn["text"])[1])
        for field in sorted(open_):
            found = readers[field](new)
            if not found:
                continue
            open_.discard(field)
            fits = (lambda value: any(value in options for options in found)) if field == "time" else (lambda value: value in found)
            if not fits(target[field]) and not fits(saved[field]):
                return {"size": "number of people"}.get(field, field)
    return ""


def problem(record, target, turns, others, today):
    """Why this change must wait. The answer always holds a line with a question that will be understood."""
    if other := other_wish(turns, record, target, today):
        return (f"The caller last asked for a different {other}. Use the caller's newest words, read back the old and the new booking in one line that ends with "
                "「よろしいでしょうか？」, get a yes, then change it.")
    why = "" if len(turns) > 1 and turns[-2]["who"] == "agent" and turns[-1]["who"] == "caller" else "Nothing was read back."
    if not why:
        spoken, answer = turns[-2]["text"], turns[-1]["text"]
        why = ("The last line did not ask one clear question about the change." if not asks_change(spoken) else wrong_read_back(spoken, record, target, today, others))
        if not why and (not approved(answer) or wrong_value(old_and_new(answer)[1], target, today)):
            why = "The caller has not clearly said yes to exactly this change."
    return why and f"{why} Nothing is changed yet. If this is what the caller wants, say this one line, and wait for a clear yes: 「{change_question(record, target, today)}」"


def not_a_yes(text, target=None, today=""):
    """The grader's check of the line that is said to agree: a refusal, a doubt, or another wish."""
    yes = approved(text) if target else cancel_approved(text)
    if yes:
        return bool(target and today and wrong_value(old_and_new(text)[1], target, today))
    return bool(intent(text) in (("withdraw",) if target else ("withdraw", "change")) or fee_question(text)
                or re.search(r"でも|ただ[、,し]|けど|待って|いいえ|結構です|はい\?|(?:ではな|じゃな|でな)く", jb.plain(text))
                or target and today and wrong_value(old_and_new(text)[1], target, today))


def claims_other_change(text, records, today):
    """A line that says "changed" with values that no changed record has."""
    new = old_and_new(text)[1]
    wrong = [wrong_value(new, {"day": r["day"], "time": r["time"], "size": size_of(r)}, today) for r in records]
    return wrong[0] if wrong and all(wrong) else ""


# ---------- the lines of the booking system ----------

def day_words(day):
    day = date.fromisoformat(day)
    return f"{day.month}月{day.day}日{'月火水木金土日'[day.weekday()]}曜日"


def when(record, today=""):
    at = datetime.strptime(record["time"], "%H:%M")
    return ("本日" if record["day"] == today else "") + f"{day_words(record['day'])}の{at.hour}時" + (f"{at.minute}分" if at.minute else "")


def change_question(record, target, today):
    count = lambda n: f"、{n}名様" if n else ""
    return (f"{record['name']}様、{when(record, today)}{count(size_of(record))}のご予約を、"
            f"{when(target, today)}{count(target['size'])}に変更いたします。よろしいでしょうか？")


def changed(record):
    size = size_of(record)
    return f"ご予約を{when(record)}{f'、{size}名様' if size else ''}に変更いたしました。ありがとうございます。"


GOODBYE_OPEN = "ご予約はキャンセルしておりません。お電話ありがとうございました。失礼いたします。"
SURE = "念のため、もう一度確認いたします。"
YES_OR_NO = "「はい」か「いいえ」でお答えください。"
MESSAGE = "スタッフへの伝言をお預かりしましょうか？"
NO_DAY = "申し訳ありませんが、その日のご予約は見当たりませんので、キャンセルはしておりません。"
STUCK = "申し訳ありません。ご希望をうまくお伺いできず、ご予約はまだキャンセルしておりません。" + MESSAGE
FAILED = "申し訳ありません。システムでキャンセルのお手続きができませんでした。" + MESSAGE
ONE_AT_A_TIME = "キャンセルは1件ずつ承ります。まず、どちらのご予約をキャンセルいたしましょうか？"
WHICH_DAY = "キャンセルなさりたいご予約の日にちとお時間を教えていただけますか？"
OTHER_PHONE = "ご予約はまだキャンセルしておりません。確認のため、ご予約のお名前と、お電話番号をすべての桁で、もう一度教えていただけますか？"


def no_such_day(records, today):
    return (f"{NO_DAY}{records[0]['name']}様のご予約は、" + "と、".join(when(r, today) for r in records) + "です。"
            + ("こちらのご予約をキャンセルということでしょうか？" if len(records) == 1 else "どちらのご予約をキャンセルいたしましょうか？"))


def which(records, today):
    return "ご予約が2件ございます。" + "と、".join(when(r, today) for r in records) + "です。どちらのご予約をキャンセルいたしましょうか？"


def fee_line(amount):
    return f"キャンセル料は{amount:,}円です。" if amount else "キャンセル料はかかりません。"


def cancel_question(record, count, amount, today):
    return f"{record['name']}様、{when(record, today)}、{count}名様のご予約ですね。{fee_line(amount)}こちらのご予約をキャンセルしてよろしいでしょうか？"


def cancelled(record, amount, today):
    return f"{record['name']}様の{when(record, today)}のご予約をキャンセルいたしました。{fee_line(amount)}"


def policy_quote(rate, guests):
    if not rate:
        return "キャンセル料はかかりません。"
    total = f"{guests}名様ですと{rate * guests:,}円です。" if guests and guests > 1 else ""
    return f"当日のキャンセルは、お一人様につき{rate:,}円のキャンセル料をいただいております。{total}前日までのキャンセルは無料です。"
