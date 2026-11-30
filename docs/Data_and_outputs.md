# Data and outputs: every file the analysis uses or makes

This document goes through every file the system reads or writes, with a few real rows or lines from each, so you can see exactly what the data looks like. Most examples follow well **W-112** around its loss on 03/14/2026 (scenario SC-P07), so the pieces join up.

| Part | Files | Made by |
|---|---|---|
| The synthetic field | `data/practice.duckdb`, `data/heldout.duckdb` (9 tables each) | `python -m datagen.generate` |
| The answer keys | `ground_truth/practice.json`, `ground_truth/heldout.json` | `python -m datagen.generate` |
| The settings | `catalog/causes.yaml`, `config.yaml`, `investigator/prompts/*.md` | Written by hand, kept in git |
| Saved model answers | `cache/*.json` | Every live model call |
| One investigation | `outputs/briefs/<well>_<date>.md` and `.pdf`, `outputs/traces/<well>_<date>.json` | The app or `python -m investigator investigate` |
| The evaluation | `outputs/eval/<set>_report.md`, `_results.csv`, `_summary.json` | `python -m evaluation.run` |

## 1. The databases: 9 tables each

Both databases have the same 300 wells and the same 180 days (01/01/2026 to 06/29/2026). Only the planted problems differ. They are DuckDB files, which the system reads through `investigator/db.py`. That file cuts everything off at the investigation morning, so the past is all it can see.

### `wells`: 300 rows, one per well

Who each well is and what equipment it shares with others.

| well_id | well_name | api_number | field_id | facility_id | power_feeder_id | gathering_line_id | area | well_type | lift_type | is_metered | first_production_date |
|---|---|---|---|---|---|---|---|---|---|---|---|
| W-087 | Dry Fork 4-2H | 42-475-30887 | Dry Fork | CTB-10 | F-1 | GL-05 | SOUTH | oil | esp | True | 2024-02-03 |
| W-112 | Cedar Creek 12-1H | 42-301-31234 | Cedar Creek | CTB-04 | F-7 | GL-02 | NORTH | oil | esp | True | 2024-06-18 |
| W-140 | Red Mesa 7-2H | 42-389-31140 | Red Mesa | CTB-06 | F-4 | GL-03 | CENTRAL | oil | rod_pump | False | 2023-09-11 |

- `facility_id` is the battery, `power_feeder_id` the power line, `gathering_line_id` the pipeline and `area` the weather area. Stage 3 checks each of these groups.
- `is_metered` False (W-140, Red Mesa) means the well's volume is a share of the battery total, not its own meter reading. That is where allocation errors come from.

### `daily_production`: 54,000 rows, one per well per day

What each well actually produced, and how it ran.

| record_id | well_id | date | oil_bbl | gas_mcf | water_bbl | tubing_psig | casing_psig | line_psig | choke_64ths | uptime_hours | is_allocated |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P-112-20260312 | W-112 | 2026-03-12 | 200.1 | 614.8 | 209.5 | 193.0 | 273.0 | 84.0 | 24 | 23.2 | False |
| P-112-20260313 | W-112 | 2026-03-13 | 179.8 | 552.5 | 188.3 | 194.0 | 277.0 | 85.0 | 24 | 22.8 | False |
| P-112-20260314 | W-112 | 2026-03-14 | 0.0 | 0.0 | 0.0 | 89.0 | 306.0 | 85.0 | 24 | 0.0 | False |

- `record_id` is the ID the brief cites, for example P-112-20260314.
- On 03/14, W-112 made nothing and ran 0 hours. Tubing pressure fell to 89 psi and casing pressure rose to 306 psi, the pattern of a stopped pump.
- `choke_64ths` is the choke size in 64ths of an inch. `is_allocated` says whether the volume was shared out from the battery total.

### `forecasts`: 54,450 rows

What each well was expected to produce each day, and when that forecast was made.

| well_id | date | forecast_oil_bbl | forecast_gas_mcf | forecast_water_bbl | forecast_version | created_date | method |
|---|---|---|---|---|---|---|---|
| W-112 | 2026-03-14 | 203.1 | 619.7 | 207.1 | v2025-12 | 2025-12-15 | hyperbolic |

- The day's forecast is 203.1 bbl oil + 619.7 Mcf gas ÷ 6 = 306.4 boe, the number on the morning list.
- `created_date` matters: the investigation only sees forecasts made before its morning. This one is 90 days old on 03/15, one of the facts Stage 2 weighs.
- `method` shows how it was made. A generic type curve or an old fit is a sign of a stale forecast.

