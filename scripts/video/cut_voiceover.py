"""Cut the teammates' voiceover into one clean clip per cue.

The recording has false starts and retakes; CUTS lists the take to keep for each
cue (approximate times from a transcript). Each boundary is moved to the middle of
the nearest quiet gap so no word is clipped. Usage: cut_voiceover.py <src> <outdir>
"""
import json, subprocess, sys, wave, numpy as np, pathlib, tempfile, os

CUTS = {  # cue: (start, end) seconds in the source recording
 "c01": (1.3, 7.1),   "c02": (7.5, 22.95),  "c03": (23.05, 32.2), "c04": (41.9, 50.1),
 "c05": (50.3, 59.8), "c06": (62.5, 71.1),  "c07": (78.9, 91.8),  "c08": (96.0, 116.6),
 "c09": (117.2, 122.9), "c10": (123.3, 132.9), "c11": (133.5, 136.95), "c12": (137.2, 146.5),
 "c13": (146.8, 149.7),
}
src, out = sys.argv[1], pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
tmp = pathlib.Path(tempfile.mkdtemp()) / "m.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", str(tmp)], check=True)
w = wave.open(str(tmp)); a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
HOP = 0.02
db = np.array([20 * np.log10(np.sqrt((a[int(i*HOP*16000):int((i+1)*HOP*16000)] ** 2).mean()) + 1e-9) for i in range(int(len(a)/16000/HOP))])
quiet = db < -38
def nearest_gap(t, width=0.7, need=0.16):
    lo, hi = max(0, int((t - width) / HOP)), min(len(db) - 1, int((t + width) / HOP))
    best = None
    i = lo
    while i <= hi:
        if quiet[i]:
            j = i
            while j + 1 < len(db) and quiet[j + 1]: j += 1
            if (j - i + 1) * HOP >= need:
                mid = (i + j + 1) / 2 * HOP
                if best is None or abs(mid - t) < abs(best - t): best = mid
            i = j + 1
        else:
            i += 1
    return best if best is not None else t
for cid, (s, e) in CUTS.items():
    s2, e2 = nearest_gap(s), nearest_gap(e)
    if e2 <= s2 + 0.5: e2 = e
    dur = e2 - s2
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{s2:.3f}", "-t", f"{dur:.3f}", "-i", src, "-vn",
                    "-af", f"highpass=f=70,afade=t=in:d=0.03,afade=t=out:st={dur-0.04:.3f}:d=0.04",
                    "-ar", "48000", "-ac", "2", str(out / f"{cid}.wav")], check=True)
    print(f"{cid}: {s:.2f}->{s2:.2f}   {e:.2f}->{e2:.2f}   {dur:.1f}s")
