# System explanation: the whole process, step by step

This is a guide to understanding the Shortfall Investigator System from start to finish. It follows one well, W-112, through every step, so each idea has a real example next to it. Every step is explained the same way: **what it is**, **what it does**, **how it does it**, and **what it found for W-112**.

## Contents

1. The problem, in one paragraph
2. The big picture
3. The data the system works on
4. Stage 0: the morning list
5. The 12 investigation stages
6. The three branches
7. Where the AI models are used, and how they are kept honest
8. What comes out: the brief and the trace
9. The app and its five tabs
10. The evaluation: how we know it is right
11. Words to know
12. The whole system in one minute

## 1. The problem, in one paragraph

An oil company runs hundreds of wells. Every morning, engineers compare yesterday's production for each well with its forecast. When a well comes in short, someone has to find out why, quickly, because every day of lost oil costs money. The answer is spread across many places: production numbers and pressures, maintenance work orders, scribbled shift notes, well tests, and a calendar of outages and planned work. The records often disagree with each other, a loss can have more than one cause, and the obvious explanation is sometimes wrong. This system does that investigation and writes a short brief: what caused the loss, the evidence, how sure it is, and what to check next.

## 2. The big picture

The work moves in one direction, top to bottom:

1. **Data:** a synthetic oilfield of 300 wells over 180 days.
2. **Morning list:** which wells came in short yesterday?
3. **The engineer picks a well.**
4. **Twelve stages** investigate it. Nine are plain code; three use a Claude model for language work.
5. **The brief and the trace** are saved. The engineer can approve, correct or reject the brief first.
6. **The evaluation** checks the answers against the known truth.

The main design idea: **code makes every decision, and the AI models only do the jobs that need language.** Claude Haiku reads the shift notes, and Claude Sonnet checks for contradictions and writes the brief. Finding the loss, weighing the evidence, splitting the loss and judging confidence are fixed rules in code. That makes every answer repeatable and traceable to the records behind it. The diagram of this flow is in `docs/ARCHITECTURE.md`.

## 3. The data the system works on

**What it is:** two databases, `data/practice.duckdb` and `data/heldout.duckdb`, built by `python -m datagen.generate`. Both describe the same invented oilfield with different problems planted in it.

**What is in each database:**

| Table | What it holds |
|---|---|
| `wells` | 300 wells: name, field, battery, power feeder, gathering line, oil or gas, type of lift, metered or allocated |
| `daily_production` | One row per well per day for 180 days (01/01/2026 to 06/29/2026): oil, gas, water, hours run, tubing, casing and line pressure, choke |
| `forecasts` | The expected volume per well per day, with when each forecast was made |
| `shift_notes` | About 3,100 handover notes written the way crews write: shorthand, typos, nicknames like "112" or "12-1H" |
| `work_orders` | Maintenance jobs: what, which well, opened and closed when |
| `events` | The calendar: power outages, storms, planned shutdowns, buyer cutbacks |
| `well_tests` | Separate measurements of each well's real rate |
| `facility_daily` | Each battery's daily totals and equipment status |
| `past_cases` | 150 solved problems from 2024 and 2025 |

**The planted problems:** 60 scenarios with known answers, 40 in practice and 20 in held back. Some have one clear cause, some have two causes at once, some have a red herring (a tempting clue that is not the cause), some hit a whole group of wells, and some are not real losses at all. The true answers are in `ground_truth/`, which only the evaluation reads.

**The time rule:** an investigation happens on a morning at 7:00 AM and can only see the past. `investigator/db.py` hides everything after the day before: production up to yesterday, notes written before 7:00 AM, and work orders as they stood that morning. The system can never peek at the future.

## 4. Stage 0: the morning list

**What it is:** the list an engineer looks at first thing: which wells fell short yesterday.

**What it does:** gives every well one of three labels for a production day: **Shortfall**, **Watch** or **Noise**.

**How it does it** (`investigator/detector.py`):

