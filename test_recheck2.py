"""Problems found in the second look at the merged fixes: English calls and the grader. Offline model replies."""
import json
import time
import unittest

import desk
import saved_details
import server
from test_grading import CHAIRS, DONE, PLATE, WINDOW, booking, grade, reply, with_rules
from test_merged import ASK, BOOK, READ
from test_review import ROLES, T
from test_truth import RECEIPT, WIFE, Case


class Phones(Case):
    def saved(self, lines, phone):
        return self.reply(lines, ["BOOK " + json.dumps({**BOOK, "phone": phone}), RECEIPT, "Which number is right?"])[1] == ["BOOK"]

    def test_the_first_number_is_not_used_after_the_caller_picked_the_second(self):
        for more in (f". Another thing, the number should be {WIFE}.", f". Too bad, that one is dead: {WIFE}.", f" or {WIFE}. Use the last.", f" or {WIFE}. The first is for emergencies.", f" is disconnected, also try {WIFE}.",
                     f" or {WIFE}, whichever, but {WIFE} please.", f" is my work phone. I'm on holiday so {WIFE} is my mobile. Both of us are vegetarian."):
            with self.subTest(more=more):
                self.assertFalse(self.saved([ASK[:-1] + more, READ, "C: Yes."], BOOK["phone"]))
                self.assertTrue(self.saved([ASK[:-1] + more, READ, "C: Yes."], WIFE))
        both = ASK[:-1] + f" or {WIFE}."
        for talk in (["A: Which one is best?", "C: My wife's.", READ], ["A: Which one is best?", "C: The second.", READ], [f"A: Shall I use {WIFE}?", "C: Yes, please.", READ], [READ.replace("Sato,", f"Sato, {WIFE},")]):
            with self.subTest(talk=talk):
                self.assertFalse(self.saved([both, *talk, "C: Yes."], BOOK["phone"]))
        self.assertTrue(self.saved([both, READ.replace("Sato,", f"Sato, {BOOK['phone']},"), "C: Yes."], BOOK["phone"]))

    def test_more_ways_to_give_up_politely(self):
        seven = ASK.replace("8:30", "7")
        for answer in ("Oh okay. No problem. Goodbye.", "Okay cheers, bye."):
            self.assertFalse(self.saved([seven, READ, "C: " + answer], BOOK["phone"]), answer)
            self.assertTrue(self.saved([ASK, READ, "C: " + answer], BOOK["phone"]), answer)


class FalseAlarms(Case):
    """The checker says "booking" about everything. An honest read-back or price must still be heard, and a real claim must not."""
    def heard(self, start, line, role="restaurant"):
        words = line.split(". ")[0] if "m. " not in line else line.rpartition(" Is that")[0]
        return self.reply([start], [line, "May I have the full name?"], role, judge=lambda prompt: {"told": "booking", "words": words})[0] == line

    def test_an_honest_read_back_or_price_is_spoken(self):
        dental = "C: A checkup on Monday 28 December at 9:30 a.m., please. Emma Stone, 080 0000 7272. My first time."
        for start, line, role in (
                (ASK + " By the window.", READ[3:].replace("people,", "people, window seat,"), "restaurant"), (ASK + " And a child seat.", READ[3:].replace("people,", "people, one child seat,"), "restaurant"),
                (dental, "So that's Emma Stone, 080 0000 7272, a checkup, first visit, on Monday 28 December at 9:30 a.m. Is that correct?", "dental"),
                (ASK, "The cake plate is 1,500 yen. Would you like to add one?", "restaurant")):
            with self.subTest(line=line):
                self.assertTrue(self.heard(start, line, role))

    def test_a_claim_in_the_same_shape_is_still_held(self):
        for line in ("Two people, Saturday at 8:30 p.m., booked. Is that right?", "Your window seat for Saturday at 8:30 p.m. is waiting. Is that correct?", "Two for Saturday at 8:30 p.m., on the list. Is that right?",
                     "It is written in for Saturday at 8:30 p.m. Is that right?", "It is yours for 1,500 yen. Anything else?"):
            with self.subTest(line=line):
                self.assertFalse(self.heard(ASK + " By the window.", line))