### `shift_notes`: about 3,100 rows

Handover notes written the way crews write: shorthand, typos and nicknames.

| note_id | timestamp | crew | facility_id | text |
|---|---|---|---|---|
| N-1202 | 2026-03-12 06:13:00 | night | CTB-04 | 12-1H ESP trippd on OL, reset. hloding for now |
| N-2231 | 2026-03-14 18:40:00 | day | CTB-04 | 112 wont restart, faulted on restart x2 OL. left SI pls sned elec + pump hand |
| N-2240 | 2026-03-15 06:05:00 | night | CTB-04 | 12-1H back on. rest of batt normal |

- "12-1H" and "112" are both W-112. Stage 5 must work that out.
- "OL" means overload and "SI" means shut in. N-1202 shows the pump was already tripping two days early.
- N-2240 says "back on", but the production row shows 0 hours run. That is the planted contradiction Stage 8 catches.
- Notes are written per battery (`facility_id`), not per well. A note written before 7:00 AM belongs to the previous production day.

### `work_orders`: 459 rows

Maintenance jobs: what, which well, opened and closed when.

| wo_id | well_id | facility_id | equipment | wo_type | priority | description | opened_date | closed_date | status |
|---|---|---|---|---|---|---|---|---|---|
| 4000124 | W-087 | CTB-10 | chemical pump | corrective | 3 | SCALE INHIBITOR PUMP NOT STROKING - REPAIR | 2026-02-27 | 2026-03-09 | closed |
| 4004471 | W-112 | CTB-04 | ESP | corrective | 1 | ESP FAIL TO RESTART - PULL & REPLACE | 2026-03-15 | 2026-03-17 | closed |
| 4000262 | W-112 | CTB-04 | ESP | preventive | 4 | ESP VSD FILTER CHANGE | 2026-04-22 | 2026-04-22 | closed |

- W-087's chemical pump job (scale inhibitor not stroking) is the clue behind its scale problem in scenario SC-P15.
- W-112's pull-and-replace job opens on 03/15. An investigation on the morning of 03/15 sees it as just opened, not closed. Work orders appear as they stood that morning.
- Most work orders are routine background, like the filter change, so the records do not simply point at the answer.

### `events`: 59 rows

The calendar: power outages, weather, planned shutdowns and buyer cutbacks.

| event_id | event_type | start_time | end_time | scope_type | scope_id | is_planned | description |
|---|---|---|---|---|---|---|---|
| EV-031 | power_outage | 2026-03-14 07:30:00 | 2026-03-14 15:00:00 | feeder | F-7 | False | Utility outage on F-7, restored 15:00 |
| EV-001 | weather | 2026-01-01 00:00:00 | 2026-01-02 12:00:00 | area | NORTH | False | Hard freeze warning |
| EV-005 | weather | 2026-01-12 00:00:00 | 2026-01-13 12:00:00 | area | NORTH | False | Hard freeze warning |

- `scope_type` and `scope_id` say which group the event hits. EV-031 is aimed at feeder F-7, which is how Stage 3 ties the drop to an outage, and how Stage 9 measures the outage's share: 7.5 hours.

### `well_tests`: 1,802 rows

Separate measurements of each well's real rate, taken every few weeks.

| test_id | well_id | test_date | duration_hours | oil_bbl_d | gas_mcf_d | water_bbl_d | tubing_psig | is_valid |
|---|---|---|---|---|---|---|---|---|
| WT-0912 | W-112 | 2026-03-02 | 24.0 | 177.2 | 533.3 | 184.1 | 189.0 | True |
| WT-0522 | W-112 | 2026-02-21 | 24.0 | 206.6 | 668.9 | 230.1 | 196.0 | True |

- WT-0912 on 03/02: 177.2 bbl oil + 533.3 Mcf ÷ 6 = 266 boe/d, against a forecast of about 311. Stage 2 notes this as a weak hint that the forecast runs high.
- Tests matter most at allocated batteries. A recent test beats an allocated number under the trust rules.

### `facility_daily`: 2,160 rows, one per battery per day

Each battery's measured totals and equipment status.

