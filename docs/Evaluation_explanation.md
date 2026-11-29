# Evaluation explanation: the test scenarios, the held-back set, and how we know the answers are right

The assignment asks: "Show us how you know your system's answers are right." This document explains how that was done: what the test scenarios are, why they are split into a practice set and a held-back set, how each answer is scored, what the live results were, where the system goes wrong, and what the app's Evaluation tab shows.

## Contents

1. The idea in one paragraph
2. The test scenarios: what they are and how they are made
3. Two sets: practice and held back, and why
4. How one scenario is run and scored
5. The three shortcuts to beat
6. Is the confidence honest?
7. The live results
8. Every scenario, one by one
9. Where it goes wrong, and why
10. Time and cost
11. The Evaluation tab in the app
12. Honest limits
13. How to run it yourself

## 1. The idea in one paragraph

You cannot prove a system is right on real data unless you already know the real answers, and with real shortfalls nobody does for certain. So the data generator **plants** problems into a healthy synthetic field, the way real wells break, and writes down the true answer for each one. The investigator is then run on every planted problem without ever seeing the answers, and its brief is compared with the truth. To make the comparison fair, the problems are split into a **practice set**, used while building and tuning, and a **held-back set**, kept aside and run only to report. To show the system adds something, it is also compared with three simple shortcuts an engineer might use instead.

## 2. The test scenarios: what they are and how they are made

**What a scenario is:** one planted problem on one well, with a known answer. For example, SC-P07: W-112's pump fails during a power outage on 03/14/2026, and the answer key says ESP failure caused 66% of the loss and the outage 34%.

**How they are made** (`datagen/scenarios.py`): the field starts healthy, with only normal noise. The generator then breaks it on purpose, in three layers:

1. **Changes to production.** It stops a well for some hours, slows it down, chokes it back, lets water in or moves its pressures, and records exactly how much volume each change took.
2. **The records a real problem leaves behind.** One function per cause writes what crews and systems would really produce: events, work orders and shift notes. The notes describe **symptoms** ("wont restart"), never the diagnosis ("the ESP failed").
3. **Scenario recipes.** These combine the above into five kinds of test, add red herrings and contradictions, and write the answer key.

**The five kinds of scenario:**

| Kind | What it tests | Example |
|---|---|---|
| **Clean** | One clear cause | SC-H06: an ESP failure, nothing else going on |
| **Multi cause** | Two causes at once, and splitting the loss between them | SC-P07: ESP failure 66% plus power outage 34% |
| **Red herring** | A tempting clue that is **not** the cause | SC-P15: W-087 has been sliding since 03/01 from scale after its inhibitor pump stopped; a freeze warning on the morning it is flagged looks guilty, but W-087 is an oil well and the decline began weeks earlier |
| **Shared** | A whole group of wells dropping together | SC-P32: the gas buyer cuts back, hitting 60 wells at once |
| **No real loss** | A shortfall that exists only on paper | SC-P31: neighbour W-143 stopped but still reported 24 hours, so the battery total was split wrongly and healthy W-140 looks short |

**What else is planted to make it hard:**

- **Contradictions:** a hopeful "back on" note while the meter shows 0 hours, or a job marked closed too early.
- **Red herrings:** a scary but irrelevant note or event near a real problem.
- **Background noise:** routine work orders, events and notes that happened but have nothing to do with any problem, so the records do not simply point at the answer.
- **Messy notes:** typos, shorthand and nicknames, including two pads with the same nickname.

**The answer key** (`ground_truth/practice.json` and `heldout.json`) holds, for each scenario: the true causes and their shares, whether the loss is real, the expected scope and shape, the red herrings, the planted contradictions, when the loss started, and a one-line explanation. **Only the evaluation reads it.** The investigator never sees it.

## 3. Two sets: practice and held back, and why

| | Practice | Held back |
|---|---|---|
| Scenarios | 40 (SC-P01 to SC-P40) | 20 (SC-H01 to SC-H20) |
| Clean | 12 | 6 |
| Multi cause | 8 | 4 |
| Red herring | 8 | 4 |
| Shared | 6 | 3 |
| No real loss | 6 | 3 |
| Used for | Building and tuning the rules | Reporting only |
| Database | `data/practice.duckdb` | `data/heldout.duckdb` |

**Why two sets:** while building, every time a practice scenario came out wrong, the rules were adjusted until it came out right. That makes the practice score look better than the system really is, because the rules were fitted to those exact cases, like a student who has seen the exam questions. The held-back set is a fresh exam: the same kinds of problem, built with a different random seed, never looked at while tuning. Its score is the honest one, and it is the one to quote.