1. Converts oil and gas to one unit, barrels of oil equivalent (boe): oil barrels + gas in thousand cubic feet ÷ 6.
2. Works out the **gap** for each well: (Forecast − Actual) ÷ Forecast.
3. Works out each well's **wobble**: how much its gap normally changes from one day to the next. It takes the middle value of those daily changes over the previous 30 days and multiplies it by 1.25. A steady well has a small wobble and a jumpy well a large one, so "unusual" means unusual for that well.
4. Labels each well:
   - **Shortfall:** the gap is over 10%, over twice the wobble, and over 20 boe a day.
   - **Watch:** a smaller gap, but below forecast 5 days in a row, or drifting down over 14 days.
   - **Noise:** below forecast, but within the well's normal wobble.

**W-112:** on 03/14/2026 it was forecast at 306.4 boe and produced 0. Its wobble is about 6%, so a 100% gap is far beyond normal. It tops the Shortfall list.

## 5. The 12 investigation stages

The engineer picks W-112, and the investigation runs the next morning, 03/15/2026.

### Stage 1: Intake

**What it is:** sizing up the loss.

**What it does:** finds how big the loss is, when it started, and whether it was sudden or gradual.

**How it does it** (`investigator/intake.py`): it tries every possible start day over the last 45 days. For each, it fits two simple pictures to the gap: flat before the start, then either a sudden step or a steady slide after it. The best-fitting start day wins. If the loss reached at least 60% of its size within the first two days, it is **sudden**; otherwise **gradual**. Then it measures the loss window against the 14 days before: lost volume for oil, gas and water, water cut, pressures, hours lost and choke changes.

**W-112:** the loss started on 03/14 and was sudden. 306.4 boe lost in one day, all three phases fell to zero, 24 hours of run time lost, tubing pressure fell from about 193 to 89 psi and casing pressure rose from about 275 to 306 psi.

### Stage 2: Reality check

**What it is:** asking "is this loss real, or only on paper?" before hunting for a broken part.

**What it does:** checks four ways a well can look short without losing a barrel.

**How it does it** (`investigator/reality_check.py`):

- **Stale forecast:** the forecast is old or a generic curve, and the gap has grown slowly for months. The forecast is wrong, not the well.
- **Allocation error:** at the Red Mesa batteries, each well's volume is a share of the battery total. If a stopped neighbour still reports 24 hours, it keeps getting a share and every other well looks short.
- **Meter fault:** a metered well reads zero while its pressures show it flowing all day.
- **Sensor problems:** pressures missing or frozen, so later stages should not trust them.

Each finding has a strength and record IDs. This stage never ends the investigation, because a paper loss can hide a real one.

**W-112:** the forecast was 90 days old, and the last well test before the loss (WT-0912 on 03/02) measured 266 boe/d against 311 forecast. Only a weak hint, so the loss is treated as real.

### Stage 3: Scoping

**What it is:** asking "is this one well's problem, or did a whole group drop together?"

**What it does:** checks every group the well belongs to: its power feeder (electric wells only), its battery, its gathering line, and its field or area.

**How it does it** (`investigator/scoping.py`): for each group, it asks whether each member dropped more than 10% around the day the loss started. If at least half the group dropped together, the cause is shared. A calendar event aimed at the group also counts when at least 3 wells dropped hard. Then it checks whether this well is clearly **worse than its group**. If so, the shared event is part of the story but the well has its own problem too.

**W-112:** all 25 electric wells on power feeder F-7 dropped together, and the calendar shows outage EV-031 on F-7. So a power outage is involved. But W-112 lost 100% and stayed down while its neighbours came back, so it also has its own problem.

### Stage 4: Context

**What it is:** gathering the file an engineer would pull up.

**What it does:** collects every record the later stages may need into one evidence pack.

**How it does it** (`investigator/context.py`): it takes shift notes, work orders, events, well tests, battery totals and the neighbours' production, from 14 days before the loss started up to yesterday. It also lists every record ID in the pack, so Stage 12 can later catch any ID that was not really there.

### Stage 5: Note reading (Claude Haiku)

**What it is:** turning messy shift notes into clear facts.

**What it does:** reads notes like "12-1H ESP trippd on OL" and writes down facts: which well, what was observed, and whether it was running afterwards.

**How it does it** (`investigator/note_reading.py`):

