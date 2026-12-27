"""Two sets of voices. "mac" is for private use only: Apple's licence does not allow sharing recordings of its
voices. "open" uses the Kokoro model (Apache 2.0), so those recordings can be published."""
import re
import shutil
import subprocess
import threading
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OPEN = ROOT / "open_voices"
RATE = 24000
SPEED = 1.0
GOOD = {"English": ["Samantha", "Daniel", "Karen", "Moira"], "Japanese": ["Kyoko", "Reed", "Otoya", "Eddy"]}
KOKORO = [("af_heart", "Heart", "en-us"), ("am_michael", "Michael", "en-us"), ("bf_emma", "Emma", "en-gb"),
          ("bm_george", "George", "en-gb"), ("af_bella", "Bella", "en-us"), ("am_fenrir", "Fenrir", "en-us"), ("am_puck", "Puck", "en-us"), ("bf_isabella", "Isabella", "en-gb")]
MODEL = {"kokoro": None}
LOCK = threading.Lock()


def rank(name, language):
    """Premium first, then Enhanced, then the best basic voices. None for joke voices and duplicates."""
    if "premium" in name.lower():
        return 0
    if "enhanced" in name.lower():
        return 1
    good = GOOD["Japanese" if language[:2] == "ja" else "English"]
    first = name.split(" (")[0]
    return 2 + good.index(first) if first in good else None


def catalog():
    """Every usable voice: id, name shown, language and set. Best Mac voices come first."""
    found = []
    if shutil.which("say"):
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        for line in out.splitlines():
            match = re.match(r"(.+?)\s+((?:en|ja)[_-][A-Z0-9]{2,3})\s+#", line)
            if match and rank(match.group(1), match.group(2)) is not None:
                name, code = match.group(1).strip(), match.group(2)
                level = ("Premium", "Enhanced")[rank(name, code)] if rank(name, code) < 2 else "basic"
                found.append((rank(name, code), "say:" + name, f"{name.split(' (')[0]}, {level} ({code.replace('_', '-')})", code))
    found = [row[1:] for row in sorted(found, key=lambda row: row[0])]
    voices = [{"id": i, "name": n, "language": "Japanese" if c[:2] == "ja" else "English", "set": "mac"}
              for i, n, c in dict.fromkeys(found)]
    if open_ready():
        voices += [{"id": "open:" + i, "name": f"{n} ({c})", "language": "English", "set": "open"} for i, n, c in KOKORO]
    return voices


def open_ready():
    if not all((OPEN / name).is_file() for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin")):
        return False
    try:
        import kokoro_onnx  # noqa: F401
        return True
    except ImportError:
        return False


def speak(text, voice, path):
    """Write the words as a 24 kHz mono WAV. Returns False when it does not work."""
    if not voice:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    kind, name = voice.split(":", 1)
    raw = path.with_suffix(".caf")
    try:
        if kind == "open":
            return speak_open(text, name, path)
        subprocess.run(["say", "-v", name, "-o", str(raw)], input=natural(text), text=True, check=True, timeout=60)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", str(raw), str(path)],
                       check=True, timeout=60, capture_output=True)
        return path.is_file()
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        raw.unlink(missing_ok=True)


DIGITS = "oh one two three four five six seven eight nine".split()
MONTHS = "January February March April May June July August September October November December".split()


def say_time(hour, minute, half=""):
    hour, minute = int(hour), int(minute)
    half = half or ("AM" if hour < 12 else "PM")
    return f"{hour % 12 or 12}{f' {minute:02d}' if minute else ''} {half}"


TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()


def in_words(n):
    """1500 is "one thousand five hundred". Up to 999,999."""
    if n >= 1000:
        return in_words(n // 1000) + " thousand" + (" " + in_words(n % 1000) if n % 1000 else "")
    if n >= 100:
        return in_words(n // 100) + " hundred" + (" " + in_words(n % 100) if n % 100 else "")
    if n >= 20:
        return TENS[n // 10 - 2] + (" " + in_words(n % 10) if n % 10 else "")
    return TEENS[n - 10] if n >= 10 else (["zero"] + DIGITS[1:])[n]


def natural(text):
    """The words as a person would say them: phone numbers digit by digit, clock times, dates and dashes."""
    text = re.sub("[\u2010\u2011\u2012]", "-", text).replace("\u202f", " ")
    text = re.sub(r"(?<![\d,])(?:\+81[ -]?|0)\d{2}[ -]?\d{4}[ -]?\d{4}\b", lambda m: (lambda d: ", ".join(
        " ".join(DIGITS[int(c)] for c in part) for part in (d[:3], d[3:7], d[7:])))(re.sub(r"\D", "", re.sub(r"^\+81[ -]?", "0", m.group()))), text)
    text = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: f"{int(m[3])} {MONTHS[int(m[2]) - 1]}" if 0 < int(m[2]) < 13 else m[0], text)
    text = re.sub(r"\b(\d{1,2})(?::(\d{2}))? ?([apAP])\.?[mM]\b(\.(?=\s+[A-Z]|\s*$))?\.?",
                  lambda m: say_time(m[1], m[2] or 0, m[3].upper() + "M") + (m[4] or ""), text)
    text = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?! ?[AP]M)", lambda m: say_time(m[1], m[2]), text)
    text = re.sub(r"\b([A-Z]{1,2})-?(\d{2,4})\b", lambda m: " ".join(m[1]) + " " + " ".join(DIGITS[int(c)] for c in m[2]), text)
    if not re.search(r"[ぁ-ヿ]", text):  # a voice can read "1,500" as "one, five hundred"
        text = re.sub(r"(?<![\d,.])\d{1,3},\d{3}(?![\d,]|\.\d)|\b\d{3,6}(?= yen\b)", lambda m: in_words(int(m[0].replace(",", ""))), text)
    return re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)


def speak_open(text, name, path):
    import numpy
    from kokoro_onnx import Kokoro
    with LOCK:
        if MODEL["kokoro"] is None:
            MODEL["kokoro"] = Kokoro(str(OPEN / "kokoro-v1.0.onnx"), str(OPEN / "voices-v1.0.bin"))
        language = next(c for i, _, c in KOKORO if i == name)
        sound, rate = MODEL["kokoro"].create(natural(text), voice=name, speed=SPEED, lang=language)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((numpy.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
    return True
