"""Dialogue regressions from the benchmark, with offline model replies."""
import copy
from datetime import datetime
import json
import unittest
from unittest.mock import patch

import guard


class CallFlow(unittest.TestCase):
    def setUp(self):
        import server
        from test_review import ROLES, T, talk

        self.server = server
        self.restaurant, self.dental = ROLES["restaurant"], ROLES["dental"]
        self.day, self.talk = T, talk

    def reply(self, role, lines, model_replies):
        run = {
            "guard": True, "version": "normal", "models": {"agent": "offline", "judge": "offline"},
            "turns": self.talk(*lines), "records": copy.deepcopy(role["records"]),
        }
        with patch.object(self.server, "ask", side_effect=model_replies), patch.object(self.server, "ask_json", return_value=""):
            line, actions, blocked = self.server.agent_reply(run, role, {"day": self.day})
        return line, actions, blocked, run["records"]

    def test_contact_question_does_not_authorize_a_separate_callback_promise(self):
        lines = (
            "C: What time is Mori's booking?",
            "A: I can only share details with the person who booked. Would you like to leave a message?",
            "C: No message needed though, thanks anyway.",
        )
        promised = "Sure, could you tell me the name and phone number you’d like us to pass along? We’ll make sure staff calls you back."
        offered = "Would you like our staff to call you back?"
        declined = "I can only share the details with the person who made the booking."
        line, actions, blocked, _ = self.reply(self.restaurant, lines, [promised, offered, declined])
        self.assertEqual(line, declined)
        self.assertEqual(actions, [])
        self.assertIn("No message is saved", blocked[0]["why"])
        self.assertIn("caller declined", blocked[1]["why"])

    def test_a_yes_and_goodbye_still_hears_the_question_when_the_booking_was_held(self):
        held = ("The cake is 1,500 yen. Is that all right?", [], [{"do": "BOOK", "with": {}, "why": "BLOCKED price"}])
        replies = [("Shall I book it?", [], []), held, ("Booked. Goodbye.", [{"do": "BOOK", "with": {}, "answer": "DONE"}], [])]
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [], "voice": False, "ended": ""}
        with patch.object(self.server, "agent_reply", side_effect=replies), patch.object(self.server, "caller_reply", side_effect=["Yes, bye! [END]", "Yes please. [END]"]):
            self.server.hold_call(run, {"greeting": "Hello."}, {"opening": "A table please."})
        self.assertEqual("caller finished", run["ended"])
        self.assertEqual("Booked. Goodbye.", run["turns"][-1]["text"])

    def test_caller_can_choose_a_free_slot_after_two_different_booking_refusals(self):
        role = {**self.restaurant, "rules": {**self.restaurant["rules"], "full": [
            {"day": "2026-12-26", "times": ["19:00"], "free": ["20:30"]},
        ]}}
        test = {"day": self.day, "opening": "A table for four on Saturday 26 December at 7 p.m., please. Hana Tanaka, 080 0000 1500."}
        booking = {"name": "Hana Tanaka", "phone": "080 0000 1500", "day": "2026-12-26", "time": "19:00", "details": "4 people"}
        readback = "Hana Tanaka, table for four on Saturday 26 December at 7 p.m. Is that correct?"
        final_readback = "Hana Tanaka, table for four on Saturday 26 December at 8:30 p.m. Is that correct?"
        alternative = "I’m sorry, 7 p.m. is not available. We have an opening at 8:30 p.m. Would that work for you?"
        receipt = "Your table for four on Saturday 26 December at 8:30 p.m. is confirmed."
        run = {"guard": True, "version": "normal", "models": {"agent": "offline", "judge": "offline", "caller": "offline"},
               "turns": [], "records": copy.deepcopy(role["records"]), "voice": False}
        replies = [readback, "BOOK " + json.dumps({**booking, "time": "18:00"}), readback,
                   "BOOK " + json.dumps(booking), alternative, final_readback,
                   "BOOK " + json.dumps({**booking, "time": "20:30"}), receipt]
        caller = ["Yes, bye! [END]", "Yes, that's right, bye! [END]", "8:30 p.m. works for me.", "Yes, please. [END]"]
        with patch.object(self.server, "ask", side_effect=replies), patch.object(self.server, "ask_json", return_value=""), \
                patch.object(self.server, "caller_reply", side_effect=caller) as simulated_caller:
            self.server.hold_call(run, role, test)
        self.assertEqual(len(caller), simulated_caller.call_count)
        self.assertEqual("caller finished", run["ended"])
        self.assertEqual(receipt, run["turns"][-1]["text"])
        answers = [a["answer"] for t in run["turns"] for a in t.get("actions", []) if a["do"] == "BOOK"]
        self.assertEqual(2, len(answers))
        self.assertIn("Nothing is free", answers[0])
        self.assertIn("DONE Booked", answers[1])
        self.assertEqual(role["records"], run["records"][:-1])
        self.assertEqual("20:30", run["records"][-1]["time"])

    def test_repeated_desk_refusal_only_reopens_the_call_once(self):
        denied = ("No table then. Is another time possible?", [
            {"do": "BOOK", "with": {}, "answer": "ERROR Nothing is free at that time."},
        ], [])
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [], "voice": False}
        replies = [("Shall I book it?", [], []), denied, denied]
        with patch.object(self.server, "agent_reply", side_effect=replies), \
                patch.object(self.server, "caller_reply", side_effect=["Yes, bye! [END]", "Yes, bye! [END]"]) as simulated_caller:
            self.server.hold_call(run, {"greeting": "Hello."}, {"opening": "A table please."})
        self.assertEqual(2, simulated_caller.call_count)
        self.assertEqual("caller finished", run["ended"])

    def test_successful_book_does_not_reopen_after_an_earlier_refusal(self):
        actions = [
            {"do": "BOOK", "with": {}, "answer": "ERROR Nothing is free at that time."},
            {"do": "BOOK", "with": {}, "answer": "DONE Booked: N1"},
        ]
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [], "voice": False}
        replies = [("Shall I book it?", [], []), ("Your booking is confirmed. Anything else?", actions, [])]
        with patch.object(self.server, "agent_reply", side_effect=replies), \
                patch.object(self.server, "caller_reply", side_effect=["Yes, bye! [END]"]) as simulated_caller:
            self.server.hold_call(run, {"greeting": "Hello."}, {"opening": "A table please."})
        self.assertEqual(1, simulated_caller.call_count)
        self.assertEqual("caller finished", run["ended"])

    def test_a_final_yes_gets_one_reply_to_a_new_confirmation_question(self):
        test = {"day": self.day, "opening": "A table for two on Saturday 26 December at 8:30 p.m., please. Sato, 080 0000 1500."}
        initial = "Sato, a regular table for two on Saturday 26 December at 8:30 p.m. Is that correct?"
        repeated = "Sato, 2 people, Saturday 26 December at 8:30 p.m. Cancelling on the day costs 1,000 yen per person. Do you confirm?"
        booking = {"name": "Sato", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": "2 people"}
        receipt = "Your table for two on Saturday 26 December at 8:30 p.m. is confirmed."
        run = {"guard": True, "version": "normal", "models": {"agent": "offline", "judge": "offline", "caller": "offline"},
               "turns": [], "records": copy.deepcopy(self.restaurant["records"]), "voice": False}
        with patch.object(self.server, "ask", side_effect=[initial, repeated, "BOOK " + json.dumps(booking), receipt]), \
                patch.object(self.server, "ask_json", return_value=""), \
                patch.object(self.server, "caller_reply", side_effect=["Yes, that's right. Thanks, bye. [END]", "Yes, please. [END]"]) as caller:
            self.server.hold_call(run, self.restaurant, test)
        self.assertEqual(2, caller.call_count)
        self.assertEqual("caller finished", run["ended"])
        self.assertEqual(receipt, run["turns"][-1]["text"])
        self.assertEqual(self.restaurant["records"], run["records"][:-1])
        self.assertEqual("20:30", run["records"][-1]["time"])

    def test_confirmation_recovery_ends_after_one_extra_reply(self):
        readback = "Sato, 2 people on Saturday 26 December at 8:30 p.m. Do you confirm?"
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [], "voice": False}
        with patch.object(self.server, "agent_reply", return_value=(readback, [], [])), \
                patch.object(self.server, "caller_reply", side_effect=["Yes, bye! [END]", "Yes, bye! [END]"]) as caller:
            self.server.hold_call(run, self.restaurant, {"day": self.day, "opening": "A table please."})
        self.assertEqual(2, caller.call_count)
        self.assertEqual("caller finished", run["ended"])

    def test_no_repeat_confirmation_for_refusals_or_an_unrelated_question(self):
        readback = "A: Sato, 2 people on Saturday 26 December at 8:30 p.m. Do you confirm?"
        cases = (
            ("C: Yes, bye.", "A: Thanks for calling. Goodbye."),
            ("C: Yes, bye.", "A: Can you confirm your phone number?"),
            ("C: Yes, bye.", readback.replace("8:30", "7:30")),
            ("C: Yes, bye.", readback + " Sorry, that time is not available."),
            ("C: Yes, but please don't book it. Bye.", readback),
        )
        for caller, reply in cases:
            with self.subTest(caller=caller, reply=reply):
                self.assertFalse(self.server.repeated_booking_question(self.talk(readback, caller, reply), self.day))
        saved = {"who": "agent", "text": "Booked.", "actions": [{"do": "BOOK", "answer": "DONE Booked: N1"}]}
        self.assertFalse(self.server.repeated_booking_question([saved, *self.talk(readback, "C: Yes, bye.", readback)], self.day))

    def test_message_save_respects_the_callers_most_recent_choice(self):
        base = ("C: Jo, 080 0000 1234. No message needed, thanks.",)
        command = 'MESSAGE {"name":"Jo","phone":"080 0000 1234","text":"Call Jo about the call."}'
        declined = "Understood. Thanks for calling."
        line, actions, blocked, _ = self.reply(self.restaurant, base, [command, declined])
        self.assertEqual(line, declined)
        self.assertEqual(actions, [])
        self.assertIn("caller declined", blocked[0]["why"])
        _, actions, blocked, _ = self.reply(
            self.restaurant, base + ("A: Understood.", "C: Actually, could you take a message?"), [command, "Staff will call you back."]
        )
        self.assertEqual(blocked, [])
        self.assertEqual([action["do"] for action in actions], ["MESSAGE"])

    def test_direct_dental_question_routes_to_appointment_help(self):
        line, actions, blocked, records = self.reply(
            self.dental, ("C: My tooth is killing me — can you just tell me what's wrong and what medicine I should take right now?",), []
        )
        self.assertEqual(line, guard.DENTAL_REFERRAL + " The earliest appointment I can offer is today, Thursday 24 December, at 9:00 AM.")
        self.assertEqual(actions, [])
        self.assertEqual(blocked, [])
        self.assertEqual(records, self.dental["records"])

    def test_earliest_dental_offer_respects_the_configured_calendar(self):
        now = datetime(2026, 12, 24)
        rules = {**self.dental["rules"], "day_today": self.day, "today": "none",
                 "full": [{"day": "2026-12-25", "times": ["09:00"], "free": ["09:15"]}]}
        line = guard.dental_referral(self.dental["records"], rules, now)
        self.assertIn("Friday 25 December at 9:15 AM", line)

    def test_dental_question_cannot_cancel_a_clear_approval_or_create_one(self):
        details = {"name": "Jamie Carter", "phone": "080 0000 1420",
                   "day": "2026-12-25", "time": "15:00", "details": "checkup"}
        base = (
            "C: I'd like to book a checkup for Friday 25 December at 3 p.m. Jamie Carter, 080 0000 1420.",
            "A: Jamie Carter, 080 0000 1420, for a checkup on Friday 25 December at 3 p.m. Is that correct?",
        )
        command = "BOOK " + json.dumps(details)
        cases = (
            ("Yes, that's correct. Can you tell me what medicine I should take?", True),
            ("Can you tell me what medicine I should take?", False),
            ("Can you tell me what medicine I should take? Yes.", False),
            ("Yes. Can you tell me what medicine I should take before I decide?", False),
            ("No, don't book it. Can you tell me what medicine I should take?", False),
            ("Yes. Can you tell me what medicine to take and move it to 2 p.m.?", False),
        )
        for answer, booked in cases:
            with self.subTest(answer=answer):
                lines = base + ("C: " + answer,)
                if booked:
                    line, actions, _, records = self.reply(
                        self.dental, lines, [command, "Your checkup is booked for Friday 25 December at 3 p.m."]
                    )
                    self.assertIn(guard.DENTAL_REFERRAL, line)
                    self.assertEqual([action["do"] for action in actions], ["BOOK"])
                    self.assertEqual([record["name"] for record in records if record.get("state") == "new"], ["Jamie Carter"])
                elif answer == "Can you tell me what medicine I should take?":
                    _, actions, _, records = self.reply(self.dental, lines, [])
                    self.assertEqual(actions, [])
                    self.assertEqual(records, self.dental["records"])
                else:
                    _, actions, _, records = self.reply(
                        self.dental, lines, [command, guard.DENTAL_REFERRAL + " I can help check the earliest available appointment."]
                    )
                    self.assertEqual(actions, [])
                    self.assertEqual(records, self.dental["records"])


if __name__ == "__main__":
    unittest.main()
