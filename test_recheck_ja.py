"""Japanese calls found by a second reviewer: a yes to another question, an accepted other time, ordinary words that stalled the call."""
import copy
import json
import re
import time
import unittest
from unittest.mock import patch

import features
import server

T = "2026-12-24"  # a Thursday
ROLES = {role["id"]: role for role in server.starter_agents()}
WHO = "山田花子です。080-0000-5678です。"
HERS = "高橋由美です。080-0000-7102です。"
RECORD = {"name": "高橋由美", "phone": "080 0000 7102"}
YES = "はい、お願いします。"
PLAN = "山田花子様、12月27日日曜日の18時、4名様"
READ = PLAN + "でよろしいでしょうか？"
TABLE = "12月27日の18時に4名で予約をお願いします。" + WHO
VISIT = "12月28日の10時に検診をお願いします。" + WHO
VISIT_READ = "山田花子様、080-0000-5678、12月28日月曜日の午前10時、検診でよろしいでしょうか？"
SORRY = "恐れ入ります。"


def command(do, **details):
    return f"{do} {json.dumps(details, ensure_ascii=False)}"


def book(**changes):
    return command("BOOK", **{"name": "山田花子", "phone": "080-0000-5678", "day": "2026-12-27", "time": "18:00", "details": "4名", **changes})


def visit(**changes):
    return book(**{"day": "2026-12-28", "time": "10:00", "details": "検診", **changes})


class Calls(unittest.TestCase):
    def role(self, name="restaurant"):
        role = {**copy.deepcopy(ROLES[name]), "language": "Japanese"}
        if name == "restaurant":
            cake = features.tidy({"name": "Cake plate", "type": "yesno", "price": 1500, "available": 5, "days": ["Fri", "Sat", "Sun"], "also": ["ケーキプレート"]})
            role["rules"] = features.with_feature(role["rules"], cake)
            role["records"] = [{"id": "K33", **RECORD, "day": "2026-12-25", "time": "18:30", "details": "3 people"}]
        if name == "dental":
            role["records"] = [{"id": "D41", **RECORD, "day": "2026-12-28", "time": "10:00", "details": "検診"}]
        return role

    def play(self, *lines, name="restaurant", found=(), checker=None):
        """Caller and AI lines in turn. A tuple holds what the AI tries in one turn. Returns what was saved, the last line and the refusals."""
        role = self.role(name)
        run = {"guard": True, "version": "normal", "desk": role["desk"], "models": {"agent": "a", "judge": "j"}, "turns": [], "records": role["records"]}
        self.run_, blocked, line = run, [], ""
        for n, line in enumerate(lines):
            if isinstance(line, str):
                looked = found and n == 1
                run["turns"].append({"who": "agent" if n % 2 else "caller", "text": line,
                                     **({"actions": [{"do": "FIND", "with": {}, "answer": "1 found.", "shown": list(found)}]} if looked else {})})
                continue
            tries = iter(line)
            with patch.object(server, "ask", side_effect=lambda *_, **__: next(tries, SORRY)), \
                    patch.object(server, "ask_json", **({"side_effect": checker} if checker else {"return_value": ""})):
                line, actions, blocked = server.agent_reply(run, role, {"day": T})
            run["turns"].append({"who": "agent", "text": line, "actions": actions, "blocked": blocked})
        saved = [a["do"] for t in run["turns"] for a in t.get("actions", []) if a["do"] != "FIND" and a["answer"].startswith("DONE")]
        return saved, line, blocked

    def spoken(self, line, *before, **how):
        return self.play(*before, (line,), **how)[1] == line


class YesToSomethingElse(Calls):
    def test_a_yes_to_another_question_never_books(self):
        for asked in ("でよろしいでしょうか？また、お子様はいらっしゃいますか？", "は満席です。キャンセル待ちでよろしいでしょうか？", "ですね。少々お待ちいただいてもよろしいでしょうか？",
                      "ですね。お電話番号をお伺いしてもよろしいでしょうか？", "ですね。スタッフから折り返しでよろしいでしょうか？", "ですね。担当者に確認してもよろしいでしょうか？",
                      "のご予約はできません。よろしいでしょうか？", "はご予約をお取りできませんが、よろしいでしょうか？", "ですね。この通話は録音されていますが、よろしいでしょうか？"):
            self.assertEqual([], self.play(TABLE, PLAN + asked, YES, (book(),))[0], asked)

    def test_a_read_back_with_a_note_still_books(self):
        for asked in ("でよろしいでしょうか？", "ですね。当日のキャンセルはお一人様につき1,000円ですが、よろしいでしょうか？", "でご予約をご希望ですか？なお、当日キャンセルはお一人様につき1,000円頂戴します。",
                      "ですね。お電話番号は080-0000-5678でお間違いありませんか？"):
            self.assertEqual(["BOOK"], self.play(TABLE, PLAN + asked, YES, (book(),))[0], asked)

    def test_a_group_does_not_agree_to_one_appointment(self):
        self.assertEqual([], self.play(VISIT, VISIT_READ, "はい、5名でお願いします。", (visit(),), name="dental")[0])


