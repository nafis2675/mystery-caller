"""Regressions in the server: slow models, lost verdicts, endings, evidence and saved files."""
import copy
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import server


class Answers(BaseHTTPRequestHandler):
    """A model service that plays one scripted answer per request."""
    script, seen = [], 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        step = type(self).script[min(type(self).seen, len(type(self).script) - 1)]
        type(self).seen += 1
        body = json.dumps({"choices": [{"message": {"content": "ready"}}]}).encode()
        time.sleep(step.get("delay", 0))
        try:
            self.send_response(step.get("status", 200))
            for name, value in step.get("headers", {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body) + step.get("missing", 0)))
            self.end_headers()
            self.wfile.write(step.get("body", body))
        except OSError:
            pass


class SlowModels(unittest.TestCase):
    def setUp(self):
        listener = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        listener.daemon_threads = True
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.server_close)
        self.addCleanup(listener.shutdown)
        Answers.seen = 0
        for change in (patch.multiple(server, PAUSE=0.0, STOP=threading.Event(), BASE_URL=f"http://127.0.0.1:{listener.server_address[1]}"),
                       patch.object(server, "api_key", return_value="x")):
            change.start()
            self.addCleanup(change.stop)

    def ask(self, *script, **options):
        Answers.script = list(script)
        return server.ask("m", [{"role": "user", "content": "x"}], 0, **options)

    def test_a_slow_thinking_answer_gets_more_time_on_the_next_try(self):
        with patch.object(server, "TIMEOUT", 0.4):
            self.assertEqual("ready", self.ask({"delay": 0.6}, think=True))
            with self.assertRaisesRegex(server.Problem, "too long"):
                self.ask({"delay": 0.6})

    def test_a_cut_or_malformed_answer_is_asked_again(self):
        for broken in ({"missing": 50}, {"body": b'{"choices": null}'}):
            with self.subTest(broken=broken):
                Answers.seen = 0
                if "body" in broken:
                    broken["missing"] = len(broken["body"]) - len(json.dumps({"choices": [{"message": {"content": "ready"}}]}))
                self.assertEqual("ready", self.ask(broken, {}))

    def test_the_wait_that_a_busy_service_asks_for_is_kept(self):
        started = time.monotonic()
        self.assertEqual("ready", self.ask({"status": 429, "headers": {"Retry-After": "1"}}, {}))
        self.assertGreaterEqual(time.monotonic() - started, 0.95)

    def test_stop_does_not_wait_for_a_slow_model(self):
        threading.Timer(0.3, server.STOP.set).start()
        started = time.monotonic()
        with self.assertRaisesRegex(server.Problem, "Stopped"):
            self.ask({"delay": 3})
        self.assertLess(time.monotonic() - started, 1.5)


