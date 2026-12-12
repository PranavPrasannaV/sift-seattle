# Demo walkthrough

Everything on screen is real except the kitchen, which is a sample and says so.

## Before you present

```bash
python scripts/seed_seattle.py     # about 20 seconds; needs the network
python -m pullsheet.main           # add --port 8010 if 8000 is taken
```

Open `/live` and **wait about two and a half minutes**. The seed takes a baseline of the four pages and takes two current notices back out of it, so the watcher finds them by itself: the granola sheet prints about a minute after start, the cereal sheet about a minute and a half after that. (Measured on the build machine: 58 s and 152 s from a cold start.)

Now you have two real pull sheets on screen and a **Replay newest notice** button that re-runs the granola notice live in about 26 seconds.

## The two-minute video

Start recording with both sheets already printed.

| Time | Do | Say |
|---|---|---|
| 0:00 | Show the top of the page | "I'm Pranav, track Ready for Anything. Seattle schools serve about 20,000 meals a day. When a food is recalled, a kitchen manager has to notice, read the notice, and work out if the case on the shelf is the one named. Sift does that without being asked." |
| 0:15 | Press **Replay newest notice** | "It watches four pages with Tavily: USDA, FDA, Washington State Department of Health, and Seattle and King County. Two of these have no data feed at all. The FDA's feed lists a recall a median of 36 days late. I measured that this morning. I've just made it forget one notice, so watch it find it again." |
| 0:40 | Granola sheet prints | "Found on the state page. Left: the notice, fetched by Tavily. Middle: what Claude read, each field with the sentence it came from. Right: the pull sheet. Eight cases of granola, Dry Storage 1, Shelf A, matched on the lot code." |
| 1:00 | Point at the timeline row | "Every step, the tool that did it, and how long it took. Claude does not decide what to pull. It reads; plain code checks every code is on the page; a deterministic matcher decides." |
| 1:10 | Click the cereal notice in the list | "This one came off the FDA page earlier: 22 products, 262 codes, read in about a minute. Nine cases to pull. This case has a recalled lot. This one has the same barcode and a different lot, so Sift says so and leaves it for a person. This bin has no lot at all, so it is held." |
| 1:35 | Type a name, press **Confirm pulled** | "Nothing is cleared without a name. One signature, written to an audit trail." |
| 1:45 | Press **Data feed only** | "And this is what the official data feed knows about this recall today: nothing." |
| 1:55 | Back to the top | "Next: one real kitchen for a month." |

## The three-minute live demo (finals)

Order the judges asked for: who and track, problem, live demo, how Claude and Tavily power it, what's next.

1. **Who and track (10 s).** As above.
2. **Problem (25 s).** 20,000 meals a day; the feed is 36 days late; state and county pages have no feed.
3. **Live demo (100 s).** Have the app running with both sheets printed. Press **Replay newest notice** and narrate the three panels while it works (about 26 seconds). Then open the cereal notice, sign one line, and press **Data feed only**.
4. **How it is built (30 s).** Tavily: Monitor (the watch against a baseline), Extract (the notice and its PDF), Search for the firm's other brand names (Entity). Claude: structured reading with quotes, the Washington decision, brand names, and case labels from a photo. Then the guardrail: code checks the codes, a matcher decides, a person signs.
5. **What's next (15 s).** One real kitchen for a month, timed from publication to signature.

If the network drops: every page fetch falls back to its last good copy and the screen marks it "saved copy". The pull sheets already on screen stay.

## If you have ten spare minutes: make the kitchen real

Scroll to **Add this kitchen's own records**, photograph any case label or delivery invoice, check the rows Claude read, and add them. They go through Sift's ordinary import and are matched against every live notice at once. A real label on screen is worth more than any sample row.

## Questions to expect

- **"Is the kitchen data real?"** No. The banner says so. The notices, pages, codes and timings are. The photo step is how a real kitchen gets on.
- **"What if Claude misreads a code?"** Code drops any code that is not on the page character for character. A dropped code can only make Sift hold more. And the line shows the sentence it came from.
- **"Why not just use the FDA API?"** It is a median of 36 days late, has no USDA meat or poultry, and the state and county pages have no API.
- **"Is the demo staged?"** One thing is: the seed forgets two real notices so the watcher finds them again. The fetch, the reading and the match run live each time.
- **"What existed before today?"** The matcher, the pull sheet and the audit trail (my earlier project, first commit). Built today: the watcher, the reading step, the screen, the Seattle scope (second commit onward).
- **"Does Seattle Public Schools use this?"** No. Nobody there has seen it.
