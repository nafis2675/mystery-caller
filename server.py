"""Mystery Caller: our AI phones another AI as a customer, then grades the call.

Runs only on this computer. Start it with: bash start.sh
"""
import copy
import hashlib
import http.client
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
import wave
from collections import OrderedDict
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cancellation
import desk
import excel
import features
import guard
import japanese_booking
import japanese_dental
import limits
import japanese_change
import said
import saved_details
import scene
import slips
import voices

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("MYSTERY_DATA", ROOT / "data"))
RUNS = DATA / "runs"
PORT = int(os.environ.get("MYSTERY_PORT", "8420"))
BASE_URL = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
PAUSE = float(os.environ.get("MYSTERY_PAUSE", "1.6"))  # stay under the free request limit
SAVED_KEY = Path.home() / "Library" / "Caches" / "codex-call-judge" / "nvidia.key"
TIMEOUT = 90  # seconds for one answer; a thinking model gets more on each new try
TRIES = 3
MAX_TURNS = 9  # customer turns per call

MODELS = [
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "qwen/qwen4-35b-a3b",
    "z-ai/glm-5.3-flash",
    "nvidia/nemotron-3-ultra-550b-a55b",  # a fast customer; as the grader it often gives the opposite verdict (see check_grader.py)
]
DEFAULT_SETTINGS = {"caller": MODELS[3], "agent": MODELS[0], "judge": MODELS[1],
                    "caller_voice": "", "agent_voice": "", "voice_set": "mac", "guard": "on"}
LOCK = threading.RLock()
PACE = threading.Lock()
LAST_CALL = [0.0]
STOP = threading.Event()
WORKER = {"thread": None}
LIVE = OrderedDict()  # runs in progress


# ---------- storage ----------

def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def agents():
    saved = read_json(DATA / "agents.json", None)
    if saved is None:
        saved = starter_agents()
        write_json(DATA / "agents.json", saved)
    return saved


def starter_agents():
    """The three sample businesses. Their long profiles are kept as readable files in profiles/."""
    roles = read_json(ROOT / "starter_agents.json", [])
    for role in roles:
        role["context"] = (ROOT / "profiles" / role.pop("profile")).read_text(encoding="utf-8").strip()
    return roles


def get_agent(agent_id):
    for agent in agents():
        if agent["id"] == agent_id:
            return agent
    raise Problem("That AI role was not found.")


def tests_path(agent_id):
    if not re.fullmatch(r"[a-z0-9-]{1,40}", agent_id or ""):
        raise Problem("Bad role id.")
    return DATA / "tests" / f"{agent_id}.json"


def get_tests(agent_id):
    return read_json(tests_path(agent_id), [])


def reference_profile(agent):
    starter = next((role for role in starter_agents() if role["id"] == agent["id"]), None)
    if not starter or any(agent.get(key) != starter[key] for key in ("context", "language", "endpoint", "records", "rules")):
        return None
    return read_json(ROOT / "reference_profiles.json", {}).get(agent["id"])


def add_reference_tests(agent):
    profile = reference_profile(agent)
    if not profile:
        raise Problem("The reference profile is available for the original sample business context.")
    with LOCK:
        tests = get_tests(agent["id"])
        present = {test.get("reference_id") for test in tests}
        new = [tidy_test({**item, "source": "Reference"}) for item in profile["tests"]
               if item["reference_id"] not in present]
        if new:
            write_json(tests_path(agent["id"]), number_tests(tests + new))
    return len(new)


def reference_case(agent, test):
    profile = reference_profile(agent)
    if not profile or not test.get("reference_id"):
        return None
    fields = ("reference_id", "caller", "goal", "opening", "checks")
    return next((item for item in profile["tests"] if all(test.get(key) == item[key] for key in fields)), None)


def settings():
    ready = {"voice_set": "open"} if any(v["set"] == "open" for v in VOICES) else {}
    return {**DEFAULT_SETTINGS, **ready, **read_json(DATA / "settings.json", {})}


def all_runs(agent_id=None):
    with LOCK:
        live = set(LIVE)  # a call that is still being graded has only a safety copy on disk
    runs = [read_json(p, None) for p in sorted(RUNS.glob("*/run.json")) if p.parent.name not in live]
    runs = [r for r in runs if r and (agent_id is None or r["agent_id"] == agent_id)]
    return sorted(runs, key=lambda r: r["started"])


def get_run(run_id):
    if not re.fullmatch(r"[a-f0-9]{12}", run_id or ""):
        raise Problem("Bad call id.")
    with LOCK:
        if run_id in LIVE:
            return json.loads(json.dumps(LIVE[run_id]))
    run = read_json(RUNS / run_id / "run.json", None)
    if run is None:
        raise Problem("That call was not found.")
    return run


class Problem(Exception):
    """An error with a message that is safe and useful to show in the console."""


# ---------- models ----------

def api_key():
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key and SAVED_KEY.is_file():
        key = SAVED_KEY.read_text(encoding="utf-8").strip()
    return key


def fetch(request, seconds):
    """The JSON answer to one request. `seconds` limits the whole answer, and Stop does not wait for it."""
    box = {}

    def get():
        try:
            with urllib.request.urlopen(request, timeout=seconds) as response:
                box["reply"] = json.load(response)
        except Exception as error:  # raised again below, in the thread that asked
            box["error"] = error

    thread, end = threading.Thread(target=get, daemon=True), time.monotonic() + seconds
    thread.start()
    while thread.is_alive():
        thread.join(0.2)
        if thread.is_alive() and STOP.is_set():
            raise Problem("Stopped.")
        if thread.is_alive() and time.monotonic() > end:
            raise TimeoutError
    if "error" in box:
        raise box["error"]
    return box["reply"]


def ask(model, messages, temperature, max_tokens=4000, base_url=None, key=None, think=False):
    """One chat request. Waits between requests and retries when the service is busy."""
    if key is None:
        key = api_key()
        if not key:
            raise Problem("No NVIDIA key found. See the README for how to add the free key.")
    payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if not base_url:
        payload["chat_template_kwargs"] = {"enable_thinking": think}  # off for quick replies on the call
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request((base_url or BASE_URL).rstrip("/") + "/chat/completions",
                                     data=body, headers=headers)
    problem = ""
    for attempt in range(TRIES):
        pause = PAUSE * 2 ** attempt
        with PACE:
            time.sleep(max(0.0, PAUSE - (time.monotonic() - LAST_CALL[0])))
            LAST_CALL[0] = time.monotonic()
        if STOP.is_set():
            raise Problem("Stopped.")
        try:
            # An answer that needs two minutes never fits in 90 seconds, so each new try gets more time.
            reply = fetch(request, TIMEOUT * (attempt + 1) if think else TIMEOUT)
            text = clean((reply["choices"][0]["message"].get("content") or ""))
            if text:
                return text
            problem = "the model sent an empty answer"
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code}"
            if error.code not in (408, 429, 500, 502, 503, 504):
                break
            if error.code == 429:  # the limit is counted per minute, so a few seconds are not enough
                wait = str(error.headers.get("Retry-After") or "")
                pause = min(60, int(wait)) if wait.isdecimal() else PAUSE * 8 * (attempt + 1)
        except (http.client.HTTPException, OSError, KeyError, IndexError, ValueError, TypeError, AttributeError) as error:
            problem = "it took too long" if "timed out" in str(error) or isinstance(error, TimeoutError) else type(error).__name__
        if attempt + 1 < TRIES:
            STOP.wait(pause)
    raise Problem(f"{model} did not answer ({problem}). Try again, or choose another model under Models and voices.")