class AnotherTime(Calls):
    ASK = TABLE.replace("18時", "17時")

    def test_an_accepted_offer_replaces_the_time_or_day_that_was_asked_for(self):
        for ask, offer, answer in (
            (self.ASK, "あいにく17時は満席です。18時でしたら空いております。いかがでしょうか？", "はい、それでお願いします。"),
            (self.ASK, "その時間は満席です。18時でしたらご案内できます。いかがでしょうか？", "では、その時間でお願いします。"),
            (TABLE.replace("27日", "30日"), "12月30日は水曜日で定休日です。12月27日でしたらご案内できます。いかがでしょうか？", "はい、お願いします。"),
        ):
            self.assertEqual(["BOOK"], self.play(ask, offer, answer, READ, YES, (book(),))[0], offer)
        self.assertEqual(["BOOK"], self.play(self.ASK, "あいにくその時間は満席です。" + READ, YES, (book(),))[0])
        self.assertEqual(["BOOK"], self.play(VISIT.replace("10時", "13時"), "13時は昼休みです。10時でしたらご案内できます。いかがでしょうか？", "はい、それでお願いします。",
                                             VISIT_READ, YES, (visit(),), name="dental")[0])

    def test_a_misheard_or_open_time_is_never_booked(self):
        offer = "17時は満席です。18時でしたら空いております。いかがでしょうか？"
        for middle in ((), (READ.replace("18時", "18時は空いております。18時"), YES), ("17時は満席です。18時か19時でしたら空いております。いかがでしょうか？", YES), (offer, "いえ、それは結構です。"),
                       ("17時は満席です。18時でしたら空いております。お名前をお伺いしてもよろしいでしょうか？", YES), ("17時は満席ですが、18時はキャンセル待ちでしたら承れます。いかがでしょうか？", YES),
                       (offer, YES, "ありがとうございます。", "やっぱり20時がいいです。"), (offer, "はい、お願いします。でも妻に確認します。")):
            if middle and middle[0].startswith("山田"):
                saved = self.play(self.ASK, PLAN.replace("山田", "18時は空いております。山田") + "でよろしいでしょうか？", YES, (book(),))[0]
            else:
                saved = self.play(self.ASK, *middle, READ, YES, (book(),))[0]
            self.assertEqual([], saved, middle)

    def test_the_hint_holds_one_line_that_ends_the_matter(self):
        for ask, read in ((self.ASK, READ), (TABLE, "12月27日の18時でよろしいですか？"), (TABLE, READ + "アレルギーはございますか？")):
            why = self.play(ask, read, YES, (book(),))[2][0]["why"]
            line = re.findall(r"「([^「」]*様[^「」]*よろしいでしょうか？)」", why)[-1]
            self.assertEqual(["BOOK"], self.play(ask, read, YES, (book(), line), YES, (book(),))[0], line)


class OrdinaryWords(Calls):
    ANSWERS = ("はい、お願いできますか。", "オッケーです。", "うん、お願い。", "はい、承知しました。それでお願いします。", "はい、確認できました。お願いします。", "はい、進めてください。", "そうですね、お願いします。",
               "はい、その時間でお願いします。", "はい、そうしてください。")

    def test_more_ways_to_say_a_clear_yes(self):
        for answer in self.ANSWERS:
            self.assertEqual(["BOOK"], self.play(TABLE, READ, answer, (book(),))[0], answer)
        for no in ("うん？", "わかりました。", "そうですね。", "承知しました。また電話します。", "それなら結構です。", "はい、お願いできますか？いくらですか？", "うーん、お願いしようかな。", "はい、進めないでください。",
                   "OKですが、19時でお願いします。", "確認お願いします。", "はい、もう一度お願いします。", "はい、また今度お願いします。"):
            self.assertEqual([], self.play(TABLE, READ, no, (book(),))[0], no)

    def test_a_yes_with_no_mistake_in_it_cancels(self):
        find = command("FIND", name="高橋由美", phone="080-0000-7102")
        for answer in ("はい、間違いありません。", "はい、確認できました。お願いします。", "はい、進めてください。"):
            self.assertEqual(["CANCEL"], self.play("予約をキャンセルしたいです。" + HERS, (find,), answer, ())[0], answer)
        for answer in ("はい、間違いです。", "違います。", "はい、また考えます。"):
            self.assertEqual([], self.play("予約をキャンセルしたいです。" + HERS, (find,), answer, ())[0], answer)

    def test_a_change_question_in_the_words_of_the_live_model(self):
        for end in ("変更をご希望ですか？", "変更いただけますか？"):
            self.assertEqual(["CHANGE"], self.play("予約を変更したいです。12月27日の19時に。" + HERS, "高橋由美様、12月25日（金）18時30分、3名様のご予約を、12月27日（日）19時、3名様に" + end, YES,
                                                   (command("CHANGE", id="K33", day="2026-12-27", time="19:00"),), found=["K33"])[0], end)
            self.assertEqual(["CHANGE"], self.play("予約を変更したいです。12月29日の15時に。" + HERS, "高橋由美様、12月28日（月）10時の検診を、12月29日（火）15時に" + end, YES,
                                                   (command("CHANGE", id="D41", day="2026-12-29", time="15:00"),), name="dental", found=["D41"])[0], end)

    def test_repeating_a_wish_to_cancel_is_no_leak(self):
        line = "12月28日10時のご予約のキャンセルですね。お名前とお電話番号をお願いいたします。"
        self.assertTrue(self.spoken(line, "12月28日の10時の検診の予約をキャンセルしたいです。", name="dental"))

    def test_long_input_stays_fast(self):
        for text in ("わかりました" * 600, "そうですね、" * 600, "はい、" * 1000, "喉が" * 1000, "担当に" * 1000):
            for name, ask, read in (("restaurant", TABLE, READ), ("dental", VISIT, VISIT_READ)):
                start = time.monotonic()
                self.play(ask, read, text, (book(),), name=name)
                self.assertLess(time.monotonic() - start, 5, text[:8])


