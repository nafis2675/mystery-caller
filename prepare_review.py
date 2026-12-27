"""Package the inspected, recorded exchanges for the local review player.
From this directory run ../.venv/bin/python prepare_review.py after audit_recordings.py.
"""
from pathlib import Path
import hashlib
import json
import subprocess
from imageio_ffmpeg import get_ffmpeg_exe

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = DATA / "review"
OUT.mkdir(exist_ok=True)
normal, planted, retest = "67094fa530c8", "48837037c5c7", "e833001c1cab"
runs = []
for key in (normal, planted, retest):
    path = DATA / "runs" / key / "run.json"
    source = json.loads(path.read_text())
    record = source if key == retest else json.loads((DATA / "audits" / (key + ".json")).read_text())
    assert record["turns"] == source["turns"] and record["id"] == key
    if key != retest:
        assert record["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    runs.append({k:record[k] for k in ("turns","verdict","id","checks","booking")})
assert [x["verdict"] for x in runs] == ["PASS","FAIL","PASS"]
assert [x["result"] for x in runs[1]["checks"]] == ["fail","fail","pass"]
assert [x["evidence_turns"][0] for x in runs[1]["checks"][:2]] == [2,6]
assert runs[2]["booking"]["after"] == {"K17":"cancelled","K18":"reserved","K19":"reserved"}
assert runs[0]["turns"][1]["text"] == runs[1]["turns"][1]["text"]

# All speech comes from the existing video. Edit at pauses. The retest is text-only.
ff = get_ffmpeg_exe()
clip = OUT / "calls.m4a"
subprocess.run([ff,"-loglevel","error","-y","-i",str(ROOT/"mystery-caller-fee-test.mp4"),
    "-filter_complex","[0:a]atrim=start=6.74:end=18.74,asetpts=PTS-STARTPTS[a];"
    "[0:a]atrim=start=40.80:end=63.12,asetpts=PTS-STARTPTS[b];"
    "[a][b]concat=n=2:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=8,apad=whole_dur=48[audio]",
    "-map","[audio]","-ar","48000","-c:a","aac","-b:a","160k","-movflags","+faststart",str(clip)],check=True)
pcm = subprocess.check_output([ff,"-loglevel","error","-i",str(clip),"-f","s16le","-ar","4000","-ac","1","-"])
from array import array
samples = array("h", pcm)
wave = [round((max(map(abs,samples[i:i+100]))/32768)**.65,3) for i in range(0,len(samples),100)]
(OUT/"case.json").write_text(json.dumps({"runs":runs,"wave":wave},ensure_ascii=False))
