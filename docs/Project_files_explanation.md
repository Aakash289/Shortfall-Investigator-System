# Project files explanation: every folder and file, and why it is there

This guide walks through the project folder by folder. For each file it says what the file does and why the project needs it. The picture of the same layout is in `docs/PROJECT_STRUCTURE.md`.

Two notes before starting:

- Every folder that holds Python code also has an empty `__init__.py`. It tells Python the folder is a package, so code can be run as `python -m app` or imported as `from investigator import graph`. It is not listed again below.
- Files marked **(your machine only)** are made when you run the project. They are kept out of git by `.gitignore`, because they are either secret, large, or rebuilt with one command.

## The top level

| File | What it does | Why it is there |
|---|---|---|
| `README.md` | Overview, features, setup, how to use it, the design and why, the data, the results and the assumptions | The first thing a reviewer reads; the assignment asks for setup, design and assumptions |
| `config.yaml` | Every threshold and setting in one place: Shortfall rules, scoping shares, the keep line, confidence rules, model names, prices, cache folder | Behaviour can be changed and re-tested without touching code; nothing is a hidden number |
| `requirements.txt` | The Python packages and their minimum versions, including fpdf2 for the PDF brief | `pip install -r requirements.txt` sets up any machine the same way |
| `pytest.ini` | Tells pytest where the tests are | So `python -m pytest` finds all the tests with no extra options |
| `.gitignore` | Lists what git must never upload: the API key, the virtual environment, generated data, the cache, your own runs | Keeps the key secret and the repository small |
| `.env.example` | A template with the line `ANTHROPIC_API_KEY=your-key-here` | Shows how to set the key without ever sharing a real one |
| `.env` (your machine only) | Your real API key | Read at start-up; never uploaded |
| `.venv/` (your machine only) | The virtual environment with the installed packages | Keeps this project's packages apart from the rest of your computer |

## `app/`: the demo screen

A five-tab Gradio app on top of the same investigator the command line uses. Run it with `python -m app`.

| File | What it does | Why it is there |
|---|---|---|
| `__main__.py` | Starts the app and opens it in the browser | So `python -m app` is the only command needed |
| `ui.py` | Builds the five tabs (Morning list, Investigation, Evidence and trace, Sources traced, Evaluation), wires every button, runs an investigation in the background so the stage strip moves, pauses for the engineer's review, and saves the brief (PDF and Markdown) and trace after the decision, offering them as downloads | The screen used in the demo and the walkthrough |
| `views.py` | Turns results into what the screen shows: the stage strip, confidence badges, the loss split bar, the causes table, the evidence table, the speed and cost table, the Sources traced tables and record detail, the evaluation tiles and bars | Kept apart from Gradio so every piece can be tested without starting the app |
| `data.py` | Loads the morning list for a day, the demo scenario list (ID, well and day only, never the answer), one well's details, the data range, and the saved evaluation reports | Plain data functions, also testable without Gradio |

## `investigator/`: the system itself

The 12 stages, the graph that runs them, the command line and the model client.

### The stages, in the order they run