1. Sends the notes to Claude Haiku in batches of 20, with a list of the wells and the nicknames crews use for them.
2. Haiku fills in a fixed form, one fact per observation. It records what was seen ("tripped on overload", "won't restart"), never the cause.
3. Code then checks every fact:
   - The note ID must be one that was sent.
   - The well must be on the list.
   - One of the well's names must really appear in the note.
   - If a nickname fits two wells, both are listed and the match is marked unsure.
4. Code adds what it can work out for certain. A note written before 7:00 AM belongs to the previous production day.

**W-112:** N-2231 "112 wont restart" (03/14, 18:40), N-1202 "12-1H ESP trippd on OL" (03/12), and N-2240 "12-1H back on" (06:05).

### Stage 6: Candidates

**What it is:** the starting list of possible causes.

**What it does:** starts from all 21 causes and removes only those that are physically impossible for this well.

**How it does it** (`investigator/candidates.py`): each cause says which wells it can affect. A rod pump failure cannot happen to an ESP well, liquid loading only happens in gas wells, and an allocation error needs an allocated well. Everything else stays, even if it looks unlikely, so it is weighed with evidence instead of being dropped quietly.

**W-112:** 5 causes removed (rod pump failure, gas lift problem, liquid loading, hydrates or freezing, allocation error), leaving 16.

### Stage 7: Evidence

**What it is:** gathering the case for and against each cause.

**What it does:** runs each cause's rules over the measurements and the evidence pack. Each piece of evidence is **for** or **against**, **strong**, **moderate** or **weak**, and comes with one plain sentence and its record IDs.

**How it does it** (`investigator/evidence.py` and `investigator/causes.py`): first it measures the well once: how far each phase fell, and how water cut, pressures, hours and choke moved. Then each cause's rules look for its signs. For example, the ESP rule looks for notes about trips or no restart, zero hours, and tubing falling with casing rising. The rules are written separately from the data generator, so the system is not just recognising its own planted patterns.

**W-112, for ESP failure:** "won't restart" (strong), earlier overload trips (moderate), 24 hours lost (moderate), tubing fell to line pressure (weak), casing rose 31 psi (weak). **Against water breakthrough:** the water cut has not risen.

### Stage 8: Contradictions (Claude Sonnet)

**What it is:** finding records that cannot both be true.

**What it does:** catches cases where, for example, a crew wrote "back on" but the meter shows the well ran 0 hours. Trusting the wrong record gives the wrong answer.

**How it does it** (`investigator/contradictions.py`):

1. Builds a case file of the well's daily rows, the note facts, work orders, events and tests.
2. Claude Sonnet lists pairs of records about the same well and day that cannot both be true.
3. Code checks every pair and decides which to trust with five rules, in order:
   - A measured value beats a crew note.
   - A measured value beats an allocated number.
   - A well test under 30 days old beats allocation.
   - A later note beats an earlier one.
   - A note beats an allocated number when a measured pressure agrees with the note.
4. Code also runs its own checks, so an obvious clash the model missed is still caught.
5. Evidence that rests only on a record not to believe is set aside.

**W-112:** N-2240 says "back on" at 06:05, but the production record shows 0 hours run. The measured value wins, so N-2240 goes on the list of records not to believe.

### Stage 9: Scoring and the loss split

**What it is:** adding up the evidence and deciding which causes are real.

**What it does:** scores every cause, keeps the strong ones, and shares out the lost volume between them.

**How it does it** (`investigator/scoring.py`):

- **Score:** strong is 3 points, moderate 2, weak 1. For adds, against subtracts, and set-aside evidence counts for nothing. A cause is **kept** at 4 points or more.
- **Split:** causes whose effect can be measured get exactly that first. A power outage gets its hours times the well's forecast rate. What is left goes to the other kept causes in proportion to their scores. Anything no cause explains is reported as **unexplained**, never forced onto a cause.
- **No cause kept:** the best-scoring cause is named as a **best lead**, clearly marked as not confirmed.
- **Real or paper:** if the causes are a stale forecast, an allocation error or a meter fault, the loss is only on paper.

**W-112:** ESP failure 9 points, power outage 8, all others 0 or below. The outage lasted 7.5 hours, so it gets 31% of the loss. The ESP gets the remaining 69%.

### Stage 10: Confidence