Both databases share the same 300 wells and layout. Only the planted problems differ.

## 4. How one scenario is run and scored

For each scenario, `python -m evaluation.run`:

1. Reads the scenario's well and investigation morning from the answer key, and nothing else.
2. Runs the full investigation exactly as the app does: all 12 stages, live models, the second look when confidence is Low.
3. Compares the result with the answer key on every check below (`evaluation/metrics.py`).
4. Works out what each of the three shortcuts would have guessed.
5. Saves the trace and brief, adds a row to the CSV, and prints one line, for example `[ 1/20] SC-H01 MISS Low truth: paraffin 100% found: (lead: scale)`.

If one scenario fails (for example the credits run out), the run carries on, and only the failed ones need running again. Answers already in the cache cost nothing.

**The checks, in plain words:**

| Check | Question it answers | How it is decided |
|---|---|---|
| Main cause right | Did it name the biggest true cause? | The cause with the largest share it kept, or its best lead if it kept nothing, must equal the largest cause in the answer key |
| Main cause kept (stricter) | Same, but with enough evidence to commit? | Only counts a kept cause, not a best lead |
| Every cause with 10% or more kept | When there are two causes, did it find both? | Every true cause worth 10% or more must be kept |
| Loss split accuracy | How close were the percentages? | 1 minus half the total difference between the true and found shares. 66 / 34 found as 69 / 31 scores 0.97; "100% unexplained" scores 0 |
| Scope right | One well, or a whole group? | Stage 3's answer must equal the expected scope |
| Real or paper right | Was oil really lost? | Must match the answer key |
| Red herrings not kept | Did it ignore the planted decoy? | No red herring may be among the kept causes |
| Red herrings named | Did it say why the decoy is not the cause? | The decoy must appear in the brief's "ruled out" |
| Planted contradictions caught | Did it trust the right record? | The false record must be on the "do not believe" list |
| Record IDs invented | Did the model make up a record? | Counts IDs Stage 12 had to remove |
| Loss start within 2 days | Did it find when the loss began? | Stage 1's start date must be within 2 days of the truth |
| Sudden or gradual right | Did it get the shape? | Stage 1's shape must match |

## 5. The three shortcuts to beat

A score means little on its own, so the evaluation also scores three quick methods an engineer might use on a busy morning (`evaluation/baselines.py`):

| Shortcut | How it guesses |
|---|---|
| Most common cause | Always guesses the cause seen most often in the 150 past cases |
| Rule of thumb | Guesses from the well's lift type and whether the drop was sudden or slow |
| Nearest past case | Finds the most similar past case and copies its cause |

The shortcuts cannot spot a paper loss or a shared loss, so they always say "real" and "this well". They still score well on those two checks only because most cases happen to be real and single-well. The shortcuts never feed back into the investigator; they are only a yardstick.

## 6. Is the confidence honest?

Every brief says High, Medium or Low. If those labels mean anything, High answers should almost always be right and Low answers should be wrong more often. The evaluation counts how often each level was right:

| Confidence | Practice | Held back | Both sets |
|---|---|---|---|
| High | 7 of 7 (100%) | 5 of 5 (100%) | 12 of 12 (100%) |
| Medium | 13 of 15 (87%) | 3 of 5 (60%) | 16 of 20 (80%) |
| Low | 13 of 18 (72%) | 6 of 10 (60%) | 19 of 28 (68%) |

Across both sets, accuracy falls as confidence falls, and every High answer was right. So an engineer can act on a High answer and should check a Low one in the field first. In the held-back set alone, Medium and Low are both 60%, but there are only 5 Medium cases, too few to read much into.

## 7. The live results

Run with the real models on 28 Nov 2026.

**The headline:**

| Check | Held back (20) | Practice (40) | Best shortcut (held back) |
|---|---|---|---|
| **Main cause right** | **14 (70%)** | 33 (82%) | 9 (45%), nearest past case |
| Scope right | 20 (100%) | 40 (100%) | 16 (80%) |
| Real or paper loss right | 19 (95%) | 38 (95%) | 17 (85%) |
| High-confidence answers right | 5 of 5 | 7 of 7 | |

**Everything else:**