| File | Stage | What it does | Why it is there |
|---|---|---|---|
| `detector.py` | 0 | Compares each well's production with its forecast for one day and labels it Shortfall, Watch or Noise, against the well's own normal wobble | Decides which wells are worth investigating, the way the morning call does |
| `intake.py` | 1 | Finds when the loss started (testing every start day in the last 45 days), whether it was sudden or gradual, and measures lost volume per phase, pressures, hours and water cut | Every later stage needs to know the size, start and shape of the loss |
| `reality_check.py` | 2 | Checks whether the loss is only on paper: a stale forecast, an allocation error at Red Mesa, a meter fault, or missing or frozen sensors | Stops a crew being sent to a healthy well; it is a hint only, because a paper loss can hide a real one |
| `scoping.py` | 3 | Checks whether the well's power feeder, battery, gathering line or field dropped together, and whether the well is worse than its group | A whole-group drop points to a shared cause; the graph takes the shared route |
| `context.py` | 4 | Gathers every note, work order, event, test, battery total and neighbour record from 14 days before the loss onwards, and lists every record ID | One evidence pack for the later stages; the ID list lets stage 12 catch invented records |
| `note_reading.py` | 5 | Sends the shift notes to Claude Haiku in batches of 20, gets back facts ("tripped on overload"), then checks every well name, note ID and timestamp in code | Crews write in shorthand and nicknames; a model reads that well, and code makes sure it did not slip |
| `candidates.py` | 6 | Starts from the 21 causes and removes only those that are impossible for this well (for example a rod pump failure on an ESP well) | Nothing plausible is dropped before the evidence is weighed |
| `causes.py` | 7 | The rules for recognising each of the 21 causes: what an engineer looks for in the numbers and records | Written separately from the data generator, so the evaluation does not just compare the generator with itself |
| `evidence.py` | 7 | Measures the well once, then runs every candidate's rules over the measurements and the evidence pack; each piece is for or against, strong, moderate or weak, with record IDs | Turns records into points that can be added up and traced |
| `contradictions.py` | 8 | Builds a case file, asks Claude Sonnet which records cannot both be true, applies the five trust rules in code, and runs its own checks too | Hopeful notes and allocated numbers can mislead; trusting the wrong record gives the wrong answer |
| `scoring.py` | 9 | Adds the points, keeps causes at 4 or more, splits the lost volume (measured causes first, the rest by score), reports unexplained loss, and decides real or paper | Handles more than one cause and never forces an answer |
| `confidence.py` | 10 | Runs the six-point checklist on the leading cause and gives High, Medium or Low, with a sentence per check and the field check that would raise it | Confidence is a checklist an engineer can argue with, not a feeling |
| `brief.py` | 11 | Gathers the findings into one block, asks Claude Sonnet to fill in the brief, lays it out as Markdown; writes a plain brief in code if the model cannot be reached | The brief is what the engineer reads; the model only words what code has already worked out |
| `validate.py` | 12 | Checks every cause, share, record ID and number in the brief against the findings, fixes what it can, flags the rest, and saves the brief, its PDF copy and the trace | Nothing reaches the engineer without being checked |
| `sources.py` | after 12 | Builds the sources pack for one investigation: the well, the forecast, every table read, and every cited record fetched in full from its table; writes it as PDF and CSV with a fingerprint | Lets anyone trace every line of a brief back to the stored data, the same way every time |
| `brief_pdf.py` | 12 | Lays the saved brief out as an A4 PDF (headings, lists, tables, the rejected warning) with fpdf2, written beside the Markdown | Engineers print and email briefs; a PDF needs no Markdown viewer |
| `past_cases.py` | after 11 | Finds up to 3 similar solved cases from the 150 past cases, by well type, lift, scope, shape, phases and pressure trends | A reminder for the engineer of how similar problems were fixed; never adds points to a cause |

### Running the stages

| File | What it does | Why it is there |
|---|---|---|
| `graph.py` | Runs the stages as a LangGraph graph with three branches (shared route, second look when confidence is Low, engineer review). Holds the `Investigation` class, which times each stage, records its model calls, pauses for review and resumes | Code chooses every branch; the app, the command line and the evaluation all run through this one class |
| `pipeline.py` | `investigate()` for one well, plus the helper that lists every known record ID | The single entry point older code and tests call |
| `cli.py` | The command line: `scenarios`, `morning`, `investigate` (with `--review` and `--wider`) | Run and show everything from a terminal, without the app |
| `__main__.py` | Makes `python -m investigator ...` run the command line | Convenience |
| `run_stages.py` | Runs stages 1 to 4 for one well and prints what each found, or the later stages with options | A way to look inside single stages while building and debugging |
| `costs.py` | Joins each stage's time with its model calls and prices the tokens | The speed, tokens and cost table in the app and the trace |