| record_id | facility_id | date | oil_bbl | gas_mcf | water_bbl | inlet_psig | compressor_status |
|---|---|---|---|---|---|---|---|
| F-CTB04-20260313 | CTB-04 | 2026-03-13 | 3761.5 | 20732.5 | 5499.7 | 85.0 | running |
| F-CTB04-20260314 | CTB-04 | 2026-03-14 | 3110.2 | 17784.1 | 4834.5 | 85.0 | running |

- CTB-04's total fell on 03/14 because of the outage and W-112, but its compressor kept running. That evidence counts against a battery or compressor trip.
- At Red Mesa, these totals are what gets shared out between the allocated wells.

### `past_cases`: 150 rows

Solved problems from 2024 and 2025: what the loss looked like, what it turned out to be, and how it was fixed.

| case_id | date | well_id | well_type | lift_type | scope | shape | phases_dropped | tubing_trend | casing_trend | note_symptoms | confirmed_cause_id | fix | days_to_resolve |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PC-022 | 2024-09-24 | W-015 | oil | esp | well | sudden | all | down | up | ['wont restart' 'faulted'] | esp_failure | Replaced ESP | 4 |
| PC-028 | 2024-10-25 | W-054 | oil | esp | well | sudden | all | down | up | ['wont restart' 'faulted'] | esp_failure | Replaced ESP motor | 5 |

- Used for the "Similar past cases" at the end of the brief, matched on well type, lift, scope, shape, phases dropped and pressure trends. They are a reminder only and never add points.

## 2. The answer keys: `ground_truth/*.json`

One entry per planted scenario. **Only the evaluation reads these; the investigator never does.**

```json
{
  "scenario_id": "SC-P07",
  "type": "multi_cause",
  "target_well_id": "W-112",
  "investigation_date": "2026-03-15",
  "flagged_production_day": "2026-03-14",
  "flag_label": "Shortfall",
  "window_start": "2026-03-14",
  "window_end": "2026-03-14",
  "affected_well_ids": [
    "W-112"
  ],
  "is_real_loss": true,
  "causes": [
    {
      "cause_id": "esp_failure",
      "share_of_loss": 0.655
    },
    {
      "cause_id": "power_outage",
      "share_of_loss": 0.345
    }
  ],
  "lost_boe_in_window": 306.4,
  "red_herrings": [],
  "planted_contradictions": [
    {
      "record_a": "N-2240",
      "record_b": "P-112-20260314",
      "true": "P-112-20260314",
      "about": "The night note says W-112 is back on, but it made nothing and ran 0 hours that production day"
    }
  ],
  "related_real_loss": null,
  "expected_scope": "well",
  "expected_shape": "sudden",
  "difficulty": "normal",
  "explanation": "A power outage on F-7 stopped every electric well. The others restarted, but W-112's weak ESP failed to restart."
}
```

- `causes` and `share_of_loss` are the truth the evaluation compares with. The system found 69% and 31%.
- `red_herrings` lists tempting wrong causes planted in other scenarios. `planted_contradictions` lists the clashes Stage 8 should catch.
- `expected_scope` and `expected_shape` are checked against Stages 3 and 1.

## 3. The settings

### `catalog/causes.yaml`: the 21 causes

What each cause is. The full list is explained in `docs/Causes_explanation.md`.

```yaml
  - id: esp_failure
    name: ESP failure
    group: well
    applies_to: {well_types: [oil], lift_types: [esp]}
    scope: well
    shape: sudden
    description: The electric submersible pump deep in the well stops or fails to restart, so the well stops lifting fluid.
    data_signature:
      phases: all drop to near zero together
      uptime: falls to zero or near zero
      tubing_pressure: falls toward line pressure
      casing_pressure: rises slowly as fluid level climbs
```

- `applies_to` is what Stage 6 uses to remove impossible causes. `data_signature` is used only by the generator to plant the problem. How the investigator recognises it is written separately in `investigator/causes.py`.

### `config.yaml`: every threshold

```yaml
detector:
  gap_pct: 0.10          # Shortfall: more than 10% below forecast...
  wobble_multiple: 2.0   # ...and more than twice the well's normal daily wobble...
  min_boe_d: 20          # ...and more than 20 boe/d lost

scoring:
  keep_threshold: 4

confidence:
  high_threshold: 8
  min_source_types: 2

llm:
  note_model: claude-haiku-5-5
  contradiction_model: claude-sonnet-5-5
  brief_model: claude-sonnet-5-5
  prices:
    claude-haiku-5-5: {input: 0.10, output: 0.50}
    claude-sonnet-5-5: {input: 2.00, output: 10.00}
```