| Check | Held back | Practice |
|---|---|---|
| Main cause kept (stricter) | 9 (45%) | 29 (72%) |
| Every cause with 10% or more kept | 10 (50%) | 29 (72%) |
| Loss split accuracy | 0.49 | 0.71 |
| Red herrings not kept | 4 of 4 | 8 of 8 |
| Red herrings named in "ruled out" | 4 of 4 | 8 of 8 |
| Planted contradictions caught | 2 of 2 | 6 of 6 |
| Record IDs the model invented | 0 | 0 |
| Briefs with an unresolved flag | 1 | 0 |
| Loss start within 2 days | 14 (70%) | 32 (80%) |
| Sudden or gradual right | 13 (65%) | 34 (85%) |
| Second look taken | 10 of 20 | 18 of 40 |

**All three shortcuts:**

| Shortcut | Held back: main cause | Practice: main cause |
|---|---|---|
| Most common cause | 2 (10%) | 4 (10%) |
| Rule of thumb | 5 (25%) | 14 (35%) |
| Nearest past case | 9 (45%) | 21 (52%) |
| **The investigator** | **14 (70%)** | **33 (82%)** |

**By kind of scenario, main cause right:**

| Kind | Held back | Practice |
|---|---|---|
| Clean | 4 of 6 | 10 of 12 |
| Multi cause | 2 of 4 | 6 of 8 |
| Red herring | 2 of 4 | 6 of 8 |
| Shared | 3 of 3 | 6 of 6 |
| No real loss | 3 of 3 | 5 of 6 |

**How to read the gap between 70% and 45% kept:** "main cause right" counts an answer where nothing reached the keep line but the best lead was right. In held back, 5 of the 14 right answers were such leads (SC-H03, H07, H09, H12, H18), and every one was marked Low. They are real answers the engineer sees ("nothing is proven, best lead: water breakthrough"), but with thin evidence. The same leads explain the low split accuracy: a case with nothing kept scores 0 on the split, even when the lead is right.

## 8. Every scenario, one by one

### Held back (the fair test)

| Scenario | Kind | Answer key | What the system found | Confidence | Main cause right |
|---|---|---|---|---|---|
| SC-H01 | Clean | Paraffin (wax) 100% | Best lead only: scale buildup | Low | **No** |
| SC-H02 | Clean | Offset frac shut-in 100% | Offset frac shut-in 100% | Medium | Yes |
| SC-H03 | Clean | Faster natural decline 100% | Best lead only: faster natural decline | Low | Yes |
| SC-H04 | Clean | Liquid loading 100% | Nothing kept, no lead | Low | **No** |
| SC-H05 | Clean | Choke change 100% | Choke change 100% | Medium | Yes |
| SC-H06 | Clean | ESP failure 100% | ESP failure 100% | High | Yes |
| SC-H07 | Red herring | Water breakthrough 100% | Best lead only: water breakthrough | Low | Yes |
| SC-H08 | Red herring | Paraffin (wax) 100% | Nothing kept, no lead | Low | **No** |
| SC-H09 | Red herring | Water breakthrough 100% | Best lead only: water breakthrough | Low | Yes |
| SC-H10 | Red herring | Liquid loading 100% | Nothing kept, no lead | Low | **No** |
| SC-H11 | Multi cause | ESP failure 82%, Power outage 18% | ESP failure 82%, Power outage 18% | High | Yes |
| SC-H12 | Multi cause | Water breakthrough 97%, Scale buildup 3% | Best lead only: water breakthrough | Low | Yes |
| SC-H13 | Multi cause | Battery or compressor trip 50%, Rod pump failure 50% | Rod pump failure 62%, Battery or compressor trip 38% | Medium | **No** |
| SC-H14 | Multi cause | Liquid loading 74%, Hydrates or freezing 26% | Hydrates or freezing 100% | Medium | **No** |
| SC-H15 | Shared | Gathering line or separator constraint 100% | Gathering line or separator constraint 79% | High | Yes |
| SC-H16 | Shared | Battery or compressor trip 100% | Battery or compressor trip 96% | High | Yes |
| SC-H17 | Shared | Power outage 100% | Power outage 93% | Medium | Yes |
| SC-H18 | No real loss | Stale or wrong forecast 100% | Best lead only: stale or wrong forecast | Low | Yes |
| SC-H19 | No real loss | Allocation error 100% | Allocation error 100% | High | Yes |
| SC-H20 | No real loss | Meter or data fault 100% | Meter or data fault 100% | Low | Yes |

### Practice (used for tuning)

