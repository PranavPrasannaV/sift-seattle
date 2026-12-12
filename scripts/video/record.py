"""Record the live demo in a headless browser, paced by the narration clips.

Usage: python scripts/video/record.py <workdir>

<workdir>/tts/<cue>.wav must exist (make_audio.py). Writes <workdir>/frames/*.jpg
and <workdir>/timeline.json. Every action runs against the real app on port 8010;
nothing is mocked. Re-seed first (scripts/seed_seattle.py) so both notices are
matched and nothing is signed, and re-seed afterwards because the take signs a
line and adds a photo row.
"""
import base64, json, pathlib, re, subprocess, sys, time
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8010/live"
HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent.parent
WORK = pathlib.Path(sys.argv[1])
CHECK = "--check" in sys.argv
LABEL = ROOT / "docs" / "demo" / "test-case-label.png"
GAP = 0.35  # seconds of air between cues

CUES = json.load(open(HERE / "cues.json", encoding="utf-8"))
DUR = {}
for c in CUES:
    DUR[c["id"]] = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
         str(WORK / "tts" / (c["id"] + ".wav"))]))

CURSOR_JS = """
(() => {
  const mk = () => {
    if (document.getElementById('__cur')) return;
    const c = document.createElement('div'); c.id = '__cur';
    c.style.cssText = 'position:fixed;z-index:2147483647;width:26px;height:26px;pointer-events:none;left:-60px;top:-60px';
    c.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2l7.5 19 2.8-7.8L22 10.5z" fill="#26302A" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.body.appendChild(c);
    addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', e => {
      const r = document.createElement('div');
      r.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;border:3px solid #4F7A5E;border-radius:50%;width:14px;height:14px;left:' + (e.clientX - 7) + 'px;top:' + (e.clientY - 7) + 'px';
      document.body.appendChild(r);
      r.animate([{transform: 'scale(1)', opacity: 1}, {transform: 'scale(4.2)', opacity: 0}], {duration: 520, easing: 'ease-out'}).onfinish = () => r.remove();
    }, true);
  };
  if (document.body) mk(); else addEventListener('DOMContentLoaded', mk);
})();
"""

