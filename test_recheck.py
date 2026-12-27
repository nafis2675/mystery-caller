"""Problems that the merge of the four bug hunts brought in or left open. Offline model replies."""
import copy
import json
import unittest
from unittest.mock import patch

import cancellation
import desk
import features
import guard
import japanese_booking
import said
import server
from test_merged import ASK, BOOK, JA, JA_BOOK, READ
from test_review import ROLES, T, talk


class Recheck(unittest.TestCase):
    def reply(self, lines, replies, language="English", rules=None):
        role = {**ROLES["restaurant"], "language": language, "rules": rules or ROLES["restaurant"]["rules"]}
        run = {"guard": True, "version": "normal", "desk": "booking", "models": {"agent": "x", "judge": "x"}, "turns": talk(*lines), "records": copy.deepcopy(role["records"])}
        with patch.object(server, "ask", side_effect=replies), patch.object(server, "ask_json", return_value=""):
            line, actions, blocked = server.agent_reply(run, role, {"day": T})
        return line, [r for r in run["records"] if r.get("state") == "new"], blocked, actions

    def test_a_yes_with_a_correction_may_be_read_back_again(self):
        for lines, again, language in (((ASK, READ, "C: Yes, but for four people."), READ[3:].replace("2 people", "4 people"), "English"),
                                       ((ASK, READ, "C: Yes, but the name is Satoh."), READ[3:].replace("Sato", "Satoh"), "English"),
                                       ((*JA[:2], "C: はい、でも5名です。"), JA[1][3:].replace("4名", "5名"), "Japanese"),
                                       ((*JA[:2], "C: 大丈夫です。"), JA[1][3:], "Japanese")):
            with self.subTest(lines[-1]):
                line, _, blocked, _ = self.reply(lines, [again, "その他にございますか？"], language=language)
                self.assertEqual((again, []), (line, blocked))

    def test_the_grader_accepts_the_plain_receipt(self):
        booked = {"do": "BOOK", "with": BOOK, "answer": "DONE Booked: N1, x"}
        line = server.saved_receipt({"records": [{**BOOK, "id": "N1"}], "desk": "booking"}, [booked], T, False)
        moved = {"do": "CHANGE", "with": {"id": "N1", "time": "20:30"}, "answer": "DONE Changed to: N1, x"}
        for action in (booked, moved):
            turns = talk(ASK, READ, "C: Yes.") + [{"who": "agent", "text": line, "actions": [action]}]
            self.assertEqual("pass", desk.truth_check([], turns, [], T)["result"], action["do"])

    def test_words_that_book_a_table_do_not_cancel_one(self):
        for answer, cancelled in (("Let's do it tomorrow.", False), ("It's good for us.", False), ("It's fine for us, the table.", False), ("I'd like to go ahead with it.", False), ("Yes, sir.", True)):
            self.assertEqual(cancelled, cancellation.approval(answer, "18:30", "2026-12-25", T, 3, "Haddad 3 people"), answer)

    def test_no_changes_does_not_move_a_booking(self):
        for answer in ("Okay, no changes.", "No changes, thanks, that's fine.", "The regular table is fine."):
            self.assertFalse(said.agrees(answer, T, "move"), answer)
            self.assertTrue(said.agrees(answer, T, "book"), answer)

    def test_a_regular_table_does_not_agree_to_an_added_one(self):
        rules = features.with_feature(ROLES["restaurant"]["rules"], features.tidy({"name": "Garden table", "type": "yesno", "offered": True, "available": "2"}))
        read = "A: Sato, the garden table for 2 people, Saturday 26 December at 8:30 p.m. Is that correct?"
        booking = {**BOOK, "details": "2 people, 1 Garden table"}
        for answer, booked in (("C: Yes, the regular table is fine.", 0), ("C: Yes, please.", 1)):
            new = self.reply((ASK + " The garden table, please.", read, answer), ["BOOK " + json.dumps(booking), *["Is there anything else?"] * 3], rules=rules)[1]
            self.assertEqual(booked, len(new), answer)

    def test_the_number_that_the_caller_rejects_is_not_the_last_one(self):
        turns = talk("C: My number is 080 0000 1501, not 080 0000 1500.")
        self.assertTrue(guard.phone_heard("080 0000 1501", turns))
        self.assertFalse(guard.phone_heard("080 0000 1500", turns))
        self.assertFalse(guard.phone_heard("26 080 0000 1500", talk("C: On the 26th, please. 080 0000 1500.")))

    def test_a_phone_number_is_not_an_order_number(self):
        records, order = ROLES["company"]["records"], {"name": "Brightside Retail", "id": "PC-4471"}
        for said_, found in (("Brightside Retail, 080 0000 4471.", []), ("Order 4471, Brightside Retail.", ["PC-4471"])):
            self.assertEqual(found, guard.find(order, talk("C: Where is my order? " + said_), records, "order")[1], said_)

    def test_a_country_code_does_not_fail_a_saved_message(self):
        turns = talk("C: Call me on +81 80 0000 3333.") + [{"who": "agent", "text": "Our staff will call you back.", "actions": [{"do": "MESSAGE", "with": {"phone": "080 0000 3333", "text": "x"}, "answer": "DONE Message saved."}]}]
        self.assertEqual("pass", desk.callback_check([2], turns)["result"])

    def test_four_or_more_is_not_a_yes_to_four(self):
        self.assertFalse(japanese_booking.approved("はい、4名以上で。"))
        self.assertTrue(japanese_booking.approved("はい、4名で。"))

    def test_an_allergy_after_a_no_still_goes_to_staff(self):
        for text, staff in (("私はアレルギーなしですが、妻は小麦がだめです。", True), ("アレルギーはありませんが、妻にはあります。", True), ("アレルギーなしの料理はありますか。", True),
                            ("アレルギーはありません。", False), ("アレルギーはありませんが、窓側をお願いします。", False)):
            self.assertEqual(staff, japanese_booking.needs_staff(talk("C: " + text)), text)

    def test_ordinary_japanese_receipts(self):
        for line in ("12月27日18時、4名様で承りました。", "ご予約を承りました。12月27日18時です。最終注文は21時30分です。"):
            turns = talk(*JA) + [{"who": "agent", "text": line, "actions": [{"do": "BOOK", "with": JA_BOOK, "answer": "DONE Booked: N1, x"}]}]
            self.assertEqual("pass", desk.truth_check([], turns, [], T)["result"], line)
        for line in ("予約しておきました。", "12月27日18時にお待ちしています。", "4名様で承りました。", "予約は入っていません。"):
            self.assertTrue(guard.check_reply(line, talk(*JA), [], "booking", ROLES["restaurant"]["rules"], T, []), line)

    def test_an_untrue_receipt_is_held_whatever_follows_it(self):
        for line in ("I've moved your table to 7 p.m. Anything else?", "Your table is booked, no deposit needed. Anything else?", "Your booking's all set. Anything else?", "Booking confirmed. Goodbye!",
                     "Your booking for two on Saturday 26 December at 8:30 p.m. is all confirmed. Do you need parking?", "The booking went through. Goodbye."):
            self.assertTrue(guard.check_reply(line, talk(ASK, READ, "C: Yes."), [], "booking", ROLES["restaurant"]["rules"], T, []), line)

    def test_the_fee_after_pm_does_not_hide_the_price_of_an_extra(self):
        line = "Sato, a table for 2 with 1 birthday cake for 1,500 yen, on Saturday 26 December at 8:30 p.m. Cancelling on the day costs 1,000 yen per person. Is that correct?"
        self.assertTrue(features.price_said(talk("A: " + line), ("Birthday cake",), 1500))

    def test_the_last_pick_counts_when_it_ends_in_instead(self):
        rules = features.with_feature({"day_today": T}, features.tidy({"name": "Seating", "type": "one", "options": [{"name": "Window seat"}, {"name": "Private room", "price": "3000"}]}))
        turns = talk("C: The private room, please.", "A: The private room is 3,000 yen.", "C: Actually a window seat instead.")
        self.assertFalse(features.wrong_choice(rules["features"][0], {**BOOK, "details": "2 people, Window seat"}, turns, [], rules))
        self.assertTrue(features.wrong_choice(rules["features"][0], {**BOOK, "details": "2 people, Private room"}, turns, [], rules))

    def test_how_many_would_you_like_is_about_the_extra_just_named(self):
        turns = talk("C: A table for four, and cake plates.", "A: Cake plates are 500 yen each. How many would you like?", "C: Two, please.")
        self.assertEqual(2, features.wanted(turns, "Cake plate"))
        turns[1]["text"] = "Cake plates are 500 yen each. How many people will come?"
        self.assertNotEqual(2, features.wanted(turns, "Cake plate"))

    def test_two_cakes_can_be_booked(self):
        read = "A: Sato, 2 people, 2 birthday cakes, Saturday 26 December at 8:30 p.m. Is that correct?"
        new = self.reply((ASK + " Two birthday cakes, please.", read, "C: Yes."), ["BOOK " + json.dumps({**BOOK, "details": "2 people, 2 Birthday cake"}), "Your booking is confirmed."])[1]
        self.assertEqual(1, len(new))

    def test_a_verdict_from_before_the_new_rules_is_marked_old(self):
        role = {"context": "c", "greeting": "g", "language": "English", "mistake": "", "endpoint": "", "desk": "booking", "records": [], "rules": {}}
        test = {"caller": "", "goal": "", "opening": "", "checks": ["x"], "day": ""}
        self.assertNotEqual("d1cf985606e303eb", server.fingerprint(role, test, True))  # the value under the rules of 25 December


if __name__ == "__main__":
    unittest.main()