**What it is:** how sure the system is, and why.

**What it does:** gives **High**, **Medium** or **Low** from a six-point checklist on the leading cause.

**How it does it** (`investigator/confidence.py`):

1. **Strong score:** 8 points or more.
2. **Two kinds of source:** for example notes and pressure, so one bad record cannot carry the answer.
3. **Timing fits:** the loss has the shape this cause usually has.
4. **No open contradiction:** nothing it rests on is disputed.
5. **Clear lead:** no competing cause within 2 points.
6. **Loss accounted for:** no more than 25% unexplained.

All six pass: High. One fails: Medium. Two or more fail, or nothing was kept: Low. Every failed check says what would raise the confidence, so the engineer knows what to go and look at.

**W-112:** all six pass, so High.

### Stage 11: The brief (Claude Sonnet)

**What it is:** the write-up for the morning call.

**What it does:** turns the findings into a short brief.

**How it does it** (`investigator/brief.py`): code gathers every finding, number and record ID into one block. Claude Sonnet fills in a fixed form: headline, what happened, causes, what looked guilty but is not, records to doubt, a confidence note, and next steps. The model can only use what is in the findings. Code then lays it out and adds the confidence checklist and up to 3 **similar past cases** from `past_cases`. Those are a reminder only and never add points. If the model cannot be reached, code writes a plain brief from the same findings.

### Stage 12: Validation

**What it is:** the final check before anyone reads the brief.

**What it does:** compares the brief with the findings, fixes what it can and flags the rest.

**How it does it** (`investigator/validate.py`):

- **Fixed:** a cause that was not kept is removed and a missing one added; a wrong share is replaced; an unknown record ID is removed; a confidence level that does not match is corrected.
- **Flagged at the top of the brief:** a number or date that appears nowhere in the findings, or a paper loss whose headline does not say so.

Then the brief and the full trace are saved. The brief is saved twice: as Markdown, and as an A4 PDF beside it (`investigator/brief_pdf.py`), ready to download, print or email.

**W-112:** 4 record IDs and 22 numbers checked, no problems.

## 6. The three branches

The stages run as a LangGraph graph (`investigator/graph.py`), so the path can branch. Code, not the model, decides every branch.

| Branch | When | What happens |
|---|---|---|
| **Shared route** | Stage 3 finds the whole group dropped | Adds up the whole group's loss, so the brief can say how much the battery or feeder lost in total, not just this well |
| **Second look** | Stage 10 gives Low confidence, the first time only | Gathers 30 days of records instead of 14, looks three times further back for notes and work orders, then runs note reading, evidence, contradictions, scoring and confidence again. Both results are kept in the trace |
| **Engineer review** | Review is switched on | Pauses after Stage 12. Approve adds "Approved." at the end; a correction adds the engineer's words; Reject puts a "do not use" warning at the top. The decision is saved in the brief and the trace. It does not change the causes or scores |

## 7. Where the AI models are used, and how they are kept honest

| Stage | Model | Its job | How code checks it |
|---|---|---|---|
| 5 | Claude Haiku 5.5 | Read shift notes into facts | Note IDs, well names, nicknames and timestamps checked; missed mentions listed |
| 8 | Claude Sonnet 5.5 | Spot records that cannot both be true | Code applies the trust rules itself and runs its own checks |
| 11 | Claude Sonnet 5.5 | Write the brief | Stage 12 checks every cause, share, ID and number |

**Other safeguards** (`investigator/llm/client.py`):

- The models must answer by filling in a fixed form. An answer that does not fit is sent back once with the error.
- Prompts are kept as files in `investigator/prompts/` with a version number.
- Every answer is cached in `cache/`, keyed by the model, the prompt version and the input. A repeat run is instant, free and identical.
- Every call records its tokens, time and cost.

## 8. What comes out: the brief and the trace

**The brief**, saved in `outputs/briefs/W-112_20260315.md`, with the same brief as a PDF in `outputs/briefs/W-112_20260315.pdf`:

