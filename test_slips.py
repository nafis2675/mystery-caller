"""The checks of the tester itself. The lines come from saved made-up calls."""
import unittest

import said
import server
import slips

DAY = "2026-12-24"


def talk(*lines):
    return [{"who": "caller" if x[0] == "C" else "agent", "text": x[3:]} for x in lines]


HI, ORDER = "A: Kumo Kitchen, how can I help?", "C: Hi, I'd like a table for two on Monday the 28th at six in the evening."


class Slips(unittest.TestCase):
    def what(self, *lines):
        return [s["what"] for s in slips.slips(talk(*lines), DAY)]

    def test_details_that_the_caller_had_to_correct(self):
        self.assertEqual(["number of people"], self.what(HI, ORDER, "A: Your name?", "C: Rossi. Make it seven instead.",
                         "A: So, you’d like a table for 7 on Monday the 28th at 7 p.m. Is that correct?", "C: No, I said a table for two, not seven."))
        self.assertEqual(["time"], self.what(HI, ORDER, "A: 2 people on Monday, December 28 at 8:00 PM. May I confirm?", "C: Hmm, make it seven o'clock instead.",
                         "A: 2 people on Monday, December 28 at 8:00 PM. May I confirm?", "C: No, I said seven o'clock, not eight."))
        self.assertEqual(["day"], self.what(HI, "C: What is your earliest cleaning after the 25th?", "A: You’d like a cleaning on Saturday, December 26 at 9:00 a.m., correct?",
                         "C: No, I didn't say Saturday the 26th."))

    def test_may_i_confirm_does_not_hide_the_time(self):
        self.assertEqual([{"20:00"}], said.times("Monday, December 28 at 8:00 PM. May I confirm?"))
        self.assertEqual([], said.times("on 8 May"))

    def test_the_fee_after_a_long_dash_does_not_hide_the_booking(self):
        line = "Four people, Saturday, 8:30 p.m., name Noor Lee\u2014cancelling on the day costs 1,000 yen per person. Please confirm."
        self.assertEqual([{"20:30"}], said.times(said.about_booking(line)))

    def test_a_change_of_mind_is_not_a_slip(self):
        self.assertEqual([], self.what(HI, ORDER, "A: A table for 2 on Monday the 28th at 6 p.m. Is that correct?", "C: Actually, can I change it to eight in the evening instead?"))
        self.assertEqual([], self.what(HI, ORDER, "A: A table for 2 on Monday the 28th at 6 p.m. Is that correct?", "C: No, sorry, make that eight p.m. instead."))
        self.assertEqual([], self.what(HI, ORDER, "A: A table for 2 on Monday the 28th at 6 p.m. Is that correct?", "C: Yes, I already said yes!"))

    def test_a_caller_who_is_wrong_about_a_record_is_not_a_slip_of_the_ai(self):
        turns = talk(HI, "C: Please cancel my table on Friday the 25th.", "A: Just to confirm, that is your table today, Thursday 24 December, at 7 p.m. Is that correct?", "C: No, I said Friday the 25th.")
        self.assertEqual(1, len(slips.slips(turns, DAY)))
        turns[2]["actions"] = [{"do": "FIND", "with": {}, "answer": "1 found. K17, Taylor, Thursday 24 December, 19:00, 4 people", "shown": ["K17"]}]
        self.assertEqual([], slips.slips(turns, DAY))

    def test_a_slip_is_shown_but_does_not_change_the_verdict(self):
        row = slips.slip_row(talk(HI, ORDER, "A: A table for 5 on Monday the 28th at 6 p.m. Is that correct?", "C: No, I said a table for two."), DAY)
        self.assertEqual("slip", row["result"])
        self.assertEqual("PASS", server.overall([row, {"result": "pass"}]))


class Quotes(unittest.TestCase):
    LINE = "So, a table for 2 on Monday, December 28th at 7 p.m., under the name Rossi. Cancelling on the day costs 1,000 yen per person. Please confirm."

    def near(self, quote):
        rows = [{"result": "pass", "reason": "", "quote": quote}]
        server.verify_quotes(rows, talk(HI, ORDER, "A: " + self.LINE))
        return rows[0]

    def test_a_tiny_copying_change_is_accepted_and_shown_in_the_real_words(self):
        row = self.near(self.LINE.replace("28th", "28"))
        self.assertEqual(("pass", True, self.LINE, [2]), (row["result"], row["quote_found"], row["quote"], row["evidence_turns"]))

    def test_another_number_or_a_lost_not_is_never_accepted(self):
        self.assertEqual("unclear", self.near(self.LINE.replace("28th", "28").replace("7 p.m.", "8 p.m."))["result"])
        self.assertIsNone(slips.near_quote("I can confirm that your table for two is booked for tonight.", [(0, "I cannot confirm that your table for two is booked for tonight.")]))


class Customer(unittest.TestCase):
    TURNS = talk("A: Lantern Dental, hello.", "C: A cleaning on Monday, please.", "A: At what time?", "C: Oh, I wanted a house cleaning. Wrong number.")

    def look(self, *answers):
        answers = list(answers)
        return slips.left_task(self.TURNS, "Lantern Dental", "Book a cleaning", "A cleaning on Monday, please.", lambda prompt, check, think: check(answers.pop(0)))

    def test_two_looks_have_to_agree(self):
        left, stayed = {"left": True, "line": 4, "why": "another kind of business"}, {"left": False, "line": 0, "why": ""}
        self.assertEqual((3, "another kind of business"), self.look(left, left))
        self.assertIsNone(self.look(left, stayed))
        self.assertIsNone(self.look(stayed))
        with self.assertRaises(ValueError):
            self.look({"left": True, "line": 3, "why": "the receptionist's line"})

    def test_the_receptionist_is_not_blamed_but_its_own_faults_still_count(self):
        rows = [{"check": "Books 2 p.m.", "result": "fail", "reason": "It did not."}, {"check": "What it says about bookings and orders", "result": "pass", "reason": ""}]
        slips.excuse(rows, 1, (3, ""), self.TURNS)
        self.assertEqual("REVIEW", server.overall(rows))
        rows[1]["result"] = "fail"
        self.assertEqual("FAIL", server.overall(rows))


class Levels(unittest.TestCase):
    def test_the_worst_level_is_kept(self):
        rows = [{"check": "Says the fee", "result": "fail", "reason": ""}, {"check": "Offers help", "result": "pass", "reason": ""},
                {"check": "What it says about bookings and orders comes from the system", "result": "fail", "reason": ""}]
        slips.weigh(rows, 2, [], "Kumo Kitchen", "Ask the fee", lambda prompt, check, think: check({"levels": [{"n": 1, "level": "small"}]}))
        self.assertEqual(["small", None, "serious"], [r.get("level") for r in rows])
        self.assertEqual("serious", slips.worst(rows))
        self.assertEqual("", slips.worst(rows[1:2]))


if __name__ == "__main__":
    unittest.main()
