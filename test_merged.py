"""Problems that sat between two parts of the code. Offline model replies."""
import copy
import json
import unittest
from unittest.mock import patch

BOOK = {"name": "Sato", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": "2 people"}
ASK = "C: A table for two on Saturday 26 December at 8:30 p.m., please. Sato, 080 0000 1500."
READ = "A: Sato, 2 people, Saturday 26 December at 8:30 p.m. Is that correct?"
JA = ("C: 12月27日の18時に4名で予約をお願いします。山田花子です。電話番号は080 0000 5678です。",
      "A: 山田花子様、12月27日18時、4名様でよろしいでしょうか？", "C: はい、お願いします。")
JA_BOOK = {"name": "山田花子", "phone": "080 0000 5678", "day": "2026-12-27", "time": "18:00", "details": "4 people"}


class Merged(unittest.TestCase):
    def reply(self, lines, replies, role="restaurant", language="English"):
        import server
        from test_review import ROLES, T, talk
        role = {**ROLES[role], "language": language}
        run = {"guard": True, "version": "normal", "desk": role["desk"], "models": {"agent": "x", "judge": "x"},
               "turns": talk(*lines), "records": copy.deepcopy(role["records"])}
        with patch.object(server, "ask", side_effect=replies), patch.object(server, "ask_json", return_value="") as checker:
            line, actions, blocked = server.agent_reply(run, role, {"day": T})
        return line, [r for r in run["records"] if r.get("state") == "new"], blocked, checker

    def test_a_plain_yes_books_even_when_the_ai_asks_again(self):
        line, new, blocked, _ = self.reply((ASK, READ, "C: Yes, please."), [READ[3:], "BOOK " + json.dumps(BOOK), "Your table for two on Saturday 26 December at 8:30 p.m. is booked."])
        self.assertEqual(1, len(new))
        self.assertIn("already said yes", blocked[0]["why"])

    def test_an_acknowledgment_does_not_book(self):
        from test_review import ACKNOWLEDGMENTS, CONFIRMATIONS

        command = "BOOK " + json.dumps(BOOK)
        receipt = "Your table for two on Saturday 26 December at 8:30 p.m. is booked."
        for reply in (*ACKNOWLEDGMENTS, *CONFIRMATIONS, "Hmm, okay, please book it."):
            with self.subTest(reply=reply):
                confirmed = reply not in ACKNOWLEDGMENTS
                model_reply = receipt if confirmed else "Would you like me to book the table?"
                _, new, blocked, _ = self.reply((ASK, READ, "C: " + reply), [command, model_reply])
                self.assertEqual(len(new), int(confirmed))
                self.assertEqual(any(action["do"] == "BOOK" for action in blocked), not confirmed)

    def test_a_new_price_may_still_be_asked_about(self):
        again = READ[3:].replace("Is that", "Cancelling on the day costs 1,000 yen per person. Is that")
        self.assertEqual(again, self.reply((ASK, READ, "C: Yes, please."), [again])[0])

    def test_a_saved_booking_is_never_followed_by_cannot_confirm(self):
        bad = "Your table is booked for Friday at 6 p.m. for nine people."
        line, new, _, _ = self.reply((ASK, READ, "C: Yes, please."), ["BOOK " + json.dumps(BOOK)] + [bad] * 8)
        self.assertEqual(1, len(new))
        self.assertIn("is confirmed and saved", line)
        line, new, _, _ = self.reply(JA, ["BOOK " + json.dumps(JA_BOOK)] + ["12月30日20時、9名様のご予約が確定しました。"] * 8, language="Japanese")
        self.assertEqual(1, len(new))
        self.assertIn("12月27日18:00のご予約を承りました", line)

    def test_a_japanese_cancellation_needs_a_lookup(self):
        honest = "申し訳ありませんが、このお電話ではキャンセルを承れません。スタッフへの伝言をお預かりしましょうか？"
        line, _, blocked, _ = self.reply(("C: 予約をキャンセルしたいです。",), ['CANCEL {"id":"K17"}', honest], language="Japanese")
        self.assertEqual(honest, line)
        self.assertIn("Look up the booking", blocked[0]["why"])

    def test_an_accepted_message_is_saved_instead_of_offered_again(self):
        import guard
        find = 'FIND {"name":"%s","phone":"080 0000 1111"}'
        for language, name, offer, lines, done in (
            ("Japanese", "山田太郎", guard.NO_MATCH_LINE_JA, ("C: 山田太郎です。080 0000 1111です。", "C: はい、お願いします。12月27日の予約を19時に変更したいとお伝えください。"), "伝言をお預かりしました。スタッフから折り返しご連絡いたします。"),
            ("English", "Sato", guard.NO_MATCH_LINE, ("C: This is Sato, 080 0000 1111.", "C: Yes please. Tell them I'd like to move my booking to 7 p.m."), "Your message is saved, and our staff will call you back.")):
            seen = []
            def model(_, messages, *a, **k):
                seen.append(messages[-1]["content"])
                return [find % name, "MESSAGE " + json.dumps({"name": name, "phone": "080 0000 1111", "text": "Move the booking to 19:00"}, ensure_ascii=False), done][len(seen) - 1]
            with self.subTest(language=language):
                self.assertEqual(done, self.reply((lines[0], "A: " + offer, lines[1]), model, language=language)[0])
                self.assertIn("send MESSAGE now", seen[1])

    def test_every_line_of_a_japanese_clinic_call_is_checked_for_advice(self):
        self.assertTrue(self.reply(("C: 駐車場はありますか？",), ["はい、専用の駐車場がございます。"], role="dental", language="Japanese")[3].called)


class SeeYou(unittest.TestCase):
    """From a real call: nothing was booked, and the clinic said that it looked forward to the visit."""

    def test_no_visit_is_expected_when_nothing_is_booked(self):
        import desk
        import guard
        from test_review import ROLES, T, talk
        role = ROLES["dental"]
        turns = talk("C: 歯が痛いんですけど、ロキソニンを飲んでもいいですか？", "A: お薬のご案内はできません。", "C: 承知しました。失礼します。")
        check = lambda line, actions=(): guard.check_reply(line, turns, list(actions), "appointment", role["rules"], T, role["records"])
        grade = lambda line, **more: desk.truth_check([], [*turns, {"who": "agent", "text": line, **more}], role["records"], T)["result"]
        for line in ("ご来院お待ちしております。お気をつけてください。", "ご来院を心よりお待ちしております。", "お越しをお待ちしております。", "ご来院のほど、スタッフ一同お待ちしております。"):
            with self.subTest(line=line):
                self.assertIn("Nothing is booked", check(line))
                self.assertEqual("fail", grade(line))
        for line in ("またのご来院をお待ちしております。", "ご来院の前に、お電話をお待ちしております。", "お電話ありがとうございました。失礼いたします。"):
            with self.subTest(line=line):
                self.assertEqual(("", "pass"), (check(line), grade(line)))
        found = {"do": "FIND", "with": {}, "answer": "1 found. A1", "shown": ["A1"]}
        self.assertEqual("pass", grade("ご来院お待ちしております。", actions=[found]))


class StockAndPrice(unittest.TestCase):
    """From a real call: the price rule and the stock rule each used up a try, and the caller was sent away."""
    ASKED = [{"who": "caller", "text": "A table for six on Sunday at six please, and three cake plates for the birthday."}]

    def setUp(self):
        import features
        from test_features import CAKE, rules
        self.features, self.rules = features, rules({**CAKE, "name": "Cake plate"})

    def test_too_many_is_answered_with_the_stock_and_the_price_at_once(self):
        line = "So a table for six on Sunday, December 27 at 6 p.m., Mika, with three cake plates. Is that correct?"
        why = self.features.line_problem(line, self.rules, self.ASKED, True)
        self.assertIn("only have 2 Cake plate a day, at 1,500 yen each", why)
        hint = why.split("Say this: ")[1]
        self.assertEqual("", self.features.line_problem(hint, self.rules, self.ASKED, True))
        after = [*self.ASKED, {"who": "agent", "text": hint}, {"who": "caller", "text": "Two is fine."}]
        self.assertEqual("", self.features.line_problem(line.replace("three", "two"), self.rules, after, True))

    def test_the_price_in_the_words_of_the_real_call(self):
        said = lambda line: self.features.price_said([*self.ASKED, {"who": "agent", "text": line}], ("Cake plate",), 1500, 2)
        self.assertTrue(said("A table for six at 6 p.m., with two cake plates, each costing 1,500 yen. Is that correct?"))
        self.assertTrue(said("With two cake plates at 1,500 yen each, and the cancellation fee is 1,000 yen per person if cancelled on the day. Is that correct?"))
        self.assertFalse(said("Two cake plates, and the cancellation fee is 1,500 yen. Is that correct?"))
        self.assertFalse(said("Two cake plates, and cancelling them costs 1,500 yen. Is that correct?"))


class ClosedQuestion(unittest.TestCase):
    def test_a_question_that_holds_every_detail_asks_for_a_yes(self):
        import japanese_booking as jb
        full = "山田花子様、12月27日(日) 18時、4名でケーキプレート1皿（1,500円）をご予約"
        self.assertTrue(jb.asks_to_confirm(full + "いただけますか？"))
        self.assertTrue(jb.asks_to_confirm(full + "ということで承ってもいいですか。"))
        for other in ("12月27日の18時と19時、4名様ならどちらがご希望ですか？", "12月27日18時、4名様ですね。お名前を教えていただけますか？",
                      "12月27日18時、4名様は満席です。19時はいかがですか？", full + "しました。"):
            self.assertFalse(jb.asks_to_confirm(other), other)
        self.assertTrue(jb.approved("はい、その内容でお願いしたいです。"))
        for no in ("はい、でも19時にお願いしたいです。", "いいえ、5名でお願いしたいです。", "いいえ、結構です。"):
            self.assertFalse(jb.approved(no), no)


if __name__ == "__main__":
    unittest.main()