### Shared pieces

| File | What it does | Why it is there |
|---|---|---|
| `db.py` | Read-only access to a database as it looked on the investigation morning: production up to the day before, notes written before 7:00 AM, work orders as they stood | The investigation can never see the future, just like a real morning |
| `models.py` | The Pydantic shapes of every stage's result and every model answer | A contract between stages; the trace is these shapes saved as JSON |
| `config.py` | Loads `config.yaml` once | Every module reads the same settings |

### `investigator/llm/`: the door to Claude

| File | What it does | Why it is there |
|---|---|---|
| `client.py` | The one place every Claude call goes through: structured answers that must fit a form, retries when an answer does not fit, the response cache, token and time counts | The three model stages get the same safeguards, and repeat runs are free and identical |
| `prompts.py` | Loads the prompt files and their version headers | A prompt change bumps its version, which changes the cache key |

### `investigator/prompts/`: what the models are told

| File | What it does | Why it is there |
|---|---|---|
| `note_reader.md` | Instructions for Haiku: read shift notes as a production engineer and write down observations, never causes | Prompts are kept as readable, versioned documents, not strings hidden in code |
| `contradiction_checker.md` | Instructions for Sonnet: find records about the same well and day that cannot both be true, using the five trust rules | Same reason |
| `brief_writer.md` | Instructions for Sonnet: write the brief for the foreman, using only the findings given | Same reason |

## `catalog/`

| File | What it does | Why it is there |
|---|---|---|
| `causes.yaml` | The 21 causes, each with its ID, name, group, which wells it can hit (well type and lift), its usual reach (one well or a group), its usual shape (sudden, gradual or either), a plain description, and the data signature the generator uses to plant it | One shared list of what each cause is, used by the generator, the investigator and the evaluation. How the investigator recognises a cause lives separately in `investigator/causes.py`, so the evaluation is not circular |

## `datagen/`: the synthetic data

Builds both databases and the answer keys with `python -m datagen.generate`, from fixed seeds, so the data is the same every time.

| File | What it does | Why it is there |
|---|---|---|
| `generate.py` | Runs every step in order and writes `data/practice.duckdb`, `data/heldout.duckdb` and the two answer keys | One command builds everything |
| `world.py` | Lays out the field: 3 fields, 12 batteries, 8 power feeders, 6 gathering lines and 300 wells of different types and lifts | Shared causes need shared equipment to hit |
| `production.py` | Simulates 180 days of oil, gas, water, pressures, choke and hours for every well, with decline and noise, then measures and allocates it | Realistic numbers that behave like real wells, including allocation at Red Mesa |
| `forecasts.py` | Writes the forecasts: mostly good, some deliberately stale or generic | Bad forecasts are a common source of losses that are not real |
| `scenarios.py` | Plants the 60 problems with known answers: clean single causes, two causes at once, red herrings, shared losses and paper losses | Gives the evaluation something with a right answer to check |
| `records.py` | Writes the background paperwork: well tests, routine work orders and events that have nothing to do with any problem | Without it, every record would point straight at the answer |
| `notes.py` | Writes shift notes the way crews do: shorthand, typos, nicknames, hopeful "back on" notes | Keeps note reading hard and realistic |
| `phrase_bank.yaml` | The phrases, typos and nicknames the note writer draws from | Keeps wording varied and easy to extend |
| `past_cases.py` | Writes about 150 solved problems from 2024 and 2025 | Feeds the similar past cases and the nearest-past-case shortcut |

## `evaluation/`: the proof

| File | What it does | Why it is there |
|---|---|---|
| `run.py` | Runs the investigator on every planted scenario, scores it, and writes the report, CSV and summary (`--split`, `--only`, `--offline`) | One command produces the numbers in the README and the app |
| `metrics.py` | Scores one answer against its answer key: main cause, every cause, loss split, scope, real or paper, red herrings, contradictions, invented IDs, start, shape, cost | The answer key is read only here, never by the investigator |
| `baselines.py` | Three shortcuts to beat: most common cause, rule of thumb, nearest past case | Shows what the investigator adds over a simple guess |