- Change a number here and rerun to see its effect. For example, raising `keep_threshold` to 5 makes the system keep fewer causes.

### `investigator/prompts/*.md`: what the models are told

Three files: `note_reader.md`, `contradiction_checker.md` and `brief_writer.md`. Each starts with a header, then a system section and a user section:

```markdown
---
id: note_reader
version: 1.2
model_setting: note_model
---
## system
You are a production engineer with fifteen years on Permian Basin leases. Every morning you
read the field crews' shift handover notes and turn them into a clean list of facts for the
team. You know how crews write: shorthand (SD = shut down, SI = shut in, OL = overload, ...
```

- `version` is part of the cache key. Changing a prompt means bumping its version, so old cached answers are not reused by mistake.

## 4. The cache: `cache/*.json`

One file per model answer, named by the prompt and a key, for example `note_reader-84ff8131...json`. The key is made from the model, the prompt version, the system text, the user text and the answer form. The same question is answered from the file instead of calling the model again.

```json
{
 "model": "claude-haiku-5-5",
 "prompt_id": "note_reader",
 "prompt_version": "1.2",
 "input_tokens": 3120,
 "output_tokens": 1480,
 "seconds": 9.4,
 "answer": {"facts": [{"note_id": "N-2231", "well_ids": ["W-112"], "subject": "well",
                       "observation": "would_not_restart",
                       "detail": "Would not restart, faulted twice on overload, left shut in",
                       "status_after": "down", "well_match": "certain"}]}
}
```

The token and time numbers and the wording of the fact here are illustrative; the field names are the real ones the model must fill in. Files saved before drop 15 have no `input_tokens`, `output_tokens` or `seconds`; those were added so a repeat run can say what a fresh run would cost.

## 5. One investigation: the brief and the trace

### The brief: `outputs/briefs/W-112_20260315.md`

What the engineer reads. The beginning of W-112's brief:

```markdown
# W-112 lost 306.4 boe from 03/14/2026: ESP failure and Power outage (High confidence).

**W-112** Cedar Creek 12-1H · CTB-04 · esp oil · investigated 03/15/2026 · loss 03/14/2026 to 03/14/2026 · **306.4 boe** · confidence **High**

## What happened
Of 306 boe lost: ESP failure 69% (211 boe); Power outage 31% (96 boe).

## Causes

| Cause | Share | boe | Why |
|---|---|---|---|
| ESP failure | 69% | 210.6 | Crew could not restart it: "112 wont restart" (N-2231, 03/14/2026 18:40) W-112 stopped: 24 hours lost in the window and 1 day(s) with almost no output (N-2231, P-112-20260314) |
| Power outage | 31% | 95.7 | EV-031: Utility outage on F-7, restored 15:00 (7.5 hours, 03/14/2026 07:30) 25 of 25 electric wells on F-7 dropped more than 10% together, and the calendar has EV-031 aimed at this group. Wells that dropped: W-012, W-015, W-038, W-055, W-064, W-065, W-071, W-072 and others. (EV-031) |

## Records not to believe
- **N-2240**: It says W-112 running again at 06:05: "12-1H back on", but P-112-20260314 shows ran 0 hours and made 0 boe (usually about 298).
```

After this come the confidence checklist, the next steps, the similar past cases, a line on what code checked and, if review was on, the engineer's decision.

### The brief as a PDF: `outputs/briefs/W-112_20260315.pdf`

The same brief, laid out on A4 pages by `investigator/brief_pdf.py` and saved beside the Markdown at the same moment. It has the headline in dark blue, each section title with a thin rule under it, the causes table with a dark header row, indented bullet and numbered lists, a red warning box at the top if the engineer rejected the brief, and "Shortfall Investigator System · Page N of M" at the foot of every page. The app offers it first in the download box.

### The sources pack: `outputs/sources/W-112_20260315_sources.pdf` and `.csv`

Made by the Sources traced tab (`investigator/sources.py`) for every investigation. It holds the well's row, the forecast it was judged against with that day's actual, a table of everything read (table, what, rows read, rows cited), and every record the brief, evidence and contradictions cite, fetched in full from its table with how it was used and a query to check it, then the settings used. The CSV has one row per item (`section, record_id, table, when, what_it_says, used_as, cited_in, query, row_json`). Its last line is the pack fingerprint, which is the same every time the same well and day are run.

