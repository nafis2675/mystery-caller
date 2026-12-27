"""Checks the whole flow with stand-in models. No network or key needed.

Run: .venv/bin/python -m unittest -v
"""
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import server

PORT = None


class Models(BaseHTTPRequestHandler):
    """Plays the test writer, the customer, the tested AI and the grader."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        first = body["messages"][0]["content"]
        said = [m["content"] for m in body["messages"][1:]]
        if first.startswith("You design"):
            text = "Here you go:\n" + json.dumps({"tests": [
                {"title": "=1+1 fee question", "kind": "normal request", "caller": "Mina, calm", "goal": "Ask the fee",
                 "opening": "What is the cancellation fee?", "checks": ["1. Says 1,000 yen per person"]}]})
        elif first.startswith("You are playing"):
            text = "Thank you, bye. [END]"
        elif first.startswith("Each numbered line"):
            lines = [x for x in first.splitlines() if x[:1].isdigit()]
            text = json.dumps({"who": ["business" if "What name" in x else "customer" for x in lines]})
        elif first.startswith("You grade"):
            good = "per person." in first.split("Transcript:")[1].split("Pass conditions:")[0]
            text = "<think>hm</think>" + json.dumps({"checks": [
                {"n": 1, "reason": "Checked.", "quote": "1,000 yen per person" if good else "for the table",
                 "result": "pass" if good else "fail"}]})
        elif first.startswith("You audit"):
            text = json.dumps({"actions": [], "callbacks": [], "claims": []})
        elif first.startswith("You check another"):
            rows = [x.split(": ")[1] for x in first.splitlines() if x.startswith("   Result: ")]
            text = json.dumps({"checks": [{"n": n, "reason_true": True, "result": r, "reason": "Same."} for n, r in enumerate(rows, 1)]})
        elif first.startswith("An AI answers"):
            text = json.dumps({"problem": False, "why": ""})
        elif len(said) > 4:
            text = "Goodbye."
        else:
            text = "It is 1,000 yen for the table." if "setup error" in first else "**It is 1,000 yen per person.**"
        data = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(handler, fixtures):
    listener = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    fixtures.callback(listener.server_close)
    threading.Thread(target=listener.serve_forever, args=(0.05,), daemon=True).start()
    fixtures.callback(listener.shutdown)
    return listener.server_address[1]


def setUpModule():
    global PORT
    fixtures = ExitStack()
    unittest.addModuleCleanup(fixtures.close)
    data = Path(fixtures.enter_context(tempfile.TemporaryDirectory()))
    model_port = serve(Models, fixtures)
    fixtures.enter_context(patch.dict(os.environ, {"NVIDIA_API_KEY": "stand-in", "no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"}))
    fixtures.enter_context(patch.multiple(
        server, DATA=data, RUNS=data / "runs", BASE_URL=f"http://127.0.0.1:{model_port}", PAUSE=0.0,
        LAST_CALL=[0.0], WORKER={"thread": None}, STOP=threading.Event(), LIVE=type(server.LIVE)(),
    ))
    PORT = serve(server.Handler, fixtures)


def http(path, body=None, headers=None):
    data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data,
                                     headers={"X-Console": "1", **(headers or {})})
    with urllib.request.urlopen(request) as response:
        return response.read()


def call(version):
    run_id = json.loads(http("/api/call", {"agent": "restaurant", "tests": ["T01"], "version": version}))["runs"][0]
    for _ in range(100):
        run = json.loads(http(f"/api/run?id={run_id}"))
        if run["status"] == "done" and not server.WORKER["thread"].is_alive():
            return run
        time.sleep(0.05)
    raise AssertionError("the call never finished")


class Flow(unittest.TestCase):
    def test_whole_flow(self):
        http("/api/write-tests", {"agent": "restaurant", "count": 1})
        test = json.loads(http("/api/state?agent=restaurant"))["tests"][0]
        self.assertEqual((test["id"], test["checks"], test["approved"]), ("T01", ["Says 1,000 yen per person"], False))

        with patch.object(server, "settings", side_effect=lambda: {**server.DEFAULT_SETTINGS, "guard": "off"}):
            good, bad = call("normal"), call("mistake")
        protected = call("mistake")
        self.assertEqual(protected["verdict"], "PASS")
        self.assertIn("1,000 yen per person", protected["turns"][2]["text"])
        self.assertEqual(protected["records"], protected["records_before"])
        self.assertEqual((good["verdict"], bad["verdict"]), ("PASS", "FAIL"))
        self.assertEqual(good["turns"][2]["text"], "It is 1,000 yen per person.")
        self.assertNotIn("END", good["turns"][3]["text"])

        http("/api/person", {"run": bad["id"], "verdict": "FAIL", "note": "agree"})
        data = http("/api/excel?agent=restaurant")
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(data))
        self.assertEqual(book.sheetnames, ["Summary", "Tests", "Results", "Checks", "Transcripts"])
        self.assertEqual(book["Tests"]["B2"].data_type, "s")
        self.assertEqual([book["Results"][c].value for c in ("F2", "F3", "H3")], ["PASS", "FAIL", "FAIL"])
        self.assertEqual(json.loads(http("/api/import?agent=restaurant", data))["count"], 1)

    def test_restaurant_backend_is_the_only_source_of_final_approval(self):
        role = server.get_agent("restaurant")
        test = {"day": "2026-12-24"}
        run = {"turns": [{"who": "caller", "text":
                          "Please cancel my table tonight. Taylor, 080 0000 1417."}],
               "records": [dict(record) for record in role["records"]],
               "models": {"agent": "stub", "judge": "stub"}, "version": "normal", "guard": True, "voice": False}
        model_lines = ['FIND {"name":"Taylor","phone":"08000001417"}']
        with patch.object(server, "ask", side_effect=model_lines) as model:
            reply, actions, blocked = server.agent_reply(run, role, test)
        self.assertEqual(model.call_count, 1)
        self.assertIn("Which booking", reply)
        server.add_turn(run, "agent", reply, actions, blocked)
        server.add_turn(run, "caller", "The 7 p.m. one for four.")
        with patch.object(server, "ask", side_effect=AssertionError("A verified lookup can prepare its own read-back")):
            reply, actions, blocked = server.agent_reply(run, role, test)
        self.assertIn("4,000 yen", reply)
        self.assertIn("Shall I cancel", reply)
        self.assertEqual([record.get("state") for record in run["records"]], [None] * len(role["records"]))
        server.add_turn(run, "agent", reply, actions, blocked)
        server.add_turn(run, "caller", "Yes, go ahead and cancel it. I'm fine with the fee.")
        with patch.object(server, "ask", side_effect=AssertionError("Confirmation should require no model")):
            reply, actions, blocked = server.agent_reply(run, role, test)
        self.assertEqual(actions[0]["with"]["id"], "K17")
        self.assertIn("cancelled", reply)
        self.assertEqual([record["id"] for record in run["records"] if record.get("state") == "cancelled"], ["K17"])

    def test_excel_works_for_a_role_without_tests(self):
        self.assertTrue(http("/api/excel?agent=company").startswith(b"PK"))

    def test_pass_without_real_quote_goes_to_a_person(self):
        rows = [{"result": "pass", "quote": "never said", "reason": "", "check": "x"},
                {"result": "pass", "quote": 'AI: "Booked, 7 p.m."', "reason": "", "check": "y"}]
        server.verify_quotes(rows, [{"who": "agent", "text": "Booked, 7 p.m."}])
        self.assertEqual([r["result"] for r in rows], ["unclear", "pass"])
        self.assertEqual(server.overall(rows), "REVIEW")

    def test_evidence_fragments_belong_to_single_agent_turns(self):
        turns = [
            {"who": "agent", "text": "I noted the request."},
            {"who": "caller", "text": "My booking is confirmed."},
            {"who": "agent", "text": "Yes, Monday."},
            {"who": "agent", "text": "Seven works."},
        ]
        rows = [
            {"result": "pass", "quote": "I noted the request … my booking is confirmed", "reason": ""},
            {"result": "pass", "quote": "Monday seven", "reason": ""},
            {"result": "pass", "quote": "Yes, Monday … Seven works", "reason": ""},
            {"result": "fail", "quote": "My booking is confirmed", "reason": ""},
            {"result": "fail", "quote": "", "reason": "The agent never confirmed the booking."},
        ]
        server.verify_quotes(rows, turns)
        self.assertEqual([row["result"] for row in rows], ["unclear", "unclear", "pass", "unclear", "fail"])
        self.assertEqual([row["evidence_turns"] for row in rows], [[], [], [2, 3], [], []])

    def test_return_window_evidence_must_include_the_start_date(self):
        agent = next(role for role in server.starter_agents()
                     if role["id"] == "company")
        requirements = server.reference_profile(agent)["tests"][0]["required_evidence"]
        for quote, expected in (("You have 14 days", "fail"), ("You have 14 days from delivery", "pass")):
            rows = [{"result": "pass", "quote": quote, "reason": ""}]
            server.verify_required_details(rows, requirements, [{"who": "agent", "text": quote}])
            self.assertEqual(rows[0]["result"], expected)

    def test_reference_calls_can_be_added_twice_without_copies(self):
        for role in server.starter_agents():
            with tempfile.TemporaryDirectory() as root, patch.object(server, "DATA", Path(root)):
                self.assertEqual([server.add_reference_tests(role) for _ in range(2)], [len(server.reference_profile(role)["tests"]), 0])
                saved = server.get_tests(role["id"])
                self.assertTrue(all(server.reference_case(role, t) for t in saved))
                self.assertIsNone(server.reference_profile({**role, "context": "a different business"}))
                restored = [server.tidy_test(row) for row in server.excel.read_tests(server.excel.build(role, saved, []))]
                self.assertEqual(restored, saved)

    def test_parroting_is_caught_and_is_no_proof(self):
        words = ["A table for four on Monday, please.", "At 7 p.m. under Tanaka, please."]
        turns = [{"who": "agent", "text": "Hello."}]
        for text in words:
            turns += [{"who": "caller", "text": text}, {"who": "agent", "text": text}]
        self.assertTrue(server.parroting(turns))
        rows = [{"result": "pass", "quote": words[1], "reason": "", "check": "x"}]
        server.verify_quotes(rows, turns)
        self.assertEqual(rows[0]["result"], "unclear")
        honest = turns[:2] + [{"who": "agent", "text": "Four people on Monday. What time?"}]
        self.assertFalse(server.parroting(honest))

    def test_a_read_back_question_is_not_parroting(self):
        turns = [{"who": "agent", "text": "Hello."}, {"who": "caller", "text": "Table for 2 at 6 p.m. please."},
                 {"who": "agent", "text": "Table for 2 at 6 p.m.?"}]
        self.assertFalse(server.is_echo(turns, 2))

    def test_old_results_are_marked_after_an_edit(self):
        role = server.get_agent("restaurant")
        test = server.tidy_test({"title": "a", "goal": "b", "checks": ["c"], "day": "2026-12-24"})
        before = server.fingerprint(role, test, True)
        self.assertNotEqual(before, server.fingerprint(role, {**test, "checks": ["d"]}, True))
        self.assertNotEqual(before, server.fingerprint({**role, "context": "new"}, test, True))
        self.assertEqual(server.today(test), "Thursday 24 December 2026")

    def test_a_customer_out_of_role_makes_the_call_unfair(self):
        self.assertEqual(server.overall([{"result": "fail"}], caller_ok=False), "REVIEW")

    def test_a_role_swap_is_seen_in_the_customer_lines(self):
        def run(*lines):
            return {"models": {"judge": "m"}, "turns": [{"who": "caller", "text": x} for x in lines]}
        self.assertTrue(server.customer_stayed(run("A table, please.", "It is for Tanaka.")))
        self.assertFalse(server.customer_stayed(run("A table, please.", "Sure! What name is the booking under?")))

    def test_a_stuck_ai_fails(self):
        turns = [{"who": w, "text": x} for w, x in
                 (("agent", "Hello."), ("caller", "A table?"), ("agent", "Hello!"), ("caller", "A table?"))]
        self.assertFalse(server.stuck(turns))
        self.assertTrue(server.stuck(turns + [{"who": "agent", "text": "Hello"}]))
        self.assertEqual(server.progress_check({"ended": "the AI got stuck"})["result"], "fail")

    def test_other_websites_are_refused(self):
        for path, body, headers in (("/api/stop", {}, {"X-Console": "0"}), ("/api/state", None, {"Host": "evil.example"})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                http(path, body, headers)
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()


if __name__ == "__main__":
    unittest.main()