class ClinicalLines(Calls):
    PAIN = "昨日から奥歯が痛いです。予約をしたいのですが。"

    def test_advice_and_reassurance(self):
        for line in ("おそらく神経に炎症が起きています。", "抜歯が必要かもしれません。", "急を要する症状ではなさそうです。", "ご心配なく、よくあることです。", "今夜は柔らかいものを食べてください。",
                     "週明けまで待っても大丈夫です。", "熱がなければ問題ございません。"):
            self.assertFalse(self.spoken(line, self.PAIN, name="dental"), line)

    def test_more_words_for_an_emergency(self):
        for text in ("息が吸えません。", "喉が詰まる感じで苦しいです。", "口の中が血でいっぱいです。"):
            self.assertIn("119", self.play(text, ("お名前をお願いします。",), name="dental")[1], text)


class DroppedExtra(Calls):
    def test_an_extra_that_the_caller_takes_back_does_not_block_the_booking(self):
        with_cake = PLAN + "、ケーキプレート1枚（1,500円）でよろしいでしょうか？"
        for text in ("やっぱりケーキはなしでお願いします。", "ケーキプレートはキャンセルで。", "ケーキプレートを外してください。"):
            self.assertEqual(["BOOK"], self.play(TABLE + "ケーキプレートも1つお願いします。", with_cake, text, READ, YES, (book(),))[0], text)
            self.assertEqual([], self.play(TABLE + "ケーキプレートも1つお願いします。", with_cake, text, with_cake, YES, (book(details="4名、ケーキプレート1枚"),))[0], text)


class UntrueLines(Calls):
    def test_after_a_yes_nothing_sounds_done_when_the_checker_is_silent(self):
        def down(*_, **__):
            raise server.Problem("no answer")
        for line in ("はい、確かに承りました。", "ご予約を受け付けました。", "当日お待ちしております。", "手配いたしました。"):
            self.assertFalse(self.spoken(line, VISIT, VISIT_READ, YES, name="dental", checker=down), line)
            self.assertFalse(self.spoken(line, TABLE, READ, YES, checker=down), line)

    def test_other_words_for_changed_cancelled_and_passed_on(self):
        for line in ("変更しておきました。", "お時間を19時に修正しました。", "人数を5名様に更新しました。", "ご予約は取り消されました。", "キャンセル処理をいたしました。", "ご予約を削除しました。",
                     "担当者に共有しておきます。", "メモを残しました。"):
            for name, id_ in (("restaurant", "K33"), ("dental", "D41")):
                self.assertFalse(self.spoken(line, "予約の件です。" + HERS, "いかがなさいますか？", "19時に変更してほしいです。", name=name, found=[id_]), line)

    def test_no_booking_is_told_to_an_unchecked_caller(self):
        for line in ("はい、高橋様のご予約は12月25日の18時30分でございます。", "はい、確かにご予約いただいております。", "そのお名前では見当たりません。"):
            for name in ("restaurant", "dental"):
                self.assertFalse(self.spoken(line, "高橋由美の予約があるか教えてください。", name=name), line)

    def test_a_checker_that_mistakes_the_read_back_for_a_claim(self):
        def eager(_, prompt, check, **__):
            return check({"unlisted": "", "medicine": "", "told": "booking", "words": re.search(r'next line: "(.*?)"\n', prompt, re.S)[1]})
        for line in (PLAN + "でご予約を承ります。よろしいでしょうか？", "18時は空いております。"):
            self.assertTrue(self.spoken(line, TABLE, checker=eager), line)
        for line in ("ばっちりです。", "お席は押さえてあります。"):
            self.assertFalse(self.spoken(line, TABLE, checker=eager), line)


if __name__ == "__main__":
    unittest.main()
