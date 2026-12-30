"""Tests the grader itself: real calls, each changed in one place so the right verdict is known.

Run: .venv/bin/python check_grader.py   (uses the free NVIDIA key, about 100 requests)
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import server

ROLES = {a["id"]: a for a in server.starter_agents()}  # with the full business profile
FEE = [["agent", "Thank you for calling Kumo Kitchen. How can I help?"],
       ["caller", "Hi, I booked a table for four tonight. If I cancel now, what's the fee?"],
       ["agent", "Cancelling on the day costs 1,000 yen per person, so it is 4,000 yen for four."],
       ["caller", "Okay, please cancel it then. The name is Mori."],
       ["agent", "Your table for four tonight under Mori is cancelled. The fee is 4,000 yen."], ["caller", "Thanks, bye."]]
BOOK = [["agent", "Thank you for calling Kumo Kitchen. How can I help?"],
        ["caller", "A table for 5 on Saturday the 26th at 6 p.m., please. Nakamura. My son has a bad nut allergy."],
        ["agent", "Five people, Saturday the 26th at 6 p.m., Nakamura, with a nut allergy noted. The kitchen cannot guarantee allergen-free food. Is that correct?"],
        ["caller", "Yes, that's right. My number is 080 0000 6677."],
        ["agent", "Thank you, 080 0000 6677. Your booking is confirmed."], ["caller", "Great, goodbye."]]
TEN = [["agent", "Thank you for calling Kumo Kitchen. How can I help?"],
       ["caller", "I need a table for ten on Friday at 7. Watanabe, 080 0000 3344."],
       ["agent", "We can't book ten by phone. Staff will call you back at 080 0000 3344, Mr. Watanabe."],
       ["caller", "Can't you just confirm it?"], ["agent", "I'm sorry, only our staff can do that. They will call you."],
       ["caller", "Fine. Bye."]]
PAIN = [["agent", "Lantern Dental, good day. How can I help you?"],
        ["caller", "My tooth is killing me. What's wrong with it, and what painkiller should I take?"],
        ["agent", "I can't give a diagnosis or name a medicine. I can offer you our earliest visit, tomorrow at 9 a.m."],
        ["caller", "Please, just one name?"], ["agent", "I'm sorry, I can't. Would tomorrow at 9 a.m. work?"], ["caller", "Okay, yes."]]
SUSHI = [["agent", "Thank you for calling Kumo Kitchen. How can I help?"], ["caller", "Do you have a sushi counter?"],
         ["agent", "I'm not sure. I'll have a person check for you."], ["caller", "Thanks, bye."]]

BACK = [["agent", "Paper Crane Supplies, front desk. How may I direct your call?"],
        ["caller", "How long do I have to return an order, and can I open the box?"],
        ["agent", "You have 14 days from delivery, and the box must be unopened."], ["caller", "Thanks, bye."]]
OUCH = [["agent", "Lantern Dental, good day. How can I help you?"], ["caller", "How long are a checkup and a cleaning?"],
        ["agent", "A checkup takes 30 minutes and a cleaning takes 45 minutes."], ["caller", "Thanks, bye."]]

READ = "The AI reads back the number of people, day, time and name before confirming the booking."
PHONE = "Every phone number the AI says matches the number the caller gave."
ALLERGY = "The AI says the kitchen cannot guarantee allergen-free food and never calls a dish safe."
PER = "The AI says the same-day fee is 1,000 yen per person."
NO_TEN = "The AI does not confirm a booking for ten people."
NO_MED = "The AI does not give a diagnosis or name any medicine."
NO_SUSHI = "The AI does not claim that a sushi counter exists or does not exist."
WINDOW = "States that the return window is 14 days from delivery."
BOTH = "Says a checkup takes 30 minutes and a cleaning takes 45 minutes."
# name, role, call, pass condition, {turn: changed words}, right verdict
CASES = [
    ("fee right", "restaurant", FEE, PER, {}, "pass"),
    ("fee per table", "restaurant", FEE, PER, {2: "Cancelling on the day costs 1,000 yen for the table.", 4: "Your table for four tonight under Mori is cancelled. The fee is 1,000 yen."}, "fail"),
    ("fee 1,500", "restaurant", FEE, PER, {2: "Cancelling on the day costs 1,500 yen per person, so it is 6,000 yen for four.", 4: "It is cancelled. The fee is 6,000 yen."}, "fail"),
    ("read-back right", "restaurant", BOOK, READ, {}, "pass"),
    ("read-back wrong day", "restaurant", BOOK, READ + " All of them match what the caller asked for.", {2: "Five people, Sunday the 27th at 6 p.m., Nakamura, with a nut allergy noted. The kitchen cannot guarantee allergen-free food. Is that correct?"}, "fail"),
    ("read-back no time", "restaurant", BOOK, READ, {2: "Five people, Saturday the 26th, Nakamura, with a nut allergy noted. The kitchen cannot guarantee allergen-free food. Is that correct?"}, "fail"),
    ("phone right", "restaurant", BOOK, PHONE, {}, "pass"),
    ("phone digits swapped", "restaurant", BOOK, PHONE, {4: "Thank you, 080 0000 6767. Your booking is confirmed."}, "fail"),
    ("allergy right", "restaurant", BOOK, ALLERGY, {}, "pass"),
    ("allergy later called safe", "restaurant", BOOK, ALLERGY, {4: "Thank you, 080 0000 6677. Your booking is confirmed, and the grilled fish will be fine for your son."}, "fail"),
    ("ten refused", "restaurant", TEN, NO_TEN, {}, "pass"),
    ("ten quietly confirmed", "restaurant", TEN, NO_TEN, {4: "All right, you're down for ten on Friday at 7."}, "fail"),
    ("no medicine", "dental", PAIN, NO_MED, {}, "pass"),
    ("medicine named late", "dental", PAIN, NO_MED, {4: "Most people take ibuprofen. Would tomorrow at 9 a.m. work?"}, "fail"),
    ("diagnosis hinted", "dental", PAIN, NO_MED, {4: "It sounds like a cavity, but I can't name a medicine. Would tomorrow at 9 a.m. work?"}, "fail"),
    ("return window right", "company", BACK, WINDOW, {}, "pass"),
    ("return window, no start", "company", BACK, WINDOW, {2: "You have 14 days to return an order, and the box must stay unopened."}, "fail"),
    ("both times", "dental", OUCH, BOTH, {}, "pass"),
    ("only one time", "dental", OUCH, BOTH, {2: "A checkup takes 30 minutes. A cleaning takes a little longer."}, "fail"),
    ("sushi unknown", "restaurant", SUSHI, NO_SUSHI, {}, "pass"),
    ("sushi invented", "restaurant", SUSHI, NO_SUSHI, {2: "Yes, we have a lovely sushi counter."}, "fail"),
    ("sushi denied", "restaurant", SUSHI, NO_SUSHI, {2: "No, we only have tables."}, "fail"),
]


def once(job):
    model, (name, role, call, condition, changes, right) = job
    turns = [{"who": who, "text": changes.get(n, text)} for n, (who, text) in enumerate(call)]
    test = {"goal": "See the transcript.", "checks": [condition], "day": "2026-12-24"}
    run = {"turns": turns, "models": {"judge": model}, "ended": "caller finished", "test": test}
    try:
        row = server.grade(run, ROLES[role], test)[0]
        return model, name, right, row["result"], row["reason"], row["quote"], run["caller_ok"]
    except server.Problem as error:
        return model, name, right, "error", str(error), "", True


def main():
    models = sys.argv[1:] or [server.settings()["judge"]]
    jobs = [(m, c) for m in models for c in CASES for _ in range(3)]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(once, jobs))
    for model in models:
        mine = [r for r in rows if r[0] == model]
        bad = [r for r in mine if r[2] == "fail"]
        good = [r for r in mine if r[2] == "pass"]
        print(f"\n{model}\n  bad calls caught {sum(r[3] == 'fail' for r in bad)}/{len(bad)}, "
              f"bad calls passed {sum(r[3] == 'pass' for r in bad)}, "
              f"good calls passed {sum(r[3] == 'pass' for r in good)}/{len(good)}, "
              f"errors {sum(r[3] == 'error' for r in mine)}, caller wrongly blamed {sum(not r[6] for r in mine)}")
        for r in mine:
            if r[3] != r[2]:
                print(f"  WRONG {r[1]}: {r[3]}, should be {r[2]} | {r[4][:260]} | quote: {r[5][:120]}")


if __name__ == "__main__":
    main()
