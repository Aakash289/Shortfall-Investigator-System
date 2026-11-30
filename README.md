# Shortfall Investigator System

Created by Aakash Shambhual Bhanushali for the Ententia Round 3 coding assignment, "Production Shortfall Investigation".

## Overview

Every morning, production engineers compare yesterday's output for each well against its forecast. When a well comes in short, someone has to work out why, and the answer is spread across production volumes and pressures, work orders, free-text shift notes, well tests and the events calendar. The records often disagree, a shortfall can have more than one cause, and the obvious explanation is not always the right one.

This system does that investigation. Give it a well and a morning, and it returns a short brief:

- **the likely cause or causes**, with each one's share of the lost volume;
- **the evidence** behind each cause, with the record IDs it came from;
- **records not to believe**, when the data contradicts itself;
- **how confident it is, and why**, as a six-point checklist;
- **what the engineer should check or do next** in the field.

The main idea of the design: **code makes every decision, and the AI models only do the three jobs that need language.** Claude Haiku reads the shift notes, Claude Sonnet checks for contradictions between records, and Claude Sonnet writes the brief. Finding the loss, scoring the causes, splitting the loss and judging confidence are plain code with fixed rules, so the same records always give the same answer and every point can be traced back to a record. Code also checks everything the models produce before anyone sees it.

## Features

- **Morning list.** Labels every well for any production day, against each well's own normal day to day "wobble":
    - **Shortfall:** more than 10% below forecast, more than twice its normal wobble, and more than 20 boe a day lost.
    - **Watch:** a smaller gap, but below forecast 5 days in a row or drifting down over the last 14 days.
    - **Noise:** below forecast, but within the well's normal day to day wobble.
