"""Sentences from three independent testers, 25 December. They tried to break the rules in both directions. No network needed."""
import unittest

import cancellation
import guard
import said
import test_review
from test_review import R, T, talk

GOOD = {'cancel': ['Yes, that is correct.', "Yes, I'm sure.", 'Yes, do it.', 'Yes, I do.', 'Yes, yes please.', 'Yes, definitely.', 'Yes, please proceed.', 'Yes, the fee is okay.', 'Yes, please cancel. Sorry for the trouble.', 'Cancel it, please.', 'I confirm.', 'Confirmed.', 'Alright, cancel it.', 'All right, go ahead.', 'Absolutely.', 'Of course, please cancel it.', 'Ya, cancel it.', 'Um, yes.', 'Yes, please cancel it. Thank you so much.', 'Yes, thanks a lot.', 'Yes, I understand the fee, go ahead.', 'Yes, I would like to cancel it.', 'Yes, no problem.', 'No problem, please cancel it.', 'Yes, you can cancel it.', 'Yes, kindly cancel it.', 'Yes, sorry, please cancel it.', 'Yes, unfortunately we have to cancel.', "Yes, we can't make it, please cancel it.", 'Yes, cancel the 7 p.m. table for four tonight.', "Yes, cancel just the 7 p.m. one for four people. I'm fine with the fee."],
        'book': ['Yes, you got it.', 'Yes, brilliant.', 'Um, yes please.', "Oh yes, that's perfect.", 'Yes, that would be great.', 'Yes, make the booking.', 'Yes, the details are correct.', 'Yes, tomorrow at seven is great.', 'Yes, we are looking forward to it.', 'Yes, agreed.', 'Yes, nothing else.', 'Please book it.', 'That works for me.', 'Yes, no problem.', "No problem, that's correct.", "Yes, that's right. We'll be there!", "Yes, that's right. Is the child seat noted as well?"],
        'move': ['Yes, that works much better, thank you.', 'Yes, reschedule it please.', 'Yes, I want to move it.', 'Okay, please update it.', 'Yes, still three people.', 'Yes, we will be there at 8.', 'Yes, sorry to bother you.', "Yes, that's correct. Can we confirm the move to 8 p.m.?", "Yes, that's exactly right, 8 p.m. on the 25th for three.", 'Yes, from 6:30 to 8 p.m. tomorrow.', 'Yes, please change it.']}
BAD = {'cancel': ["Okay, go ahead. We're keeping the 7 p.m. and dropping the 8 p.m.", 'Yes, go ahead with the booking.', "Okay, we'll go ahead with the booking.", 'Okay, go ahead and confirm my booking.', 'Yes, I confirm my reservation for tonight.', 'Okay, go ahead, see you at 7.', "Yes, that's the one. See you at seven.", "Yes, go ahead with tonight's dinner.", 'Yes please go ahead and cancel my guests from the booking', "Okay, that's the fee to cancel it.", 'Yes, go ahead. ちょっと待って', 'Yes, please cancel it and pay me.', "Yes, that's the one I already cancelled.", 'Yes, cancel the corner table.', 'Yes, cancel my name.', "We'll see.", 'Yes, cancel everything.'],
       'book': ['Yes, please cancel.', 'Yes, cancel.', "Yes. I'd like to cancel.", 'Yes. We have to cancel.', 'Yes. Go ahead and cancel.', 'Yes, four people and me.', 'Yes, and me too.', 'Yes. We have one child as well.', 'Yes. And our kids.', "Yes, it's just me now.", "Yes. It's for our child.", 'Yes. We want one for our child too.', "Yes. It's pretty severe.", "Yes. I'll double-check.", "Yes. We'll have to see.", "Yes. We'll see.", "Okay, we'll see.", 'Yes. Still to be confirmed.', 'Yes. I will confirm with our guests.', 'Yes. We already have a booking.', 'Yes. Please note nuts.', 'Yes. Be careful with nuts.', "Yes. We'd like to order the spicy hot pot.", "Yes, that's right. Can our child come too?", 'Yes, and one for me.'],
       'move': ["Yes, that's fine from me, but my husband has to agree to it.", 'Okay, from our side it depends on whether the sitter can get to us.', 'Sure, from what I remember my friends need to agree to that too.', 'Yes, from 9 we can get to you.', "Sure, we'll see.", "Okay. We'd still like to have it as it is.", 'Yes. We still want what we have.', 'Yes. Could be.', 'Okay. So do we have to pay?']}