| Scenario | Kind | Answer key | What the system found | Confidence | Main cause right |
|---|---|---|---|---|---|
| SC-P07 | Multi cause | ESP failure 66%, Power outage 34% | ESP failure 69%, Power outage 31% | High | Yes |
| SC-P15 | Red herring | Scale buildup 100% | Scale buildup 100% | Medium | Yes |
| SC-P31 | No real loss | Allocation error 100% | Allocation error 100% | High | Yes |
| SC-P01 | Clean | ESP failure 100% | ESP failure 100% | High | Yes |
| SC-P02 | Clean | Gas lift problem 100% | Gas lift problem 100% | Medium | Yes |
| SC-P03 | Clean | Sand or debris plugging 100% | Sand or debris plugging 100% | Medium | Yes |
| SC-P04 | Clean | Liquid loading 100% | Best lead only: liquid loading | Low | Yes |
| SC-P05 | Clean | Offset frac shut-in 100% | Offset frac shut-in 100% | Medium | Yes |
| SC-P06 | Clean | Choke change 100% | Choke change 74% | Low | Yes |
| SC-P08 | Clean | Rod pump failure 100% | Rod pump failure 100% | Medium | Yes |
| SC-P09 | Clean | Scale buildup 100% | Nothing kept, no lead | Low | **No** |
| SC-P10 | Clean | Paraffin (wax) 100% | Scale buildup 100% | Medium | **No** |
| SC-P11 | Clean | Rod pump failure 100% | Rod pump failure 100% | Medium | Yes |
| SC-P12 | Clean | Water breakthrough 100% | Water breakthrough 56%, Battery or compressor trip 44% | Low | Yes |
| SC-P13 | Clean | Faster natural decline 100% | Best lead only: faster natural decline | Low | Yes |
| SC-P14 | Red herring | Rod pump failure 100% | Rod pump failure 100% | Medium | Yes |
| SC-P16 | Red herring | Scale buildup 100% | Choke change 64% | Low | **No** |
| SC-P17 | Red herring | Scale buildup 100% | Scale buildup 100% | Low | Yes |
| SC-P18 | Red herring | Liquid loading 100% | Nothing kept, no lead | Low | **No** |
| SC-P19 | Red herring | Scale buildup 100% | Scale buildup 100% | Low | Yes |
| SC-P20 | Red herring | Scale buildup 100% | Scale buildup 100% | Low | Yes |
| SC-P21 | Red herring | Water breakthrough 100% | Best lead only: water breakthrough | Low | Yes |
| SC-P22 | Multi cause | ESP failure 70%, Power outage 30% | ESP failure 72%, Power outage 28% | High | Yes |
| SC-P23 | Multi cause | Water breakthrough 93%, Scale buildup 7% | Water breakthrough 100% | Low | Yes |
| SC-P24 | Multi cause | Battery or compressor trip 50%, Rod pump failure 50% | Battery or compressor trip 68%, Rod pump failure 32% | Medium | Yes |
| SC-P25 | Multi cause | Liquid loading 64%, Hydrates or freezing 36% | Hydrates or freezing 100% | Medium | **No** |
| SC-P26 | Multi cause | Rod pump failure 65%, Power outage 35% | Rod pump failure 65%, Power outage 35% | Low | Yes |
| SC-P27 | Multi cause | Scale buildup 75%, Choke change 25% | Choke change 38% | Low | **No** |
| SC-P28 | Multi cause | ESP failure 64%, Power outage 36% | ESP failure 64%, Power outage 36% | Medium | Yes |
| SC-P29 | Shared | Planned shutdown 100% | Planned shutdown 100% | High | Yes |
| SC-P30 | Shared | Gathering line or separator constraint 100% | Gathering line or separator constraint 73% | Low | Yes |
| SC-P32 | Shared | Buyer curtailment 100% | Buyer curtailment 98% | High | Yes |
| SC-P33 | Shared | Weather blocking access 100% | Weather blocking access 100% | Medium | Yes |
| SC-P34 | Shared | Battery or compressor trip 100% | Battery or compressor trip 100% | Medium | Yes |
| SC-P35 | Shared | Power outage 100% | Power outage 96% | Medium | Yes |
| SC-P36 | No real loss | Stale or wrong forecast 100% | Best lead only: stale or wrong forecast | Low | Yes |
| SC-P37 | No real loss | Allocation error 100% | Allocation error 100% | Medium | Yes |
| SC-P38 | No real loss | Meter or data fault 100% | Meter or data fault 100% | Low | Yes |
| SC-P39 | No real loss | Scale buildup 60%, Stale or wrong forecast 40% | Best lead only: stale or wrong forecast | Low | **No** |
| SC-P40 | No real loss | Allocation error 100% | Allocation error 100% | High | Yes |

