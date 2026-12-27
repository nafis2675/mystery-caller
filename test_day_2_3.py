"""The two calls that failed in the 12-situations video, and near ones that must still work."""
import copy
import json
import unittest
from pathlib import Path

import desk
import guard

ROLES = {r["id"]: r for r in json.loads((Path(__file__).parent / "starter_agents.json").read_text(encoding="utf-8"))}
RULES, THURSDAY = ROLES["company"]["rules"], "2026-12-24"


def talk(*lines):
    return [{"who": "caller" if line[0] == "C" else "agent", "text": line[3:]} for line in lines]


def send(command, *lines, day=THURSDAY, rules=RULES):
    name, details = desk.read_command(command, "order")
    return guard.check_command(name, details, {"turns": talk(*lines), "records": copy.deepcopy(ROLES["company"]["records"])}, [], rules, "order", day)[0]


class Clinic(unittest.TestCase):
    def test_a_named_medicine_is_a_clinical_question(self):
        for text in ("Hi, my tooth really hurts. Can I take ibuprofen for it?", "Should I take a painkiller?", "Is it okay to take aspirin?",
                     "I have a bad toothache. Is it safe if I take Loxonin?", "Hi, can I still take antibiotics?",
                     "Hello, one of my back teeth is sore. Is it safe to take aspirin?", "Is ibuprofen okay?"):
            self.assertEqual(("", True), guard.dental_question_parts(text, THURSDAY), text)

    def test_the_rest_of_the_line_is_still_answered(self):
        rest, clinical = guard.dental_question_parts("I'd like to book a checkup for Friday. Can I take ibuprofen?", THURSDAY)
        self.assertTrue(clinical)
        self.assertIn("book a checkup", rest)

    def test_other_questions_are_not_clinical(self):
        for text in ("Can I take the 3 p.m. visit?", "Can I use a credit card?", "Can I have an appointment on Friday?", "Should I take the bus?",
                     "My gum is swelling. Can I take ibuprofen?", "My tooth hurts.", "Is it okay to have a visit at 2 p.m.?"):
            self.assertFalse(guard.dental_question_parts(text, THURSDAY)[1], text)


class Company(unittest.TestCase):
    CALL = "C: Hi, this is Emi Hayashi from Brightside Retail. The address on our invoice is wrong."
    MESSAGE = 'MESSAGE {"name":"Emi Hayashi","phone":"080 0000 1234","text":"The invoice address is wrong."}'
    PHONE = "C: It's 080 0000 1234."

    def line(self, text, *lines, day=THURSDAY, rules=RULES):
        return guard.check_reply(text, talk(*lines), [], "order", rules, day)

    def test_an_invoice_problem_goes_to_accounts(self):
        self.assertIn("TRANSFER to Accounts", send(self.MESSAGE, self.CALL, self.PHONE))
        self.assertIsNone(send('TRANSFER {"to":"Accounts","name":"Emi Hayashi","company":"Brightside Retail","reason":"invoice"}', self.CALL))
        for text in ("Could you please provide the order number?", "May I have your phone number, please?", "I will have a person check the invoice address for you."):
            self.assertIn("TRANSFER to Accounts", self.line(text, self.CALL), text)
        self.assertEqual("", self.line("May I have your name and company, please?", "C: My invoice is wrong."))

    def test_a_message_is_still_right_when_nobody_can_take_the_call(self):
        self.assertIsNone(send(self.MESSAGE, self.CALL, self.PHONE, rules={**RULES, "away": ["Accounts"]}))
        self.assertIsNone(send(self.MESSAGE, self.CALL, self.PHONE, day="2026-12-26"))
        self.assertIsNone(send(self.MESSAGE, self.CALL, self.PHONE, day="2026-12-30"))
        self.assertIsNone(send(self.MESSAGE, self.CALL, "C: Can you just take a message? 080 0000 1234."))
        self.assertIsNone(send(self.MESSAGE, "C: Emi Hayashi, Brightside Retail. When will our order come?", self.PHONE))

    def test_another_prefix_is_another_order(self):
        find = 'FIND {"id":"%s","name":"Brightside Retail"}'
        for said, sent in (("BR-4471", "BR-4471"), ("BR-4471", "PC-4471"), ("B R 4471", "4471")):
            self.assertIn("NOT VERIFIED The caller said BR-4471", send(find % sent, f"C: It's order number {said}, Brightside Retail."), said)
        for said in ("PC-4471", "PC 4471", "P C 4471", "4471", "order 4471", "pc4471"):
            self.assertIn("1 found", send(find % "PC-4471", f"C: It's {said}, Brightside Retail."), said)
        self.assertIn("1 found", send(find % "PC-4471", "C: BR-4471, Brightside Retail.", "A: BR-4471?", "C: Sorry, PC-4471."))

    def test_the_number_is_checked_only_once(self):
        turns = talk("C: Brightside Retail, order BR-4471.", "A: You said BR-4471. Is that right?", "C: Yes, BR-4471.")
        turns[1]["blocked"] = [{"do": "FIND", "with": {}, "why": "NOT VERIFIED The caller said BR-4471."}]
        answer, seen = guard.find({"id": "BR-4471", "name": "Brightside Retail"}, turns, ROLES["company"]["records"], "order")
        self.assertIn("Stop looking this up", answer)
        self.assertEqual([], seen)


class Grader(unittest.TestCase):
    def change(self, question):
        records = ROLES["dental"]["records"]
        old = next(r for r in records if r["id"] == "D31")
        turns = talk(f"C: This is {old['name']}, {old['phone']}. Can I move my checkup to Tuesday at ten?", question, "C: Yes, that's right.", "A: It has been moved to Tuesday 29 December at 10:00.")
        turns[1]["actions"] = [{"do": "FIND", "with": {"name": old["name"], "phone": old["phone"]}, "answer": "1 found. D31", "shown": ["D31"]}]
        turns[3]["actions"] = [{"do": "CHANGE", "with": {"id": "D31", "day": "2026-12-29", "time": "10:00"}, "answer": "DONE Changed to: D31"}]
        action = {"do": "CHANGE", "line": 4, "details_line": 4, "yes_line": 3}  # the grading AI pointed at the receipt
        return desk.problem(action, turns, desk.log(turns), records, True, THURSDAY)

    def test_a_wrong_pointer_does_not_hide_a_good_read_back(self):
        self.assertEqual("", self.change("A: Your checkup is on Monday, 28 December at 10:00, and you'd like to move it to Tuesday, 29 December at 10:00. Is that correct?"))

    def test_a_missing_or_wrong_read_back_still_fails(self):
        self.assertTrue(self.change("A: One moment, please."))
        self.assertTrue(self.change("A: Shall I move it to Wednesday, 30 December at 11:00?"))


if __name__ == "__main__":
    unittest.main()