log = []
def say(*a):
    print(*a, flush=True)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": 1536, "height": 864}, device_scale_factor=1.25)
    ctx.add_init_script(CURSOR_JS)
    page = ctx.new_page()
    page.goto(URL, wait_until="load")
    page.wait_for_selector("#p3 .hero__n, #p3 .waiting", timeout=30000)
    page.wait_for_timeout(1500)

    pos = {"x": 700.0, "y": 300.0}
    def sleep(s):
        if s > 0:
            page.wait_for_timeout(int(s * 1000))
    def until(t):
        sleep(t - time.time())
    def glide(loc, dx=0.5, dy=0.5, n=22, dwell=0.0):
        box = loc.bounding_box()
        if not box:
            return
        x, y = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
        x0, y0 = pos["x"], pos["y"]
        for i in range(1, n + 1):
            t = i / n; t = t * t * (3 - 2 * t)
            page.mouse.move(x0 + (x - x0) * t, y0 + (y - y0) * t)
            page.wait_for_timeout(16)
        pos["x"], pos["y"] = x, y
        sleep(dwell)
    def click(loc, **kw):
        glide(loc, **kw)
        sleep(0.12)
        page.mouse.down(); page.mouse.up()
    def scroll_page_to(sel, off=96):
        page.evaluate("""([s, o]) => { const el = document.querySelector(s); if (!el) return;
          window.scrollTo({top: el.getBoundingClientRect().top + scrollY - o, behavior: 'smooth'}); }""", [sel, off])
    def scroll_top():
        page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
    def pane_to(sel, off=0):
        page.evaluate("""([s, o]) => { const pane = document.querySelector('aside.pane'); const el = document.querySelector(s);
          if (!pane || !el) return;
          pane.scrollTo({top: el.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop - o, behavior: 'smooth'}); }""", [sel, off])
    def pane_by(dy):
        page.evaluate("(d) => document.querySelector('aside.pane')?.scrollBy({top: d, behavior: 'smooth'})", dy)
    def row(title):
        return page.locator("button.notice-row", has_text=title).first
    def seen_of(title):
        m = re.search(r"seen (\d\d:\d\d:\d\d)", row(title).inner_text() if row(title).count() else "")
        return m.group(1) if m else None
    def safe(name, fn):
        try:
            fn()
        except Exception as e:  # keep recording; report afterwards
            say("  !! step failed:", name, "->", str(e)[:160])
            log.append((name, str(e)[:160]))

    if CHECK:
        for sel in ["#btn-replay", "#mode-feed", "#mode-live", "#sources li.source", "button.notice-row",
                    "#lines-slot .line", ".signoff input", "#photo", "aside.pane", "#p2", "#timeline", "#stats .stat"]:
            say(f"{sel:28} {page.locator(sel).count()}")
        say("notice rows:", [r.inner_text()[:50].replace("\n", " ") for r in page.locator("button.notice-row").all()])
        browser.close(); sys.exit(0)

    # ---- starting state: live mode, granola selected, scrolled to the top
    safe("start-state", lambda: (page.locator("#mode-live").click() if page.locator("#mode-live[aria-pressed=false]").count() else None))
    if row("KIND").count() and row("KIND").get_attribute("aria-pressed") != "true":
        row("KIND").click()
    scroll_top(); sleep(1.2)
    page.mouse.move(60, 40); pos.update(x=60.0, y=40.0)
    sleep(0.5)

    # ---- screencast
    frames = []
    fdir = WORK / "frames"; fdir.mkdir(parents=True, exist_ok=True)
    for old in fdir.glob("*.jpg"): old.unlink()
    cdp = ctx.new_cdp_session(page)
    def on_frame(params):
        i = len(frames)
        (fdir / f"f{i:06d}.jpg").write_bytes(base64.b64decode(params["data"]))
        frames.append(params["metadata"]["timestamp"])
        try:
            cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
        except Exception:
            pass
    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1920, "maxHeight": 1080, "everyNthFrame": 1})
    while not frames:
        sleep(0.05)
    t0 = time.time() - 0.0
    first_ts = frames[0]
    starts = {}

    OLD = {"c01": 7.7, "c02": 17.9, "c03": 10.4, "c04": 10.1, "c05": 19.9, "c06": 10.9, "c07": 16.7,
           "c08": 24.8, "c09": 7.3, "c10": 11.0, "c11": 3.7, "c12": 13.2, "c13": 4.2}
    cur = {"id": "c01"}
    def at(s, x):  # offsets below were written for the 0.0-rate synthetic voices; scale to this clip
        return s + x * DUR[cur["id"]] / OLD[cur["id"]]
    def cue(cid):
        cur["id"] = cid
        starts[cid] = time.time()
        say(f"{cid} at {time.time() - t0:5.1f}s  ({DUR[cid]:.1f}s)")
        return starts[cid]
    def end_of(cid, s):
        until(s + DUR[cid] + GAP)

    # c01 hello
    s = cue("c01"); sleep(1.0)
    safe("c01", lambda: glide(page.locator("a.mark"), dwell=0.2))
    end_of("c01", s)

    # c02 the problem
    s = cue("c02")
    safe("c02a", lambda: glide(page.locator("#p3 .hero__n, #p3 .waiting").first, 0.5, 0.5, n=30))
    until(at(s, 9.0))
    safe("c02b", lambda: glide(page.locator("#stats"), 0.1, 0.5))
    end_of("c02", s)

    # c03 the gap: the four pages
    s = cue("c03")
    srcs = page.locator("#sources li.source")
    safe("c03a", lambda: glide(srcs.nth(1), 0.55, 0.5))
    until(at(s, 4.5))
    safe("c03b", lambda: glide(srcs.nth(2), 0.55, 0.5))
    until(at(s, 7.0))
    safe("c03c", lambda: glide(srcs.nth(3), 0.55, 0.5))
    end_of("c03", s)

    # c04 forget one notice, then press Replay near the end
    s = cue("c04")
    safe("c04a", lambda: glide(srcs.nth(0), 0.5, 0.5, n=18))
    until(at(s, 3.0))
    old_seen = seen_of("KIND")
    until(s + DUR["c04"] - 2.4)
    safe("c04-click", lambda: click(page.locator("#btn-replay")))
    t_click = time.time()
    end_of("c04", s)

    # c05 Tavily + Claude read it: walk down the right-hand panel
    s = cue("c05")
    sleep(0.8)
    safe("c05a", lambda: glide(page.locator("#timeline"), 0.3, 0.12, n=26))
    until(at(s, 5.5))
    safe("c05b", lambda: glide(page.locator("#timeline"), 0.3, 0.45, n=26))
    until(at(s, 11.0))
    safe("c05c", lambda: glide(page.locator("#timeline"), 0.3, 0.78, n=26))
    end_of("c05", s)
    # wait for the notice to be found again and matched (real time, no cuts)
    waited0 = time.time()
    while time.time() - t_click < 150:
        try:
            r = row("KIND")
            if r.count():
                txt = r.inner_text()
                m = re.search(r"seen (\d\d:\d\d:\d\d)", txt)
                if "MATCHED" in txt and m and m.group(1) != old_seen:
                    break
        except Exception:
            pass
        sleep(0.5)
    say(f"   replay finished {time.time() - t_click:.1f}s after the click; waited {time.time() - waited0:.1f}s past the narration")
    sleep(0.8)
    safe("select-kind", lambda: (row("KIND").click() if row("KIND").get_attribute("aria-pressed") != "true" else None))
    sleep(0.8)

    # c06 the pull sheet
    s = cue("c06")
    scroll_top()
    safe("c06a", lambda: glide(page.locator("#p3 .hero__n").first, 0.5, 0.5, n=26))
    until(at(s, 4.0))
    scroll_page_to("#lines-slot", 100)
    sleep(0.9)
    safe("c06b", lambda: glide(page.locator("#lines-slot .line").first, 0.3, 0.25, n=26))
    end_of("c06", s)

    # c07 what Claude read
    s = cue("c07")
    scroll_top(); sleep(0.5)
    pane_to("#p2", 4)
    sleep(0.9)
    safe("c07a", lambda: glide(page.locator("#p2"), 0.35, 0.2, n=28))
    until(at(s, 7.0))
    pane_by(260); sleep(0.5)
    safe("c07b", lambda: glide(page.locator("#p2"), 0.35, 0.55, n=26))
    until(at(s, 12.5))
    pane_by(300); sleep(0.5)
    safe("c07c", lambda: glide(page.locator("#p2"), 0.35, 0.8, n=26))
    end_of("c07", s)

    # c08 the matcher: open the cereal recall
    s = cue("c08")
    pane_to("#timeline", 0)
    safe("c08a", lambda: click(row("Millville")))
    sleep(1.2)
    safe("c08b", lambda: glide(page.locator("#timeline"), 0.4, 0.42, n=26))
    until(at(s, 9.0))
    scroll_page_to("#lines-slot", 100)
    sleep(0.9)
    lines = page.locator("#lines-slot .line")
    safe("c08c", lambda: glide(lines.nth(0), 0.35, 0.3, n=24))
    until(at(s, 15.5))
    safe("c08d", lambda: glide(lines.nth(1), 0.35, 0.3, n=24))
    until(at(s, 20.0))
    safe("c08e", lambda: glide(lines.nth(2), 0.35, 0.3, n=24))
    end_of("c08", s)

    # c09 sign-off, then the official feed
    s = cue("c09")
    scroll_page_to("#lines-slot", 100)
    def sign():
        box = page.locator("#lines-slot .line").first.locator(".signoff input")
        click(box)
        page.keyboard.type("M. Rivera", delay=45)
        sleep(0.4)
        click(page.locator("#lines-slot .line").first.get_by_role("button", name="Confirm pulled"))
    safe("c09a", sign)
    until(at(s, 3.4))
    safe("c09b", lambda: click(page.locator("#mode-feed")))
    sleep(1.0)
    end_of("c09", s)

    # c10 photo of a case label
    s = cue("c10")
    safe("c10a", lambda: click(page.locator("#mode-live")))
    sleep(0.6)
    scroll_page_to("section.records", 90)
    sleep(1.0)
    safe("c10b", lambda: page.set_input_files("#photo", str(LABEL)))
    t_photo = time.time()
    try:
        page.wait_for_selector("#photo-rows table.rows", timeout=90000)
    except Exception as e:
        say("  !! photo rows never appeared", str(e)[:100])
    say(f"   photo read in {time.time() - t_photo:.1f}s")
    def fill_row():
        inputs = page.locator("#photo-rows input")
        for idx, val in [(0, "Dry Storage 2 - Shelf C"), (2, "4"), (3, "CS")]:
            glide(inputs.nth(idx), 0.4, 0.5, n=14)
            inputs.nth(idx).click()
            page.keyboard.type(val, delay=22)
    safe("c10c", fill_row)
    sleep(0.8)
    until(s + DUR["c10"] + GAP)

    # c11 add it: matched straight away
    s = cue("c11")
    safe("c11a", lambda: click(page.get_by_role("button", name="Add to kitchen records")))
    sleep(1.6)
    scroll_page_to("#lines-slot", 100)
    sleep(0.9)
    safe("c11b", lambda: glide(page.locator("#lines-slot .line", has_text="BERRY COLOSSAL CRUNCH CEREAL").first, 0.3, 0.3, n=24))
    end_of("c11", s)

    # c12 / c13 wrap-up
    s = cue("c12")
    scroll_top(); sleep(0.6)
    safe("c12a", lambda: glide(page.locator("#stats .stat").nth(2), 0.5, 0.5, n=26))
    until(at(s, 4.0))
    safe("c12b", lambda: glide(page.locator("#stats .stat").nth(3), 0.5, 0.5, n=20))
    until(at(s, 7.0))
    safe("c12c", lambda: glide(page.locator("#p3 .hero__n").first, 0.5, 0.5, n=24))
    end_of("c12", s)
    s = cue("c13")
    end_of("c13", s)
    sleep(1.2)
    t_end = time.time()

    cdp.send("Page.stopScreencast")
    sleep(0.3)
    browser.close()

rel = lambda t: t - t0
timeline = {
    "frames": [ts - first_ts for ts in frames],
    "cues": {k: {"start": rel(v), "dur": DUR[k]} for k, v in starts.items()},
    "end": rel(t_end),
    "failed": log,
}
json.dump(timeline, open(WORK / "timeline.json", "w"))
say(f"frames: {len(frames)}  total video: {rel(t_end):.1f}s  failed steps: {len(log)}")