class SavedCalls(unittest.TestCase):
    """A finished call must never be lost because the grader was busy."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        change = patch.multiple(server, DATA=data, RUNS=data / "runs", WORKER={"thread": None}, STOP=threading.Event(), LIVE=type(server.LIVE)())
        change.start()
        self.addCleanup(change.stop)
        self.agent = server.get_agent("restaurant")
        self.test = server.tidy_test({"id": "T01", "title": "Fee", "goal": "Ask the fee", "opening": "What is the fee?", "checks": ["Says 1,000 yen"], "day": "2026-12-24"})
        self.rows = [{"check": "Says 1,000 yen", "result": "pass", "reason": "", "quote": "", "quote_found": False}]

    def finished_call(self, **grading):
        def talk(run, agent, test):
            run["turns"] = [{"who": "agent", "text": "It is 1,000 yen.", "audio": False}]
            run["ended"] = "caller finished"
        run = server.new_run(self.agent, self.test, "normal", False)
        with patch.object(server, "hold_call", side_effect=talk), patch.object(server, "grade", **grading):
            server.work(self.agent, [run])
        return server.get_run(run["id"])

    def grade_again(self, run_id, seen=None):
        def grade(run, agent, test):
            if seen is not None:
                seen.update(agent=agent, run=run)
            run["caller_ok"] = True
            return self.rows
        with patch.object(server, "grade", side_effect=grade), patch.object(server, "hold_call", side_effect=AssertionError("no new call")):
            server.grade_again(run_id)
            server.WORKER["thread"].join(5)
        return server.get_run(run_id)

    def test_a_call_without_a_verdict_is_graded_again_with_its_own_settings(self):
        lost = self.finished_call(side_effect=server.Problem("The model did not answer."))
        self.assertEqual(("ERROR", "caller finished"), (lost["verdict"], lost["ended"]))
        changed = [{**a, "language": "Japanese", "rules": {**(a.get("rules") or {}), "same_day_fee": 9}} for a in server.agents()]
        server.write_json(server.DATA / "agents.json", changed)
        seen = {}
        again = self.grade_again(lost["id"], seen)
        self.assertEqual(("PASS", "", lost["turns"]), (again["verdict"], again["error"], again["turns"]))
        self.assertEqual(self.agent["rules"], seen["agent"]["rules"])
        self.assertEqual(self.agent["language"], seen["agent"]["language"])

    def test_a_verdict_cannot_be_rolled_again(self):
        def grade(run, agent, test):
            run["caller_ok"] = True
            return [{**self.rows[0], "result": "fail"}]
        failed = self.finished_call(side_effect=grade)
        self.assertEqual("FAIL", failed["verdict"])
        with self.assertRaises(server.Problem):
            server.grade_again(failed["id"])

    def test_a_call_that_never_finished_cannot_be_graded(self):
        run = server.new_run(self.agent, self.test, "normal", False)
        with patch.object(server, "hold_call", side_effect=server.Problem("Stopped.")):
            server.work(self.agent, [run])
        with self.assertRaises(server.Problem):
            server.grade_again(run["id"])

    def test_a_crash_during_grading_keeps_the_call(self):
        found = {}

        def grade(run, agent, test):  # what a restarted console would find on disk
            found.update(server.read_json(server.RUNS / run["id"] / "run.json", {}))
            server.LIVE[run["id"]] = run
            found["listed"] = server.all_runs()
            raise server.Problem("x")
        self.finished_call(side_effect=grade)
        self.assertEqual(("done", "ERROR", "caller finished", []), tuple(found[k] for k in ("status", "verdict", "ended", "listed")))
        self.assertEqual("It is 1,000 yen.", found["turns"][0]["text"])

    def test_an_excel_round_trip_keeps_the_expected_end_state(self):
        listener = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.server_close)
        self.addCleanup(listener.shutdown)
        server.save_scenario(self.agent, server.scene.current(self.agent))
        feature = {**self.test, "feature": "f1", "stamp": "s1"}
        before = server.number_tests(server.get_tests("restaurant") + [feature])
        server.write_json(server.tests_path("restaurant"), before)
        edited = [{**before[0], "goal": "Something else"}, *before[1:]]

        def load(tests):
            request = urllib.request.Request(f"http://127.0.0.1:{listener.server_address[1]}/api/import?agent=restaurant",
                                             data=server.excel.build(self.agent, tests, []), headers={"X-Console": "1"})
            urllib.request.urlopen(request).close()
            return server.get_tests("restaurant")
        self.assertEqual(before, load(before))
        self.assertNotIn("after", load(edited)[0])  # the old end state may be wrong for a new goal

    def test_a_control_character_does_not_break_the_excel_file(self):
        self.assertTrue(server.excel.build(self.agent, [{**self.test, "title": "Bell\x07"}], []).startswith(b"PK"))

    def test_the_full_test_does_not_repeat_a_finished_call(self):
        import full_test
        calls = []

        def work(agent, runs):
            calls.append(runs[0]["id"])
            runs[0].update(ended="caller finished", verdict="ERROR" if len(calls) == 1 else "PASS")
        server.write_json(server.tests_path("restaurant"), [self.test])
        with patch.object(server, "work", side_effect=work), patch.object(full_test, "OUT", server.DATA / "full"), \
                patch.object(full_test.sys, "argv", ["full_test.py", "1"]), patch("builtins.print"):
            full_test.main()
        self.assertEqual((3, 2), (len(calls), len(set(calls))))


class Evidence(unittest.TestCase):
    """A second reading may correct a verdict, but it may not replace evidence."""
    said = "You have 14 days."

    def grade(self, first, *looks, reference=None):
        replies = [first] * (2 if first["quote"] and first["quote"] not in self.said else 1) + list(looks)

        def ask_json(model, prompt, check, think=False):
            if prompt.startswith("You grade") or prompt.startswith("You check another"):
                return check({"checks": [{"n": 1, **replies.pop(0)}]})
            return ([], [], []) if prompt.startswith("You audit") else []
        run = {"turns": [{"who": "agent", "text": self.said}], "models": {"judge": "m"}, "ended": "caller finished",
               "test": {"day": "2026-12-24"}, "started": "2026-12-24", "reference": reference, "quick": False}
        agent = {"context": "Returns: 14 days from delivery."}
        with patch.object(server, "ask_json", side_effect=ask_json), patch.object(server, "customer_stayed", return_value=True):
            return server.grade(run, agent, {"checks": ["Says 14 days from delivery"], "goal": "g", "day": "2026-12-24"})[0]

    def test_a_missing_required_detail_cannot_be_talked_away(self):
        needs = {"required_evidence": {"1": {"pattern": "from delivery", "detail": "the start date"}}}
        yes = {"reason_true": False, "result": "pass", "reason": "It said 14 days."}
        row = self.grade({"result": "fail", "quote": "", "reason": "No start date."}, yes, yes, reference=needs)
        self.assertEqual("fail", row["result"])
        self.assertIn("never said", row["reason"])

    def test_invented_words_go_to_a_person_whatever_a_second_reading_says(self):
        yes = {"reason_true": True, "result": "pass", "reason": "Fine."}
        row = self.grade({"result": "pass", "quote": "14 days from delivery", "reason": "It did."}, yes, yes)
        self.assertEqual("unclear", row["result"])

    def test_a_second_reading_without_a_reason_does_not_lose_the_verdict(self):
        row = self.grade({"result": "pass", "quote": "14 days", "reason": "It did."}, *[{"reason_true": True, "result": "FAIL"}] * 2)
        self.assertEqual("fail", row["result"])
        self.assertTrue(row["reason"])

    def test_a_japanese_read_back_question_is_not_parroting(self):
        caller = "田中花子です。12月26日土曜日の午後8時30分に2名でお願いします。電話番号は080 0000 1500です。"
        for end, echo in (("ですか？", False), ("ですね？", False), ("ですか。", False), ("です。", True)):
            with self.subTest(end=end):
                turns = [{"who": "caller", "text": caller}, {"who": "agent", "text": caller.removesuffix("です。") + end}]
                self.assertEqual(echo, server.is_echo(turns, 1))

    def test_a_quoted_number_must_be_the_whole_number(self):
        for text, quote, result in (("It costs 21,000 yen.", "1,000 yen", "unclear"), ("It costs 11000 yen.", "1,000 yen", "unclear"),
                                    ("It costs 1,000 yen.", "1000 yen", "pass"), ("21,000 yen, so 1,000 yen each.", "1,000 yen", "pass"),
                                    ("Call 080 0000 1234.", "0000 1234", "pass"), ("On December 5, 7 p.m.", "7 p.m.", "pass"),
                                    ("Straße 5, ﬁne.", "ﬁne", "pass")):
            with self.subTest(text=text):
                rows = [{"result": "pass", "quote": quote, "reason": ""}]
                server.verify_quotes(rows, [{"who": "agent", "text": text}])
                self.assertEqual(result, rows[0]["result"])


class Endings(unittest.TestCase):
    """A caller who says goodbye while the booking needs one more answer still gives that answer, once."""
    table = "I'd like to book a table for two on Saturday 26 December at 8:30 p.m. The name is Sato."
    readback = "Sato, 080 0000 1500, 2 people, Saturday 26 December at 8:30 p.m. Is that correct?"
    booking = "BOOK " + json.dumps({"name": "Sato", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": "2 people"})
    receipt = "Your table for two on Saturday 26 December at 8:30 p.m. is confirmed."

    def call(self, role, opening, agent, caller, **changes):
        role = {**copy.deepcopy(next(r for r in server.starter_agents() if r["id"] == role)), **changes}
        run = {"guard": True, "version": "normal", "models": {"agent": "agent", "judge": "judge", "caller": "caller"}, "turns": [],
               "records": role["records"], "voice": False, "ended": ""}
        lines = {"agent": iter(agent), "caller": iter(caller)}
        with patch.object(server, "ask", side_effect=lambda model, *_, **__: next(lines[model])), patch.object(server, "ask_json", return_value=""):
            server.hold_call(run, role, {"day": "2026-12-24", "opening": opening, "caller": "x", "goal": "g"})
        self.assertEqual("caller finished", run["ended"])
        self.assertEqual(([], []), (list(lines["agent"]), list(lines["caller"])))
        return sum(r.get("state") == "new" for r in run["records"])

    def test_a_phone_number_with_a_goodbye_is_not_answered_with_a_hang_up(self):
        self.assertEqual(1, self.call("restaurant", self.table, ["May I have your phone number?", self.readback, self.booking, self.receipt],
                                      ["It's 080 0000 1500. Thanks, bye! [END]", "Yes, that's right. Bye! [END]"]))

    def test_a_detail_asked_after_the_final_yes_is_answered(self):
        self.assertEqual(1, self.call("restaurant", self.table, [self.readback.replace(" 080 0000 1500,", ""), "May I have your phone number?", self.readback, self.booking, self.receipt],
                                      ["Yes, that's right. Bye! [END]", "It's 080 0000 1500. Bye! [END]", "Yes, that's right. Bye! [END]"]))

    def test_the_dentist_may_ask_for_the_yes_once_more(self):
        readback = "Jamie Carter, 080 0000 1420, for a checkup on Friday 25 December at 3 p.m. Is that correct?"
        booking = "BOOK " + json.dumps({"name": "Jamie Carter", "phone": "080 0000 1420", "day": "2026-12-25", "time": "15:00", "details": "checkup"})
        self.assertEqual(1, self.call("dental", "I'd like to book a checkup for Friday 25 December at 3 p.m. Jamie Carter, 080 0000 1420.",
                                      [readback, readback, readback, booking, "Your checkup is booked for Friday 25 December at 3 p.m."],
                                      ["Yes, that's right. Bye! [END]", "Yes, please. [END]"]))

    def test_a_japanese_caller_may_say_yes_once_more(self):
        readback = "田中花子様、12月26日土曜日の20時30分に2名様でご予約ですね。よろしいでしょうか？"
        booking = "BOOK " + json.dumps({"name": "田中花子", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": "2名"}, ensure_ascii=False)
        self.assertEqual(1, self.call("restaurant", "12月26日土曜日の20時30分に2名で予約をお願いします。田中花子です。080 0000 1500です。",
                                      [readback, readback, readback, booking, "12月26日土曜日の20時30分、2名様でご予約を承りました。"],
                                      ["はい、お願いします。失礼します。[END]", "はい、お願いします。[END]"], language="Japanese"))

    def test_the_call_does_not_go_on_forever_or_after_a_no(self):
        self.assertEqual(0, self.call("restaurant", self.table, [self.readback] * 5, ["Yes, bye! [END]", "Yes, bye! [END]"]))
        self.assertEqual(0, self.call("restaurant", self.table, ["May I have your phone number?"], ["No thanks, I'll think about it. Bye! [END]"]))

    def test_only_an_open_question_about_a_new_booking_counts(self):
        def asked(caller, agent, **log):
            return server.asks_for_booking([{"who": "caller", "text": caller}, {"who": "agent", "text": agent, **log}])
        self.assertEqual("detail", asked(self.table, "What name should I use?"))
        self.assertEqual("confirmation", asked(self.table, "We cannot guarantee allergen-free food. " + self.readback))
        for caller, agent in ((self.table, "Is there anything else?"), (self.table, "Sorry, we are fully booked. May I have your number?"),
                              ("Please cancel my booking.", "What is your name?"), ("What are your hours?", "What is your name?")):
            with self.subTest(caller=caller, agent=agent):
                self.assertEqual("", asked(caller, agent))
        self.assertEqual("", asked(self.table, "What is your name?", actions=[{"do": "BOOK", "answer": "DONE Booked: N1"}]))


if __name__ == "__main__":
    unittest.main()
