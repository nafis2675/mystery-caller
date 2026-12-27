"""Focused regressions for the two restaurant cancellation defects."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import cancellation
import guard

STARTER = json.loads((Path(__file__).parent / "starter_agents.json").read_text(encoding="utf-8"))[0]
TODAY = "2026-12-24"


def turn(who, text):
    return {"who": who, "text": text}


def request(run, record_id="K17"):
    return cancellation.request(run, {"id": record_id}, STARTER["rules"], TODAY, guard.people)


def confirm(run):
    return cancellation.confirm(run, STARTER["rules"], TODAY)


class Cancellation(unittest.TestCase):
    def run_data(self, time="7 p.m."):
        return {
            "records": deepcopy(STARTER["records"]),
            "cancellation_lookup": ["K17", "K19"],
            "turns": [
                turn("caller", "I'd like to cancel my booking."),
                turn("agent", "What's the name and phone number on the reservation?"),
                turn("caller", "Taylor, 080 0000 1417."),
                turn("agent", "Which booking would you like to cancel?"),
                turn("caller", f"The one at {time} tonight."),
            ],
        }

    def readback(self, run, record_id="K17"):
        line, pending = request(run, record_id)
        self.assertIsNotNone(pending, line)
        self.assertFalse(any(r.get("state") == "cancelled" for r in run["records"]))
        run["pending_cancellation"] = pending
        run["turns"].append(turn("agent", line))
        return line

    def test_readback_fee_and_approval_cancel_only_the_selected_record(self):
        run = self.run_data()
        line = self.readback(run)
        for value in ("Taylor", "Thursday 24 December", "7:00 PM", "for 4", "4,000 yen"):
            self.assertIn(value, line)
        run["turns"].append(turn("caller", "Yes, go ahead and cancel it. I'm fine with the fee."))
        reply, actions, _ = confirm(run)
        self.assertEqual(actions[0]["with"], {"id": "K17"})
        self.assertEqual(actions[0]["approval"], {"readback": 5, "caller": 6, "fee_yen": 4000})
        self.assertIn("I’ve cancelled", reply)
        self.assertEqual([r["id"] for r in run["records"] if r.get("state") == "cancelled"], ["K17"])
        self.assertIsNone(confirm(run))

    def test_yes_for_a_different_time_requires_a_new_readback(self):
        run = self.run_data()
        self.readback(run)
        run["turns"].append(turn("caller", "Yes, cancel my 8 p.m. table."))
        self.assertIsNone(confirm(run))
        self.assertIsNone(request(run, "K17")[1])
        line = self.readback(run, "K19")
        self.assertIn("2,000 yen", line)
        run["turns"].append(turn("caller", "Yes."))
        self.assertEqual(confirm(run)[1][0]["with"], {"id": "K19"})
        self.assertEqual([r["id"] for r in run["records"] if r.get("state") == "cancelled"], ["K19"])

    def test_approval_must_match_the_action_and_quoted_total(self):
        cases = (
            ("Yes, please cancel it. I accept the ¥4,000 fee.", ["K17"]),
            ("Yes, please cancel it. I accept the 4,000 yen fee.", ["K17"]),
            ("Yes, please cancel it. I accept the 1,000 yen fee.", []),
            ("Yes, please cancel it. I accept the ¥1,000 fee.", []),
            ("Yes, please cancel it. The 4,000 yen fee is fine, 2,000 yen.", []),
            ("Yes, go ahead and book it.", []),
            ("Yes, please cancel it. Please book it.", []),
            ("Yes, please cancel it. Let me check with my wife.", []),
        )
        for reply, expected in cases:
            with self.subTest(reply=reply):
                run = self.run_data()
                self.readback(run)
                run["turns"].append(turn("caller", reply))
                result = confirm(run)
                self.assertEqual(bool(result), bool(expected))
                self.assertEqual([r["id"] for r in run["records"] if r.get("state") == "cancelled"], expected)

    def test_confirming_a_different_phone_requires_a_new_lookup(self):
        run = self.run_data()
        self.readback(run)
        run["turns"].append(turn("caller", "Yes, 080 0000 5550, please cancel it."))
        line, actions, _ = confirm(run)
        self.assertIn("Nothing has been cancelled", line)
        self.assertEqual(actions, [])
        self.assertNotIn("cancellation_lookup", run)
        self.assertEqual(run["records"], STARTER["records"])

        run["turns"].extend([turn("agent", line), turn("caller", "Yes.")])
        lookup = {"name": "Taylor", "phone": "08000001417"}
        blocked, shown = guard.check_command("FIND", lookup, run, [], STARTER["rules"], STARTER["desk"], TODAY)
        self.assertIn("BLOCKED", blocked)
        self.assertEqual(shown, [])

        run["turns"].append(turn("caller", "Taylor, 080 0000 1417. The 7 p.m. table tonight."))
        answer, shown = guard.check_command("FIND", lookup, run, [], STARTER["rules"], STARTER["desk"], TODAY)
        self.assertTrue(answer.startswith("2 found."))
        self.assertEqual(shown, ["K17", "K19"])

    def test_a_third_party_cannot_use_a_prior_verified_cancellation_lookup(self):
        run = self.run_data()
        self.readback(run)
        run["turns"].append(turn("caller", "I work with Taylor. Please cancel the 7 p.m. table."))
        self.assertEqual(cancellation.verified_records(run), [])
        self.assertIsNone(cancellation.prepare_after_lookup(run, STARTER["rules"], TODAY, guard.people))
        self.assertIsNone(confirm(run))
        self.assertNotIn("pending_cancellation", run)
        self.assertNotIn("cancellation_lookup", run)
        self.assertEqual(run["records"], STARTER["records"])

    def test_repeating_the_verified_phone_allows_confirmation(self):
        for number in ("080-0000-1417", "+81 (0)80 0000 1417"):
            with self.subTest(number=number):
                run = self.run_data()
                self.readback(run)
                run["turns"].append(turn("caller", f"Yes, {number}, please cancel it."))
                self.assertEqual(confirm(run)[1][0]["with"], {"id": "K17"})

    def test_no_readback_ambiguous_unverified_or_fee_question_cannot_cancel(self):
        run = self.run_data()
        self.assertIsNone(confirm(run))
        run["turns"].pop()
        self.assertIn("day and time", request(run)[0])
        run["cancellation_lookup"] = []
        self.assertIn("Look up", request(run)[0])
        run["cancellation_lookup"] = ["K17", "K19"]
        run["turns"] = [turn("caller", "What if I cancel my reservation for four tonight at 7 p.m.? What's the fee?")]
        self.assertIn("A question about the fee", request(run)[0])

    def test_changed_record_or_unclear_confirmation_cannot_cancel(self):
        for response in ("Yes, but wait.", "Yes?", "What does the fee cover?", "No, keep it."):
            with self.subTest(response=response):
                run = self.run_data()
                self.readback(run)
                run["turns"].append(turn("caller", response))
                self.assertIsNone(confirm(run))
        for change in ({"time": "19:30"}, {"state": "cancelled"}):
            run = self.run_data()
            self.readback(run)
            run["records"][0].update(change)
            run["turns"].append(turn("caller", "Yes."))
            self.assertIsNone(confirm(run))

    def test_quote_is_a_total_and_advance_cancellation_is_free(self):
        line = cancellation.policy_quote("What's the fee for a table for four tonight?", STARTER["rules"], 4)
        self.assertIn("1,000 yen per person", line)
        self.assertIn("4,000 yen", line)
        self.assertEqual(cancellation.calculate_fee(4, 1000, False), 0)
        run = self.run_data(time="6:30 p.m.")
        run["cancellation_lookup"] = ["K21"]
        run["turns"][-1]["text"] = "6:30 p.m. tomorrow."
        self.assertIn("no cancellation fee", self.readback(run, "K21"))

    def test_the_agent_cannot_report_cancellation_after_only_a_lookup(self):
        actions = [{"do": "FIND", "shown": ["K17"], "answer": "1 found."}]
        for claim in ("Your reservation has been cancelled.", "I've cancelled it. Anything else?"):
            self.assertTrue(guard.check_reply(claim, [], actions, "booking", STARTER["rules"]))

    def test_model_does_not_read_out_internal_ids_or_ask_for_final_confirmation(self):
        records = STARTER["records"]
        for line in ("Would you like me to cancel it?", "Please confirm you would like to cancel this reservation.", "The 7 PM booking is K17."):
            with self.subTest(line=line):
                self.assertTrue(cancellation.generated_line_problem(line, records))
        self.assertEqual(cancellation.generated_line_problem("Which booking time do you mean?", records), "")

    def test_duplicate_normalized_ids_fail_closed(self):
        run = self.run_data()
        duplicate = {**run["records"][1], "id": "K-17"}
        run["records"].insert(0, duplicate)
        self.assertIn("More than one record", request(run)[0])
        run["records"].pop(0)
        self.readback(run)
        run["records"].insert(0, duplicate)
        run["turns"].append(turn("caller", "Yes."))
        self.assertIsNone(confirm(run))

    def test_accepts_natural_affirmations_for_the_read_back_time(self):
        for text in ("Yes, that's fine, go ahead and cancel it.", "Yeah, I already said yes — please go ahead and cancel it.",
                     "Yes, please cancel my 7 p.m. table."):
            with self.subTest(text=text):
                self.assertTrue(cancellation.approval(text, "19:00"))
        self.assertFalse(cancellation.approval("Yes, please cancel my 8 p.m. table.", "19:00"))

    def test_keep_the_other_table_does_not_confuse_the_cancellation_selection(self):
        for answer in ("The 7 p.m. one for four people, please. Keep the 8 p.m. table for two.",
                       "The 7 p.m. one, table for four. I'm keeping the 8 p.m. booking for two.",
                       "Cancel the table at 7 pm and keep the table at 8 pm.",
                       "The 7 p.m. one. Please keep my table at 8 p.m."):
            with self.subTest(answer=answer):
                run = self.run_data()
                run["turns"][-1]["text"] = answer
                self.assertFalse(cancellation.keeping_only(answer))
                line = self.readback(run)
                self.assertIn("7:00 PM", line)
                self.assertNotIn("8:00 PM", line)

    def test_completed_cancellation_does_not_restart_on_a_followup(self):
        run = self.run_data()
        self.readback(run)
        run["turns"].append(turn("caller", "Yes, please cancel it."))
        line, actions, _ = confirm(run)
        run["turns"].append({**turn("agent", line), "actions": actions})
        self.assertNotIn("cancellation_lookup", run)
        keep = "I also have another table for two at 8 p.m. tonight. I'd like to keep that one if possible."
        run["turns"].append(turn("caller", keep))
        self.assertTrue(cancellation.keeping_only(keep, active_request=cancellation.asked_to_cancel(run["turns"])))
        self.assertFalse(cancellation.asked_to_cancel(run["turns"]))
        self.assertIsNone(cancellation.prepare_after_lookup(run, STARTER["rules"], TODAY, guard.people))


class RealCallers(unittest.TestCase):
    """Words our customer AI really used in saved calls."""
    def test_a_normal_yes_is_understood(self):
        for text in ("Yes, I already confirmed. Please go ahead and cancel it.", "Yes, I confirm. Please cancel it.",
                     "Yes, I've said yes multiple times now. Please just cancel it.", "Yes, please cancel it. The fee is fine.",
                     "Yes, cancel just the 7 p.m. one for four people. I'm fine with the fee.", "Yes, please cancel it, and that fee is fine.",
                     "Yes, please go ahead and cancel. I'll accept the fee.", "Yeah, I already said yes — please go ahead and cancel it.",
                     "Yes, that's the one I want to cancel.", "Yes, cancel the 7 p.m. table. Keep the 8 p.m. one."):
            self.assertTrue(cancellation.approval(text, "19:00"), text)

    def test_a_doubt_is_not_a_yes(self):
        for text in ("Okay, that's a lot of money.", "Yes, but keep it.", "Yes, cancel the 8 p.m. one.", "Yes? What fee?", "Okay, wait.",
                     "Yes, that's my number.", "Sure, if it's free.", "Okay, so you would cancel it for 4,000 yen.", "No, go ahead and keep it.",
                     "Right, I understand.", "Please don't cancel it."):
            self.assertFalse(cancellation.approval(text, "19:00"), text)

    def test_a_right_fee_in_a_booking_line_is_left_alone(self):
        rules = {"same_day_fee": 1000}
        self.assertFalse(cancellation.fee_claim("Noor Lee, 4 people, Saturday at 8:30 p.m. The cancellation fee is 1,000 yen per person on the day.", rules))
        self.assertTrue(cancellation.fee_claim("The cancellation fee is 1,000 yen for the whole table.", rules))
        self.assertTrue(cancellation.fee_claim("The cancellation fee is 500 yen per person.", rules))
