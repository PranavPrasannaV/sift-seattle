# Two-minute video: shot list and voiceover

Two voices. **A** is Pranav, who built it, and carries the how. **B** is the teammate, who carries the problem and the moments a person cares about. Swap the names in the first line.

Target length is **1:48**: twelve seconds of margin under the two-minute limit. The spoken part is about 260 words, which takes about 1:45 at a normal pace, plus the pauses while you click.

## Why it is shaped this way

The judges score four things equally, and a tie goes to local impact. The time is split to match:

| Rubric line | Where it is earned | Seconds |
|---|---|---|
| Local impact | 0:05–0:22 Seattle kitchens, the 36-day gap, state and county pages with no feed | 17 |
| It works | 0:22–1:32 one live run, start to finish, on real government pages, no cuts | 70 |
| Real Claude + Tavily | named at every step as it happens, then counted at 1:32 | spread through, plus 14 |
| Demo clarity | one screen, one action at a time, every claim on screen when it is said | all of it |

Three rules the script follows:

- **Say it when it is on screen.** Every line points at something the viewer can see at that moment.
- **One word per idea.** It is always a "notice", a "pull sheet", a "shelf". No "pipeline", "ingest", "LLM", "entity resolution".
- **Engineers get one precise line each beat.** "Structured output", "deterministic matcher", "every code checked against the page". That is the part that earns their score; the rest stays plain.

## Before you press record

1. The app is running and both pull sheets are printed. Open `http://127.0.0.1:8010/live`. You should see two notices, both **MATCHED**. If not, run the two commands at the bottom and wait about two and a half minutes.
2. Make the browser full screen (F11) at 1920×1080 and set the zoom to **125%** (Ctrl and +). The text is then readable on a projector and the right-hand panel still fits.
3. Click the **KIND granola** notice so it is selected. Scroll to the top.
4. Nothing should be signed yet. If you rehearsed and signed a line, re-seed (bottom of this page).
5. Record with Windows Game Bar: **Win+Alt+R** starts and stops, **Win+Alt+M** toggles the mic. Sit together at one mic. OBS works too.

## The script

**[0:00] Screen: top of the page, granola sheet showing.**

> **A:** I'm Pranav, and this is [teammate]. This is Sift, for the Ready for Anything track.

**[0:05] Point at the big number, then at the row of four grey pills.**

> **B:** Seattle schools serve about twenty thousand meals a day. When food is recalled, every kitchen has to find the notice, read it, and check its own shelves.
>
> **B:** The FDA's data feed lists a recall a median of thirty-six days late. We measured that this morning. The state and King County pages have no feed at all.

**[0:22] Click "Replay newest notice". The granola notice drops back to "Found".**

> **A:** So Sift watches all four pages with Tavily, on its own. I'll make it forget one notice so you can watch it find it again.

**[0:30] Point at the right-hand panel, "How it got here", as each step appears.**

> **A:** Tavily Extract spots a new link: a peanut recall on the Washington State page. Tavily fetches the notice. Claude reads it into fields with structured output: company, hazard, lot codes, each with the sentence it came from. And it decides this shipped nationwide, so it reaches Washington.

*If the sheet has not printed by the end of that line, A adds:* "That's Claude Fable 5.2 reading seven thousand characters of legal text."

**[0:52] The sheet prints: "8 cases to pull". Point at the card under "What to pull".**

> **B:** There's the pull sheet. Eight cases in our sample kitchen, Dry Storage One, Shelf A. The lot matches. Nobody asked it anything.

**[1:02] Click the cereal notice in "Notices found". Point at the three cards in turn.**

> **A:** Claude never decides what to pull. Code drops any code that isn't on the page, and a deterministic matcher makes the call. This cereal recall: twenty-two products, two hundred sixty-two codes. Same barcode, different lot? Sift flags it for a person. No lot? Held.

**[1:20] On the first PULL card, type a name and click "Confirm pulled". Then click "Data feed only".**

> **B:** Nothing is cleared without a name. And this is what the official feed knows about this recall today: nothing.

**[1:32] Click "Live pages (Tavily)" again. Point at the row of figures under the number.**

> **A:** Tavily watches the pages, fetches the notices, and searches for the company's other brands. Claude reads each notice, makes the Washington call, names the brands, and reads case-label photos into inventory.
>
> **B:** Next: one real Seattle kitchen for a month.

**[1:48] Stop recording.**

## If something goes wrong while recording

- **The replay takes longer than about 35 seconds.** Keep talking with the extra line above. If it is still running, stop, re-seed, and record again. Do not cut the wait out of the middle of the run: "it works, live" is the point of the video.
- **A page shows "saved copy" or "error".** That page could not be fetched just then. The replay notice comes from the Washington State page, so it still runs. Say nothing about it.
- **You go over 2:00.** Drop "We measured that this morning" and "names the brands". Those two save about 4 seconds.

## Re-seed between takes

Stop the app first (Ctrl+C in its window), then:

```powershell
.\.venv\Scripts\python.exe scripts\seed_seattle.py
```

```powershell
.\.venv\Scripts\python.exe -m pullsheet.main --port 8010
```

Wait about two and a half minutes for both sheets before you record.