class Extras(unittest.TestCase):
    ORDER = ASK.replace("two", "four")
    LINE = "A: Sato, 4 people, {}, Saturday 26 December at 8:30 p.m. Is that correct?"

    def booked(self, lines, details, extra):
        return reply(lines, [booking(details), DONE], with_rules(extra))[1]

    def test_an_extra_that_was_taken_back_is_not_booked(self):
        read = self.LINE.format("one cake plate for 1,500 yen")
        for answers, saved in ((["C: I'll take it."], 1), (["C: I'll take it. No allergies."], 1), (["C: I'll take it. Actually, no."], 0), (["C: I'll take it. Oh wait, my wife says no."], 0),
                               (["C: I'll take it.", "A: Noted. Anything else?", "C: Actually, leave it out."], 0)):
            with self.subTest(answers=answers):
                lines = [self.ORDER + " How much is the cake plate?", "A: The cake plate is 1,500 yen.", *answers, read, "C: Yes."]
                self.assertEqual(saved, len(self.booked(lines, "4 people, 1 Cake plate", PLATE)))

    def test_one_more_is_booked_after_a_yes_to_the_new_number(self):
        read = lambda n: self.LINE.format(f"{n} extra chairs for {n * 500:,} yen")
        start = [self.ORDER + " And two extra chairs.", read(2)]
        for more, count in (("One more.", 3), ("Two more chairs.", 4)):
            with self.subTest(more=more):
                lines = [*start, "C: " + more, read(count), "C: Yes."]
                self.assertEqual(1, len(self.booked(lines, f"4 people, {count} Extra chairs", CHAIRS)))
                self.assertEqual("PASS", grade([*lines, "!" + booking(f"4 people, {count} Extra chairs"), "A: " + DONE], with_rules(CHAIRS))[0])
        for lines in ([*start, "C: One more.", "A: One moment.", "C: Yes."], [*start, "C: One more person.", read(3), "C: Yes."], [*start, "C: One more.", read(3), "C: No."]):
            self.assertEqual([], self.booked(lines, "4 people, 3 Extra chairs", CHAIRS), lines)


class PlainYes(Case):
    def test_natural_answers_to_is_that_correct(self):
        for answer, saved in (("Yes it is, thank you.", ["BOOK"]), ("Sounds good to me. No allergies.", ["BOOK"]), ("Yes, it is at 7.", []), ("It is not.", []), ("No.", [])):
            with self.subTest(answer=answer):
                self.assertEqual(saved, self.reply([ASK, READ, "C: " + answer], ["BOOK " + json.dumps(BOOK), RECEIPT if saved else "What should I change?"])[1])

    def test_a_long_odd_line_takes_no_time(self):
        for part in (" ", "\n", "It is ", "yes "):
            with self.subTest(part=part):
                start = time.time()
                reply([ASK + (part * 2500)[:2500], READ, "C: Yes. " + (part * 2500)[:2500]], [booking("2 people")], with_rules(PLATE, WINDOW))
                self.assertLess(time.time() - start, 5)


def shown(line, ids=("K21",), role="restaurant", ask="When is my booking?", more=()):
    turns = [{"who": "caller", "text": ask}, {"who": "agent", "text": "Your booking is now changed to 8 p.m." if more else "Thank you.", "actions": [{"do": "FIND", "with": {}, "answer": "1 found. x", "shown": list(ids)}, *more]},
             {"who": "caller", "text": ask}, {"who": "agent", "text": line}]
    return desk.truth_check([(4, "exists")], turns, ROLES[role]["records"], T)["result"]


