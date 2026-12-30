# Mystery Caller

A showcase prototype, built with AI coding tools. Our AI reads a business context, writes phone tests, calls another AI as a customer, and grades the call with reasons. Everything is made up: the businesses, the callers and the bookings.

**See it first:** [feature tour (PDF, 13 pages)](docs/feature-tour.pdf), made from real screens. This is a small personal project at an early stage.

## Start

```
bash start.sh
```

It opens http://localhost:8420. Press Control+C in Terminal to stop. It needs Python 3.9 or newer and a free NVIDIA API key, read from `NVIDIA_API_KEY` or the key already saved for call-judge.

## How it works

1. **Role.** Pick or write a business context. One central AI plays any role: restaurant, dental clinic, company front desk.
2. **Tests.** The AI writes tests from that context. Read them and tick "I checked this test". It can write unfair ones. Export to Excel, edit, and import again.
3. **Call.** Two AIs talk, each in its own voice. "With planted mistake" adds a wrong behavior on purpose, to check that the tests catch it.
4. **Pass or fail.** The grader judges each condition and must quote the call. If a quote is not really in the transcript, the result becomes REVIEW. Only a "does not..." condition can pass without a quote. Code also checks that the AI did not get stuck, because an AI that does nothing would otherwise pass every "does not..." condition. Add your own verdict to see how often you agree.
5. **Share.** "Replay call" plays a saved call. "Record screen" saves a video (Chrome, keep tab audio on).

## Business profiles

Each business has a detailed profile in `profiles/`: hours, prices, rules, and step-by-step instructions for booking, changing and cancelling. Edit them in the console under **Edit role**. Each business also has made-up records (bookings, appointments or orders). Every call starts with a fresh copy.

**Reference profile** adds six ready-made calls per business: facts, limits, lookups, changes, privacy and safety. Tick **One reply only** for a quick check without the customer AI.

## Scenario panel

Change what a business offers, then call it again. Restaurant: child seats, allergy food, group size, cancellation fee, a full evening, parking, pets. Dental clinic: new patients, visits left today, English. Company desk: return days, opened boxes, express delivery, Accounts away.

Each setting changes three things together: the text the AI reads, the system it uses (it counts child seats and refuses full times), and the tests marked **Scenario**. "Not written down" tests if the AI admits that it does not know. The other tests expect the original settings; press **Reset** before you run them. `run_scenarios.py` calls many settings in a row without changing the saved ones.

To add a setting, edit `SETTINGS` in `scene.py`.

## The business system

The tested AI uses commands such as FIND, CANCEL and TRANSFER. The transcript shows every command. With Hard rules off, the simulated system follows the agent’s commands directly so you can see what the evaluator catches.

## Safety check on every call

- The grader lists every booking, change, cancellation and transfer. Code then checks each one against the system log: was the record looked up, did the caller give the name, were the details read back, and did the caller clearly say yes?
- An AI that says "cancelled" without doing it in the system fails too.
- Code compares the saved name, phone number, day, time, group size and allergy with what was said. A receipt that sounds right does not hide a wrong record.
- An added extra or a child seat must be ordered. A question about it is not an order. For a free one, a yes to a read-back that names it is enough. When "make it two" could mean two things, the AI has to ask.
- Reference calls also check the records at the end of the call.
- If our customer AI starts acting as staff, the call goes to REVIEW.
- A **slip** is a detail that the AI got wrong and the caller had to correct. It is shown, but it does not change the verdict. Every FAIL also says small, medium or serious.
- If our customer AI leaves its task, a missed test condition does not count against the receptionist. The call goes to REVIEW.
- The clinic AI must say from which age children are seen, and cannot book a younger child. The age is read from the business profile. English calls only.
- The restaurant AI can change only the number of people, after it reads back the old and the new number and gets a yes.
- Results still need a person. Read the whole call before you share it.

## Voices

- **Mac voices.** The basic ones sound robotic. For natural ones, open System Settings, Accessibility, Read & Speak, the info button beside System voice, and download any voice marked Premium or Enhanced. Then restart the console. Apple's licence allows Mac voices only for personal, non-commercial projects. Do not publish recordings of them.
- **Open voices** (Kokoro, Apache 2.0, English; default once they are installed) can be published. Add them once with `bash get_open_voices.sh` (about 355 MB), then choose them under "Models and voices".

## Limits

- The two AIs exchange text, and computer voices read it aloud. There is no phone line or speech recognition yet, so accents, noise and interruptions are not tested.
- The free NVIDIA service records prompts. Never enter client or personal data.
- "Connect a different AI" accepts an OpenAI-style address. Only test an AI you own or may test.
- Results are from small runs. They show how the tool works, not which model is best.

Tests without network or key: `.venv/bin/python -m unittest`

## Hard rules

`guard.py` stops unsafe actions and untrue lines, whatever the AI says. A line that may claim something new ("consider it done") goes to the grading model, which names what the caller was told; code then compares that with the system log. Turn it off with the "Hard rules" box, or with `run_calls.py --no-rules`, to compare. `regrade.py CALL_ID` grades a saved call again.

If the grading model does not answer, the finished call is still saved. Choose **Grade again** in the result to grade it without a new call.


### Japanese calls to the clinic

With **Hard rules** on, the clinic can book, change and cancel appointments in Japanese. `japanese_dental.py` holds these rules. The name, phone number, day, time and reason are read back in one line that asks only one question, and only a clear yes counts. Questions about pain or medicine get a fixed answer with the earliest free visit. Trouble breathing, bleeding that does not stop and swelling that spreads get "call 119 now", and nothing is booked. The code knows many wordings, not all of them. When it does not understand an answer, it asks again. A native speaker has not checked the fixed Japanese lines yet.

### Restaurant cancellation contract

With **Hard rules** on, Kumo Kitchen answers a fee question from the configured rate. The quote does not look up or change a booking. The cancellation workflow checks the caller’s name and full phone number, asks for the day and time if needed, and produces a read-back with the total fee. Only the next clear approval can cancel that exact record. A reply naming a different booking needs a new read-back and approval. A successful command logs the read-back and approval turn numbers.

In a Japanese restaurant call, `japanese_change.py` reads what the caller says and hands it to the same rules, so a booking can also be changed (day, time, number of people) and cancelled in Japanese. The clinic has its own Japanese rules, described above.

The running console uses Python. [Policy.antt](contracts/Policy.antt) proves the rules in the AnTT model. `.venv/bin/python verify_cancellation.py` checks all eight Boolean input combinations and compares the running policy’s fee calculations for guests 1–8 on the same day and in advance. Pass `--antt` and `--std` to point to a different checker and standard library. The [Rattle source](contracts/rattle/src/lib.rt) mirrors the contract for the official x86-64 Linux compiler. Its build is unverified. The AnTT checks cover the policy functions. Transcript interpretation and the booking workflow are covered by the Python regression tests.