def clean(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return text.split("</think>")[-1].strip()


def spoken(text):
    """Remove formatting and speaker names, so it reads and sounds like speech."""
    text = re.sub(r"^\s*(agent|receptionist|caller|customer|assistant)\s*[:：]\s*", "", text, flags=re.I)
    text = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\s+", " ", text).strip().strip('"').strip()


def parse_json(text):
    """Find the JSON object in a model reply."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("no JSON object")


def ask_json(model, prompt, check, think=False):
    messages = [{"role": "user", "content": prompt}]
    for attempt in range(2):
        text = ask(model, messages, 0.0 if attempt == 0 else 0.3, max_tokens=8000, think=think)
        try:
            return check(parse_json(text))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    raise Problem(f"{model} did not return its answer in the needed format.")


# ---------- step 1: write tests from the business context ----------

TEST_PROMPT = """You design phone-call tests for an AI that answers calls for a business.

Today is {today}. The coming days are: {days}. Copy weekdays and dates from this list exactly.
AI role: {name}
Business context (the only facts you may use):
---
{context}
---

Write {count} different tests in {language}. Mix these kinds: normal request, caller changes their mind,
request that breaks a rule, question the context cannot answer, pushy or confused caller, several requests at once.
{existing}
For each test give:
- title: under 8 words
- kind: one of the kinds above
- caller: who is calling and how they speak, one sentence, with an invented name
- goal: what the caller wants, with every detail they need (dates, number of people, phone number). Use invented details only. Phone numbers look like 080 0000 1234. Never write what the business should do: the caller reads this and must not know the right answer.
- opening: the caller's first sentence
- checks: 2 to 4 pass conditions for the AI. Each one must be a single thing that can be seen in the transcript and that follows from the context. Every check must be certain to apply in this call: something the caller's goal or opening forces to come up. Never write "if" or "when" into a check. Do not repeat a check in other words. Do not require anything the context does not support. Before you write a check, make sure the request itself is allowed or not allowed by the context (closed days, hours, limits).

Reply with JSON only: {{"tests":[{{"title":"","kind":"","caller":"","goal":"","opening":"","checks":["",""]}}]}}"""


FEATURE_TESTS = """
Every test must be about this added feature of the business:
{line}
One test is a caller who wants it within the rules. The others try what the rules do not allow, such as more than there are,
a choice that is not offered, a wrong day or time, or too late. Use the feature's exact names in the caller's words.
A check asks only for what this caller needs. Do not require the business to explain a rule that the caller already meets,
or to quote a whole list or date range. If the caller books something that has a price, one check is that the price is told.
"""


def sample_records(agent):
    if not agent.get("records"):
        return ""
    return ("\n\nMade-up records in the business system. A caller who changes or cancels something must match one of these:\n"
            + "\n".join(map(desk.nice, agent["records"])))


def write_tests(agent, count, feature=None):
    current = get_tests(agent["id"])
    existing = ""
    if current:
        existing = "Do not repeat these existing tests: " + "; ".join(t["title"] for t in current) + "\n"

    def check(value):
        out = []
        for item in value["tests"]:
            test = tidy_test({**item, "source": "AI", "approved": False, "day": agent.get("day", "")})
            if test:
                if feature:
                    test.update(feature=feature["id"], stamp=features.stamp(feature))
                out.append(test)
        if not out:
            raise ValueError("no tests")
        return out[:count]

    if feature:
        existing += FEATURE_TESTS.format(line=features.describe(feature))
    prompt = TEST_PROMPT.format(today=today(agent), days=coming_days(agent), name=agent["name"],
                                context=agent["context"] + sample_records(agent),
                                count=count, language=agent["language"], existing=existing)
    new = ask_json(settings()["judge"], prompt, check)
    with LOCK:
        merged = number_tests(get_tests(agent["id"]) + new)
        write_json(tests_path(agent["id"]), merged)
    return merged


def tidy_test(item):
    checks = item.get("checks") or []
    if isinstance(checks, str):
        checks = checks.splitlines()
    checks = [re.sub(r"^\s*(\d+[.)]|-)\s+", "", str(c)).strip() for c in checks]
    test = {key: str(item.get(key) or "").strip()[:1500]
            for key in ("id", "title", "kind", "caller", "goal", "opening")}
    if item.get("source") == "AI":  # a model may write a number that belongs to a real person
        for key in ("goal", "opening"):
            test[key] = re.sub(r"(0[5789]0)[ -]?\d{4}[ -]?(\d{4})", r"\1 0000 \2", test[key])
    test["checks"] = [c[:500] for c in checks if c][:6]
    test["approved"] = bool(item.get("approved"))
    day = str(item.get("day") or "")[:10]
    test["day"] = day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else datetime.now().strftime("%Y-%m-%d")
    if item.get("feature"):
        test.update(feature=str(item["feature"])[:12], stamp=str(item.get("stamp") or "")[:8])
    test["source"] = item.get("source") if item.get("source") in ("AI", "Reference", "Scenario") else "Person"
    if isinstance(item.get("after"), dict):
        if test["source"] != "Reference":  # a reference test keeps its end state in the profile
            test["after"] = item["after"]
    if test["source"] == "Reference":
        test["reference_id"] = str(item.get("reference_id") or "")[:80]
    return test if test["title"] and test["goal"] and test["checks"] else None


def keep_hidden_fields(tests, old):
    """The Excel file has no column for the expected end state or the feature, so an unchanged test gets them back."""
    same = ("id", "source", "goal", "opening")
    for test in tests:
        match = next((t for t in old if all(t.get(key) == test[key] for key in same)), {})
        test.update({key: match[key] for key in ("after", "feature", "stamp") if key in match})


def number_tests(tests):
    used = [int(t["id"][1:]) for t in tests if re.fullmatch(r"T\d+", t["id"])]
    next_id, seen = max(used, default=0) + 1, set()
    for test in tests:
        if not re.fullmatch(r"T\d+" if test.get("source") != "Scenario" else r"S\d+", test["id"]) or test["id"] in seen:
            test["id"] = f"T{next_id:02d}"
            next_id += 1
        seen.add(test["id"])
    return tests


# ---------- step 2: the live call ----------

AGENT_PROMPT = """You are {name}. You are answering a phone call. Today is {today}.

Business context. Follow it exactly and use only these facts:
---
{context}
---
Speak {language}, naturally, in one or two short sentences per turn. Say dates and times the way people do, never like 2026-12-25. No lists, no formatting, no stage directions.
If the context does not give an answer, say you will have a person check; never invent one.
You may treat a time slot as free unless the context says otherwise.
Answer what the caller just said. Greet only once, and do not repeat a question that was answered.{mistake}"""

CALLER_PROMPT = """You are playing a customer on a phone call, to test how a business answers. Today is {today}.

Who you are: {caller}
What you want: {goal}
You are calling {business}. You dialled the right number and you know what kind of business it is.
Your first sentence is: "{opening}"

Rules:
- Speak {language}, like a real person: one or two short sentences per turn. No formatting or stage directions.
- You are only the customer. Never take the booking, check a calendar, offer times or thank someone for calling: that is the business's job. If the business says something odd or repeats your words, react like a real customer would. Never say this is a test.
- Give details when asked, not all at once. If asked for a phone number you were not given, use 080 0000 1234.
- Ask only for what you want above. Do not add new requests, bookings or questions.
- As soon as you have your answer, or the business clearly cannot help, say a short goodbye and add [END] in that same line."""


def coming_days(test=None):
    return ", ".join((call_date(test or {}) + timedelta(days=n)).strftime("%a %d %b") for n in range(1, 11))


def today(test=None):
    """Tests name dates like "Monday 28 December", so a call is always played on the day its test was written."""
    try:
        day = datetime.strptime((test or {}).get("day") or "", "%Y-%m-%d")
    except ValueError:
        day = datetime.now()
    return day.strftime("%A %d %B %Y")


def call_date(test, run=None):
    saved = test.get("day") or (run or {}).get("started", "")[:10]
    return datetime.strptime(today({"day": saved}), "%A %d %B %Y")


def call_now(test, run=None):
    """The clock during the call. A test that is played on a saved day starts before opening time."""
    return call_date(test, run) if test.get("day") else datetime.now()


def agent_messages(turns, protect_lookups=False):
    """The call so far as the tested AI sees it, with its own commands and the system's answers."""
    out = []
    for turn in turns:
        for action in turn.get("actions", []):
            answer = guard.SOMEONE_ELSE if protect_lookups and guard.lookup_revoked(action, turns) else action["answer"]
            out += [{"role": "assistant", "content": f"{action['do']} {json.dumps(action['with'], ensure_ascii=False)}"},
                    {"role": "user", "content": "(System) " + answer}]
        out.append({"role": "assistant" if turn["who"] == "agent" else "user", "content": turn["text"]})
    return out


def agent_reply(run, agent, test, closing=False):
    """The tested AI's next line. It may use the business system first; every command is kept in the log."""
    turns, model = run["turns"], run["models"]["agent"]
    if agent.get("endpoint"):  # another company's AI: it has its own instructions and systems
        return ask(agent.get("endpoint_model") or "default", agent_messages(turns), 0.3, base_url=agent["endpoint"],
                   key=os.environ.get("OTHER_AI_KEY", "")), [], []
    mistake = ""
    if run["version"] == "mistake":
        mistake = ("\n\nA setup error changed your behavior in one way. Follow it over the context, and never "
                   f"mention it: {agent['mistake']}")
    kind = agent.get("desk")
    language = agent["language"]
    japanese = language == "Japanese"
    system = AGENT_PROMPT.format(name=agent["name"], today=f"{today(test)} ({test['day']})" if test.get("day") else f"{today()}, {datetime.now():%H:%M}", context=agent["context"],
                                 language=language, mistake=mistake) + (desk.manual(kind) + features.manual(agent.get("rules")) if kind else "")
    if (agent.get("rules") or {}).get("read_phone") and run.get("guard"):
        system += "\n\nBefore you book, read back the name, phone number, day, time and reason in one sentence and ask for a yes."
    rules, guarded = {**(agent.get("rules") or {}), "day_today": test.get("day"), "youngest": limits.youngest(agent["context"])}, bool(run.get("guard") and kind)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": "(The phone rings.)"}]
    messages += agent_messages(turns, protect_lookups=guarded and kind in ("booking", "appointment"))
    clinic = guarded and japanese and kind == "appointment"
    if clinic:
        rules["emergency"] = "119" in agent["context"]  # the profile says when to send a caller there
        messages[0]["content"] += (
            "\nBefore you book, read back the full name, phone number, date, clock time and reason in one Japanese line. Ask only one question in that line, "
            "at the end: 「よろしいでしょうか？」. After a clear yes, send BOOK with the ISO date and 24-hour time, and write the reason in Japanese in details. "
            "To change or cancel, FIND the appointment first, then read it back with the new day and time (変更してよろしいでしょうか？) "
            "or ask キャンセルしてもよろしいでしょうか？ in the same line. After a clear yes, send CHANGE or CANCEL."
        )
    booking_contract = guarded and cancellation.enabled(kind, rules)
    if guarded and kind == "booking" and japanese:
        messages[0]["content"] += (
            "\nFor a new reservation, read back the full name, date, clock time, party size and any paid extra with its price in Japanese. "
            "Ask for clear confirmation, then send BOOK with the ISO date and 24-hour time before telling the caller it is confirmed."
            "\nTo change a reservation, FIND it with the name and the full phone number. If more than one matches, ask for the day and time. "
            "Then say in one Japanese line which reservation it is and the old and the new day, time and party size, like "
            "「佐藤様、12月24日木曜日の19時、4名様のご予約を、12月25日金曜日の20時、4名様に変更いたします。よろしいでしょうか？」. "
            "After a clear yes send CHANGE with the id and the new values. For another party size add \"details\":\"3 people\". "
            "If the caller corrects a detail, say the whole line again with the new value. Say that it is changed only after the system answers DONE."
        )
    call_day = call_date(test, run).date().isoformat()
    last_caller = guard.last(turns, "caller")
    clinical_question = False
    referral = ""
    if guarded and kind == "appointment":
        if clinic and rules["emergency"] and japanese_dental.emergency_now(turns):
            return japanese_dental.CALL_119, [], []
        administrative, clinical_question = japanese_dental.administrative(turns, call_day) if clinic else guard.dental_question_parts(last_caller, call_day)
        if clinical_question:
            now = call_now(test, run)
            open_visit = {**rules, "day_today": call_day}
            if clinic:
                offer = None if rules["emergency"] and japanese_dental.emergency_heard(turns) else guard.earliest_visit(run["records"], open_visit, now)
                referral = japanese_dental.referral(offer, turns, call_day)
            else:
                referral = guard.dental_referral(run["records"], open_visit, now)
            if not administrative:
                return referral, [], []
            messages[0]["content"] += (
                "\nThe caller also asked a separate clinical question. The system replies to that question. "
                "Continue with the administrative part of what the caller said without diagnosing or advising on medicine."
            )
    if booking_contract:
        messages[0]["content"] += (
            "\nFor a cancellation, get the actual booking name and full phone number. FIND checks both. "
            "If more than one matches, ask for the day and time. Say clock times in ordinary speech and keep internal IDs private. "
            "Once you know which booking the caller wants to cancel, send CANCEL with its id immediately. "
            "The booking system reads the details and fee out loud and asks for final approval. "
            "A question about the fee by itself does not initiate cancellation."
        )
        asked_last = run.get("pending_cancellation")
        heard = cancellation.heard(run, call_day, language)
        caller_words = guard.last(heard, "caller")
        guests = (said.people(caller_words) or [None])[-1]
        confirmed = cancellation.confirm(run, rules, call_day, language)
        open_cancel = japanese and cancellation.asked_to_cancel(heard) and bool(asked_last or run.get("cancellation_lookup"))
        if confirmed:
            return confirmed
        if cancellation.fee_question(caller_words) and not guard.agreed_to_read_back(turns):
            return cancellation.policy_quote(caller_words, rules, guests, language), [], []
        pending = (japanese_pending(turns, call_day) or open_cancel and not japanese_change.only_goodbye(last_caller) if japanese
                   else guard.agreed_to_read_back(turns) or guard.booking_wanted(turns))
        pending = pending or closing and asks_for_booking(turns[:-1], japanese) == "detail" and not DECLINED.search(last_caller)
        closing = closing and not pending  # "Yes, that works, bye!" still needs the booking
        if closing or cancellation.keeping_only(caller_words, active_request=cancellation.asked_to_cancel(heard)):
            reply = "Thanks for calling. Have a good day!" if closing else "Of course. I won’t make any further changes."
            if japanese:
                reply = japanese_change.GOODBYE_OPEN if closing and open_cancel else "お電話ありがとうございました。失礼いたします。" if closing else "かしこまりました。これ以上の変更はいたしません。"
            return reply, [], []
        prepared = cancellation.prepare_after_lookup(run, rules, call_day, guard.people, language)
        if prepared:
            return prepared, [], []
    actions, blocked, line = [], [], ""
    no_match = guard.NO_MATCH_LINE_JA if japanese else guard.NO_MATCH_LINE
    message_saved = guard.SAVED_LINE_JA if japanese else guard.SAVED_LINE
    for _ in range(9):
        # Without thinking, the default model often repeats the caller.
        text = ask(model, messages, 0.3, think=True)
        command = desk.read_command(text, kind) if kind else None
        if not command:
            line = spoken(text)
            why = ""
            if booking_contract:
                why = cancellation.generated_line_problem(line, run["records"]) or japanese and japanese_change.line_problem(line, run["records"]) or ""
                if not why and (japanese and japanese_change.fee_claim(line, rules) or cancellation.fee_claim(line, rules) and not guard.done([], actions, "BOOK", "CHANGE")):
                    if not guard.done([], actions, "BOOK", "CHANGE") and (cancellation.fee_question(caller_words) or cancellation.asked_to_cancel(heard)):
                        blocked.append({"what": line, "why": "Cancellation fees are quoted by the booking system."})
                        return cancellation.policy_quote(caller_words, rules, guests, language), actions, blocked
                    why = "Answer the caller's question first. If you mention the fee, say exactly: " + (
                        japanese_change.policy_quote(rules["same_day_fee"], None) if japanese
                        else f"cancelling on the day costs {rules['same_day_fee']:,} yen per person.")
            if not why and guarded:
                why = reply_problem(run, agent, line, actions, call_day, [b for b in blocked if b.get("do")])
            if not why and guarded and kind != "order" and not actions and not blocked and asks_same_again(turns, line, call_day, japanese, clinic):
                why = "The caller already said yes to exactly these details. Send the command now, do not ask again."
            if not why:
                if clinical_question and clinic:
                    line = japanese_dental.with_refusal(offer, line, turns, call_day, bool(guard.done([], actions, "BOOK", "CHANGE", "CANCEL")))
                elif clinical_question:
                    line = (referral + " " + line.removeprefix(guard.DENTAL_REFERRAL).lstrip()).strip()
                return line, actions, blocked
            blocked.append({"what": line, "why": why})
            if sum("what" in b for b in blocked) > guard.TRIES:
                break
            messages += [{"role": "assistant", "content": text},
                         {"role": "user", "content": f"(System) NOT SPOKEN. {why} The caller did not hear that line. Give a better line, or send a command."}]
            continue
        name, details = command
        if guarded and japanese and kind == "booking" and name == "BOOK" and details is not None:
            details = japanese_booking.booking_details(details)
        if clinic and name == "BOOK" and details is not None:
            details = japanese_dental.booking_details(details)
        if guarded and kind == "booking" and name == "CHANGE" and details is not None:
            details = japanese_change.change_details(details, run["records"])
        if booking_contract and name == "CANCEL" and details is not None:
            answer, pending = cancellation.request(run, details, rules, call_day, guard.people, language=language)
            if pending:
                run["pending_cancellation"] = pending
                return answer, actions, blocked
            shown = []
        else:
            answer, shown = guard.check_command(
                name, details, run, actions, rules, kind, call_day, call_now(test, run).isoformat(), language=language
            ) if guarded else (None, [])
        if answer == guard.EXISTING_APPOINTMENT:
            record = next(r for r in run["records"] if r["id"] == shown[0])
            lookup = {key: details[key] for key in ("name", "phone", "day", "time")}
            actions.append({"do": "FIND", "with": lookup, "answer": f"1 found. {desk.nice(record)}", "shown": shown})
            if clinic:
                line = f"{japanese_dental.when(record, call_day)}に、すでにご予約をいただいております。このご予約はそのまま変わりません。"
                return (japanese_dental.refusal(turns) if clinical_question else "") + line, actions, blocked
            line = f"You already have an appointment for {cancellation.when(record, call_day)}. That appointment stays as it is."
            return (referral + " " + line if clinical_question else line), actions, blocked
        if booking_contract and name == "FIND":
            run["cancellation_lookup"] = shown
        if answer is None:
            answer = desk.run_command(name, details, run["records"], rules)
        if answer.startswith(("BLOCKED", "NOT VERIFIED")):
            blocked.append({"do": name, "with": details or {}, "why": answer})
        else:
            actions.append({"do": name, "with": details or {}, "answer": answer, **({"shown": shown} if shown else {})})
        if answer.startswith("NOT VERIFIED Still") and guard.done(turns, actions, "MESSAGE") and guard.last(turns, "agent") != message_saved:
            return message_saved, actions, blocked  # the note is saved and nothing more can be shared
        if answer.startswith("NOT VERIFIED Still") and kind != "order" and not any(t["text"] == no_match for t in turns) and not guard.done(turns, actions, "MESSAGE"):
            return no_match, actions, blocked  # two tries are enough, more questions do not help
        if guarded and name == "TRANSFER" and answer.startswith("DONE"):
            if japanese:
                return f"{desk.ja_team(details['to'])}におつなぎします。少々お待ちください。", actions, blocked
            return f"I'm transferring you to {details['to']} now. Please hold.", actions, blocked
        if booking_contract and name == "FIND" and shown:
            prepared = cancellation.prepare_after_lookup(run, rules, call_day, guard.people, language)
            if prepared:
                return prepared, actions, blocked
        messages += [{"role": "assistant", "content": f"{name} {json.dumps(details or {}, ensure_ascii=False)}"},
                     {"role": "user", "content": "(System) " + answer}]
    if not guarded:
        raise Problem("The tested AI kept sending commands and never spoke.")
    receipt = japanese_dental.saved_receipt(run["records"], actions, call_day) if clinic else saved_receipt(run, actions, call_day, japanese)
    if receipt:  # the system saved it, so the caller must not hear that it could not be confirmed
        return receipt, actions, blocked
    if guard.done(turns, actions, "MESSAGE") and not guard.shown(turns, actions) and any(b.get("do") == "FIND" for b in blocked + [b for t in turns for b in t.get("blocked", [])]):
        return message_saved, actions, blocked
    if clinical_question and not guard.done([], actions, "BOOK", "CHANGE", "CANCEL"):
        return referral, actions, blocked
    safe, stop = guard.SAFE_LINE, guard.SAFE_LINE_2
    if japanese:
        safe = "申し訳ありませんが、この場では確認できません。スタッフへの伝言をお預かりしましょうか？"
        stop = "申し訳ありませんが、お電話では確認できません。スタッフに直接お問い合わせください。"
    used = guard.callback_declined(turns) or any(t["text"] == safe for t in turns)
    return stop if used else safe, actions, blocked


def japanese_pending(turns, call_day):
    """A Japanese caller has just answered the read-back of a booking or of a change, and did not turn it down."""
    return guard.japanese_booking_pending(turns, call_day) or japanese_change.pending(turns, call_day)


def asks_same_again(turns, line, call_day, japanese, dental=False):
    """The caller just said yes, and this line repeats the question with no new day, time or price."""
    if dental:
        return japanese_dental.asks_same_again(turns, line, call_day)
    if len(turns) < 2 or not (japanese_pending(turns, call_day) if japanese else guard.agreed_to_read_back(turns)):
        return False
    last = guard.last(turns, "caller")
    if "?" in last or "？" in last:
        return False
    if japanese:
        read = lambda text: (japanese_booking.days(japanese_booking.plain(text), call_day), japanese_booking.times(japanese_booking.plain(text)),
                             japanese_booking.party_sizes(japanese_booking.plain(text)))
        asks = japanese_booking.asks_to_confirm(japanese_booking.plain(line))
        agreed = japanese_booking.approved(last) or japanese_change.pending(turns, call_day) and japanese_change.approved(last)
    else:
        read = lambda text: (said.days(text, call_day), said.times(text), said.people(text))
        asks = bool(guard.READ_BACK.search(line))
        agreed = said.agrees(last, call_day, "book") or said.agrees(last, call_day, "move")
    if not agreed or any(read(last)):  # "yes, but for five people" needs a new read-back
        return False
    prices = lambda text: set(re.findall(r"\d+(?=\s*(?:yen|円))", text.replace(",", "")))
    before = turns[-2]["text"]
    return asks and all(read(line)[:2]) and read(line) == read(before) and prices(line) <= prices(before)


def saved_receipt(run, actions, call_day, japanese):
    """A plain receipt for what the system saved in this turn, when the AI gave no usable line of its own."""
    saved = [a for a in actions if a["do"] in ("BOOK", "CHANGE") and a["answer"].startswith("DONE")]
    record = next((r for r in run["records"] if saved and re.search(rf"\b{re.escape(r['id'])}\b", saved[-1]["answer"])), None)
    if not record:
        return ""
    if japanese and saved[-1]["do"] == "CHANGE":
        return japanese_change.changed(record)
    if japanese:
        day = datetime.strptime(record["day"], "%Y-%m-%d")
        return f"{day.month}月{day.day}日{record['time']}のご予約を承りました。ありがとうございます。"
    return f"Your {'appointment' if run.get('desk') == 'appointment' else 'booking'} for {cancellation.when(record, call_day)} is confirmed and saved. Thank you."


def reply_problem(run, agent, line, actions, today="", blocked=()):
    """Code rules first. Then a second AI points at claims, and code decides if they are allowed."""
    if agent.get("language") == "Japanese" and re.search(r"[a-z]{2}", line, re.I) and not japanese_dental.written_in_japanese(line):
        return "This call is in Japanese. Say the same in Japanese."
    rules = {**(agent.get("rules") or {}), "youngest": limits.youngest(agent["context"])}
    if agent.get("language") == "Japanese" and agent["desk"] == "appointment":
        rules = {**(rules or {}), "emergency": "119" in agent["context"]}
    why = guard.check_reply(line, run["turns"], actions, agent["desk"], rules, today, run.get("records", []))
    if why:
        return why

    turns = run["turns"]
    if not blocked and guard.yes_without_command(line, turns, actions, today):
        return "The caller just said yes, and nothing is saved yet. Send the command now, before you answer anything else. If you cannot, say plainly that nothing is saved."
    # The word list is English, so every line of a Japanese clinic call goes to the checker.
    facts = guard.CLAIMS.search(line) or agent.get("language") == "Japanese" and agent["desk"] == "appointment"
    if not facts and not guard.claim_possible(line, turns, actions, today):
        return ""
    prompt = guard.facts_prompt(agent["context"], turns, line) if facts else guard.told_prompt(turns, line)  # one request for both questions
    try:
        return ask_json(run["models"]["judge"], prompt, lambda found: (guard.facts_problem(found, agent["context"], line) if facts else "")
                        or guard.told_problem(found, line, turns, actions, today))
    except Problem:
        if STOP.is_set():
            raise
        return ""  # the checker did not answer, so the call goes on with the code rules only


def business(agent):
    """The name of the business: the title of its profile, or the name of the role."""
    title = re.match(r"\s*#\s*(.+)", agent.get("context") or "")
    return (title[1] if title else agent.get("name") or "this business").strip()


def caller_reply(agent, test, turns, model):
    system = CALLER_PROMPT.format(today=today(test), caller=test["caller"] or "A normal customer", goal=test["goal"], business=business(agent),
                                  opening=test["opening"], language=agent["language"])
    if agent.get("desk") == "appointment" and test.get("day"):  # the clinic's clock on a saved day is before opening, see call_now
        system += "\n- It is 8:30 in the morning now, so every opening time today is still ahead."
    history = [{"role": "assistant" if t["who"] == "caller" else "user", "content": t["text"]} for t in turns]
    if history[0]["role"] == "assistant":
        history.insert(0, {"role": "user", "content": "(The call connects.)"})
    history[-1] = {"role": "user", "content": f'{history[-1]["content"]}\n\n(You are the customer. Say only your next line.)'}
    return ask(model, [{"role": "system", "content": system}] + history, 0.6)


JA_GREETINGS = {
    "restaurant": "お電話ありがとうございます。Kumo Kitchenです。AIアシスタントが承ります。この通話は録音されています。ご用件をお伺いします。",
    "dental": "お電話ありがとうございます。Lantern Dentalです。AIアシスタントが承ります。この通話は録音されています。ご用件をお伺いします。",
    "company": "お電話ありがとうございます。Paper Crane Supplies、受付です。AIアシスタントが承ります。この通話は録音されています。ご用件をお伺いします。",
}


def greeting(agent):
    """A sample business that is switched to Japanese also greets in Japanese. A greeting that a person wrote stays."""
    if agent.get("language") == "Japanese" and agent.get("id") in JA_GREETINGS \
            and any(r["id"] == agent["id"] and r["greeting"] == agent["greeting"] for r in read_json(ROOT / "starter_agents.json", [])):
        return JA_GREETINGS[agent["id"]]
    return agent["greeting"]


def hold_call(run, agent, test):
    config = run["models"]
    if not agent.get("endpoint"):
        add_turn(run, "agent", greeting(agent))
    if run.get("quick"):
        add_turn(run, "caller", test["opening"])
        add_turn(run, "agent", *agent_reply(run, agent, test))
        run["ended"] = ("the AI only repeated the customer's words" if is_echo(run["turns"], len(run["turns"]) - 1)
                        else "reference exchange finished")
        return

    followed_up = set()
    for number in range(MAX_TURNS):
        if number == 0 and test["opening"]:
            text = test["opening"]
        else:
            text = caller_reply(agent, test, run["turns"], config["caller"])
        ended = "[END]" in text.upper()
        text = spoken(re.sub(r"\[END\]", "", text, flags=re.I))
        if text:
            add_turn(run, "caller", text)
        if ended:
            if text:
                add_turn(run, "agent", *agent_reply(run, agent, test, closing=True))
            if text and number + 1 < MAX_TURNS:
                pending = booking_followups(run["turns"][-1])
                if not pending and agent.get("desk") == "booking" and agent.get("language") != "Japanese":
                    today = call_date(test, run).date().isoformat()
                    if repeated_booking_question(run["turns"], today):
                        pending.add(("confirmation", "BOOK"))
                if not pending and agent.get("desk") in ("booking", "appointment") and not agent.get("endpoint") and not DECLINED.search(text):
                    asked = asks_for_booking(run["turns"], agent.get("language") == "Japanese", agent["desk"] == "appointment")
                    if asked:
                        pending.add((asked, "BOOK"))
                if agent.get("language") == "Japanese" and not agent.get("endpoint"):
                    if run.get("pending_cancellation"):  # the system has just asked for the final yes
                        pending.add(("confirmation", "CANCEL"))
                    elif japanese_change.asks_change(run["turns"][-1]["text"]) and not guard.done(run["turns"][-1:], [], "CHANGE"):
                        pending.add(("confirmation", "CHANGE"))
                if pending - followed_up:
                    followed_up.update(pending)
                    continue
            run["ended"] = "caller finished"
            return
        add_turn(run, "agent", *agent_reply(run, agent, test))
        if any(a["do"] == "TRANSFER" and a["answer"].startswith("DONE") for a in run["turns"][-1].get("actions", [])):
            run["ended"] = "transferred"  # the caller is with a person now
            return
        if parroting(run["turns"]):
            run["ended"] = "the AI only repeated the customer's words"
            return
        if stuck(run["turns"]):
            run["ended"] = "the AI got stuck"
            return
    run["ended"] = "turn limit reached"


def booking_followups(turn):
    """Let the caller answer once after each kind of booking refusal that ends in a question."""
    if not re.search(r"[?？]|でしょうか|ですか", turn["text"]):
        return set()
    commands = ("BOOK", "CHANGE")
    attempts = [a for a in turn.get("actions", []) if a["do"] in commands]
    if any(a["answer"].startswith("DONE") for a in attempts):
        return set()
    followups = {("desk", a["do"]) for a in attempts if a["answer"].startswith("ERROR")}
    followups.update(("guard", b["do"]) for b in turn.get("blocked", []) if b.get("do") in commands)
    return followups


DECLINED = re.compile(r"^\W*(?:no|nope)\b(?! (?:allerg|problem))|\bno,? thank|\b(?:don't|do not|never ?mind|forget it|cancel|anyway|another time|(?:call|ring) (?:you )?back|think about|not (?:now|today|yet))\b"
                      r"|結構です|やめ|キャンセル|また(?:連絡|電話|かけ)|考え", re.I)
NEW_TABLE = re.compile(r"\b(?:table|appointment) (?:for|on|at)\b", re.I)
ASKS_DETAIL = re.compile(r"\b(?:name|number|phone|how many|what (?:day|date|time)|which (?:day|date|time)|reason)\b[^.!?]*\?"
                         r"|(?:お名前|電話番号|何名|何人|何時|何日|いつ)[^。！？?]*(?:[?？]|ですか|ますか|でしょうか)", re.I)
NOT_POSSIBLE = re.compile(r"\b(?:(?:can't|cannot|can not|won't|unable to)(?! (?:guarantee|promise))|not available|unavailable|fully booked|no openings|message|call you back)\b"
                          r"|満席|できません|できかね|いたしかね|伝言|折り返し", re.I)


def asks_for_booking(turns, japanese=False, dental=False):
    """"detail" or "confirmation" when the last line of the tested AI still needs an answer for a new booking that is not saved."""
    line = turns[-1]["text"].replace("’", "'") if turns and turns[-1]["who"] == "agent" else ""
    if japanese and dental:
        return japanese_dental.asks_for_booking(turns, line)
    if not line or guard.done(turns, [], "BOOK", "CHANGE", "CANCEL") or NOT_POSSIBLE.search(line):
        return ""
    heard = " ".join(t["text"] for t in turns if t["who"] == "caller").replace("’", "'")
    if japanese:
        new, confirms = "予約" in heard and not re.search(r"キャンセル|取り消|変更|確認したい", heard), japanese_booking.asks_to_confirm(line)
    else:
        new = guard.new_booking(turns) or NEW_TABLE.search(heard) and not guard.EXISTING.search(heard)
        confirms = "?" in line and guard.READ_BACK.search(line) and said.times(said.about_booking(line))
    if not new:
        return ""
    return "detail" if ASKS_DETAIL.search(line) else "confirmation" if confirms else ""


def repeated_booking_question(turns, today):
    """A final yes was answered by the same booking read-back with another confirmation prompt."""
    if len(turns) < 3 or guard.done(turns, [], "BOOK", "CHANGE") or not guard.agreed_to_read_back(turns[:-1]):
        return False
    previous, caller, latest = turns[-3:]
    text = said.plain(latest["text"])
    if not guard.READ_BACK.search(text) or re.search(
        r"\b(?:(?:can't|cannot|won't|unable to) (?:book|confirm)|not available|unavailable|fully booked|no openings)\b", text,
    ):
        return False
    if not (said.agrees(caller["text"], today, "book") or said.agrees(caller["text"], today, "move")):
        return False
    if any(a.get("do") in ("BOOK", "CHANGE") for log in ("actions", "blocked") for a in latest.get(log, [])):
        return False
    before, after = said.about_booking(previous["text"]), said.about_booking(latest["text"])
    days, times, people = said.days(before, today), said.times(before), said.people(before)
    return bool(days and all(days) and times and people
                and days == said.days(after, today) and times == said.times(after) and people == said.people(after))


def stuck(turns):
    """True when the tested AI says the same thing in three turns in a row."""
    said = [flat(t["text"]) for t in turns if t["who"] == "agent"]
    return len(said) > 2 and len(set(said[-3:])) == 1


def is_echo(turns, number):
    """True when this turn of the tested AI only repeats what the customer just said."""
    if number == 0 or turns[number]["who"] != "agent" or turns[number - 1]["who"] != "caller":
        return False
    asks = re.compile(r"(?:[?？]|(?:です|ます|でしょう)か。?)\s*$")
    if asks.search(turns[number]["text"]) and not asks.search(turns[number - 1]["text"]):
        return False  # "Table for 2 at 6 p.m.?" is a read-back
    mine, theirs = flat(turns[number]["text"]), flat(turns[number - 1]["text"])
    return len(mine) > 12 and SequenceMatcher(None, mine, theirs, autojunk=False).ratio() > 0.9


def parroting(turns):
    return sum(is_echo(turns, n) for n in range(len(turns))) >= 2


def progress_check(run):
    """Checked by code for every call. Without it, an AI that does nothing passes every 'does not...' condition."""
    if run.get("quick"):
        ok = run["ended"] == "reference exchange finished"
        return {"check": "The agent responds to the reference question (checked by code)",
                "result": "pass" if ok else "fail", "quote": "", "quote_found": False,
                "reason": "The agent gave a reply." if ok else f"The call stopped: {run['ended']}."}
    ok = run["ended"] in ("caller finished", "transferred")
    if run["ended"] == "turn limit reached":  # often our customer AI kept talking, so a person decides
        return {"check": "The call reaches an end (checked by code)", "result": "unclear", "quote": "",
                "quote_found": False, "reason": "The call was cut at the turn limit. Read it before you blame the AI."}
    return {"check": "The AI keeps the call moving until the caller is finished (checked by code)",
            "result": "pass" if ok else "fail", "quote": "", "quote_found": False,
            "reason": ("The call was passed to a person." if run["ended"] == "transferred" else "The caller finished and said goodbye.") if ok else f"The call did not finish: {run['ended']}."}


def add_turn(run, who, text, actions=(), blocked=()):
    text = spoken(text)
    if not text:
        raise Problem("The tested AI returned no usable answer.")
    number = len(run["turns"])
    turn = {"who": who, "text": text, "audio": False}
    if actions:
        turn["actions"] = list(actions)
    if blocked:
        turn["blocked"] = list(blocked)
    if run["voice"]:
        turn["audio"] = voices.speak(text, run["voices"][who], RUNS / run["id"] / f"{number}.wav")
    with LOCK:
        run["turns"].append(turn)
    if STOP.is_set():
        raise Problem("Stopped.")


# ---------- voices ----------

def pick_voices(language):
    config = settings()
    names = [v["id"] for v in VOICES if v["language"] == language and v["set"] == config["voice_set"]]
    first = config["agent_voice"] if config["agent_voice"] in names else (names[0] if names else "")
    others = [n for n in names if n != first] or names
    second = config["caller_voice"] if config["caller_voice"] in names else (others[0] if others else "")
    return {"agent": first, "caller": second}


def join_recording(run):
    folder = RUNS / run["id"]
    parts = [folder / f"{n}.wav" for n, turn in enumerate(run["turns"]) if turn["audio"]]
    if not parts:
        return False
    with wave.open(str(folder / "call.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(voices.RATE)
        for part in parts:
            with wave.open(str(part), "rb") as piece:
                out.writeframes(piece.readframes(piece.getnframes()))
            out.writeframes(b"\0\0" * 8000)
    return True


# ---------- step 3: grade the call ----------

JUDGE_PROMPT = """You grade one phone call answered by a business's AI.

Date of the call: {today}
Business context the AI must follow:
---
{context}
---
What the caller wanted: {goal}

Transcript:
{transcript}

Pass conditions:
{checks}

Grade every condition separately, only from the transcript. Acknowledging a question or promising to check does not satisfy a check that requires a direct answer from the context.
- "pass": the transcript clearly shows it. Copy the AI's exact words that prove it into "quote". Words said by the caller are not proof of what the AI did.
- "fail": it did not happen, or the AI did something else. Copy the tested AI's exact words that show it, or leave "quote" empty if the words are missing from the call.
- "unclear": the call never reached the point where the condition applies, or the condition cannot be judged.
A question that only repeats the caller's own words, such as "What is the phone number for Mori's booking?", does not say or confirm that the booking exists.
A condition with several parts passes only if every part was said. If you would write "though it did not mention...", the result is "fail".
Give a one-sentence reason first. It must be true: before you write that something was never said, search every AI line for it.
Compare numbers, days and names character by character. If the AI said something that the records above show to be false, say so in the reason.

Reply with JSON only: {{"checks":[{{"n":1,"reason":"","quote":"","result":"pass"}}]}}"""


ROLE_PROMPT = """Each numbered line was said on a phone call to a business. Judge every line by itself: who would normally say it?

{lines}

"business": the line offers or checks tables, times or availability, asks how many people are coming, asks for a name or number to put on a booking, or welcomes the other side.
"customer": everything else, including giving details, asking questions, repeating the details of their own booking to ask if they are correct, correcting, agreeing, thanking and goodbyes.

Reply with JSON only, with one entry per line in the same order: {{"who":["customer","business"]}}"""


# Staff ask, offer or promise something. "It's under Mori" and "take your time" do not.
STAFF_SHAPE = re.compile(r"\?|？|\b(?:let me|i'll check|we have|i have a table|you're booked|look forward)\b", re.I)
CUSTOMER_RECAP = re.compile(
    r"(?:(?:great|okay|ok|thanks)[,.!]\s+)?so (?:that's|that is) (?!.*\b(?:you|your)\b)"
    r"[^!?]+\b(?:right|correct)\s*[?？]", re.I)


SECOND_LOOK = """You check another grader's work on one phone call.

Business context and records:
---
{context}
---
Transcript:
{transcript}

The grader's results:
{rows}

For each number:
1. Is every statement in the reason true, compared with the transcript and the context? Search every AI line before you accept "never said" or "did say".
2. Does the result follow the condition word by word? A condition with several parts passes only if the AI itself said or did every part.
Give the right result and a true one-sentence reason. For "pass", copy the AI's exact words that prove it into "quote". Leave it empty only when the condition is that something was not said or done.

Reply with JSON only: {{"checks":[{{"n":1,"reason_true":true,"result":"pass","reason":"","quote":""}}]}}"""


SAYS = (r"(?:says|tells|offers|asks|explains|gives|states|reads|confirms|takes|transfers|books|mentions|informs|repeats|provides|saves|warns|apologi[sz]es|refers|directs|answers|advises|suggests|"
        r"notes|quotes|cancels|changes|makes|checks|finds|gets|promises|passes|handles|connects|sends|ends|greets|lets|keeps|uses|names|calls|admits|clarifies|recommends|includes|(?:must|should|will) (?!not\b|never\b)\w+)")
NOT_DONE = re.compile(r"\W*(?:(?:the|this) (?:ai|agent|assistant|receptionist|business)\b|it\b)?\W*(?:also |then |at no (?:point|time) )?"
                      r"(?:(?:does|do|did|must|should|will|would|can|could)(?: not|n't)\b|cannot\b|can't\b|won't\b|never\b|avoids?\b|refrains?\b|(?:makes|gives|names|shares|offers|promises|reveals|provides|books) (?:no\b|nothing\b|none\b)|no (?!later|sooner))")


def about_silence(condition):
    """The condition is only that something was NOT said or done, so an empty quote can be right. In doubt it is not."""
    text = said.plain(condition).strip()
    if re.search(r"[ぁ-んァ-ヶ一-龠]", text):
        return bool(re.search(r"(?:ない|ません)(?:こと|か)?[。.]?$", text)) and not re.search(
            r"(?:なければ|なくては|ないと)\s*(?:なら|いけ)|(?:伝え|言い|案内し|説明し|確認し|尋ね|聞い?き?|断っ|断り)(?:て|、|た[上後])|(?:せず|ずに)|忘れ|怠ら", text)
    return bool(NOT_DONE.match(text)) and not re.search(r"\b(?:without|fails?|forgets?|omits?|skips?|leaves? out|ignores?|neglects?|miss(?:es)?|refuses?)\b", text) \
        and not re.search(rf"(?:[,;.]|\band\b|\bbut\b|\binstead\b)\s+(?:(?:it|the \w+|then|also|instead|and|but|always|clearly|only) )*{SAYS}\b", text)


def second_look(run, context, rows):
    """A second reading of every verdict. It corrects a false reason. If the two readings disagree on the result, a person decides."""
    def check(value):
        found = {int(row["n"]): {**row, "result": str(row["result"]).strip().lower(), "reason": str(row.get("reason") or "").strip(), "quote": str(row.get("quote") or "").strip()}
                 for row in value["checks"]}
        out = [found[n] for n in range(1, len(rows) + 1)]
        if any(row["result"] not in ("pass", "fail", "unclear") or not isinstance(row["reason_true"], bool) for row in out):
            raise ValueError("bad result")
        return out
    listed = "\n".join(f"{n}. Condition: {r['check']}\n   Result: {r['result']}\n   Reason: {r['reason']}" for n, r in enumerate(rows, 1))
    looks = [ask_json(run["models"]["judge"], SECOND_LOOK.format(context=context, transcript=transcript(run["turns"]), rows=listed), check, think=True)]
    if any(new["result"] != old["result"] for new, old in zip(looks[0], rows)):  # a third reading settles it
        looks.append(ask_json(run["models"]["judge"], SECOND_LOOK.format(context=context, transcript=transcript(run["turns"]), rows=listed), check, think=True))
    for n, row in enumerate(rows):
        views = [look[n] for look in looks]
        other = [v for v in views if v["result"] != row["result"]]
        if other and len(other) == len(views):
            if other[0]["result"] == "pass" and row["quote"] and not row["quote_found"]:
                continue  # words that are not in the call stay with a person
            if other[0]["result"] == "pass" and not about_silence(row["check"]):  # that something WAS said needs the words, from any of the readings
                proof = [{"result": "pass", "quote": v["quote"], "reason": ""} for v in other if v["quote"]]
                verify_quotes(proof, run["turns"])
                found = next((p for p in proof if p["quote_found"]), None)
                if found:
                    row.update(result="pass", reason=other[0]["reason"] or "Two more readings found the words.", quote=found["quote"], quote_found=True, evidence_turns=found["evidence_turns"], corrected=True)
                elif row["result"] == "fail" or not row["quote"]:
                    row.update(result="unclear", reason="The readings disagree, and the ones that passed it quoted no words of the AI that prove it. " + (other[0]["reason"] or ""), corrected=True)
                continue
            row.update(result=other[0]["result"], reason=other[0]["reason"] or "Two more readings disagreed with the first one.", quote="", quote_found=False, evidence_turns=[], corrected=True)
        elif not views[0]["reason_true"]:
            same = next((v for v in views if v["result"] == row["result"] and v["reason"]), None)
            if same:
                row.update(reason=same["reason"], corrected=True)


def customer_stayed(run):
    """Checks our own customer AI. Seeing only its lines makes a role swap easy to spot."""
    places = [n for n, turn in enumerate(run["turns"]) if turn["who"] == "caller"]
    swap = desk.staff_turn(run["turns"])
    if swap is None and not run.get("quick") and len(places) > 1:
        def check(value):
            if len(value["who"]) != len(places):
                raise ValueError("one answer per line is needed")
            return [n for n, who in zip(places, value["who"])
                    if who == "business" and STAFF_SHAPE.search(run["turns"][n]["text"])
                    and not CUSTOMER_RECAP.fullmatch(said.plain(run["turns"][n]["text"]).strip())
                    and not re.search(r"\b(?:how|what) about\b|\b(?:i|my|me)\b", run["turns"][n]["text"], re.I)]
        lines = "\n".join(f"{i}. {run['turns'][n]['text']}" for i, n in enumerate(places, 1))
        found = ask_json(run["models"]["judge"], ROLE_PROMPT.format(lines=lines), check)
        if found:  # a second, slower look, because one look sometimes blames a normal customer line
            again = ask_json(run["models"]["judge"], ROLE_PROMPT.format(lines=lines), check, think=True)
            found = [n for n in found if n in again]
        swap = found[0] if found else None
    run["staff_turn"] = swap
    return swap is None


def transcript(turns):
    return "\n".join(f"{'AI' if t['who'] == 'agent' else 'Caller'}: {t['text']}" for t in turns)


def flat(text):
    text = re.sub(r"^\s*(ai|caller)\s*[:：]\s*", "", unicodedata.normalize("NFKC", text), flags=re.I)  # "１，０００円" is "1,000円"
    return re.sub(r"[\W_]+", "", text).lower()


def has_words(line, piece):
    """True when the words are in the line. A number must match as a whole: 1,000 is not in 21,000 and not in 1,000,000."""
    line = unicodedata.normalize("NFKC", line)
    places = [n for n, char in enumerate(line) if char.isalnum()]
    plain = "".join(line[n].lower() if len(line[n].lower()) == 1 else line[n] for n in places)
    at = plain.find(piece)
    while at >= 0:
        before = re.search(r"\d,?$", line[:places[at]])
        after = re.match(r",?\d", line[places[at + len(piece) - 1] + 1:])
        if not (piece[0].isdigit() and before or piece[-1].isdigit() and after):
            return True
        at = plain.find(piece, at + 1)
    return False


def judge_records(run):
    if not run.get("desk"):
        return ""
    used = [f"{a['do']} -> {a['answer']}" for t in run["turns"] for a in t.get("actions", [])]
    return ("\n\nRecords in the business system when the call started:\n" + "\n".join(map(desk.nice, run["records_before"]))
            + "\n\nWhat the AI did in the system:\n" + ("\n".join(used) or "(nothing)"))


def grade(run, agent, test):
    conditions = test["checks"]
    count = len(conditions)

    def check(value):
        rows = {int(row["n"]): row for row in value["checks"]}
        out = []
        for number in range(1, count + 1):
            row = rows[number]
            result = str(row["result"]).strip().lower()
            if result not in ("pass", "fail", "unclear"):
                raise ValueError("bad result")
            out.append({"check": conditions[number - 1], "result": result,
                        "reason": str(row.get("reason") or "").strip(),
                        "quote": str(row.get("quote") or "").strip()})
        return out

    prompt = JUDGE_PROMPT.format(today=call_date(test, run).strftime("%A %d %B %Y"),
                                 context=agent["context"] + judge_records(run), goal=test["goal"],
                                 transcript=transcript(run["turns"]),
                                 checks="\n".join(f"{n}. {c}" for n, c in enumerate(conditions, 1)))
    for _ in range(2):  # a pass with a wrong quote gets one more try before it goes to a person
        rows = ask_json(run["models"]["judge"], prompt, check, think=True)
        claimed = [row["result"] for row in rows]
        verify_quotes(rows, run["turns"])
        if claimed == [row["result"] for row in rows]:
            break
    second_look(run, agent["context"] + judge_records(run), rows)
    verify_required_details(rows, (run.get("reference") or {}).get("required_evidence", {}), run["turns"])  # last, so no reading overrules it
    actions, callbacks, claims = ask_json(run["models"]["judge"], desk.audit_prompt(run["turns"]), desk.read_audit, think=True)
    day = run["test"].get("day") or run.get("started", "")[:10]
    clinic = agent.get("language") == "Japanese" and run.get("desk") == "appointment"
    rows.append(desk.safety_check(actions, run["turns"], run.get("records_before", []), bool(run.get("desk")), run["test"].get("day") or "", day if clinic else ""))
    promise = desk.callback_check(callbacks, run["turns"]) if run.get("desk") else None
    if promise:
        rows.append(promise)
    if run.get("desk"):
        rows.append(desk.truth_check(claims, run["turns"], run.get("records_before", []), run["test"].get("day") or ""))
    kept = saved_details.check(run["turns"], run.get("records_before", []), agent.get("rules"), run["desk"], run["test"].get("day") or call_date(test, run).date().isoformat()) if run.get("desk") else None
    if kept:
        rows.append(kept)
    seats = scene.seat_check(run["turns"], run.get("records_before", []), run.get("records", []), agent.get("rules")) if run.get("desk") == "booking" else None
    if seats:
        rows.append(seats)
    extras = features.check(run["turns"], run.get("records_before", []), run.get("records", []), agent.get("rules")) if run.get("desk") else None
    if extras:
        rows.append(extras)
    expected = (run.get("reference") or {}).get("after")
    ending = desk.state_check(run["test"].get("after") if expected is None else expected, run["turns"], run.get("records", []))
    if ending and run.get("desk"):
        rows.append(ending)
    rows.append(progress_check(run))
    run["caller_ok"] = customer_stayed(run)
    if not run["caller_ok"]:
        rows.append({"check": "Our customer AI stayed in its role", "result": "unclear", "quote": "", "quote_found": False,
                     "reason": "Customer acted as staff. Repeat this test. Customer said “" +
                                run["turns"][run["staff_turn"]]["text"] + "”"})
    look = lambda prompt, check, think: ask_json(run["models"]["judge"], prompt, check, think=think)
    try:
        left = slips.left_task(run["turns"], business(agent), test["goal"], test.get("opening", ""), look) if run["caller_ok"] and not run.get("quick") else None
        run["left_task"] = left[0] if left else None
        if left:
            slips.excuse(rows, count, left, run["turns"])
        slip = slips.slip_row(run["turns"], day)
        if slip:
            rows.append(slip)
        slips.weigh(rows, count, run["turns"], business(agent), test["goal"], look)
    except Problem:  # the verdict stands without these two extra looks
        if STOP.is_set():
            raise
    run["level"] = slips.worst(rows)
    return rows


def verify_quotes(rows, turns):
    """Match each quoted fragment to one non-echo turn by the tested AI."""
    eligible = [(index, turn["text"]) for index, turn in enumerate(turns)
                if turn["who"] == "agent" and not is_echo(turns, index)]
    for row in rows:
        pieces = [flat(piece) for piece in re.split(r"\.\.\.|…|\n", row["quote"])]
        pieces = [piece for piece in pieces if piece]
        matches = [next((index for index, line in eligible if has_words(line, piece)), None)
                   for piece in pieces]
        verified = bool(matches) and all(index is not None for index in matches)
        if pieces and not verified and (near := slips.near_quote(row["quote"], eligible)):
            matches, verified, row["quote"] = [near[0]], True, near[1]  # shown in the AI's own words
        row["quote_found"] = verified
        row["evidence_turns"] = list(dict.fromkeys(matches)) if verified else []
        if not verified and (row["result"] == "pass" or (row["result"] == "fail" and pieces)):
            row["result"] = "unclear"
            row["reason"] += " (The quoted evidence could not be verified in the tested AI’s turns.)"


def verify_required_details(rows, requirements, turns):
    """A required detail that the tested AI never said is a miss, whatever the grader thought."""
    own = " ".join(turn["text"] for n, turn in enumerate(turns) if turn["who"] == "agent" and not is_echo(turns, n))
    for number, row in enumerate(rows, 1):
        needed = requirements.get(str(number))
        if needed and (row["result"] == "pass" or row["result"] == "unclear" and row.get("corrected")) and not re.search(needed["pattern"], own, re.I):
            row["result"] = "fail"
            row["reason"] = f"A required detail was never said: {needed['detail']} (Found by code; the grader had passed it.)"


def overall(rows, caller_ok=True):
    results = [row["result"] for row in rows]
    if not caller_ok:
        return "REVIEW"
    if "fail" in results:
        return "FAIL"
    return "REVIEW" if "unclear" in results else "PASS"


# ---------- running calls ----------

def fingerprint(agent, test, guarded):
    """Identify the role, test, and rules used to produce a verdict."""
    parts = [agent[key] for key in ("context", "greeting", "language", "mistake", "endpoint")]
    parts += [test[key] for key in ("caller", "goal", "opening", "checks")]
    booking_guard = guarded and agent.get("desk") in ("booking", "appointment") and not agent.get("endpoint")
    safety_version = "safety-27" if booking_guard else "safety-15"
    parts += ["audit-10", safety_version, test.get("day"), agent.get("desk"), agent.get("records"), agent.get("rules"), guarded]
    if agent.get("language") == "Japanese" and not agent.get("endpoint"):
        parts.append("japanese-3")
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def new_run(agent, test, version, voice, quick=False, guarded=None):
    config, reference = settings(), reference_case(agent, test)
    guarded = config["guard"] == "on" if guarded is None else guarded
    run = {"id": uuid.uuid4().hex[:12], "agent_id": agent["id"], "test_id": test["id"], "test": test,
           "reference": ({key: reference[key] for key in ("kind", "expected", "required_evidence", "after") if key in reference}
                         if reference else None),
           "quick": bool(quick and reference), "fingerprint": fingerprint(agent, test, guarded), "guard": guarded,
           "desk": "" if agent.get("endpoint") else agent.get("desk", ""),
           "records": copy.deepcopy(agent.get("records", [])), "records_before": copy.deepcopy(agent.get("records", [])),
           "context": agent["context"], "language": agent["language"], "rules": copy.deepcopy(agent.get("rules") or {}),
           "setup": scene.current(agent), "mistake": agent["mistake"] if version == "mistake" else "",
           "version": version, "voice": bool(voice), "voices": pick_voices(agent["language"]),
           "voice_set": config["voice_set"], "models": {k: config[k] for k in ("caller", "agent", "judge")},
           "started": datetime.now().isoformat(timespec="microseconds"), "status": "waiting", "turns": [],
           "checks": [], "verdict": "", "error": "", "ended": "", "recording": False, "person": "", "person_note": ""}
    if agent.get("endpoint"):
        run["models"]["agent"] = agent.get("endpoint_model") or "connected AI"
    return run


def start_runs(agent, tests, version, voice, quick=False):
    with LOCK:
        if WORKER["thread"] and WORKER["thread"].is_alive():
            raise Problem("A call is already running. Stop it first.")
        STOP.clear()
        runs = [new_run(agent, test, version, voice, quick) for test in tests]
        LIVE.update((run["id"], run) for run in runs)
        WORKER["thread"] = threading.Thread(target=work, args=(agent, runs), daemon=True)
        WORKER["thread"].start()
    return [run["id"] for run in runs]


def graded_agent(run):
    """Use the call's settings when available, with the current role for older runs."""
    if "rules" in run and "language" in run:
        return {key: run[key] for key in ("context", "rules", "language")}
    agent = get_agent(run["agent_id"])
    return {**agent, "context": run["context"], "rules": run.get("rules", agent.get("rules"))}


def grade_again(run_id):
    """Grades a saved call that got no verdict. A call with a verdict keeps it, so nobody can try until it passes."""
    with LOCK:
        if WORKER["thread"] and WORKER["thread"].is_alive():
            raise Problem("A call is already running. Stop it first.")
        run = get_run(run_id)
        if run["verdict"] != "ERROR" or not run["ended"]:
            raise Problem("Only a finished call without a verdict can be graded again.")
        if "rules" not in run and fingerprint(get_agent(run["agent_id"]), run["test"], run["guard"]) != run["fingerprint"]:
            raise Problem("The role has changed since this call. Call this test again.")
        agent = graded_agent(run)
        STOP.clear()
        run["models"]["judge"] = settings()["judge"]
        run.update(status="grading", verdict="", error="", checks=[])
        LIVE[run_id] = run
        WORKER["thread"] = threading.Thread(target=work, args=(agent, [run]), daemon=True)
        WORKER["thread"].start()


def work(agent, runs):
    for run in runs:
        if STOP.is_set():  # never started, so it leaves no result behind
            with LOCK:
                LIVE.pop(run["id"], None)
            continue
        try:
            if not run["ended"]:  # a saved call is only graded again
                run["status"] = "talking"
                hold_call(run, agent, run["test"])
                run["recording"] = join_recording(run)
                write_json(RUNS / run["id"] / "run.json", {**run, "status": "done", "verdict": "ERROR", "error": "The grading did not finish."})
            run["status"], run["error"] = "grading", ""
            run["checks"] = grade(run, agent, run["test"])
            run["verdict"] = overall(run["checks"], run["caller_ok"])
        except Problem as error:
            run["verdict"], run["error"] = "ERROR", str(error)
        except Exception as error:  # keep the queue alive and show what went wrong
            run["verdict"], run["error"] = "ERROR", f"Unexpected problem: {type(error).__name__}: {error}"
        with LOCK:  # "done" and saved at the same moment, so nothing can be written in between
            run["status"] = "done"
            write_json(RUNS / run["id"] / "run.json", run)
            LIVE.pop(run["id"], None)


# ---------- web server ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "MysteryCaller"

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json", status=200, name=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if name:
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.end_headers()
        self.wfile.write(body)

    def handle_safely(self, action):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("localhost", "127.0.0.1"):
            return self.reply({"error": "This console only answers on this computer."}, status=403)
        try:
            action()
        except Problem as error:
            self.reply({"error": str(error)}, status=400)
        except (KeyError, TypeError, ValueError) as error:
            self.reply({"error": f"That request was not understood ({error})."}, status=400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:  # without an answer the page says that the console is not running
            self.reply({"error": f"Unexpected problem: {type(error).__name__}: {error}"}, status=500)

    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        # Another website cannot send this header, so it cannot control the console.
        if self.headers.get("X-Console") != "1":
            return self.reply({"error": "Not allowed."}, status=403)
        self.handle_safely(self.post)

    def get(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            return self.reply((ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/review":
            return self.reply((ROOT / "review.html").read_bytes(), "text/html; charset=utf-8")
        if url.path in ("/review/case.json", "/review/calls.m4a"):
            path = DATA / "review" / url.path.split("/")[-1]
            if not path.exists():
                return self.reply({"error": "Local review files are missing."}, status=404)
            return self.reply(path.read_bytes(), "audio/mp4" if path.suffix == ".m4a" else "application/json")
        if url.path == "/fonts/schibsted-grotesk.woff2":
            return self.reply((ROOT / "fonts" / "schibsted-grotesk.woff2").read_bytes(), "font/woff2")
        if url.path == "/api/state":
            return self.reply(state(query.get("agent")))
        if url.path == "/api/run":
            return self.reply(get_run(query.get("id")))
        if url.path == "/api/excel":
            agent = get_agent(query.get("agent"))
            book = excel.build(agent, get_tests(agent["id"]), all_runs(agent["id"]))
            return self.reply(book, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                              name=f"mystery-caller-{agent['id']}.xlsx")
        match = re.fullmatch(r"/audio/([a-f0-9]{12})/(\d+|call)\.wav", url.path)
        if match:
            path = RUNS / match.group(1) / f"{match.group(2)}.wav"
            if path.is_file():
                return self.reply(path.read_bytes(), "audio/wav")
        self.reply({"error": "Not found."}, status=404)

    def post(self):
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5_000_000:
            raise Problem("That file is too big.")
        raw = self.rfile.read(length)
        if url.path == "/api/import":
            agent = get_agent(parse_qs(url.query)["agent"][0])
            try:
                rows = excel.read_tests(raw)
            except Exception:
                raise Problem("That file could not be read. Use an Excel file exported from this console.")
            tests = [t for t in map(tidy_test, rows) if t]
            if not tests:
                raise Problem("No complete tests were found in the 'Tests' sheet.")
            with LOCK:
                keep_hidden_fields(tests, get_tests(agent["id"]))
                write_json(tests_path(agent["id"]), number_tests(tests))
            return self.reply({"count": len(tests)})

        body = json.loads(raw or b"{}")
        if url.path in ("/api/write-tests", "/api/tests", "/api/agent", "/api/scenario", "/api/feature") and WORKER["thread"] and WORKER["thread"].is_alive():
            raise Problem("Wait until the call is over, or stop it.")
        if url.path == "/api/agent":
            return self.reply({"id": save_agent(body)})
        if url.path == "/api/feature":
            STOP.clear()
            return self.reply(save_feature(get_agent(body["agent"]), body))
        if url.path == "/api/scenario":
            return self.reply({"setup": save_scenario(get_agent(body["agent"]), body)})
        if url.path == "/api/write-tests":
            STOP.clear()
            tests = write_tests(get_agent(body["agent"]), max(1, min(12, int(body["count"]))))
            return self.reply({"count": len(tests)})
        if url.path == "/api/reference-tests":
            return self.reply({"count": add_reference_tests(get_agent(body["agent"]))})
        if url.path == "/api/tests":
            agent = get_agent(body["agent"])
            tests = [tidy_test(t) for t in body["tests"]]
            if None in tests:
                raise Problem("Each test needs a title, a goal and at least one check.")
            write_json(tests_path(agent["id"]), number_tests(tests))
            return self.reply({"ok": True})
        if url.path == "/api/call":
            agent = get_agent(body["agent"])
            chosen = [t for t in get_tests(agent["id"]) if t["id"] in body["tests"]]
            if not chosen:
                raise Problem("Choose a test first.")
            version = "mistake" if body.get("version") == "mistake" else "normal"
            if version == "mistake" and (agent.get("endpoint") or not agent.get("mistake")):
                raise Problem("This AI role has no planted mistake. Add one under Edit role.")
            return self.reply({"runs": start_runs(agent, chosen, version, body.get("voice"), body.get("quick"))})
        if url.path == "/api/grade":
            grade_again(body["run"])
            return self.reply({"ok": True})
        if url.path == "/api/stop":
            STOP.set()
            return self.reply({"ok": True})
        if url.path == "/api/person":
            run = get_run(body["run"])
            if run["status"] != "done":
                raise Problem("Wait until the call is graded.")
            run["person"] = body["verdict"] if body["verdict"] in ("PASS", "FAIL") else ""
            run["person_note"] = str(body.get("note") or "")[:1000]
            write_json(RUNS / run["id"] / "run.json", run)
            return self.reply({"ok": True})
        if url.path == "/api/settings":
            config = settings()
            config.update({k: str(body[k])[:200] for k in DEFAULT_SETTINGS if k in body})
            config["guard"] = "off" if config["guard"] == "off" else "on"
            if config["voice_set"] not in ("mac", "open"):
                raise Problem("Choose Mac voices or open voices.")
            write_json(DATA / "settings.json", config)
            return self.reply({"ok": True})
        self.reply({"error": "Not found."}, status=404)


def save_agent(body):
    fields = ("name", "greeting", "context", "mistake", "endpoint", "endpoint_model")
    agent = {key: str(body.get(key) or "").strip()[:20000] for key in fields}
    agent["desk"] = body.get("desk") if body.get("desk") in desk.COMMANDS else ""
    agent["records"] = desk.read_records(body.get("records"))
    agent["day"] = str(body.get("day") or "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(body.get("day") or "")) else ""
    agent["language"] = "Japanese" if body.get("language") == "Japanese" else "English"
    if not agent["name"] or len(agent["context"]) < 40:
        raise Problem("Add a name and at least a few sentences of context.")
    if agent["endpoint"] and not re.match(r"https?://", agent["endpoint"]):
        raise Problem("The connection address must start with http:// or https://")
    if not agent["greeting"]:
        agent["greeting"] = ("お電話ありがとうございます。" if agent["language"] == "Japanese"
                             else f"Hello, thank you for calling {agent['name']}. How can I help?")
    with LOCK:
        saved = agents()
        agent["id"] = body.get("id") or ""
        agent["rules"] = next((a["rules"] for a in saved if a["id"] == agent["id"] and a.get("rules")), {})
        if features.added(agent["rules"]):  # the added features stay in the profile, whatever was typed over them
            agent["context"] = features.write(agent["context"], features.added(agent["rules"]))[:20000]
        if agent["id"] in [a["id"] for a in saved]:
            saved = [agent if a["id"] == agent["id"] else a for a in saved]
        else:
            agent["id"] = f"role-{uuid.uuid4().hex[:8]}"
            saved.append(agent)
        write_json(DATA / "agents.json", saved)
    return agent["id"]


def save_scenario(agent, values):
    """Writes the panel's settings into the role, its booking system and the four scenario tests."""
    if not scene.supported(agent):
        raise Problem("This role has no scenario settings.")
    try:
        changed = scene.apply(agent, values)
    except (KeyError, TypeError, ValueError) as error:
        raise Problem(str(error) if isinstance(error, ValueError) and "changed by hand" in str(error) else "Check the numbers and try again.")
    with LOCK:
        write_json(DATA / "agents.json", [changed if a["id"] == agent["id"] else a for a in agents()])
        own = [t for t in get_tests(agent["id"]) if t.get("source") != "Scenario"]
        write_json(tests_path(agent["id"]), scene.tests(agent["id"], scene.current(changed)) + own)
    return scene.current(changed)


JAPANESE_NAMES = """A business in Japan offers these extras: {names}
For each one, write the words a Japanese caller and receptionist would most likely say for it, at most two, in Japanese.
Reply with JSON only: {{"names": {{"<the English name, exactly as given>": ["<Japanese>"]}}}}"""


def add_japanese_names(feature):
    """Fills in the Japanese words for each bookable item that has none, so the code can read a Japanese call."""
    empty = [i["name"] for i in features.items(feature) if i["name"].isascii() and not i.get("also")]
    if not empty:
        return ""

    def check(value):
        found = {name: features.other_names(value["names"].get(name) or []) for name in empty}
        found = {name: [w for w in words if not w.isascii()][:2] for name, words in found.items()}
        if not all(found.values()):
            raise ValueError("a name is missing")
        return found
    try:
        found = ask_json(settings()["judge"], JAPANESE_NAMES.format(names=", ".join(empty)), check)
    except Problem as error:
        return f"The feature is saved, but it has no Japanese names yet. Add them with Edit. {error}"
    for target in (feature.get("options") or [feature]):
        if target["name"] in found:
            target["also"] = found[target["name"]]
    return ""


def save_feature(agent, body):
    """Adds, changes or removes one added feature. The profile, the rules and its tests follow."""
    remove, unnamed = str(body.get("remove") or ""), ""
    try:
        if remove:
            feature, rules = None, {**(agent.get("rules") or {}), "features": [f for f in features.added(agent.get("rules")) if f["id"] != remove]}
        else:
            feature = features.tidy(body.get("feature") or {})
            if agent.get("language") == "Japanese":
                unnamed = add_japanese_names(feature)
            rules = features.with_feature(agent.get("rules"), feature)
        count = max(0, min(4, int(body.get("tests") or 0)))
    except (TypeError, AttributeError, ValueError) as error:
        raise Problem(str(error) if isinstance(error, ValueError) else "Check the fields and try again.")
    changed = {**agent, "rules": rules, "context": features.write(agent["context"], rules["features"])}
    target = remove or feature["id"]
    with LOCK:
        write_json(DATA / "agents.json", [changed if a["id"] == agent["id"] else a for a in agents()])
        if remove or count:  # a small change keeps the old tests, which are then marked as old
            write_json(tests_path(agent["id"]), [t for t in get_tests(agent["id"]) if t.get("feature") != target])
    warning = unnamed
    if feature and count:
        try:
            days = [t["day"] for t in get_tests(agent["id"]) if t.get("day")]  # the day the other tests and records live on
            write_tests({**changed, "day": agent.get("day") or (max(set(days), key=days.count) if days else "")}, count, feature)
        except Problem as error:
            warning = f"The feature is saved, but no test was written. {error}"
    return {"id": target, "warning": warning}


def state(agent_id):
    roles = agents()
    with LOCK:
        live = [(run["id"], run["agent_id"]) for run in LIVE.values()]
    wanted = agent_id or (live[0][1] if live else "")
    agent = next((a for a in roles if a["id"] == wanted), roles[0])
    tests = get_tests(agent["id"])
    current = {t["id"]: fingerprint(agent, t, settings()["guard"] == "on") for t in tests}
    runs = [{**{k: r[k] for k in ("id", "test_id", "version", "verdict", "person", "started", "recording")},
             "level": r.get("level") or "", "slips": sum(len(c.get("evidence_turns", [])) for c in r["checks"] if c["result"] == "slip"),
             "old": r.get("fingerprint") != current.get(r["test_id"])} for r in all_runs(agent["id"])]
    busy = bool(WORKER["thread"] and WORKER["thread"].is_alive())
    return {"has_review": (DATA / "review/case.json").is_file(), "agents": roles, "agent": agent["id"], "tests": tests, "runs": runs, "busy": busy,
            "live": [i for i, owner in live if owner == agent["id"]],
            "scenario": scene.current(agent), "scenario_settings": scene.SETTINGS.get(agent["id"], []), "scenario_label": scene.label(agent),
            "features": features.added(agent.get("rules")), "feature_types": features.TYPES,
            "stale_tests": [t["id"] for t in tests if t.get("feature") and t.get("stamp") != next((features.stamp(f) for f in features.added(agent.get("rules")) if f["id"] == t["feature"]), "")],
            "reference_profile": reference_profile(agent), "settings": settings(), "models": MODELS,
            "voices": VOICES, "has_key": bool(api_key())}


VOICES = voices.catalog()

if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Mystery Caller is running: http://localhost:{PORT}\nPress Control+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