| Part | For W-112 |
|---|---|
| Headline | W-112 lost 306.4 boe from 03/14/2026: ESP failure and power outage (High confidence) |
| What happened | Of 306 boe lost: ESP failure 69% (211 boe), power outage 31% (96 boe) |
| Causes | Each cause with its share, boe and the evidence, with record IDs |
| Records not to believe | N-2240 says "back on", but the meter shows 0 hours |
| Confidence | High, with all six checks and why each passed |
| Next steps | What the engineer should check or do in the field to confirm the causes, written from the findings |
| Similar past cases | PC-022, PC-028, PC-043: ESP failures fixed by replacing the pump or motor in 4 to 5 days |

**The trace**, saved in `outputs/traces/W-112_20260315.json`: every stage's full output, every model call (model, prompt version, cached or not, tokens, seconds), the validation, the review decision, and speed, tokens and cost per stage. Anyone can follow exactly how the answer was reached.

## 9. The app and its five tabs

Start it with `python -m app`. It opens in the browser, with the title "Shortfall Investigator System" at the top.

### Tab 1: Morning list

**What it is for:** finding which wells fell short and picking one to investigate.

| Part of the screen | What it does |
|---|---|
| Data set | Practice or Held back: which database to use |
| Demo scenario | Picks a planted case (for example "SC-P07 · W-112 · 03/14/2026") and fills in the day and the well. It shows only the ID, well and day, never the answer |
| Production day | The day to check, anywhere from 01/01/2026 to 06/29/2026 |
| Show | Shortfall, Watch, Noise or All |
| Load the list, Previous day, Next day | Load the list for the day, or step one day back or forward |
| Data available | The date range, and a note that the first 14 days have little history |
| Counts | How many wells are Shortfall, Watch and Noise that day |
| The table | Well, name, battery, forecast, actual, lost boe/d and gap %. Click a header to sort, click a row to select a well |
| Selected well | The well's lift, battery, power feeder, gathering line, field, that day's numbers and its usual wobble |
| Options | "If the answer is unsure, look further back (30 days)" switches the second look on or off; "Let me approve or correct the brief before it is saved" switches the review on or off |
| Investigate | Runs the 12 stages and moves to the Investigation tab |
| How to read this table | Explains battery, boe, lost, gap, the three labels and wobble |

### Tab 2: Investigation

**What it is for:** watching the investigation run and reading the result.

| Part of the screen | What it does |
|---|---|
| Stage strip | The 12 stages light up as they finish, with a note if the second look runs |
| Badges | Confidence (High, Medium or Low), real or paper loss, sudden or gradual and for how many days |
| Split bar | Each kept cause's share of the loss in colour, plus any unexplained part |
| The brief | The full brief, as in section 8 |
| Checked by code | How many record IDs and numbers Stage 12 checked, model calls, and the time taken |
| Engineer review | Approve, Approve with a correction (text needed) or Reject, then Save my decision. Nothing is saved until then |
| Download: brief (PDF and Markdown) and trace | Download buttons for the three files: the PDF first, then the Markdown brief and the JSON trace |
| Speed, tokens and cost | One row per stage: seconds, model calls, calls from the cache, input and output tokens, cost in dollars, and a total. Cached calls cost nothing, and the engineer's review time is not counted |

### Tab 3: Evidence and trace

**What it is for:** seeing exactly why the system reached its answer.

| Part of the screen | What it does |
|---|---|
| Causes by score | Every scored cause with its score, whether it was kept and its share |
| Ruled out before scoring | The causes Stage 6 removed and why |
| Show the evidence for | Pick a cause to see each piece of evidence: points, source, what it shows and the record IDs |
| Contradictions | Each clash found, which record was trusted, by which rule, and whether code or the model found it |
| Reality check | The paper-loss findings from Stage 2 |
| Model calls | Every call: model, prompt and version, cached or not, tokens, seconds and cost |
| Raw trace | Every stage's full output, folded away |

### Tab 4: Sources traced

**What it is for:** tracing every piece of the investigation back to where it came from. It follows whichever run is open on the Investigation tab, and calls no model.