## `tests/`: 170 offline tests and 3 live ones

| File | What it checks |
|---|---|
| `fakes.py` | Not a test: a keyword stand-in for the note reader, so tests run with no API key and no cost |
| `test_world.py`, `test_production.py`, `test_forecasts.py`, `test_records.py`, `test_notes_and_past_cases.py`, `test_generate.py` | The data generator: layout, production, forecasts, records, notes, past cases, and a full build with its answer key |
| `test_catalog.py` | The 21-cause catalogue is complete and consistent |
| `test_detector.py` | Stage 0 labels on small hand-made data |
| `test_stages_1_to_4.py` | Intake, reality check, scoping and context on the showcase cases |
| `test_llm_and_notes.py` | The Claude client, prompt files and note reading (one live test) |
| `test_candidates_evidence.py` | Stages 6 and 7 |
| `test_contradictions.py` | Stage 8 and the trust rules (one live test) |
| `test_scoring_confidence.py` | Stages 9 and 10 |
| `test_brief.py` | Stages 11 and 12, the trace and similar past cases (one live test) |
| `test_graph.py` | The three graph branches, the review answers and the command line |
| `test_evaluation.py` | The evaluation scoring, shortcuts and report |
| `test_sources.py` | Sources traced: IDs map to their tables, every cited record is found in full, and a rerun gives the same pack, fingerprint and files |
| `test_brief_pdf.py` | The brief as a PDF: every Markdown shape, symbol swaps, and the PDF saved beside the brief |
| `test_app.py` | The app's data, views, review flow, date range and the speed and cost table |

Why tests matter here: the walkthrough asks you to change code. Running `python -m pytest` after a change shows at once whether anything else broke. The live tests run only with `RUN_LIVE=1`, so normal test runs cost nothing.

## `docs/`

| File | What it does | Why it is there |
|---|---|---|
| `ARCHITECTURE.md`, `architecture.mmd`, `architecture.png` | The whole process as a top-to-bottom diagram, with each of the 12 stages in its own box | The assignment asks for an architecture diagram |
| `PROJECT_STRUCTURE.md`, `project_structure.mmd`, `project_structure.png` | The folders and files as a top-to-bottom tree | A map of the project |
| `Project_files_explanation.md` | This guide | Explains what every file does and why |

## Folders filled when you run the project

| Folder | What is in it | Why it is there |
|---|---|---|
| `data/` (your machine only) | `practice.duckdb` and `heldout.duckdb`, each with 9 tables: wells, daily production, forecasts, shift notes, work orders, events, well tests, battery daily totals, past cases | The synthetic field the investigator works on; rebuilt by `python -m datagen.generate` |
| `ground_truth/` (your machine only) | `practice.json` and `heldout.json`: the true causes and shares for each planted scenario | Read only by the evaluation |
| `cache/` (your machine only) | One JSON file per model answer, named by prompt and a key made from the model, prompt version and input | Repeat runs are instant, free and identical |
| `outputs/briefs/` (your machine only) | `<well>_<date>.md`: each brief as the engineer reads it, with the review decision, plus the same brief as `<well>_<date>.pdf` | The result of an investigation |
| `outputs/sources/` (your machine only) | `<well>_<date>_sources.pdf` and `.csv`: the sources pack from the Sources traced tab | Traces every cited record back to its table |
| `outputs/traces/` (your machine only) | `<well>_<date>.json`: every stage's output, every model call, the checks, and speed, tokens and cost | Lets anyone see exactly how an answer was reached |
| `outputs/eval/` | `practice_report.md`, `heldout_report.md` and their CSV and summary files (kept in git); per-scenario traces in subfolders (your machine only) | The proof, readable without paying for a new run |