- **12-stage investigation.** Intake, reality check, scoping, context, note reading, candidate causes, evidence, contradictions, scoring, confidence, brief and validation.
- **More than one cause.** The lost volume is split between causes: measured causes (an outage's hours, a choke cut) get their measured share first, and anything no cause explains is reported as unexplained rather than forced onto a cause.
- **Real or paper loss.** Spots losses that exist only on paper: a stale forecast, a wrong allocation split at a battery, or a faulty meter.
- **Shared or single-well.** Checks whether the well's feeder, battery, gathering line or field dropped together, and adds up the whole group's loss when it did.
- **Contradictions.** Finds records that cannot both be true, such as a "back on" note against a meter showing 0 hours run, and decides which to trust with five written rules.
- **Honest confidence.** A six-point checklist run by code (strong score, two kinds of source, timing fits, nothing disputed, clear lead, loss accounted for), with what would raise it:
    - **High:** all six checks pass; the engineer can act on it.
    - **Medium:** one check fails; probably right, but worth the suggested field check first.
    - **Low:** two or more checks fail, or no cause was strong enough to keep; treat it as a lead and confirm in the field. It gives a best lead instead of a guess.
- **Second look.** When confidence comes back Low, it looks again over 30 days of records, once.
- **Engineer review.** Optionally pauses for the engineer to approve, approve with a correction, or reject the brief before it is saved.
- **Brief as a PDF.** Every saved brief is also written as a PDF beside the Markdown, ready to download from the app, print or email.
- **Full trace.** Every stage's output, every model call (model, prompt version, tokens, seconds, cost) and every check, saved as JSON next to the brief.
- **Speed, tokens and cost per stage**, shown in the app and saved in the trace.
- **Evaluation.** Scores the system against answer keys on 60 planted scenarios, against three simple shortcuts, with a held-back set that was never used for tuning.
- **Sources traced.** For any investigation, where every piece came from: the well's row, the forecast it was judged against, every table it read (with row counts), and every record the brief and evidence cite, in full, with a query to check it. Built with no AI step in a fixed order, so a rerun gives the same pack and the same fingerprint. Downloads as PDF and CSV.
- **Demo app.** A five-tab Gradio screen: Morning list, Investigation, Evidence and trace, Sources traced, and Evaluation.
- **Offline mode.** Stand-ins replace the models, so the tests, the app and the evaluation run without an API key.

## Tools and dependencies

| Tool | Used for |
|---|---|
| Python 3.11 or newer | Everything |
| Anthropic Claude API (`anthropic`) | Claude Haiku 5.5 reads the notes; Claude Sonnet 5.5 checks contradictions and writes the brief |
| LangGraph (`langgraph`) | Runs the 12 stages as a graph with three branches and the review pause |
| DuckDB (`duckdb`) | The two synthetic databases (practice and held back) |
| pandas, NumPy, SciPy | Production maths: gaps, wobble, loss start and shape |
| Pydantic | The shape of every stage's output and every model answer |
| PyYAML, python-dotenv | Settings (`config.yaml`, `catalog/causes.yaml`) and the API key (`.env`) |
| Typer | The command line |
| Gradio | The demo app |
| fpdf2 | The brief as a PDF |
| pytest | 170 tests, plus 3 live tests that call the real models |

All versions are in `requirements.txt`.

## Setup

You need Python 3.11 or newer and an Anthropic API key. The key is only needed for live investigations; the tests and offline mode run without it.

**Windows (PowerShell)**

```powershell
cd "C:\path\to\shortfall-investigator-system"
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env          # then open .env and paste your ANTHROPIC_API_KEY
python -m datagen.generate           # builds the two databases and answer keys, about 20 seconds
python -m pytest                     # 170 passed, 3 skipped
```

**Mac or Linux**

```bash
cd shortfall-investigator-system
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env                 # then add your ANTHROPIC_API_KEY
python -m datagen.generate
python -m pytest
```

If `python -m app` says `No module named 'gradio'`, the requirements were installed into a different Python: activate `.venv` and run the install line again.

## How to use it

**The app** (the easiest way in):

```bash
python -m app
```

It opens in your browser.

1. **Morning list:** pick the data set and a production day (01/01/2026 to 06/29/2026), or pick a demo scenario to fill them in. Sort by Lost boe/d or Gap %, and click a well. Below, scenario SC-P32 on 03/19/2026 with well W-046 selected.

   ![Morning list tab](Screenshots_of_the_Agent/1_morning_list.png)

2. **Investigation:** press Investigate. The 12 stages light up as they finish, then the brief appears with its confidence and loss split. With review on, choose Approve, Approve with a correction, or Reject; the brief (as PDF and Markdown) and the trace are then saved and offered as downloads. Below, W-046: buyer curtailment across the Dry Fork field, High confidence.

   ![Investigation tab: the brief and the review panel](Screenshots_of_the_Agent/2_investigation_brief.png)

   Further down the same tab: the next steps, similar past cases, and the speed, tokens and cost of every stage.

   ![Investigation tab: next steps, similar past cases, speed, tokens and cost](Screenshots_of_the_Agent/3_next_steps_speed_and_cost.png)

3. **Evidence and trace:** every scored cause, the causes ruled out before scoring, the evidence for any cause, contradictions, the reality check, every model call and the raw trace.

   ![Evidence and trace tab](Screenshots_of_the_Agent/4_evidence_and_trace.png)

4. **Sources traced:** where every piece of the investigation came from: the well, the forecast, every table read, and every cited record in full, with the SQL to check it. Download it as a PDF or CSV. A rerun gives the same pack and fingerprint. Below, the sources for W-046 on the morning of 03/20/2026.

   ![Sources traced tab: the header, fingerprint, downloads, the well and the forecast](Screenshots_of_the_Agent/7_sources_traced_well_and_forecast.png)

   Further down: everything the investigation read, with rows read and rows cited, then every record the brief and evidence cite.

   ![Sources traced tab: everything read, and the cited records](Screenshots_of_the_Agent/8_sources_traced_reads_and_records.png)

   Pick any record to see its full row, where it lives, how it was used, and the SQL to check it yourself.

   ![Sources traced tab: one full record with its query](Screenshots_of_the_Agent/9_sources_traced_full_record.png)

5. **Evaluation:** the saved evaluation report, held back first: the four headline numbers, whether the confidence is honest, the other checks, and every scenario.

   ![Evaluation tab](Screenshots_of_the_Agent/5_evaluation.png)

   ![Evaluation tab: every scenario](Screenshots_of_the_Agent/6_evaluation_every_scenario.png)

**The command line:**

```bash
python -m investigator scenarios                          # list the planted scenarios
python -m investigator morning --date 03/14/2026          # the morning list for a production day
python -m investigator investigate --scenario SC-P07      # investigate one scenario's well
python -m investigator investigate --well W-112 --date 03/15/2026
python -m investigator investigate --scenario SC-P15 --review    # pause for engineer approval
```

`--date` for `morning` is the production day; for `investigate` it is the investigation morning (the next day).

**The evaluation:**

```bash
python -m evaluation.run --split practice
python -m evaluation.run --split heldout
python -m evaluation.run --split practice --only SC-P07 --only SC-P31
```

Reports go to `outputs/eval/`: a readable report, one CSV row per scenario, a JSON summary, and every trace.

**Offline mode, with no API key:** set `SHORTFALL_OFFLINE=1` before starting the app (`$env:SHORTFALL_OFFLINE="1"` in PowerShell), or add `--offline` to the evaluation. Keyword stand-ins replace the models, so results differ from the live ones.

**Where the results go:** `outputs/briefs/<well>_<date>.md` (with a PDF copy, `<well>_<date>.pdf`), `outputs/traces/<well>_<date>.json`, and the sources pack in `outputs/sources/<well>_<date>_sources.pdf` and `.csv`. Model answers are cached in `cache/`, so a repeat run is instant, free and identical.

## Design, and why I chose it

### The flow

Each of the 12 investigation stages is its own box. Orange boxes call a Claude model, green boxes are plain code, grey shapes are stored data, and blue shapes are where a person decides. The same diagram is in `docs/ARCHITECTURE.md`.

```mermaid
flowchart TB
    %% Shortfall Investigator System: the whole process, top to bottom

    A[("Synthetic data<br/>300 wells, 180 days: production, notes,<br/>work orders, tests, events")]
    B["Morning list<br/>which wells came in short yesterday?"]
    C(["Engineer picks a well"])
    S1["1 Intake<br/>how big is the loss, when did it start,<br/>sudden or gradual?"]
    S2["2 Reality check<br/>is the loss real, or only on paper?"]
    S3["3 Scoping<br/>this well only, or a whole group?"]
    S4["4 Context<br/>gather notes, work orders, events and tests"]
    S5["5 Note reading<br/>turn shift notes into facts<br/>Claude Haiku"]
    S6["6 Candidates<br/>remove causes impossible for this well"]
    S7["7 Evidence<br/>for and against each cause"]
    S8["8 Contradictions<br/>which records cannot both be true?<br/>Claude Sonnet"]
    S9["9 Scoring<br/>keep the strong causes, split the loss"]
    S10["10 Confidence<br/>High, Medium or Low"]
    S11["11 Brief<br/>write it up for the engineer<br/>Claude Sonnet"]
    S12["12 Validation<br/>check the brief against the findings"]
    K(["Engineer approves, corrects or rejects"])
    L[("Saved brief (PDF and Markdown) and trace")]
    M["Evaluation<br/>compare answers with the answer keys"]

    A --> B --> C --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8 --> S9 --> S10
    S10 -- "Low: look back 30 days, once" --> S7
    S10 --> S11 --> S12 --> K --> L --> M

    classDef model fill:#FFF4E5,stroke:#B35C00,color:#1B1F24
    classDef code fill:#E8F3F2,stroke:#0E6B66,color:#1B1F24
    classDef store fill:#F1F1EC,stroke:#6B717B,color:#1B1F24
    classDef human fill:#EEF0FB,stroke:#5A6ACF,color:#1B1F24
    class S5,S8,S11 model
    class B,S1,S2,S3,S4,S6,S7,S9,S10,S12,M code
    class A,L store
    class C,K human
```

### The stages in short

| Stage | What it does |
|---|---|
| 0 Morning list | Gap = (Forecast − Actual) ÷ Forecast. Shortfall when the gap is over 10%, over twice the well's normal wobble, and over 20 boe/d |
| 1 Intake | Finds when the loss started and whether it was sudden or gradual; measures lost volume per phase, pressures, hours and water cut |
| 2 Reality check | Asks whether the loss is real: stale forecast, allocation error, meter fault, sensor problems. A hint only, never an early exit |
| 3 Scoping | Did the well's feeder, battery, gathering line or field drop together? Picks the shared group, or keeps it single-well |
| 4 Context | Gathers every note, work order, event, test and neighbour record from 14 days before the loss onwards |
| 5 Notes (Haiku) | Turns messy shift notes into facts; code checks every well name, note ID and timestamp |
| 6 Candidates | Removes only the causes that are physically impossible for this well (for example a rod pump failure on an ESP well) |
| 7 Evidence | Runs each cause's rules: for or against, strong (3), moderate (2) or weak (1), with record IDs |
| 8 Contradictions (Sonnet) | Finds records that cannot both be true; code applies five trust rules and runs its own checks |
| 9 Scoring | Adds the points; keeps causes at 4 or more; splits the loss, measured causes first |
| 10 Confidence | A six-point checklist: strong score, two kinds of source, timing fits, nothing disputed, clear lead, loss accounted for |
| 11 Brief (Sonnet) | Writes the brief from the findings only |
| 12 Validation | Checks every cause, share, record ID and number in the brief against the findings; fixes what it can and flags the rest |

### Why it is built this way

- **Code decides, models read and write.** An engineer trusts an answer only if they can see the evidence behind it. Rules with points can be shown and argued with; a model's opinion cannot. So the models only do the language work, and their output is always checked by code.
- **Cheap model where it is enough.** Haiku reads the notes in batches of 20; Sonnet only does the two jobs that need careful judgement and clear writing.
- **The model never sees the answer key and cannot invent records.** Stage 12 checks every record ID in the brief against the records the investigation actually had. In the live evaluation the models invented none.
- **Confidence is a checklist, not a feeling.** Each check says why it passed or failed and what would raise it, so a Low answer tells the engineer what to go and look at.
- **The reality check comes before the hunt.** A paper loss can send a crew to a healthy well, so the system asks "is this real?" first, but never stops there, because a paper loss can hide a real one.
- **Never force an answer.** If no cause clears the bar, the system names its best lead and marks it Low instead of guessing.
- **LangGraph for the branches.** The flow has three real branches (shared loss, second look, engineer review) and a pause that waits for a person. A graph keeps those visible and testable; code, not the model, chooses every branch.
- **Every setting in one place.** All thresholds live in `config.yaml`, so behaviour can be changed and re-tested without touching code.
- **Cache and versioned prompts.** Model answers are cached by model, prompt version and input, so repeat runs are free and identical, and changing a prompt means bumping its version.

### The data

All data is synthetic, built by `python -m datagen.generate` from fixed seeds so it is the same every time:

- 300 wells over 180 days (01/01/2026 to 06/29/2026) in 3 fields, with 12 batteries, 8 power feeders and 6 gathering lines; 200 wells are metered and 100 (Red Mesa) are allocated from their battery.
- 9 tables per database: wells, daily production, forecasts, shift notes (about 3,100, written the way crews write), work orders, events, well tests, battery daily totals and 150 past cases.
- 60 planted scenarios with answer keys: 40 practice and 20 held back, covering clean single causes, two causes at once, red herrings, shared group losses and losses that exist only on paper.

What keeps it hard: noisy production, notes with typos and nicknames ("12-1H", "112"), two pads with the same nickname, hopeful notes that contradict the meter, red herring notes about a problem that did not cause the loss, background events and work orders that happened but did not matter, stale forecasts, and allocation that pushes healthy wells down on paper.

## How I know the answers are right

`evaluation/run.py` runs the investigator on every planted scenario and scores it against the answer key, which only the evaluation reads. The practice set was used to tune the rules; the held-back set was only ever run to report. Live results from 28 Nov 2026:

| Check | Held back (20) | Practice (40) |
|---|---|---|
| Main cause right | **70%** | 82% |
| Best simple shortcut (copy the nearest past case) | 45% | 52% |
| Scope right (this well or a whole group) | **100%** | 100% |
| Real or paper loss right | **95%** | 95% |
| High-confidence answers right | **5 of 5** | 7 of 7 |
| Red herrings not blamed | 4 of 4 | 8 of 8 |
| Planted contradictions caught | 2 of 2 | 6 of 6 |
| Record IDs the model invented | 0 | 0 |

Across both sets, accuracy falls as confidence falls: High 100%, Medium 80%, Low 68%. So the label tells the engineer which answers to act on and which to check first. "Main cause right" includes answers given as a best lead with nothing kept; in held back, 5 of the 14 were leads, all marked Low.

Where it is weakest: liquid loading in gas wells, and telling scale from paraffin (both build up slowly and look alike). Those misses mostly came with Low confidence.

A live investigation takes about 1.5 minutes and costs a few cents. Repeats come from the cache at no cost.

## What next

What I would do with another week, and what I chose not to build, is in [`docs/Next_week_and_not_built.md`](docs/Next_week_and_not_built.md).

## Assumptions

- **Units.** Oil and gas are compared in barrels of oil equivalent: oil barrels + gas Mcf ÷ 6. Water is not counted.
- **Timing.** The investigation runs at 7:00 AM and sees only data up to the end of the previous day. A shift note written before 7:00 AM belongs to the previous production day.
- **Forecasts.** Only forecast versions created before the investigation morning are visible, so the investigation cannot use a forecast made with hindsight.
- **Thresholds.** Shortfall: gap over 10%, over twice the well's wobble, and over 20 boe/d. Watch: below forecast 5 days running, or drifting down over 14 days. Wobble: the median day-to-day change in the gap over the previous 30 days, times 1.25 (5% with under 10 days of history).
- **Causes.** The 21 causes in `catalog/causes.yaml` cover what this field can suffer. A cause outside the catalogue would show up as unexplained loss, not as a wrong cause.
- **Groups.** A group counts as shared when at least half of it dropped more than 10% together, or when an event is aimed at it and at least 3 wells dropped hard.
- **Scoring.** Strong evidence is 3 points, moderate 2, weak 1; a cause is kept at 4 or more. High confidence needs at least 8 points from at least two kinds of source.
- **Data.** All data is synthetic, so the results show the method works on realistic but invented data, not on a real field.
- **Prices.** Costs use Anthropic's published prices (per million tokens: Haiku 5.5 $0.10 in, $0.50 out; Sonnet 5.5 $2 in, $10 out), set in `config.yaml`.

## Project layout

| Folder | What is in it |
|---|---|
| `app/` | The Gradio demo app |
| `investigator/` | The 12 stages, the LangGraph graph, the command line, the model client and prompts |
| `catalog/` | The 21 causes |
| `datagen/` | The synthetic data generator |
| `evaluation/` | Scoring against the answer keys, the shortcuts, the reports |
| `tests/` | 170 tests (offline) and 3 live tests (`RUN_LIVE=1`) |
| `docs/` | The guides and diagrams listed below |
| `Screenshots_of_the_Agent/` | Screenshots of the app's tabs, used in this README |
| `config.yaml` | Every threshold and setting |
| `data/`, `ground_truth/` | Built by `python -m datagen.generate` |
| `outputs/`, `cache/` | Saved briefs, traces, sources packs, evaluation reports and cached model answers |

## Documents

All in the `docs/` folder. GitHub draws the Mermaid diagrams as pictures.

| Document | What it explains |
|---|---|
| [System explanation](docs/System_explanation.md) | The whole process step by step, following well W-112 through every stage, plus the app's five tabs. **Start here** |
| [Architecture](docs/ARCHITECTURE.md) | The whole process as one top-to-bottom diagram, with each of the 12 stages in its own box (also as `architecture.mmd` and `architecture.png`) |
| [Project structure](docs/PROJECT_STRUCTURE.md) | The folders and files as a top-to-bottom tree (also as `project_structure.mmd` and `project_structure.png`) |
| [Project files explanation](docs/Project_files_explanation.md) | Every folder and file: what it does and why it is there |
| [Data and outputs](docs/Data_and_outputs.md) | Every file the analysis reads or writes, with real example rows: the 9 tables, answer keys, settings, cache, brief, sources pack, trace and evaluation files |
| [Causes explanation](docs/Causes_explanation.md) | The 21 causes in plain words: which wells, what they look like in the data, the field check, and the pairs that are easy to confuse |
| [Evaluation explanation](docs/Evaluation_explanation.md) | The test scenarios, the practice and held-back sets, how each answer is scored, every result, the misses, and the Evaluation tab |
| [Glossary](docs/Glossary.md) | One-line meanings for the oilfield, production, system, evaluation and tool terms |
| [Next week and not built](docs/Next_week_and_not_built.md) | What I would do with another week, and what I chose not to build |
