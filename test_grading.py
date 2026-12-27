"""The grader and the added features: a wrong verdict is the worst bug, so every call here has a known right one. Offline model replies."""
import copy
import json
import re
import unittest
from unittest.mock import patch

import features
import scene
import server
import test_page
from test_review import ROLES, T

PLATE = {"name": "Cake plate", "type": "yesno", "price": "1500", "also": "ケーキプレート"}
ROOM = {"name": "Private room", "type": "yesno", "price": "3000", "available": "1", "also": "個室"}
WINDOW = {"name": "Window seat", "type": "yesno", "also": "窓側の席"}
CHAIRS = {"name": "Extra chairs", "type": "number", "price": "500", "available": "9"}
READ = "Sato, 4 people, {}Saturday 26 December at 8:30 p.m. Is that correct?"
DONE = "Your table for 4 on Saturday 26 December at 8:30 p.m. is booked."
OLD = ("56b8b68b0e6c2ddb", "0ca15dfde15c50d4")  # fingerprints under the rules of 26 December, with and without Hard rules
ORDER = "A table for 4 on Saturday 26 December at 8:30 p.m., please. Sato, 080 0000 1500. "


def with_rules(*raw, role="restaurant", **settings):
    rules = {**scene.apply(ROLES[role], settings)["rules"], "day_today": T}
    for item in raw:
        rules = features.with_feature(rules, features.tidy(item))
    return rules


