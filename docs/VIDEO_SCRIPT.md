# Three-minute video: shot list and voiceover

Two voices. **A** is Pranav, who built it, and carries the how. **B** is the teammate, who carries the problem and the moments a person cares about. Put your teammate's name in the first line.

Target length is **2:50**: ten seconds of margin under the three-minute limit. The spoken part is about 355 words, about 2:20 at a normal pace, plus short pauses while you click and wait.

## Why it is shaped this way

The judges score four things equally, and a tie goes to local impact. The time is split to match:

| Rubric line | Where it is earned | Seconds |
|---|---|---|
| Local impact | 0:06–0:41 Seattle schools, free meals for every student, the 36-day gap, state and county pages with no feed | 35 |
| It works | 0:41–2:38 one live run on real government pages with no cuts, a second real recall, a sign-off, a photo turned into a pull line | 117 |
| Real Claude + Tavily | every step names its tool as it happens; three Tavily uses and four Claude uses are each shown, not just listed | spread through |
| Demo clarity | one screen, one action at a time, every claim on screen when it is said | all of it |

Three rules the script follows:

- **Say it when it is on screen.** Every line points at something the viewer can see at that moment.
- **One word per idea.** It is always a "notice", a "pull sheet", a "shelf". No "pipeline", "ingest", "LLM", "entity resolution".
- **Engineers get one precise line per beat.** "Structured output", "every code checked against the page", "deterministic matcher". That earns their score; the rest stays plain.

## Before you press record

1. The app is running and both pull sheets are printed. Open `http://127.0.0.1:8010/live`. You should see two notices, both **MATCHED**, and nothing signed. If not, re-seed (bottom of this page) and wait about two and a half minutes.
2. Make the browser full screen (F11) at 1920×1080 and set the zoom to **125%** (Ctrl and +).
3. Click the **KIND granola** notice so it is selected. Scroll to the top.
4. Know where the test label is: `docs\demo\test-case-label.png` in the project folder. It is a label image made for testing, and the script says so.
5. Record with Windows Game Bar: **Win+Alt+R** starts and stops, **Win+Alt+M** toggles the mic. Sit together at one mic. OBS works too.

## The script

**[0:00] Screen: top of the page, granola sheet showing.**

> **A:** Hi, I'm Pranav, and this is [teammate]. This is Sift, for the Ready for Anything track.

**[0:06] Point at the big number.**

> **B:** Seattle Public Schools feeds about fifty thousand students in a hundred and two schools, and breakfast and lunch are now free for all of them: about twenty thousand meals a day.
>
> **B:** When food is recalled, every kitchen has to find the notice, read it, and check whether the case on its shelf is the one named.

**[0:29] Point at the four grey pills under "Pages watched by Tavily".**

> **B:** We measured this morning: the FDA's data feed lists a recall a median of thirty-six days late. The state and King County pages have no feed at all.

**[0:41] Click "Replay newest notice". The granola notice drops back to "Found".**

> **A:** So Sift watches these four pages with Tavily, on its own. I'll make it forget one notice so you can watch it find it again, live.

**[0:52] Point at the right-hand panel, "How it got here", as each step appears.**

> **A:** Tavily Extract compares the page with last time and spots a new link: a peanut recall on the Washington State page. Tavily fetches the notice. Claude reads it.

*If the sheet has not printed yet, A adds:* "That's Claude Fable 5.2 with structured output, reading seven thousand characters of legal text."

**[1:08] The sheet prints: "8 cases to pull". Point at the card under "What to pull".**

> **B:** There's the pull sheet. Eight cases in our sample kitchen, Dry Storage One, Shelf A, matched on the lot code. Nobody asked it anything.

**[1:18] Scroll the right-hand panel down through "What Claude read".**

> **A:** Claude read the company, the hazard and the lot codes, each with the exact sentence it came from. It also judged that this reaches Washington: it shipped nationwide. And Tavily Search plus Claude found the company's other brands, with sources.

**[1:35] Click the cereal notice in "Notices found". Point at the three cards in turn.**

> **A:** Claude never decides what to pull. Code drops any code that isn't on the page, and a deterministic matcher decides. This cereal recall: twenty-two products, two hundred sixty-two codes. Recalled lot: pull. Same barcode, unlisted lot: Sift says so and leaves it to a person. No lot: held.

**[2:00] On the first PULL card, type a name and click "Confirm pulled". Then click "Data feed only".**

> **B:** Nothing is cleared without a name. And here's what the official feed knows about this recall today: nothing.

**[2:14] Click "Live pages (Tavily)". Scroll to "Add this kitchen's own records". Choose `test-case-label.png`. Wait for the row.**

> **B:** No spreadsheet needed for a real kitchen: photograph a case label. This is a test label. Claude reads it into a row; you check it and add it.

**[2:32] Click "Add to kitchen records". Scroll up to "What to pull": a new PULL card appears.**

> **A:** Matched straight away: that lot is recalled too.

**[2:38] Scroll to the top. Point at the row of figures under the number.**

> **A:** Tavily watches, fetches and searches. Claude reads the notices, makes the Washington call, finds the brands and reads the photos. My earlier matcher makes the decision.
>
> **B:** Next: one real Seattle kitchen for a month.

**[2:50] Stop recording.**

## If something goes wrong while recording

- **The replay takes longer than about 35 seconds.** Keep talking with the extra line above. If it still hasn't printed, stop, re-seed, and record again. Do not cut the wait out of the middle of the run: "it works, live" is the point of the video.
- **The photo step fails or is slow.** It took about 11 seconds when tested. If it fails, skip it: go straight from the data-feed line to the closing line. You land at about 2:30.
- **A page pill shows "saved copy" or "error".** That page could not be fetched just then. The replay notice comes from the Washington State page, so the demo still runs. Say nothing about it.
- **You go over 3:00.** Drop the brand-names sentence at 1:18 and "No spreadsheet needed for a real kitchen". Those two save about 8 seconds.

## Re-seed between takes

A take signs a line and adds a photo row, so reset before the next one. Stop the app first (Ctrl+C in its window), then:

```powershell
.\.venv\Scripts\python.exe scripts\seed_seattle.py
```

```powershell
.\.venv\Scripts\python.exe -m pullsheet.main --port 8010
```

Wait about two and a half minutes for both sheets before you record.