| Part of the screen | What it does |
|---|---|
| Header | The well and morning, and the pack fingerprint: a hash of the pack's content, the same every time the same well and day are run |
| Download source records (PDF), Download as CSV | The whole pack as a file, saved in `outputs/sources/` |
| 1 · The well | The well's row from the `wells` table |
| 2 · The forecast it was judged against | The latest forecast made on or before the production day, next to the actual for that day |
| 3 · Everything the investigation read | Each table and settings file, what was read (wells, days, battery), rows read and how many are cited |
| 4 · Records the brief and evidence cite | Every cited record: its table, when, how it was used (for or against a cause, a contradiction, a similar past case) and what it says |
| Show the full record | Pick a record to see its full row, where it lives, the brief sections that cite it, and the SQL to check it yourself |

How it stays the same on a rerun: it is built by `investigator/sources.py` only from the investigation's results and the database, leaves out times and token counts, and sorts everything by table and record ID.

### Tab 5: Evaluation

**What it is for:** showing how often the system is right. It reads the saved report and calls no model.

| Part of the screen | What it does |
|---|---|
| Data set | Held back (shown first, the fair test) or Practice |
| Four tiles | Main cause right, scope right, real or paper loss right, and high confidence right, each with the other set's number beside it and a one-line meaning |
| Is the confidence honest? | Bars showing how often High, Medium and Low answers were right |
| Other checks | All causes found, loss split accuracy, red herrings, contradictions, invented IDs, loss start, sudden or gradual |
| Every scenario | Each case's answer key next to what the system found, with Yes or No |

## 10. The evaluation: how we know it is right

**What it is:** `python -m evaluation.run --split practice` (or `heldout`) runs the investigator on every planted scenario and scores each answer against its answer key.

**What it checks** (`evaluation/metrics.py`): the main cause, every cause worth 10% or more, how close the split is, the scope, real or paper, red herrings avoided, contradictions caught, record IDs invented, the loss start and the shape.

**Three shortcuts to beat** (`evaluation/baselines.py`): always guess the most common cause; guess from lift type and shape; copy the cause of the most similar past case.

**Two sets, kept apart:** the practice set was used to tune the rules. The held-back set was only ever run to report, so its numbers are the honest ones.

**Live results, held back:** main cause right 70% against 45% for the best shortcut; scope right 100%; real or paper right 95%; every High answer right; no invented records. Across both sets, High answers were right 100% of the time, Medium 80% and Low 68%, so the confidence label means something. The weakest areas are liquid loading in gas wells and telling scale from paraffin.

## 11. Words to know

| Word | Meaning |
|---|---|
| boe | Barrels of oil equivalent: oil barrels + gas Mcf ÷ 6, so oil and gas can be added together. One barrel is about 159 litres |
| Forecast | The volume a well is expected to produce each day |
| Gap | (Forecast − Actual) ÷ Forecast |
| Wobble | How much a well's gap normally changes from day to day |
| Battery (CTB) | The site where a group of wells' oil and gas is separated, measured and stored |
| Power feeder | The power line supplying a group of electrically lifted wells |
| Gathering line | The pipeline carrying a group of wells' flow to the battery |
| Allocation | Splitting a battery's measured total between its wells, used at Red Mesa |
| ESP | Electric submersible pump, a pump deep in the well |
| Rod pump, gas lift, natural flow | Other ways of lifting fluid to surface |
| Tubing and casing pressure | Pressures inside and around the production pipe; how they move shows what is happening downhole |
| Water cut | The share of produced liquid that is water |
| Choke | A valve at the wellhead that limits flow |
| Red herring | A tempting clue that is not the real cause |
| Paper loss | A shortfall in the numbers with no oil actually lost |
| Trace | The saved record of every step of one investigation |

## 12. The whole system in one minute

Every morning the system compares each well's production with its forecast and lists the wells that fell short beyond their normal wobble. For a chosen well, twelve stages work out the size, start and shape of the loss, whether it is real, and whether a whole group dropped. They gather the records, read the shift notes with Claude Haiku, list the possible causes, and gather evidence for and against each. They find contradicting records with Claude Sonnet and fixed trust rules, score the causes, split the loss, and set the confidence from a checklist. Claude Sonnet writes a brief that code then checks line by line. The engineer can approve, correct or reject it, and everything is saved in a trace. Tested on 20 held-back cases it had never seen, it found the main cause 70% of the time against 45% for the best simple method, and every High-confidence answer was right.