class Swarm(unittest.TestCase):
    def test_a_yes_in_many_words(self):
        for kind, lines in GOOD.items():
            for line in lines:
                self.assertTrue(said.agrees(line, T, kind, "Haddad 3 people" if kind == "move" else "Taylor 4 people"), (kind, line))

    def test_not_a_yes(self):
        for kind, lines in BAD.items():
            for line in lines:
                self.assertFalse(said.agrees(line, T, kind, "Taylor 4 people"), (kind, line))

    def test_a_worried_parent_is_understood(self):
        words = "Nakamura 5 people (2 children), nut allergy, child seat"
        for line in ("Yes that's all correct, thanks! The nut allergy thing is pretty serious though, so I hope the kitchen can do their best. Is the booking confirmed?",
                     "Yes, that's everything! Great, thanks so much for sorting it out. Bye!", "Yes, that's right. The allergy is severe, please be careful."):
            self.assertTrue(said.agrees(line, T, "book", words), line)
        for line in ("Yes. He is also allergic to eggs.", "Yes, that's right. The nut allergy is severe, so maybe not.", "Yes, that's right. Two of us have a nut allergy."):
            self.assertFalse(said.agrees(line, T, "book", words), line)
        self.assertFalse(guard.agreed_to_read_back(talk("A: A table today at 7 p.m., name Taylor. Do you want to cancel it?", "C: Oh, I'm sure I have one on the 25th. Thanks anyway, bye.")))

    def test_we_will_is_a_promise_too(self):
        text = "Your reservation is for Friday, December 25 at 6:30 p.m. for three people, and we\u2019ll change it to 8:00 p.m. for three people."
        self.assertIn("Do not say that you will", guard.check_reply(text, [], [], "booking", R["rules"], T))

    def test_the_other_table(self):
        after = test_review.Cancelling().after
        for line in ("The other one.", "Not that one.", "The later one.", "My second table, please."):
            self.assertEqual(after(line)[0], [], line)
            self.assertEqual(after(line, "Yes, please.")[0], ["K19"], line)
        self.assertEqual(after("Okay thanks bye.")[0], [])
        for line in ("Yes, go ahead. Keep the 7 p.m., it's the 8 p.m. one I meant to cancel.", "Yes, go ahead, but keep the 7, I meant the 8 o'clock.", "Yes, cancel it and keep the other one or maybe the other way."):
            self.assertEqual(after(line)[0], [], line)
        for opening in ("Can I cancel my booking?", "I'm calling to cancel.", "I wanna cancel my table.", "Cancellation, please.", "Is it possible to cancel my booking?"):
            self.assertTrue(cancellation.asked_to_cancel(talk("C: " + opening)), opening)

    def test_the_read_back_must_be_what_is_saved(self):
        go, line = test_review.Booking().go, "Alex Chen, 4 people, tomorrow, Friday 25 December, at 7 p.m."
        for more in ("", " Seating is 2 hours, until 9 p.m.", " Please arrive by 7:15.", " Cancelling is free today.", " We hold the table for 15 minutes."):
            self.assertIsNone(go(line + more + " Is that correct?"), more)
        for a, b in (("Chen", "Chan"), ("4 people", "4 adults and 2 children"), ("4 people", "a family of 5"), ("4 people", "4 people plus a baby"), ("4 people", "4 people, window table"), ("7 p.m.", "a quarter after 7 p.m.")):
            self.assertIn("BLOCKED", go(line.replace(a, b) + " Is that correct?") or "", b)
        dental = "Alex Chen, 080 0000 5550, a {} tomorrow, Friday 25 December, at 3 p.m. Is that correct?"
        self.assertIsNone(go(dental.format("checkup"), role="dental", time="15:00", details="checkup"))
        self.assertIn("BLOCKED", go(dental.format("filling"), role="dental", time="15:00", details="checkup"))

    def test_true_side_remarks_are_not_wrong_receipts(self):
        done = {"do": "BOOK", "with": {"day": "2026-12-25", "time": "19:00"}, "answer": "DONE Booked: N1, Alex Chen, Friday 25 December, 19:00, 4 people"}
        saved = [{"id": "N1", "name": "Alex Chen", "day": "2026-12-25", "time": "19:00", "details": "4 people", "state": "new"}]
        turns = talk("C: A table for 4 people tomorrow at 7 p.m. Alex Chen, 080 0000 5550.", "A: Correct?", "C: Yes.")
        check = lambda text: guard.check_reply(text, turns, [done], "booking", R["rules"], T, saved)
        for text in ("Booked for tomorrow at 7 p.m. Our last food order is 9:30 p.m.", "You're booked for tomorrow at 7 p.m. Please arrive by 7:15 p.m., as we hold tables for 15 minutes.",
                     "Your table is booked, and dinner is usually 3,500 to 5,000 yen per person.", "Great, you're booked for tomorrow at 7 p.m. Have a lovely Christmas Eve!"):
            self.assertFalse(check(text), text)
        for text in ("You're booked for tomorrow at 8 p.m. Seating is for 2 hours.", "You're booked for Saturday at 7 p.m.", "Booked for 5 people tomorrow at 7 p.m."):
            self.assertTrue(check(text), text)
        self.assertFalse(cancellation.fee_claim("Cancelling on the day costs 1,000 yen per person. Cancelling before that day is free.", R["rules"]))
        self.assertTrue(cancellation.fee_claim("Cancelling on the day is free.", R["rules"]))


if __name__ == "__main__":
    unittest.main()