## 9. Where it goes wrong, and why

The misses fall into a few clear groups.

| Weak spot | Scenarios | What happens | Why it is hard |
|---|---|---|---|
| Liquid loading in gas wells | P18, P25, H04, H10, H14 | Nothing is kept, or freezing takes the whole loss when both are present | It is a slow decline with weak signs, and freezing hits the same gas wells at the same time of year |
| Scale versus paraffin | P09, P10, H01, H08 | The two are confused, or nothing is kept | Both build up inside the pipe and make production slide slowly; the clues that separate them (cold weather, chemical history) are subtle |
| Slow build-ups next to another cause | P16, P27, P39 | A choke change or a stale forecast takes the lead | A sudden, clearly measured cause is easier to prove than a slow one beside it |
| A true 50 / 50 tie | H13 | Found both causes (62 / 38) but put the other one first | With a perfect tie in the answer key, "main cause" is decided by list order, so this miss is close to a coin toss |

Most misses came with Low or Medium confidence: 5 of 7 in practice and 4 of 6 in held back were Low. The brief had already told the engineer not to rely on them.

## 10. Time and cost

| | Held back | Practice |
|---|---|---|
| Scenarios | 20 | 40 |
| Model calls | 128 (7 from the cache) | 250 (165 from the cache, from an earlier partial run) |
| Tokens | 947,340 | 725,763 |
| Time | 1,736 seconds (about 29 minutes) | 1,425 seconds |

A fresh investigation takes about 1.5 minutes and costs a few cents. A repeat comes from the cache in seconds and costs nothing. Reports made after drop 15 also show the model cost directly.

## 11. The Evaluation tab in the app

The fourth tab of the app (`python -m app`) shows the saved report. It calls no model and runs nothing, so it opens instantly.

| Part of the screen | What it shows | Why it is there |
|---|---|---|
| Data set, Load the saved report | Held back (shown first) or Practice | Held back is the fair test, so it comes first |
| Caption | Live or offline run, when it was saved, scenarios, model calls and tokens | Says exactly which run the numbers come from |
| Main cause right tile | The held-back figure, with practice beside it | The single most important number |
| Scope right tile | Whether it said "this well" or "a whole group" correctly | Shows Stage 3 works |
| Real or paper loss right tile | Whether it spotted losses that exist only on paper | Shows Stage 2 works |
| High confidence right tile | How many High answers named the right cause | Shows High can be trusted |
| Is the confidence honest? | A bar for High, Medium and Low, with a note across both sets | Shows the labels mean something |
| Other checks | Every cause found, split accuracy, red herrings, contradictions, invented IDs, loss start, shape | The detail behind the headline |
| Every scenario | Each case's answer key next to what was found, with Yes or No | Nothing is hidden behind an average |

The "Main cause kept (stricter)" row and the shortcuts table were removed from the screen to keep it simple. Both are still in the saved report, ready if someone asks.

## 12. Honest limits

- **The data is synthetic.** The results show the method works on realistic but invented data, not on a real field.
- **"Right" includes best leads.** 5 of the 14 held-back right answers were low-confidence leads with nothing kept. Say so if asked.
- **The held-back set has now been seen.** Any rule change made after looking at it should be tested on a new held-back set, or reported as made after the fact.
- **Small numbers.** 20 held-back cases means one more or one fewer right answer moves the score by 5 points.
- **The answer key comes from the same generator as the data.** To limit this, the investigator's rules (`investigator/causes.py`) were written separately from the generator's planting recipes, so the system is not just recognising its own patterns.

## 13. How to run it yourself

```powershell
python -m evaluation.run --split practice
python -m evaluation.run --split heldout
python -m evaluation.run --split practice --only SC-P07 --only SC-P31
python -m evaluation.run --split practice --offline
```

The third line runs only the named scenarios. The last line uses stand-ins for the models, to check the harness without an API key; its numbers are not the real results. Reports go to `outputs/eval/`: `<set>_report.md`, `<set>_results.csv`, `<set>_summary.json`, and a trace and brief for every scenario.

These scenario tests are separate from the 166 code tests run with `python -m pytest`. The code tests check that each part works as written; the evaluation checks whether the answers are right.