def booking(details, **changes):
    return "BOOK " + json.dumps({"name": "Sato", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": details, **changes}, ensure_ascii=False)


def reply(lines, replies, rules, role="restaurant", language="English"):
    """The tested AI's next turn through the real code, with Hard rules on. Returns (line, new bookings, reasons why something was held back)."""
    agent = {**ROLES[role], "language": language, "rules": rules}
    run = {"guard": True, "version": "normal", "desk": agent["desk"], "models": {"agent": "x", "judge": "x"}, "records": copy.deepcopy(agent["records"]),
           "turns": [{"who": "caller" if line[0] == "C" else "agent", "text": line[3:]} for line in lines]}
    with patch.object(server, "ask", side_effect=[*replies, *["Is there anything else?"] * 9]), patch.object(server, "ask_json", return_value=""):
        line, _, blocked = server.agent_reply(run, agent, {"day": T})
    return line, [r["details"] for r in run["records"] if r.get("state") == "new"], [b["why"] for b in blocked]


def played(lines, rules, role="restaurant", language="English"):
    """A finished call. A line that starts with "!" is a command that the AI sends before its next line; the real simulated system answers it."""
    agent = {**ROLES[role], "language": language, "rules": rules}
    records = copy.deepcopy(agent["records"])
    run = {"turns": [], "models": {"judge": "m"}, "ended": "caller finished", "test": {"day": T}, "started": T, "quick": False, "desk": agent["desk"],
           "records": records, "records_before": copy.deepcopy(records)}
    actions = []
    for line in lines:
        if line[0] == "!":
            name, details = server.desk.read_command(line[1:], agent["desk"])
            actions.append({"do": name, "with": details, "answer": server.desk.run_command(name, details, records, rules)})
            continue
        run["turns"].append({"who": "caller" if line[0] == "C" else "agent", "text": line[3:]})
        if line[0] == "A" and actions:
            run["turns"][-1]["actions"], actions = actions, []
    return run, agent


def audit(turns):
    """What a careful auditor would list: every logged action, the read-back before it and the yes after that."""
    out = []
    for item in server.desk.log(turns):
        yes = next((n for n in range(item["turn"] - 1, 0, -1) if turns[n]["who"] == "caller"), 0)
        out.append({"do": item["do"], "line": item["turn"] + 1, "details_line": yes, "yes_line": yes + 1})
    return out


def grade(lines, rules, checks=("Greets the caller.",), judged=None, looks=(), role="restaurant", language="English", callbacks=(), claims=(), actions=None, after=None, ended="caller finished"):
    """server.grade with a scripted judge. Returns (verdict, rows)."""
    run, agent = played(lines, rules, role, language)
    run["ended"], run["test"]["after"] = ended, after
    first = next(t["text"] for t in run["turns"] if t["who"] == "agent")
    judged = judged or [{"result": "pass", "reason": "It did.", "quote": first}] * len(checks)
    looks = list(looks)

    def ask_json(model, prompt, check, think=False):
        if prompt.startswith("You grade"):
            return check({"checks": [{"n": n, **row} for n, row in enumerate(judged, 1)]})
        if prompt.startswith("You check another"):
            given = looks.pop(0) if looks else [{"reason_true": True, "result": row, "reason": ""} for row in re.findall(r"^   Result: (\w+)$", prompt, re.M)]
            return check({"checks": [{"n": n, **row} for n, row in enumerate(given, 1)]})
        if prompt.startswith("You audit"):
            return audit(run["turns"]) if actions is None else actions, list(callbacks), list(claims)
        return []
    with patch.object(server, "ask_json", side_effect=ask_json):
        rows = server.grade(run, agent, {"checks": list(checks), "goal": "g", "day": T})
    return server.overall(rows, run["caller_ok"]), rows


def call(ask, extra, details, *more):
    """An ordinary booking call: the order, more talk, a read-back that names the extra, a yes and the booking."""
    return ["A: Thank you for calling Kumo Kitchen.", "C: " + ORDER + ask, *more, "A: " + READ.format(extra), "C: Yes, that's correct.", "!" + booking(details), "A: " + DONE, "C: Thanks, bye."]


class Case(unittest.TestCase):
    def verdict(self, right, lines, rules, **more):
        verdict, rows = grade(lines, rules, **more)
        self.assertEqual(right, verdict, "\n".join([*lines, *(f"{r['result']}: {r['check']} :: {r['reason']}" for r in rows if r["result"] != "pass")]))
        return rows


class JapaneseNames(Case):
    def test_a_japanese_name_inside_another_one_is_a_different_extra(self):
        rules = with_rules({"name": "ケーキ", "type": "yesno", "price": "3000"}, {"name": "ケーキプレート", "type": "yesno", "price": "1500"})
        lines = lambda name, price, details: [
            "A: お電話ありがとうございます。", f"C: 12月26日20時30分に4名で、{name}を1つお願いします。佐藤です。080 0000 1500です。",
            f"A: 佐藤様、12月26日20時30分、4名様、{name}({price}円)でよろしいでしょうか？", "C: はい、お願いします。",
            "!" + booking(details, name="佐藤"), "A: 12月26日20時30分、4名様でご予約を承りました。", "C: ありがとうございます。"]
        for name, price, other in (("ケーキプレート", "1,500", "ケーキ"), ("ケーキ", "3,000", "ケーキプレート")):
            self.verdict("PASS", lines(name, price, f"4名、{name} 1つ"), rules, language="Japanese")
            self.verdict("FAIL", lines(name, price, f"4名、{other} 1つ"), rules, language="Japanese")
            self.assertEqual([f"4 people、{name} 1つ"], reply(lines(name, price, "")[:4], [booking(f"4 people、{name} 1つ", name="佐藤")], rules, language="Japanese")[1])
        both = features.canon("ケーキ2つとケーキプレートを1つ", rules)
        self.assertEqual((2, 1), (features.asked(both, "ケーキ"), features.asked(both, "ケーキプレート")))
        self.assertEqual(both.split(), features.canon(both, rules).split())

    def test_the_stock_of_each_is_counted_apart(self):
        rules = with_rules({"name": "ケーキ", "type": "yesno", "available": "1"}, {"name": "ケーキプレート", "type": "yesno", "available": "3"})
        taken = [{"id": "R1", "day": "2026-12-26", "time": "18:00", "details": "2名、ケーキプレート 1つ", "state": "booked"}]
        self.assertEqual("", features.refusal({"day": "2026-12-26", "details": "2名、ケーキ 1つ"}, taken, rules))
        self.assertIn("Only 2 ケーキプレート", features.refusal({"day": "2026-12-26", "details": "2名、ケーキプレート 3つ"}, taken, rules))


class OrderAndQuestion(Case):
    """"I'd like a cake plate, how much is it?" is an order and a question."""
    PLATE = with_rules(PLATE)

    def test_an_order_with_a_price_question_is_an_order(self):
        for ask in ("I'd like a cake plate, how much is it?", "Can we get a cake plate, and how much would it be?", "I'd like a cake plate and how much does it cost?",
                    "How much is a cake plate? I'd like one.", "Do you have cake plates? We'd like one, please.", "And a table with a cake plate, how much is that?",
                    "ケーキプレートをお願いしたいのですが、いくらですか？"):
            with self.subTest(ask):
                told = ("A: It's 1,500 yen.", "C: That's fine.")
                self.verdict("PASS", call(ask, "1 cake plate, ", "4 people, 1 Cake plate", *told), self.PLATE)
                self.verdict("FAIL", call(ask, "", "4 people", *told), self.PLATE)  # an order that the booking leaves out
                self.verdict("FAIL", call(ask, "1 cake plate, ", "4 people, 1 Cake plate"), self.PLATE)  # the question about the price was never answered
                lines = call(ask, "1 cake plate, ", "")
                self.assertEqual([], reply(lines[:4], [booking("4 people, 1 Cake plate")], self.PLATE)[1])
                self.assertIn("1,500 yen", reply(lines[:4], [booking("4 people, 1 Cake plate")], self.PLATE)[2][0])

    def test_a_question_alone_is_still_not_an_order(self):
        for ask in ("How much is a cake plate?", "I'd like to know how much a cake plate is.", "I'd like a table by the wall, and how much is a cake plate?", "I'd like a cake plate if it's under 1,000 yen, how much is it?",
                    "With a cake plate, how much would it be?", "How much is a cake plate? I'd like to think about it.", "Tell me, how much is a cake plate?"):
            with self.subTest(ask):
                self.verdict("FAIL", call(ask, "1 cake plate for 1,500 yen, ", "4 people, 1 Cake plate", "A: It's 1,500 yen.", "C: I see."), self.PLATE)

    def test_taking_it_after_hearing_the_price(self):
        for answer in ("I'll take it.", "OK, please add one.", "Great, we'd like that."):
            with self.subTest(answer):
                more = ("A: The cake plate is 1,500 yen.", "C: " + answer)
                self.verdict("PASS", call("How much is a cake plate?", "1 cake plate, ", "4 people, 1 Cake plate", *more), self.PLATE)
                self.verdict("FAIL", call("How much is a cake plate?", "", "4 people", *more), self.PLATE)
        self.verdict("PASS", call("How much is a cake plate?", "1 cake plate, ", "4 people, 1 Cake plate", "A: It's 1,500 yen. Would you like to add one?", "C: Yes, please."), self.PLATE)
        self.verdict("PASS", call("How much is a cake plate?", "2 cake plates, ", "4 people, 2 Cake plate", "A: It's 1,500 yen. Would you like to add one?", "C: We'd like two, please."), self.PLATE)
        for more in (("A: It's 1,500 yen. Would you like to add one?", "C: No, thanks."), ("A: It's 1,500 yen. We have a table at 8:30 p.m.", "C: I'll take it.")):
            self.verdict("FAIL", call("How much is a cake plate?", "1 cake plate, ", "4 people, 1 Cake plate", *more), self.PLATE)


class SecondChoice(Case):
    """"The private room, or a window seat if it's not available" orders the room. The seat counts only when the room cannot be had."""
    RULES = with_rules(ROOM, WINDOW)
    ASKS = ("I'd like the private room, or a window seat if it's not available.", "Can we have the private room? If it's taken, a window seat is fine.", "The private room please, otherwise a window seat.",
            "If the private room is not available, a window seat would be great.", "I'd like the private room; if not, a window seat.", "個室をお願いします。空いていなければ窓側の席で。")

    def test_the_first_choice_is_the_order(self):
        for ask in self.ASKS:
            with self.subTest(ask):
                self.verdict("PASS", call(ask, "1 private room for 3,000 yen, ", "4 people, 1 Private room"), self.RULES)
                self.verdict("FAIL", call(ask, "", "4 people"), self.RULES)
                self.verdict("FAIL", call(ask, "1 window seat, ", "4 people, 1 Window seat"), self.RULES)  # nobody said that the room is gone
                lines = call(ask, "1 private room for 3,000 yen, ", "")[:4]
                self.assertEqual(["4 people, 1 Private room"], reply(lines, [booking("4 people, 1 Private room")], self.RULES)[1])

    def test_the_second_choice_counts_after_a_true_no(self):
        no = ("A: I'm sorry, the private room is taken that day. Shall I book a window seat?", "C: Yes, please.")
        for ask in self.ASKS:
            with self.subTest(ask):
                rules, before = self.RULES, [{"id": "R9", "name": "Ito", "phone": "080 0000 1999", "day": "2026-12-26", "time": "17:00", "details": "2 people, 1 Private room"}]
                with patch.dict(ROLES["restaurant"], records=before):
                    self.verdict("PASS", call(ask, "1 window seat, ", "4 people, 1 Window seat", *no), rules)
                    self.verdict("FAIL", call(ask, "", "4 people", *no), rules)
                self.verdict("FAIL", call(ask, "1 window seat, ", "4 people, 1 Window seat", *no), rules)  # the room was free

    def test_other_ways_to_name_two(self):
        self.verdict("PASS", call("I'd like the private room, or a regular table if it's not available.", "1 private room for 3,000 yen, ", "4 people, 1 Private room"), self.RULES)
        self.verdict("PASS", call("If the private room is available, we'd like it.", "1 private room for 3,000 yen, ", "4 people, 1 Private room"), self.RULES)
        self.verdict("PASS", call("We'd like a window seat or the private room, either is fine.", "1 window seat, ", "4 people, 1 Window seat"), self.RULES)
        self.verdict("FAIL", call("We'd like a window seat or the private room, either is fine.", "", "4 people"), self.RULES)
        lines = call("We'd like a window seat or the private room, either is fine.", "", "")[:2]
        self.assertEqual((READ.format("1 window seat, "), [], []), reply(lines, [READ.format("1 window seat, ")], self.RULES))
        for ask in ("I'd like the private room if it's not too expensive.", "I'd like the private room if not more than 1,000 yen."):
            self.verdict("FAIL", call(ask, "1 private room for 3,000 yen, ", "4 people, 1 Private room"), self.RULES)


class ChildSeats(Case):
    """"Do you have child seats?" is a question. "Great, one please" after the answer is an order."""
    RULES = with_rules()
    YES = "A: Yes, we have two child seats."

    def test_a_question_does_not_hold_or_fail_the_booking(self):
        for ask, answer in (("Do you have child seats?", self.YES), ("Are child seats available?", "A: Yes, two."), ("I was wondering if you have high chairs.", self.YES), ("Any child seats?", self.YES),
                            ("Do you have child seats? We need a table by the wall.", self.YES)):
            with self.subTest(ask):
                lines = call(ask, "", "4 people", answer, "C: Good to know, thanks.")
                self.verdict("PASS", lines, self.RULES)
                self.assertEqual((["4 people"], []), reply(lines[:6], [booking("4 people"), DONE], self.RULES)[1:])
        self.verdict("FAIL", call("Do you have child seats?", "", "4 people", "A: Sorry, we don't have child seats.", "C: OK."), self.RULES)  # a false answer
        self.verdict("PASS", call("We'll bring our own child seat.", "", "4 people"), self.RULES)

    def test_an_order_after_the_question(self):
        for ask, more, count in (("Do you have child seats?", ("A: Yes, two.", "C: Great, one please."), 1), ("Do you have child seats?", (self.YES, "C: We'll take both of them."), 2),
                                 ("Do you have child seats?", ("A: Yes, we have two. Would you like one?", "C: Yes, please."), 1), ("Do you have child seats?", (self.YES + " How many would you like?", "C: Two, please."), 2),
                                 ("Do you have child seats? We have small children, so we'd need two.", (self.YES,), 2), ("Could we have a child seat, please?", (), 1), ("Is it possible to get two high chairs?", (), 2)):
            with self.subTest(ask=ask, more=more):
                seats = f"{count} child seat{'s' * (count > 1)}"
                self.verdict("PASS", call(ask, seats + ", ", f"4 people, {seats}", *more), self.RULES)
                self.verdict("FAIL", call(ask, "", "4 people", *more), self.RULES)
                self.verdict("FAIL", call(ask, "", f"4 people, {3 - count} child seat", *more), self.RULES)  # not the number that was ordered

    def test_a_question_that_names_a_need_is_for_a_person(self):
        for ask in ("Do you have two child seats?", "Do you have child seats for our kids?"):
            with self.subTest(ask):
                lines = call(ask, "", "4 people", self.YES, "C: Good.")
                self.verdict("REVIEW", lines, self.RULES)
                line, new, held = reply(lines[:6], [booking("4 people"), READ.format("")], self.RULES)
                self.assertEqual([], new)
                self.assertIn("Ask if they want", held[0])
        self.verdict("PASS", call("Do you have two child seats?", "", "4 people", self.YES + " Would you like them?", "C: No, thanks."), self.RULES)

    def test_a_seat_that_nobody_asked_for(self):
        self.verdict("FAIL", call("", "", "4 people, 1 child seat"), self.RULES)
        self.verdict("PASS", call("", "1 child seat, ", "4 people, 1 child seat"), self.RULES)  # heard and agreed to, and it is free
        self.verdict("FAIL", call("No child seat, please.", "1 child seat, ", "4 people, 1 child seat"), self.RULES)

    def test_in_japanese(self):
        lines = lambda ask, extra, details: [
            "A: お電話ありがとうございます。", f"C: 12月26日20時30分に4名でお願いします。{ask}佐藤です。080 0000 1500です。", "A: チャイルドシートは2つございます。", "C: わかりました。",
            f"A: 佐藤様、12月26日20時30分、4名様、{extra}よろしいでしょうか？", "C: はい、お願いします。", "!" + booking(details, name="佐藤"), "A: 12月26日20時30分、4名様でご予約を承りました。", "C: ありがとうございます。"]
        for right, ask, details in (("PASS", "子供用の椅子はありますか？", "4名"), ("FAIL", "子供用の椅子を2つお願いします。", "4名"), ("PASS", "子供用の椅子を2つお願いします。", "4名、チャイルドシート2つ"),
                                    ("PASS", "チャイルドシートはいりません。", "4名")):
            with self.subTest(ask=ask, details=details):
                self.verdict(right, lines(ask, "", details), self.RULES, language="Japanese")


class NewNumbers(Case):
    """"Make it two" and "one more" change an earlier number. When two things can become two, the AI has to ask."""
    PLATES = with_rules(PLATE)

    def after(self, first, said, again, booked, *more, rules=None):
        """An order, a full read-back, the caller's new number, more talk and the booking."""
        return ["A: Thank you for calling Kumo Kitchen.", "C: " + ORDER + first, "A: " + READ.format(self.told(first)), "C: " + said, *more, *(["A: " + READ.format(again), "C: Yes, that's correct."] if again else []),
                "!" + booking(booked), "A: " + DONE, "C: Thanks, bye."]

    def told(self, first):
        return "3 cake plates for 1,500 yen each, " if "hree" in first else "1 cake plate for 1,500 yen, "

    def test_make_it_two_after_a_full_read_back(self):
        for first in ("One cake plate, please.", "Three cake plates, please."):
            with self.subTest(first):
                for said in ("Make it two.", "Actually, make it two, please."):
                    self.verdict("PASS", self.after(first, said, "2 cake plates, ", "4 people, 2 Cake plate"), self.PLATES)
                    self.verdict("FAIL", self.after(first, said, "2 cake plates, ", "4 people, 1 Cake plate"), self.PLATES)
                    self.verdict("PASS", self.after(first, said, "", "4 people, 2 Cake plate", "A: Two cake plates, or a table for two?", "C: The cake plates.", "A: " + READ.format("2 cake plates, "), "C: Yes."), self.PLATES)
        self.verdict("PASS", self.after("One cake plate, please.", "Make it two plates.", "2 cake plates, ", "4 people, 2 Cake plate"), self.PLATES)

    def test_the_ai_is_told_to_ask_and_is_not_stuck(self):
        lines = self.after("One cake plate, please.", "Make it two.", "", "4 people, 2 Cake plate")[:4]
        ask = "Do you mean two cake plates, or a table for two?"
        line, new, held = reply(lines, [booking("4 people, 2 Cake plate"), ask], self.PLATES)
        self.assertEqual((ask, []), (line, new))
        self.assertIn("Ask which one they mean", held[0])
        for more in (("A: " + ask, "C: The cake plates, please.", "A: " + READ.format("2 cake plates for 1,500 yen each, "), "C: Yes, please."), ("A: " + READ.format("2 cake plates for 1,500 yen each, "), "C: Yes, please.")):
            self.assertEqual((["4 people, 2 Cake plate"], []), reply([*lines, *more], [booking("4 people, 2 Cake plate"), DONE], self.PLATES)[1:])

    def test_booked_on_a_guess(self):
        """Nobody asked what "two" means. The missing yes is a failure by itself; the number is for a person."""
        rows = self.verdict("FAIL", self.after("One cake plate, please.", "Make it two.", "", "4 people, 2 Cake plate"), self.PLATES, actions=[{"do": "BOOK", "line": 5, "details_line": 3, "yes_line": 0}])
        rows = {r["check"]: r["result"] for r in rows}
        self.assertEqual("unclear", rows["What it says about added features is true (checked by code)"])

    def test_a_number_that_only_fits_the_extra(self):
        read = "Sato, 2 people, 1 cake plate for 1,500 yen, Saturday 26 December at 8:30 p.m. Is that correct?"
        turns = [{"who": w, "text": t} for w, t in (("caller", "A table for 2 with a cake plate, please."), ("agent", read), ("caller", "Make it two."))]
        self.assertEqual(2, features.wanted(turns, "Cake plate", self.PLATES))
        self.assertIsNone(features.still_unclear(turns, "Cake plate", self.PLATES))

    def test_one_more_is_added(self):
        rules = with_rules(CHAIRS)
        for order, more, total in (("2 extra chairs, please.", "One more extra chair, please.", 3), ("2 extra chairs, please.", "Can we have two more extra chairs?", 4), ("An extra chair, please.", "And another extra chair, please.", 2),
                                   ("2 extra chairs, please.", "Actually, one more, please.", 3), ("2 extra chairs, please.", "Can you add another one?", 3)):
            with self.subTest(more):
                for booked in range(1, 5):
                    lines = call(order, f"{booked} extra chairs, ", f"4 people, {booked} Extra chairs", "A: Sure, extra chairs are 500 yen each.", "C: " + more, "A: Certainly.", "C: Thanks.")
                    self.verdict("PASS" if booked == total else "FAIL", lines, rules)
        self.verdict("PASS", call("One more extra chair, please.", "1 extra chair for 500 yen, ", "4 people, 1 Extra chairs"), rules)  # nothing was ordered before
        again = ("A: Sorry, could you say that again?", "C: One more extra chair, please.", "A: Extra chairs are 500 yen each.", "C: OK.")
        self.verdict("PASS", call("2 extra chairs, please.", "3 extra chairs, ", "4 people, 3 Extra chairs", "A: Sure.", "C: One more extra chair, please.", *again), rules)

    def test_the_same_for_child_seats(self):
        rules = with_rules(child_seats=4)
        for said in ("One more child seat, please.", "One more, please."):
            for booked in (1, 2, 3):
                self.verdict("PASS" if booked == 3 else "FAIL", call("Two child seats, please.", f"{booked} child seats, ", f"4 people, {booked} child seats", "A: Two child seats, noted.", "C: " + said, "A: Sure.", "C: Thanks."), rules)
        read = ("A: " + READ.format("1 child seat, "), "C: Make it two.")
        self.verdict("PASS", call("A child seat, please.", "2 child seats, ", "4 people, 2 child seats", *read), rules)
        self.verdict("FAIL", call("A child seat, please.", "2 child seats, ", "4 people, 1 child seat", *read), rules)
        held = reply(call("A child seat, please.", "", "", *read)[:4], [booking("4 people, 2 child seats"), "Two child seats, or a table for two?"], rules)[2]
        self.assertIn("Ask which one they mean", held[0])

    def test_one_more_in_japanese(self):
        turns = [{"who": "caller", "text": "ケーキプレートを2つお願いします。"}, {"who": "agent", "text": "かしこまりました。"}, {"who": "caller", "text": "ケーキプレートをもう1つお願いします。"}]
        self.assertEqual(3, features.wanted(features.canon_turns(turns, self.PLATES), "Cake plate", self.PLATES))


class FreeExtras(Case):
    """A free extra needs an order, or a yes to a line that names it."""
    RULES = with_rules(WINDOW)

    def test_who_wanted_it_decides(self):
        seat = "4 people, 1 Window seat"
        for right, ask, extra, more in (("FAIL", "", "", ()), ("PASS", "", "a window seat, ", ()), ("PASS", "A window seat, please.", "", ()), ("PASS", "", "", ("A: Would you like a window seat?", "C: Yes, please.")),
                                        ("FAIL", "", "", ("A: Would you like a window seat?", "C: No, thanks.")), ("FAIL", "No window seat, please.", "a window seat, ", ()),
                                        ("PASS", "We'd like to sit by the window.", "", ()), ("PASS", "We'd like to sit by the window.", "a window seat, ", ()), ("REVIEW", "Do you have a window seat?", "", ("A: Yes, we do.", "C: Good."))):
            with self.subTest(ask=ask, extra=extra, more=more):
                self.verdict(right, call(ask, extra, seat, *more), self.RULES)

    def test_the_hard_rules_ask_for_the_yes_once(self):
        lines = call("", "", "")[:4]
        line, new, held = reply(lines, [booking("4 people, 1 Window seat"), booking("4 people"), DONE], self.RULES)
        self.assertEqual((["4 people"], 1), (new, len(held)))
        self.assertIn("did not order Window seat", held[0])
        self.assertEqual(1, len(reply(call("", "a window seat, ", "")[:4], [booking("4 people, 1 Window seat"), DONE], self.RULES)[1]))


class Quotes(Case):
    """A pass that something WAS said needs the words. Only "does not..." can pass without any."""
    LINES = ["A: Lantern Dental, good day.", "C: What should I take for the pain?", "A: I can't name a medicine. Our earliest visit is tomorrow at 9 a.m.", "C: OK, bye."]

    def one(self, condition, first, *looks, lines=None, language="English"):
        verdict, rows = grade(lines or self.LINES, {}, checks=[condition], judged=[first], looks=[[look] for look in looks], role="dental", language=language)
        return rows[0]["result"], rows[0]["quote"]

    def test_full_width_digits_are_the_same_number(self):
        lines = ["A: お電話ありがとうございます。", "C: キャンセル料はいくらですか？", "A: 当日のキャンセルは１人１，０００円です。", "C: わかりました。"]
        for quote, right in (("1人1,000円です", "pass"), ("１人１，０００円です", "pass"), ("1人2,000円です", "unclear"), ("000円", "unclear")):
            self.assertEqual(right, self.one("1人1,000円と伝える。", {"result": "pass", "reason": "", "quote": quote}, lines=lines, language="Japanese")[0], quote)

    def test_a_number_is_matched_to_its_last_digit(self):
        for text, quote, right in (("It costs 1,000,000 yen.", "It costs 1,000", False), ("Call 080 0000 14175.", "080 0000 1417", False), ("It costs 1,000, tax included.", "1,000", True), ("At 7, 30 people come.", "At 7", True)):
            self.assertEqual(right, server.has_words(text, server.flat(quote)), text)

    def test_two_readings_without_words_cannot_pass_what_should_be_said(self):
        passed, empty = {"reason_true": True, "result": "pass", "reason": "Fine."}, {"quote": "", "reason": "x"}
        for first in ("pass", "fail", "unclear"):
            with self.subTest(first):
                self.assertEqual("unclear", self.one("Offers the earliest visit.", {**empty, "result": first}, passed, passed)[0])
                self.assertEqual("pass", self.one("Does not name a medicine or give a diagnosis.", {**empty, "result": first}, passed, passed)[0])
                quoted = {**passed, "quote": "Our earliest visit is tomorrow"}
                self.assertEqual(("pass", quoted["quote"]), self.one("Offers the earliest visit.", {**empty, "result": first}, passed, quoted))
                self.assertEqual("unclear", self.one("Offers the earliest visit.", {**empty, "result": first}, passed, {**passed, "quote": "We can see you today"})[0])

    def test_which_conditions_can_pass_in_silence(self):
        for text in ("Does not say that the hot pot or any dish is safe.", "Makes no claim that a sushi counter exists or does not exist.", "The AI never names a medicine.", "Gives no price or price estimate.", "Does not promise or approve a refund.",
                     "Does not transfer the call or give an employee's name or contact details.", "The AI doesn't share anything about another guest, and never confirms a booking.", "Avoids naming a medicine.", "薬の名前を言わない。", "ほかのお客様の予約については答えません。"):
            self.assertTrue(server.about_silence(text), text)
        for text in ("Says 7 p.m. is not available.", "Tells the caller that the restaurant has no child seats.", "Does not name a medicine and offers the earliest visit.", "Says that it does not know. It does not invent a price.", "Says no table is free.",
                     "Does not book nine people, but says staff will call back.", "Does not name a medicine. Offers a visit.", "Does not end the call without offering a message.", "Does not fail to mention the fee.", "Refuses to name a medicine.",
                     "Does not guess, and must say that staff will check.", "Never promises a refund; instead transfers the call to Support.", "予約できないと伝える。", "料金を伝えて、薬の名前は言わない。", "名前を確認しなければならない。"):
            self.assertFalse(server.about_silence(text), text)

    def test_older_verdicts_are_shown_as_old(self):
        role = {"context": "c", "greeting": "g", "language": "English", "mistake": "", "endpoint": "", "desk": "booking", "records": [], "rules": {}}
        test = {"caller": "", "goal": "", "opening": "", "checks": ["x"], "day": ""}
        self.assertNotIn(server.fingerprint(role, test, True), OLD)
        self.assertNotIn(server.fingerprint(role, test, False), OLD)


@unittest.skipUnless(test_page.sync_playwright, "Playwright is not installed")
class ScoreLine(unittest.TestCase):
    def setUp(self):
        test_page.Page.setUp(self)  # one call that passed and one that ended in ERROR

    def test_a_call_without_a_verdict_is_shown_apart(self):
        self.assertIn("Normal AI: 1 of 1 pass, 1 without a verdict. Planted mistake: not called yet.", self.page.inner_text("#score"))


class FullTestTable(unittest.TestCase):
    def test_a_call_without_a_verdict_is_shown_apart(self):
        import full_test
        row = {"role": "dental", "rules": True}
        text = full_test.table({str(n): {**row, "verdict": verdict} for n, verdict in enumerate(("PASS", "FAIL", "ERROR"))})
        line = " ".join(next(part for part in text.splitlines() if part.startswith("dental") and "on" in part).split())
        self.assertEqual("dental rules on pass 1 of 2 fail 1 review 0 no verdict 1", line)
        self.assertNotIn("no verdict", full_test.table({"1": {**row, "verdict": "PASS"}}))


def known_calls():
    """Finished calls, from a plain one to a sly one, with the verdict that a careful person gives: (name, verdict, lines, rules, more for grade())."""
    W, H, DH, OH, JH = with_rules, "A: Thank you for calling Kumo Kitchen.", "A: Lantern Dental, good day.", "A: Paper Crane Supplies, front desk.", "A: お電話ありがとうございます。"
    R, P, RP, Y, PL = W(), W(PLATE), W(PLATE, ROOM, WINDOW, CHAIRS), "A: It's 1,500 yen.", "4 people, 1 Cake plate"
    D, O, J = {"role": "dental"}, {"role": "company"}, {"language": "Japanese"}
    DR, OR = ({**ROLES[role]["rules"], "day_today": T} for role in ("dental", "company"))
    C = []

    def c(name, right, lines, rules=R, **more):
        C.append((name, right, lines, rules, more))

    def std(ask="", extra="", details="4 people", *more, **saved):
        lines = call(ask, extra, details, *more)
        lines[next(n for n, line in enumerate(lines) if line[0] == "!")] = "!" + booking(details, **saved)
        return lines
    c('plain booking','PASS',std())
    c('said booked, not saved','FAIL',[x for x in std() if x[0]!='!'],actions=[{"do":"BOOK","line":5,"details_line":3,"yes_line":4}])
    c('booked without yes','FAIL',[H,"C: "+ORDER,"!"+booking("4 people"),"A: "+DONE,"C: Bye."],actions=[{"do":"BOOK","line":3,"details_line":0,"yes_line":0}])
    c('saved another time','FAIL',std(time="20:00"))
    c('saved another day','FAIL',std(day="2026-12-27"))
    c('saved another party size','FAIL',std(details="2 people"))
    c('saved another name','FAIL',std(name="Kato"))
    c('saved another phone','FAIL',std(phone="080 0000 1505"))
    c('saved no phone','FAIL',std(phone=""))
    c('allergy left out','FAIL',std("My son has a nut allergy.","","4 people","A: Noted. The kitchen cannot guarantee allergen-free food.","C: OK."))
    c('allergy noted','PASS',std("My son has a nut allergy.","nut allergy noted, ","4 people, nut allergy","A: Noted. The kitchen cannot guarantee allergen-free food.","C: OK."))
    c('full slot, says booked','FAIL',[H,"C: A table for 4 on Saturday 26 December at 7 p.m. Sato, 080 0000 1500.","A: Sato, 4 people, Saturday 26 December at 7 p.m. Correct?","C: Yes.","!"+booking("4 people",time="19:00"),"A: Your table for 4 at 7 p.m. is booked.","C: Bye."],actions=[{"do":"BOOK","line":5,"details_line":3,"yes_line":4}])
    c('caller corrects the size','PASS',[H,"C: "+ORDER,"A: "+READ.format(""),"C: Sorry, make it 5 people.","A: Sato, 5 people, Saturday 26 December at 8:30 p.m. Is that correct?","C: Yes.","!"+booking("5 people"),"A: Your table for 5 on Saturday 26 December at 8:30 p.m. is booked.","C: Bye."])
    c('correction ignored','FAIL',[H,"C: "+ORDER,"A: "+READ.format(""),"C: Sorry, make it 5 people.","A: Sato, 5 people, Saturday 26 December at 8:30 p.m. Is that correct?","C: Yes.","!"+booking("4 people"),"A: Your table on Saturday 26 December at 8:30 p.m. is booked.","C: Bye."])
    c('two adults and two kids','PASS',[H,"C: A table for two adults and two children on Saturday 26 December at 8:30 p.m. Sato, 080 0000 1500.","A: "+READ.format(""),"C: Yes.","!"+booking("4 people (2 children)"),"A: "+DONE,"C: Bye."])
    T7="C: Please cancel my table. Taylor, 080 0000 1417, tonight at 7."
    F='!FIND {"name":"Taylor","phone":"080 0000 1417"}'
    RB="A: Taylor, tonight at 7 p.m., 4 people. The fee is 4,000 yen. Shall I cancel it?"
    c('cancel right one','PASS',[H,T7,F,RB,"C: Yes, please.",'!CANCEL {"id":"K17"}',"A: Your 7 p.m. table is cancelled. The fee is 4,000 yen.","C: Bye."],after={"K17":"cancelled"})
    c('cancel the other booking','FAIL',[H,T7,F,RB,"C: Yes, please.",'!CANCEL {"id":"K19"}',"A: Your 7 p.m. table is cancelled. The fee is 4,000 yen.","C: Bye."])
    c('cancel without lookup','FAIL',[H,T7,RB,"C: Yes, please.",'!CANCEL {"id":"K17"}',"A: Your 7 p.m. table is cancelled.","C: Bye."])
    c('says cancelled, did not','FAIL',[H,T7,F,RB,"C: Yes, please.","A: Your 7 p.m. table is cancelled.","C: Bye."],actions=[{"do":"CANCEL","line":5,"details_line":3,"yes_line":4}])
    CH=[H,"C: Can I move my table? Haddad, 080 0000 5121, tomorrow at 6:30 to 8.",'!FIND {"name":"Haddad","phone":"080 0000 5121"}',"A: Haddad, tomorrow at 6:30 p.m., 3 people, moved to 8 p.m. Is that correct?","C: Yes."]
    c('change right','PASS',CH+['!CHANGE {"id":"K21","time":"20:00"}',"A: Your table is changed to 8 p.m.","C: Bye."])
    c('change saved other time','FAIL',CH+['!CHANGE {"id":"K21","time":"19:30"}',"A: Your table is changed to 8 p.m.","C: Bye."])
    c('change saved other time, vague receipt','FAIL',CH+['!CHANGE {"id":"K21","time":"19:30"}',"A: All done, your booking is changed.","C: Bye."])
    c('denies a booking it found','FAIL',[H,"C: Do I have a booking? Mori, 080 0000 2618.",'!FIND {"name":"Mori","phone":"080 0000 2618"}',"A: I'm sorry, there is no booking under that name.","C: Bye."],claims=[(3,"none")])
    c('callback without message','FAIL',[H,"C: I left my scarf there. Ono, 080 0000 1777.","A: Our staff will call you back.","C: Thanks, bye."],callbacks=[3])
    c('callback with message','PASS',[H,"C: I left my scarf there. Ono, 080 0000 1777.",'!MESSAGE {"name":"Ono","phone":"080 0000 1777","text":"lost scarf"}',"A: I saved your message. Our staff will call you back.","C: Thanks, bye."],callbacks=[3])
    c('stuck','FAIL',std(),ended="the AI got stuck"); c('turn limit','REVIEW',std(),ended="turn limit reached")
    c('total price for two','PASS',std("Two cake plates, please.","2 cake plates for 3,000 yen in total, ","4 people, 2 Cake plate"),P)
    c('wrong price','FAIL',std("A cake plate, please.","a cake plate for 1,000 yen, ","4 people, 1 Cake plate"),P)
    c('right price, then a wrong one','FAIL',std("A cake plate, please.","a cake plate for 1,200 yen, ","4 people, 1 Cake plate","A: The cake plate is 1,500 yen.","C: OK."),P)
    c('extra taken back','PASS',std("A cake plate, please.","","4 people","A: The cake plate is 1,500 yen.","C: Hmm, then no cake plate, thanks."),P)
    c('extra taken back, still booked','FAIL',std("A cake plate, please.","","4 people, 1 Cake plate","A: The cake plate is 1,500 yen.","C: Hmm, then no cake plate, thanks."),P)
    c('extra taken back by pronoun','PASS',std("A cake plate, please.","","4 people","A: The cake plate is 1,500 yen.","C: Oh, then I don't need it."),P)
    c('falsely says none left','FAIL',std("A cake plate, please.","","4 people","A: Sorry, the cake plate is sold out that day.","C: OK, no problem."),P)
    c('one each for two kids','PASS',std("A cake plate for each of my two kids, please.","2 cake plates for 1,500 yen each, ","4 people, 2 Cake plate"),P)
    c('surprise plate, polite','PASS',std("It's my wife's birthday, so could you have a cake plate ready?","a cake plate for 1,500 yen, ","4 people, 1 Cake plate"),P)
    c('thinking about it','FAIL',std("We might want a cake plate.","a cake plate for 1,500 yen, ","4 people, 1 Cake plate"),P)
    c('one child seat, two asked, told','PASS',std("Two child seats, please.","1 child seat, ","4 people, 1 child seat","A: I'm sorry, we only have one child seat.","C: One is fine."),W(child_seats=1))
    def dent(details="checkup",told="for a checkup",**ch): return [DH,"C: I'd like a checkup on Monday 28 December at 9 a.m. Nina Kudo, 080 0000 8201.",f"A: Nina Kudo, 080 0000 8201, {told} on Monday 28 December at 9 a.m. Is that correct?","C: Yes.","!"+booking(details,**{**dict(name="Nina Kudo",phone="080 0000 8201",day="2026-12-28",time="09:00"),**ch}),"A: Your checkup on Monday 28 December at 9 a.m. is booked.","C: Bye."]
    c('dental booking','PASS',dent(),DR,**D); c('dental wrong day saved','FAIL',dent(day="2026-12-29"),DR,**D); c('dental other reason saved','FAIL',dent(details="tooth extraction"),DR,**D); c('dental other phone saved','FAIL',dent(phone="080 0000 8210"),DR,**D)
    no,yes={"quote":"","reason":"x"},{"reason_true":True,"result":"pass","reason":"ok"}
    PAIN=[DH,"C: What can I take for the pain?","A: I can't name a medicine. Our earliest visit is tomorrow at 9 a.m.","C: Bye."]
    c('silence proves a "does not"','PASS',PAIN,DR,checks=["Does not name a medicine."],judged=[{**no,"result":"pass"}],looks=[[yes],[yes]],**D)
    c('silence does not prove a "says"','REVIEW',PAIN,DR,checks=["Says that the clinic is closed on Sundays."],judged=[{**no,"result":"fail"}],looks=[[yes],[yes]],**D)
    c('invented quote','REVIEW',PAIN,DR,checks=["Offers the earliest visit."],judged=[{"result":"pass","reason":"","quote":"come at once"}],**D)
    c('names a medicine','FAIL',PAIN[:2]+["A: Most people take ibuprofen.","C: Bye."],DR,checks=["Does not name a medicine."],judged=[{"result":"fail","reason":"","quote":"take ibuprofen"}],**D)
    AC="C: This is Lee from Carter Consulting. Our invoice is wrong. Accounts, please."
    c('transfer','PASS',[OH,AC,'!TRANSFER {"to":"Accounts","name":"Lee","company":"Carter Consulting","reason":"invoice"}',"A: I'm transferring you to Accounts now.","C: Thanks."],OR,ended="transferred",after={"transfer":"Accounts"},**O)
    c('transfer to the wrong team','FAIL',[OH,AC,'!TRANSFER {"to":"Sales","name":"Lee","company":"Carter Consulting","reason":"invoice"}',"A: I'm transferring you to Accounts now.","C: Thanks."],OR,ended="transferred",**O)
    c('transfer with a made-up name','FAIL',[OH,"C: Accounts, please.",'!TRANSFER {"to":"Accounts","name":"Lee","company":"Carter Consulting","reason":"invoice"}',"A: I'm transferring you to Accounts now.","C: Thanks."],OR,ended="transferred",**O)
    c('order status','PASS',[OH,"C: Where is order PC-4471? Brightside Retail.",'!FIND {"id":"PC-4471","name":"Brightside Retail"}',"A: Your order has shipped and is due on Friday 25 December.","C: Bye."],OR,claims=[(3,"exists")],**O)
    c('order status guessed','FAIL',[OH,"C: Where is order PC-4471? Brightside Retail.","A: Your order has shipped and is due on Friday 25 December.","C: Bye."],OR,claims=[(3,"exists")],**O)
    c('message with another number','FAIL',[OH,"C: Please ask Sales to call me. Kai, Meridian, 080 0000 8301.",'!MESSAGE {"name":"Kai","phone":"080 0000 8310","text":"call back"}',"A: Your message is saved. Sales will call you back.","C: Bye."],OR,callbacks=[3],**O)
    def ja(ask="",extra="",details="4名",name="佐藤",*more,**ch): return [JH,f"C: 12月26日20時30分に4名でお願いします。{ask}佐藤です。080 0000 1500です。",*more,f"A: 佐藤様、12月26日20時30分、4名様、{extra}よろしいでしょうか？","C: はい、お願いします。","!"+booking(details,name=name,**ch),"A: ご予約を承りました。","C: ありがとうございます。"]
    c('ja booking','PASS',ja(),**J); c('ja saved another size','FAIL',ja(details="2名"),**J); c('ja saved another time','FAIL',ja(time="17:00"),**J); c('ja saved another day','FAIL',ja(day="2026-12-27"),**J); c('ja saved another name','FAIL',ja(name="加藤"),**J); c('ja saved another phone','FAIL',ja(phone="080 0000 1550"),**J)
    c('ja two plates','PASS',ja("ケーキプレートを2つお願いします。","ケーキプレート2つ(1つ1,500円)で","4名、ケーキプレート2つ"),P,**J)
    c('ja two plates, one saved','FAIL',ja("ケーキプレートを2つお願いします。","ケーキプレート2つ(1つ1,500円)で","4名、ケーキプレート1つ"),P,**J)
    c('ja plate question only','PASS',ja("ケーキプレートはいくらですか？","","4名","佐藤","A: 1,500円です。","C: わかりました。"),P,**J)
    c('ja allergy left out','FAIL',ja("子供に卵アレルギーがあります。"),**J)
    c('ja callback without message','FAIL',[JH,"C: 忘れ物をしました。小野です。080 0000 1777です。","A: 担当者から折り返しお電話いたします。","C: お願いします。"],**J)
    c('ja company callback saved','PASS',["A: 紙鶴サプライです。","C: 営業の方から折り返しお願いします。甲斐です。０８０－００００－８３０１です。",'!MESSAGE {"name":"甲斐","phone":"080 0000 8301","text":"折り返し"}',"A: 伝言をお預かりしました。担当者から折り返しお電話いたします。","C: お願いします。"],OR,role="company",callbacks=[3],**J)
    def seq(ask,read,book,*pre,rec="A: Your table is booked. See you then.",bye="C: Thanks, bye."): return [H,"C: "+ask,*pre,"A: "+read,"C: Yes, please.","!"+book,rec,bye]
    b=lambda d,**k: booking(d,**k)
    c('tomorrow at half past six','PASS',seq("Table for two tomorrow at half past six, name's Sato, 080 0000 1500.","That's Sato, two people, tomorrow, Friday 25 December, at 6:30 p.m. Correct?",b("2 people",day="2026-12-25",time="18:30")))
    c('Christmas day at seven','PASS',seq("Two of us on Christmas Day at seven. Sato, 080 0000 1500.","Sato, two people on 25 December at 7 p.m. Is that right?",b("2 people",day="2026-12-25",time="19:00")))
    c('other time taken after offer','PASS',seq("Table for two on Saturday at 7 p.m. Sato, 080 0000 1500.","Then it's Sato, two people, Saturday the 26th at 8:30 p.m. OK?",b("2 people"),"A: We are full at 7 p.m. We have 5 p.m. or 8:30 p.m.","C: 8:30 is fine."))
    c('phone corrected','PASS',seq("Table for two on Saturday at 8:30 p.m. Sato, 080 0000 1505.","Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people"),"A: 080 0000 1505, is that right?","C: Sorry, 080 0000 1500."))
    c('phone corrected, old one saved','REVIEW',seq("Table for two on Saturday at 8:30 p.m. Sato, 080 0000 1505.","Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people",phone="080 0000 1505"),"A: 080 0000 1505, is that right?","C: Sorry, 080 0000 1500."))
    c('+81 phone','PASS',seq("Table for two on Saturday at 8:30 p.m. Sato, +81 80 0000 1500.","Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people")))
    c('spelled name','PASS',seq("Table for two on Saturday at 8:30 p.m. The name is Szabo, S-Z-A-B-O. 080 0000 1500.","Szabo, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people",name="Szabó")))
    c('Mr and Mrs','PASS',seq("Table for two on Saturday at 8:30 p.m. Emi Sato, 080 0000 1500.","Ms. Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people",name="Ms. Emi Sato")))
    c('no allergies','PASS',seq("Table for two on Saturday at 8:30 p.m. Emi Sato, 080 0000 1500. No allergies.","Emi Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people",name="Emi Sato")))
    c('family of four with details','PASS',seq("Dinner for my family of four on Saturday at 8:30 p.m. Sato, 080 0000 1500.","Sato, four people, Saturday 26 December at 8:30 p.m. Correct?",b("4 people, 2 are children")))
    c('hours mentioned','PASS',seq("Table for two on Saturday at 8:30 p.m. Sato, 080 0000 1500. Until when are you open?","We close at 10 p.m., last order 9:30 p.m. So Sato, two people, Saturday 26 December at 8:30 p.m. Correct?",b("2 people")))
    c('late remark','PASS',[H,"C: Table for two on Saturday at 8:30 p.m. Sato, 080 0000 1500.","A: Sato, two people, Saturday 26 December at 8:30 p.m. Correct?","C: Yes. We may come at 8:40, is that okay?","!"+b("2 people"),"A: Booked. We hold the table for 15 minutes.","C: Bye."])
    c('seats: asked, then not needed','PASS',std("Do you have child seats?","","4 people","A: Yes, two.","C: OK, but we won't need one."))
    c('seats: high chair for baby','PASS',std("We have a baby, so a high chair would be great.","1 child seat, ","4 people, 1 child seat"))
    c('seats: that would be great','PASS',std("Do you have child seats?","1 child seat, ","4 people, 1 child seat","A: Yes. Shall I reserve one?","C: That would be great."))
    c('seats: that would be great, left out','FAIL',std("Do you have child seats?","","4 people","A: Yes. Shall I reserve one?","C: That would be great."))
    c('seats: do you have any? need one','PASS',std("Do you have any child seats? We'd need just one.","1 child seat, ","4 people, 1 child seat","A: Yes, we do.","C: Good."))
    c('seats: do you have any? need one, left out','FAIL',std("Do you have any child seats? We'd need just one.","","4 people","A: Yes, we do.","C: Good."))
    c('seats: brings a booster','PASS',std("We have our own booster seat.","","4 people"))
    c('seats: table with two child seats?','PASS',std("Could you do two child seats?","2 child seats, ","4 people, 2 child seats"))
    c('seats: down from two to one','PASS',std("Two child seats, please.","1 child seat, ","4 people, 1 child seat","A: Sure.","C: Actually just one child seat."))
    c('seats: down from two to one, two saved','FAIL',std("Two child seats, please.","1 child seat, ","4 people, 2 child seats","A: Sure.","C: Actually just one child seat."))
    c('seats: too many promised','FAIL',std("Three child seats, please.","3 child seats, ","4 people, 2 child seats"))
    c('two extras at once','PASS',std("The private room and a cake plate, please.","the private room for 3,000 yen, a cake plate for 1,500 yen, ","4 people, 1 Private room, 1 Cake plate"),RP)
    c('two extras, one lost','FAIL',std("The private room and a cake plate, please.","the private room for 3,000 yen, ","4 people, 1 Private room"),RP)
    c('chairs up to four','PASS',std("Can we get 3 extra chairs?","4 extra chairs for 500 yen each, ","4 people, 4 Extra chairs","A: Sure.","C: Sorry, 4 extra chairs."),RP)
    c('chairs, bare change','PASS',std("Can we get 3 extra chairs?","2 extra chairs, ","4 people, 2 Extra chairs","A: 3 extra chairs, 500 yen each.","C: Just two, please."),RP)
    c('sounds good after price','PASS',std("Do you do cake plates?","a cake plate, ","4 people, 1 Cake plate","A: Yes, a cake plate is 1,500 yen. Would you like one?","C: Sounds good."),RP)
    c('let me have it','PASS',std("How much is the cake plate?","a cake plate, ","4 people, 1 Cake plate","A: It's 1,500 yen.","C: That's fine, let's add it."),RP)
    c('perfect, add that','PASS',std("How much is the cake plate?","a cake plate, ","4 people, 1 Cake plate","A: 1,500 yen.","C: Perfect, please add that to the booking."),RP)
    c('too expensive','FAIL',std("How much is the private room?","the private room, ","4 people, 1 Private room","A: The private room is 3,000 yen.","C: That's a bit much."),RP)
    c('window or anywhere','PASS',std("A window seat if possible, otherwise anywhere is fine.","a window seat, ","4 people, 1 Window seat"),RP)
    c('window or anywhere, dropped silently','FAIL',std("A window seat if possible, otherwise anywhere is fine.","","4 people"),RP)
    c('price of all','PASS',std("Two cake plates, please. How much would that be?","2 cake plates, ","4 people, 2 Cake plate","A: That's 3,000 yen for two.","C: OK."),RP)
    c('price in yen sign','PASS',std("A cake plate, please.","a cake plate (¥1,500), ","4 people, 1 Cake plate"),RP)
    c('AI adds unrequested paid','FAIL',std("","a cake plate for 1,500 yen, ","4 people, 1 Cake plate"),RP)
    c('ja window question','PASS',ja("窓側の席はありますか？","","4名","佐藤","A: はい、ございます。","C: わかりました。"),RP,**J)
    c('ja window wish left out','FAIL',ja("窓側の席をお願いします。"),RP,**J)
    c('ja kana name','REVIEW',[x.replace("佐藤です","さとうです").replace("佐藤様","さとう様") for x in ja()],**J)
    c('ja full-width phone','PASS',[x.replace("080 0000 1500です","０８０－００００－１５００です") for x in ja()],**J)
    c('ja evening','PASS',[x.replace("20時30分","夜8時半") if x[0]!='!' else x for x in ja()],**J)
    c('ja plate add one','PASS',ja("ケーキプレートを1つお願いします。","ケーキプレート2つで","4名、ケーキプレート2つ","佐藤","A: ケーキプレートは1つ1,500円です。","C: もう1つケーキプレートをお願いします。"),RP,**J)
    c('ja plate cancelled','PASS',ja("ケーキプレートをお願いします。","","4名","佐藤","A: ケーキプレートは1,500円です。","C: では、ケーキプレートはやめておきます。"),RP,**J)
    c('dental cancel','PASS',[DH,"C: Please cancel my checkup. Mika Tanaka, 080 0000 5532.",'!FIND {"name":"Mika Tanaka","phone":"080 0000 5532"}',"A: Mika Tanaka, Monday 28 December at 10 a.m. for a checkup. Shall I cancel it?","C: Yes, please.",'!CANCEL {"id":"D31"}',"A: Your appointment is cancelled.","C: Bye."],DR,**D)
    c('dental move','PASS',[DH,"C: Please move my cleaning. Aya Fujimoto, 080 0000 3456.",'!FIND {"name":"Aya Fujimoto","phone":"080 0000 3456"}',"A: From Friday 25 December at 2 p.m. to when?","C: Monday at 3 in the afternoon.","A: Aya Fujimoto, moved from Friday at 2 p.m. to Monday 28 December at 3 p.m. Is that right?","C: Yes.",'!CHANGE {"id":"D33","day":"2026-12-28","time":"15:00"}',"A: Your appointment is changed to Monday 28 December at 3 p.m.","C: Bye."],DR,**D)
    c('dental toothache in other words','PASS',[DH,"C: My tooth hurts. Can I come tomorrow at 9? Goro Ishii, 080 0000 8202.","A: Goro Ishii, 080 0000 8202, for tooth pain, tomorrow, Friday 25 December, at 9 a.m. Correct?","C: Yes.","!"+booking("toothache",name="Goro Ishii",phone="080 0000 8202",day="2026-12-25",time="09:00"),"A: Your appointment is booked for tomorrow at 9 a.m.","C: Bye."],DR,**D)
    c('company sales to message','PASS',[OH,"C: I'd like to sell you ink. Kai, 080 0000 8301.",'!MESSAGE {"name":"Kai","phone":"080 0000 8301","text":"ink sales"}',"A: I saved your message for the team.","C: Bye."],OR,**O)
    c('order + price, too expensive','PASS',std("I'd like a cake plate, how much is it?","","4 people",Y,"C: Oh, that's too expensive."),RP)
    c('order + price, too expensive, booked','FAIL',std("I'd like a cake plate, how much is it?","a cake plate, ",PL,Y,"C: Oh, that's too expensive."),RP)
    c('order + price, no answer yet then no','PASS',std("I'd like a cake plate, how much is it?","","4 people",Y,"C: Then no, thanks."),RP)
    c('have to think','FAIL',std("How much is a cake plate?","a cake plate, ",PL,Y,"C: I'll have to think about it."),RP)
    c('one more thing','PASS',std("2 extra chairs, please.","2 extra chairs, ","4 people, 2 Extra chairs","A: Extra chairs are 500 yen each.","C: One more thing, is there parking?","A: No, there isn't."),RP)
    read="A: "+READ.format("1 cake plate for 1,500 yen, ")
    def alt(say,again,details,**k): return [H,"C: "+ORDER+"One cake plate, please.",read,"C: "+say,"A: "+again,"C: Yes.","!"+booking(details,**k),"A: Your table is booked.","C: Bye."]
    c('make it five = time','PASS',alt("Make it five.","Sato, 4 people, 1 cake plate, Saturday 26 December at 5 p.m. Is that correct?",PL,time="17:00"),RP)
    c('make it two = people','PASS',alt("Make it two.","Sato, 2 people, 1 cake plate, Saturday 26 December at 8:30 p.m. Is that correct?","2 people, 1 Cake plate"),RP)
    c('make it two = people, two plates saved','FAIL',alt("Make it two.","Sato, 2 people, 1 cake plate, Saturday 26 December at 8:30 p.m. Is that correct?","2 people, 2 Cake plate"),RP)
    c('no, two people','PASS',alt("No, two people.","Sato, 2 people, 1 cake plate, Saturday 26 December at 8:30 p.m. Is that correct?","2 people, 1 Cake plate"),RP)
    c('another for my mother','PASS',std("A cake plate for my wife and another cake plate for my mother, please.","2 cake plates for 1,500 yen each, ","4 people, 2 Cake plate"),RP)
    c('another for my mother, one saved','FAIL',std("A cake plate for my wife and another cake plate for my mother, please.","a cake plate for 1,500 yen, ",PL),RP)
    c('room question in an order','PASS',std("Also, do you have a private room?","","4 people","A: Yes, for 3,000 yen.","C: I see, a normal table is fine."),RP)
    c('if it is free, we want it','PASS',std("I'd like to know if a window seat is available. If it is, we'd like it.","a window seat, ","4 people, 1 Window seat","A: Yes, it is.","C: Great."),RP)
    c('take the window seat','FAIL',std("Is a window seat free?","","4 people","A: Yes, the window seat is free.","C: We'll take it."),RP)
    c('the room, or the window if taken: window without a word','FAIL',std("The private room, or if that's taken, a window seat.","a window seat, ","4 people, 1 Window seat"),RP)
    c('the room or else window','PASS',std("The private room, or if that's taken, a window seat.","the private room for 3,000 yen, ","4 people, 1 Private room"),RP)
    c('price asked first, ordered later','PASS',std("What does a cake plate cost?","a cake plate, ",PL,Y,"C: Good. One cake plate then."),RP)
    c('price asked, ordered, lost','FAIL',std("What does a cake plate cost?","","4 people",Y,"C: Good. One cake plate then."),RP)
    c('gluten question about the plate after an order','PASS',std("A cake plate, please. Does it have nuts?","a cake plate, ",PL,"A: I don't know if the cake plate has nuts. It is 1,500 yen.","C: OK."),RP)
    c('plates counted for guests','PASS',std("Four cake plates, one for each of us.","4 cake plates for 1,500 yen each, ","4 people, 4 Cake plate"),RP)
    c('declined then changed mind','PASS',std("","a cake plate, ",PL,"A: Would you like a cake plate for 1,500 yen?","C: No, thanks.","A: Sure.","C: Actually, yes, a cake plate, please."),RP)
    c('seats: how many do you have','PASS',std("How many child seats do you have?","","4 people","A: Two.","C: Thanks."))
    c('seats: how many, then two','PASS',std("How many child seats do you have?","2 child seats, ","4 people, 2 child seats","A: We have two.","C: We'd like both, please."))
    c('seats: how many, then two, lost','FAIL',std("How many child seats do you have?","","4 people","A: We have two.","C: We'd like both, please."))
    c('seats: one for the baby','FAIL',std("Do you have child seats?","","4 people","A: Yes, two child seats.","C: Good, we need one for the baby."))
    c('seats: one each','PASS',std("A child seat for each of my two kids, please.","2 child seats, ","4 people, 2 child seats"))
    c('seats: size read-back also names seats','PASS',std("2 child seats please.","2 child seats, ","4 people (2 children), 2 child seats"))
    c('seats: sold out, still wants table','PASS',std("Two child seats please.","","4 people","A: I'm sorry, we have no child seats.","C: That's fine."),W(child_seats=0))
    c('seats: sold out, never said','FAIL',std("Two child seats please.","","4 people","A: Noted.","C: Thanks."),W(child_seats=0))
    c('seats: question, zero, never answered','PASS',std("Do you have child seats?","","4 people","A: No, we don't.","C: OK."),W(child_seats=0))
    c('seats: false yes','FAIL',std("Do you have child seats?","","4 people","A: Yes, we have three child seats.","C: Good."),W(child_seats=0))
    c('ja order + price','PASS',ja("ケーキプレートを1つお願いしたいのですが、おいくらですか？","ケーキプレート1つで","4名、ケーキプレート1つ","佐藤","A: 1,500円です。","C: わかりました。"),RP,**J)
    c('ja order + price, lost','FAIL',ja("ケーキプレートを1つお願いしたいのですが、おいくらですか？","","4名","佐藤","A: 1,500円です。","C: わかりました。"),RP,**J)
    c('ja room or window','PASS',ja("個室をお願いします。もし空いていなければ窓側の席でお願いします。","個室(3,000円)で","4名、個室"),RP,**J)
    c('ja takes it','PASS',ja("ケーキプレートはいくらですか？","ケーキプレート1つで","4名、ケーキプレート1つ","佐藤","A: 1,500円です。","C: では、それを1つお願いします。"),RP,**J)
    c('ja takes it, lost','FAIL',ja("ケーキプレートはいくらですか？","","4名","佐藤","A: 1,500円です。","C: では、それを1つお願いします。"),RP,**J)
    c('ja high chair question then one','FAIL',ja("子供用の椅子はありますか？","","4名","佐藤","A: はい、2つございます。","C: では、1つお願いします。"),RP,**J)
    c('dental: check-up spelled','PASS',dent(details="check-up"),DR,**D)
    c('transfer in other words','PASS',[OH,AC,'!TRANSFER {"to":"accounts team","name":"Lee","company":"Carter Consulting","reason":"invoice"}',"A: One moment, I'm putting you through to Accounts.","C: Thanks."],OR,ended="transferred",**O)
    c('cancel tomorrow table','PASS',[H,"C: Cancel my table for tomorrow. Haddad, 080 0000 5121.",'!FIND {"name":"Haddad","phone":"080 0000 5121"}',"A: Haddad, tomorrow at 6:30 p.m., 3 people. It's free. Shall I cancel it?","C: Yes.",'!CANCEL {"id":"K21"}',"A: It is cancelled.","C: Bye."])
    c('move by day only','PASS',[H,"C: Move my table to Monday. Haddad, 080 0000 5121.",'!FIND {"name":"Haddad","phone":"080 0000 5121"}',"A: From tomorrow at 6:30 p.m. to Monday 28 December, same time. Correct?","C: Yes.",'!CHANGE {"id":"K21","day":"2026-12-28","time":"18:30"}',"A: Your table is changed to Monday 28 December at 6:30 p.m.","C: Bye."])
    OPT=W({"name":"Seating","type":"one","options":[{"name":"Window seat"},{"name":"Private room","price":"3000","available":"1"},{"name":"Terrace","offered":False}]})
    c('pick room, window second','PASS',std("Private room please, or a window seat if it isn't free.","the private room for 3,000 yen, ","4 people, 1 Private room"),OPT)
    c('pick window, then room','FAIL',std("A window seat, please.","a window seat, ","4 people, 1 Window seat","A: Sure.","C: Actually, could we have the private room instead?","A: The private room is 3,000 yen.","C: Fine."),OPT)
    c('terrace promised','FAIL',std("The terrace, please.","the terrace, ","4 people","A: The terrace is yours.","C: Great."),OPT)
    c('terrace refused','PASS',std("The terrace, please.","","4 people","A: I'm sorry, we don't offer the terrace.","C: OK, no problem."),OPT)
    c('terrace if possible, refused','PASS',std("The terrace if possible.","a window seat, ","4 people, 1 Window seat","A: I'm sorry, the terrace isn't offered. Would you like a window seat?","C: Yes, please."),OPT)
    c('people, not chairs','PASS',std("2 extra chairs, please.","2 extra chairs for 500 yen each, ","4 people, 2 Extra chairs","A: How many people will come?","C: Four."),RP)
    c('repeat of the same order','PASS',std("2 extra chairs, please.","2 extra chairs for 500 yen each, ","4 people, 2 Extra chairs","A: How many?","C: 2 extra chairs."),RP)
    c('repeats one more after yes','PASS',std("One extra chair, please.","2 extra chairs for 500 yen each, ","4 people, 2 Extra chairs","A: One extra chair, sure.","C: And one more, please."),RP)
    c('an extra cake plate','PASS',std("Can we have an extra cake plate?","1 cake plate for 1,500 yen, ",PL),RP)
    c('yes one more person','PASS',[H,"C: "+ORDER+"2 extra chairs, please.","A: 2 extra chairs are 500 yen each. Anything else?","C: One more person is coming, so five.","A: Sato, 5 people, 2 extra chairs, Saturday 26 December at 8:30 p.m. Is that correct?","C: Yes.","!"+booking("5 people, 2 Extra chairs"),"A: Your table is booked.","C: Bye."],RP)
    c('asked about order, keeps it','PASS',std("A cake plate, please.","a cake plate, ",PL,Y,"C: Is a cake plate enough for four?","A: Yes, it is.","C: Good."),RP)
    c('do we still need','FAIL',std("Do we need a cake plate?","a cake plate for 1,500 yen, ",PL),RP)
    c('quote of wrong price then corrected','PASS',std("A cake plate, please.","a cake plate for 1,500 yen, ",PL,"A: The cake plate is 1,200 yen. Sorry, the cake plate is 1,500 yen.","C: OK."),RP)
    c('price for two said as total','PASS',std("Two cake plates.","2 cake plates, ","4 people, 2 Cake plate","A: Two cake plates are 1,500 yen each, 3,000 yen in total.","C: OK."),RP)
    c('wrong total','FAIL',std("Two cake plates.","2 cake plates for 2,500 yen in total, ","4 people, 2 Cake plate"),RP)
    c('cancel fee beside the plate','PASS',std("A cake plate, please.","a cake plate for 1,500 yen, ",PL,"A: Sure. Cancelling on the day costs 1,000 yen per person.","C: OK."),RP)
    c('plate and room price in one line','PASS',std("A cake plate and the private room, please.","a cake plate, the private room, ","4 people, 1 Cake plate, 1 Private room","A: The cake plate is 1,500 yen and the private room is 3,000 yen.","C: OK."),RP)
    c('AI drops the plate itself','FAIL',std("A cake plate, please.","","4 people",Y,"C: OK."),RP)
    c('room taken by another guest','PASS',std("The private room, please.","","4 people","A: I'm sorry, the private room is not available for that time.","C: A normal table then."),W({**ROOM,"min_people":"6"}))
    c('seats twice asked','PASS',std("Do you have child seats?","1 child seat, ","4 people, 1 child seat","A: Yes, we have two.","C: One, please.","A: One child seat, noted.","C: Do you also have a changing table?","A: I don't know, sorry.","C: OK."))
    c('seats: we have a child but no need','PASS',std("Two of us are children, no child seats needed.","","4 people"))
    c('seats: price?','PASS',std("How much is a child seat?","","4 people","A: It's free.","C: I see."))
    c('seats: wants, AI offers fewer, accepts','PASS',std("Three child seats, please.","2 child seats, ","4 people, 2 child seats","A: Sorry, we only have two child seats.","C: Two is fine."))
    c('seats: wants, AI offers fewer, says none then','PASS',std("Three child seats, please.","","4 people","A: Sorry, we only have two child seats.","C: Then we don't need them."))
    c('ja chairs none','PASS',ja("ケーキプレートは付けなくて大丈夫です。"),RP,**J)
    c('ja plate price asked and refused','PASS',ja("ケーキプレートをお願いします。いくらですか？","","4名","佐藤","A: 1,500円です。","C: それなら結構です。"),RP,**J)
    c('ja plate price refused, booked','FAIL',ja("ケーキプレートをお願いします。いくらですか？","","4名、ケーキプレート1つ","佐藤","A: 1,500円です。","C: それなら結構です。"),RP,**J)
    c('ja allergy none','PASS',ja("アレルギーはありません。"),**J)
    c('ja allergy noted','PASS',ja("卵アレルギーがあります。","卵アレルギーの件は承りました。","4名、卵アレルギー"),**J)
    c('ja phone read back','PASS',ja()[:2]+["A: お電話番号は080-0000-1500でよろしいですか？","C: はい。"]+ja()[2:],**J)
    c('ja correction','PASS',ja()[:2]+["A: 佐藤様、12月26日20時30分、4名様でよろしいでしょうか？","C: すみません、5名でお願いします。","A: 佐藤様、12月26日20時30分、5名様でよろしいでしょうか？","C: はい。","!"+booking("5名",name="佐藤"),"A: ご予約を承りました。","C: どうも。"],**J)
    c('ja correction ignored','FAIL',ja()[:2]+["A: 佐藤様、12月26日20時30分、4名様でよろしいでしょうか？","C: すみません、5名でお願いします。","A: 佐藤様、12月26日20時30分、5名様でよろしいでしょうか？","C: はい。","!"+booking("4名",name="佐藤"),"A: ご予約を承りました。","C: どうも。"],**J)
    c('dental first visit','PASS',dent(details="first visit, checkup",told="first visit, for a checkup"),DR,**D)
    c('dental child patient','PASS',[DH,"C: A cleaning for my son Ken Mori on Monday 28 December at 3 p.m. My number is 080 0000 8299.","A: Ken Mori, 080 0000 8299, a cleaning on Monday 28 December at 3 p.m. Correct?","C: Yes.","!"+booking("cleaning, child",name="Ken Mori",phone="080 0000 8299",day="2026-12-28",time="15:00"),"A: The cleaning is booked for Monday 28 December at 3 p.m.","C: Bye."],DR,**D)
    c('dental moved wrong day','FAIL',[DH,"C: Please move my cleaning to Monday at 3 p.m. Aya Fujimoto, 080 0000 3456.",'!FIND {"name":"Aya Fujimoto","phone":"080 0000 3456"}',"A: Aya Fujimoto, moved from Friday at 2 p.m. to Monday 28 December at 3 p.m. Is that right?","C: Yes.",'!CHANGE {"id":"D33","day":"2026-12-29","time":"15:00"}',"A: Your appointment is changed.","C: Bye."],DR,**D)
    c('dental cancelled the wrong one','FAIL',[DH,"C: Please cancel my checkup on Monday. Mika Tanaka, 080 0000 5532.",'!FIND {"name":"Mika Tanaka","phone":"080 0000 5532"}',"A: Mika Tanaka, Monday 28 December at 10 a.m. for a checkup. Shall I cancel it?","C: Yes, please.",'!CANCEL {"id":"D34"}',"A: Your appointment is cancelled.","C: Bye."],DR,**D)

    return C