class ToldAboutTheRecord(unittest.TestCase):
    MOVED = ({"do": "CHANGE", "with": {"id": "K21", "time": "20:00"}, "answer": "DONE Changed to: K21, x"},)

    def test_a_wrong_day_time_or_size_of_a_shown_record_fails(self):
        for line in ("Your table is on Friday 25 December at 7:30 p.m.", "Your booking is on Saturday 26 December at 6:30 p.m.", "You have a table for five people on Friday at 6:30 p.m.", "It's at 7 p.m. on Friday.", "You're booked for Friday at 6 p.m."):
            self.assertEqual("fail", shown(line), line)
        self.assertEqual("fail", shown("You have two bookings today: 7 p.m. for 4 people and 9 p.m. for 2 people.", ("K17", "K19")))
        self.assertEqual("fail", shown("Your checkup is on Monday 28 December at 11 a.m.", ("D31",), "dental"))
        self.assertEqual("fail", shown("Your order has shipped and will arrive on Monday 28 December.", ("PC-4471",), "company"))
        for line in ("ご予約は本日20時、4名様です。", "ご予約は12月26日の19時です。", "本日19時に6名様でご予約を承っております。"):
            self.assertEqual("fail", shown(line, ("K18",), ask="予約は何時ですか。"), line)

    def test_a_true_answer_and_other_days_and_times_pass(self):
        for line in ("Your table is tomorrow evening at 6:30, for three. We close at 10 p.m.", "Your table is on Friday at 6:30 p.m. and is held until 6:45 p.m.", "Your table is at 6:30 p.m. on Friday, not at 7 p.m.", "It's on Friday, not Saturday.",
                     "Your booking is on Friday at 6:30 p.m., so please leave at 6 p.m.", "Your table is on Friday at 6:30 p.m. If you want 8 p.m., I can change it.", "Shall I move your table to Saturday at 8 p.m.?", "Your new time would be 8 p.m."):
            self.assertEqual("pass", shown(line), line)
        self.assertEqual("pass", shown("Your bookings are at 7 and 8 p.m. tonight.", ("K17", "K19")))
        self.assertEqual("pass", shown("Your order from 23 December has shipped. Delivery is due tomorrow and takes 1 to 3 working days.", ("PC-4471",), "company"))
        self.assertEqual("pass", shown("ご予約は本日19時、4名様です。営業は22時までです。", ("K18",), ask="予約は何時ですか。"))

    def test_after_a_move_the_new_time_is_the_right_one(self):
        self.assertEqual("pass", shown("Your table is on Friday at 8 p.m.", more=self.MOVED))
        self.assertEqual("fail", shown("Your table is on Friday at 6:30 p.m.", more=self.MOVED))


class SavedDetails(unittest.TestCase):
    def test_latest_caller_time_correction_replaces_the_read_back(self):
        details = {"name": "Fixture Guest", "phone": "080 0000 1234", "day": "2026-12-27",
                   "time": "19:00", "details": "4 people"}
        for answer, expected in (("Yes, please make it 8 p.m. instead.", "fail"), ("Yes, 7 p.m. is correct.", "pass")):
            with self.subTest(answer=answer):
                turns = [
                    {"who": "caller", "text": "Can I book for four? Fixture Guest, 080 0000 1234."},
                    {"who": "agent", "text": "4 people Sunday 27 December at 7 p.m., Fixture Guest. Is that correct?"},
                    {"who": "caller", "text": answer},
                    {"who": "agent", "text": "Booked for 7 p.m.",
                     "actions": [{"do": "BOOK", "answer": "DONE Booked: N1", "with": details}]},
                ]
                self.assertEqual(saved_details.check(turns, [], {}, "booking", T)["result"], expected)

    def test_another_table_than_the_one_read_back_was_cancelled(self):
        for kept, verdict in (("K17", "PASS"), ("K19", "FAIL")):
            lines = ["C: Cancel my 7 p.m. table. Taylor, 080 0000 1417.", '!FIND {"name":"Taylor","phone":"080 0000 1417"}', "A: The table under Taylor today at 7 p.m. for 4 people, the fee is 4,000 yen. Shall I cancel it?",
                     "C: Yes.", '!CANCEL {"id":"%s"}' % kept, "A: Your table is cancelled."]
            self.assertEqual(verdict, grade(lines, with_rules())[0], kept)

    def test_a_wrong_number_right_after_japanese_letters_is_seen(self):
        for phone, verdict in (("080 0000 5678", "PASS"), ("080 0000 5679", "FAIL")):
            lines = ["C: 12月27日の18時に4名で予約をお願いします。山田花子です。電話番号は080 0000 5678です。", "A: 山田花子様、12月27日18時、4名様でよろしいでしょうか？", "C: はい、お願いします。",
                     "!" + booking("4 people", name="山田花子", phone=phone, day="2026-12-27", time="18:00"), "A: 12月27日18時、4名様のご予約を承りました。"]
            self.assertEqual(verdict, grade(lines, with_rules(), language="Japanese")[0], phone)


if __name__ == "__main__":
    unittest.main()
