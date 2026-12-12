"""Synthesise every cue in cues.json to <outdir>/<id>.wav and print durations."""
import json, subprocess, sys, pathlib
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
rate = sys.argv[2] if len(sys.argv) > 2 else "-1"
here = pathlib.Path(__file__).parent
total = 0.0
for c in json.load(open(here / "cues.json", encoding="utf-8")):
    txt = out / (c["id"] + ".txt"); txt.write_text(c["text"], encoding="utf-8")
    wav = out / (c["id"] + ".wav")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(here / "tts.ps1"),
                    "-Voice", c["voice"], "-TextFile", str(txt), "-OutFile", str(wav), "-Rate", rate], check=True)
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)]))
    total += d; print(c["id"], c["voice"], round(d, 1))
print("total", round(total, 1))