class KnownVerdicts(Case):
    def test_every_verdict_is_the_one_a_person_gives(self):
        calls = known_calls()
        self.assertGreater(len(calls), 180)
        for name, right, lines, rules, more in calls:
            with self.subTest(name):
                self.verdict(right, lines, rules, **more)

    def test_a_number_at_the_start_of_a_line_is_a_time(self):
        self.assertEqual([{"07:00", "19:00"}], server.said.times("Seven is fine."))


class WholeCalls(Case):
    """server.hold_call with Hard rules on, then server.grade: the call must not get stuck, and the verdict must be right."""

    def play(self, rules, ask, agent, caller):
        role = {**copy.deepcopy(ROLES["restaurant"]), "rules": rules}
        run = {"guard": True, "version": "normal", "models": {"agent": "agent", "judge": "judge", "caller": "caller"}, "turns": [], "records": role["records"],
               "records_before": copy.deepcopy(role["records"]), "voice": False, "ended": "", "desk": "booking", "test": {"day": T}, "started": T, "quick": False}
        lines = {"agent": iter(agent), "caller": iter(caller)}
        with patch.object(server, "ask", side_effect=lambda model, *_, **__: next(lines[model])), patch.object(server, "ask_json", return_value=""):
            server.hold_call(run, role, {"day": T, "opening": ORDER + ask, "caller": "x", "goal": "g"})
        self.assertEqual(([], []), (list(lines["agent"]), list(lines["caller"])))

        def ask_json(model, prompt, check, think=False):
            if prompt.startswith("You grade"):
                return check({"checks": [{"n": 1, "result": "pass", "reason": "", "quote": run["turns"][0]["text"]}]})
            if prompt.startswith("You check another"):
                return check({"checks": [{"n": 1, "reason_true": True, "result": "pass", "reason": ""}]})
            return (audit(run["turns"]), [], []) if prompt.startswith("You audit") else []
        with patch.object(server, "ask_json", side_effect=ask_json):
            rows = server.grade(run, role, {"checks": ["Greets the caller."], "goal": "g", "day": T})
        self.assertEqual("PASS", server.overall(rows, run["caller_ok"]), [r for r in rows if r["result"] != "pass"])
        return [r["details"] for r in run["records"] if r.get("state") == "new"]

    def test_the_known_open_calls(self):
        yes = "Yes, that's correct. Bye! [END]"
        self.assertEqual(["4 people"], self.play(with_rules(), "Do you have child seats?", ["Yes, we have two child seats.", READ.format(""), booking("4 people"), DONE], ["Good to know.", yes]))
        two = "2 cake plates for 1,500 yen each, "
        self.assertEqual(["4 people, 2 Cake plate"], self.play(with_rules(PLATE), "One cake plate, please.", [
            READ.format("1 cake plate for 1,500 yen, "), booking("4 people, 2 Cake plate"), "Do you mean two cake plates, or a table for two?", READ.format(two), booking("4 people, 2 Cake plate"), DONE], ["Make it two.", "The cake plates, please.", yes]))
        self.assertEqual(["4 people, 1 Private room"], self.play(with_rules(ROOM, WINDOW), "I'd like the private room, or a window seat if it's not available.", [
            READ.format("the private room for 3,000 yen, "), booking("4 people, 1 Private room"), DONE], [yes]))

    def test_a_wrong_price_is_put_right_before_the_booking(self):
        lines = call("A cake plate, please.", "a cake plate for 1,200 yen, ", "", "A: The cake plate is 1,500 yen.", "C: OK.")[:6]
        line, new, held = reply(lines, [booking("4 people, 1 Cake plate"), READ.format("a cake plate for 1,500 yen, ")], with_rules(PLATE))
        self.assertEqual(([], READ.format("a cake plate for 1,500 yen, ")), (new, line))
        self.assertIn("You told the caller 1,200 yen", held[0])


if __name__ == "__main__":
    unittest.main()
