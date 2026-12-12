"""Turn a recorded take into the final mp4: frames + voiceover clips + captions.

Usage: python scripts/video/assemble.py <workdir> <out.mp4>
Needs <workdir>/frames, <workdir>/timeline.json (record.py) and <workdir>/tts/<cue>.wav.
"""
import json, pathlib, re, subprocess, sys

WORK = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2]).resolve()
HERE = pathlib.Path(__file__).parent
tl = json.load(open(WORK / "timeline.json"))
cues = {c["id"]: c for c in json.load(open(HERE / "cues.json", encoding="utf-8"))}
fdir = WORK / "frames"
# optional: cut=<from>:<to> removes a dead stretch (seconds on the take's own clock), e.g. a stalled step
keep = list(enumerate(tl["frames"])); end = tl["end"]
for arg in sys.argv[3:]:
    if arg.startswith("cut="):
        lo, hi = map(float, arg[4:].split(":")); d = hi - lo
        keep = [(i, t if t < lo else t - d) for i, t in keep if t < lo or t >= hi]
        for c in tl["cues"].values():
            if c["start"] >= hi: c["start"] -= d
        end -= d
TOP = {"c10", "c11"}  # captions go to the top while the buttons at the bottom are in use

# 1. screen frames -> a constant-rate silent video
lst = []
for k, (i, t) in enumerate(keep):
    nxt = keep[k + 1][1] if k + 1 < len(keep) else end
    lst.append(f"file 'frames/f{i:06d}.jpg'\nduration {max(nxt - t, 0.001):.4f}")
lst.append(f"file 'frames/f{keep[-1][0]:06d}.jpg'")
(WORK / "frames.txt").write_text("\n".join(lst), encoding="utf-8")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "frames.txt",
                "-vf", "scale=1920:1080:flags=lanczos,format=yuv420p", "-r", "30", "-c:v", "libx264",
                "-preset", "medium", "-crf", "18", "-t", f"{end:.3f}", "silent.mp4"], cwd=WORK, check=True)

# 2. captions: each cue's text split into sentences, timed across its clip
def srt_time(t):
    h, rem = divmod(t, 3600); m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"
blocks, n = [], 0
for cid, info in sorted(tl["cues"].items()):
    text = cues[cid]["text"]
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    total = sum(len(p) for p in parts)
    t = info["start"] + 0.08
    span = info["dur"] - 0.16
    for p in parts:
        d = span * len(p) / total
        n += 1
        blocks.append(f"{n}\n{srt_time(t)} --> {srt_time(t + d - 0.03)}\n{'{\\an8}' if cid in TOP else ''}{p}\n")
        t += d
(WORK / "captions.srt").write_text("\n".join(blocks), encoding="utf-8")

# 3. voiceover track: every clip dropped in at the moment its cue began on screen
cmd = ["ffmpeg", "-y", "-v", "error"]
filt = []
for k, (cid, info) in enumerate(sorted(tl["cues"].items())):
    cmd += ["-i", f"tts/{cid}.wav"]
    ms = int(info["start"] * 1000)
    filt.append(f"[{k}:a]adelay={ms}|{ms}[a{k}]")
ins = "".join(f"[a{k}]" for k in range(len(tl["cues"])))
filt.append(f"{ins}amix=inputs={len(tl['cues'])}:normalize=0:dropout_transition=0,"
            f"loudnorm=I=-16:TP=-1.5:LRA=9,apad=whole_dur={end:.3f}[mix]")
cmd += ["-filter_complex", ";".join(filt), "-map", "[mix]", "-t", f"{end:.3f}", "-ar", "48000", "voice.wav"]
subprocess.run(cmd, cwd=WORK, check=True)

# 4. mux with burned-in captions
# libass sizes SRT captions against a 288-pixel-high canvas, so these are 1080p pixels / 3.75
style = ("FontName=Arial,Bold=0,FontSize=9,PrimaryColour=&H00FFFFFF,OutlineColour=&HE0101612,"
         "BorderStyle=1,Outline=2.2,Shadow=1,MarginV=8,MarginL=90,MarginR=90,Alignment=2")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", "silent.mp4", "-i", "voice.wav",
                "-vf", f"subtitles=captions.srt:force_style='{style}'",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(OUT)],
               cwd=WORK, check=True)
# silent copy (no captions) in case the voiceover is re-recorded
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", "silent.mp4", "-c", "copy",
                str(OUT.with_name(OUT.stem + "-silent.mp4"))], cwd=WORK, check=True)
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(OUT)]))
print(f"{OUT}  {int(dur // 60)}:{dur % 60:04.1f}  ({OUT.stat().st_size / 1e6:.1f} MB)")