### The trace: `outputs/traces/W-112_20260315.json`

Everything behind the brief: every stage's full output, every model call, the checks, the review, and speed, tokens and cost. A shortened excerpt:

```json
{
  "run": {
    "well_id": "W-112",
    "as_of": "2026-03-15",
    "split": "practice",
    "database": "data/practice.duckdb",
    "seconds": 0.4,
    "config_hash": "59f506131f89",
    "trace_hash": "ab08c3a750576783",
    "saved_at": "2026-11-28T18:24:25"
  },
  "stages": {
    "intake": {
      "well_id": "W-112",
      "loss_start": "2026-03-14",
      "shape": "sudden",
      "lost_boe": 306.4,
      "uptime_lost_hours": 24.0
    },
    "scores": {
      "causes": [
        {
          "cause_id": "esp_failure",
          "points_for": 9,
          "points_against": 0,
          "score": 9,
          "kept": true,
          "share": 0.687,
          "lost_boe": 210.6
        }
      ]
    },
    "llm_calls": [
      {
        "model": "claude-haiku-5-5",
        "prompt_id": "note_reader",
        "prompt_version": "1.2",
        "from_cache": false,
        "input_tokens": "...",
        "output_tokens": "...",
        "seconds": "..."
      }
    ],
    "path": [
      "intake",
      "reality_check",
      "scoping",
      "context",
      "note_reading",
      "..."
    ]
  }
}
```

- Top-level `stages` holds intake, reality_check, scoping, group_loss, context, note_reading, candidates, evidence, contradictions, scores, confidence, first_pass, findings, brief, validation, review, llm_calls, path and, from drop 15, speed_and_cost.
- `path` is the route the graph took, which shows whether the shared route or the second look ran.

## 6. The evaluation files: `outputs/eval/`

### The report: `heldout_report.md` and `practice_report.md`

The readable summary. The top of the live held-back report:

```markdown
# Evaluation: Held-back set (never tuned on)

20 scenarios, live models. 128 model calls (7 from the cache), 947,340 tokens, 1736 seconds.

## Headline

| Check | Investigator | Most common cause | Rule of thumb | Nearest past case |
|---|---|---|---|---|
| Main cause right | 14/20 (70%) | 2/20 (10%) | 5/20 (25%) | 9/20 (45%) |
| Real or paper loss right | 19/20 (95%) | 17/20 (85%) | 17/20 (85%) | 17/20 (85%) |
| Scope right | 20/20 (100%) | 16/20 (80%) | 16/20 (80%) | 16/20 (80%) |
```

After this come every check, the confidence table, results by kind of scenario, every scenario, and the misses. Reports made after drop 15 also show the model cost on the second line.

### The results: `heldout_results.csv` and `practice_results.csv`

One row per scenario, with every check. The columns, and the row for SC-P07:

```text
scenario_id,type,well_id,truth,found,confidence,main_cause,main_kept,all_causes,split_accuracy,scope,real_or_paper,herrings,herrings_avoided,herrings_named,contradictions,contradictions_caught,invented_ids,brief_problems,start,shape,second_look,calls,cache_hits,tokens,seconds
SC-P07,multi_cause,W-112,"esp_failure 66%, power_outage 34%","esp_failure 69%, power_outage 31%",High,True,True,True,0.968,True,True,0,True,True,1,1,0,0,True,True,False,4,0,0,0.6
```

Results made after drop 15 also have a `cost` column. This example row comes from an offline run, which is why the tokens are 0.

### The summary: `heldout_summary.json` and `practice_summary.json`

The same totals as numbers, for code to read. The app's Evaluation tab is built from this file and the CSV. Its fields:

```text
scenarios, main_cause, main_kept, all_causes, split_accuracy, scope, real_or_paper,
herrings_avoided, herrings_named, contradictions, invented_ids, brief_problems, start, shape,
second_look, calls, cache_hits, tokens, seconds, cost, by_confidence, by_type,
baseline_most_common, baseline_rule_of_thumb, baseline_nearest_case, split, mode, errors, wall_seconds
```

A count is stored as a pair, right and total. For example `"main_cause": [14, 20]` means 14 right out of 20.

### Per-scenario traces: `outputs/eval/<set>/traces/` and `briefs/`

A full trace and brief for every scenario in the run, in the same format as section 5. They stay on your machine and are not uploaded to git.
