# Glossary

One line for each term used in the project, grouped by topic and in alphabetical order within each group.

## Oilfield terms

| Term | Meaning |
|---|---|
| Allocated well | A well with no meter of its own, whose volume is a share of its battery's measured total (the Red Mesa wells) |
| Allocation | Splitting a battery's measured total between its wells, in proportion to each well's last test rate and reported hours |
| Area | A weather area (North, Central or South); storms and freezes hit all wells in one area |
| Barrel (bbl) | The oil industry's unit of volume: 42 US gallons, about 159 litres |
| Battery (CTB) | A central tank battery: the site where a group of wells' oil, gas and water is separated, measured and stored |
| Casing pressure | The pressure in the space around the production pipe; it rises when fluid builds up behind a stopped pump |
| Choke | A valve at the wellhead that limits how fast the well flows; a smaller choke means less flow |
| Compressor | Equipment at the battery that pushes gas into the pipeline; if it trips, wells behind it are held back |
| Curtailment | The gas buyer taking less gas than usual, so wells across a field are cut back |
| Downtime | Hours a well was not producing |
| ESP | Electric submersible pump: an electric pump deep in the well that lifts the fluid |
| Feeder (power feeder) | The power line that supplies a group of electrically lifted wells |
| Field | A group of wells under one name: Cedar Creek, Dry Fork or Red Mesa |
| Gas lift | Lifting fluid by injecting gas into the well to make the column lighter |
| Gathering line | The pipeline carrying a group of wells' flow to the battery |
| Hot oil job | Pumping heated oil down a well to melt paraffin (wax) |
| Hydrates | Ice-like plugs that form in gas wells and lines in very cold weather |
| Liquid loading | A gas well slowing until water collects at the bottom and chokes off the flow |
| Mcf | Thousand cubic feet, the unit for gas volume |
| Meter (metered well) | A well with its own measurement of what it produces |
| Methanol | A chemical injected to stop or melt hydrates and freezing |
| Natural flow | A well that flows on its own pressure, with no pump |
| Offset frac | Fracturing a new well nearby; existing wells are shut in to protect them |
| Paraffin | Wax from the oil that coats the inside of the pipe and restricts flow, worse in cold weather |
| Planned shutdown | Maintenance scheduled in advance that takes wells or a battery offline |
| Rod pump | A surface pumping unit (the nodding "pumpjack") that lifts fluid with rods down the well |
| Scale | Mineral deposits from produced water that build up inside the pipe or pump |
| Scale inhibitor | A chemical pumped into a well to stop scale forming |
| Shift handover note | The note a crew leaves at 6:00 AM or 6:00 PM about what happened on their shift |
| Shut in (SI) | A well deliberately closed so it produces nothing |
| Trip | Equipment stopping itself for protection, for example a pump tripping on overload (OL) |
| Tubing pressure | The pressure in the production pipe; it falls toward line pressure when nothing is being lifted |
| Water breakthrough | Water reaching the well and taking the place of oil in the flow |
| Water cut | The share of produced liquid that is water |
| Well test | A separate measurement of a well's real rate over a set time, usually 24 hours |
| Wellhead | The equipment at the top of the well at the surface |
| Work order | A maintenance job: what is to be done, on which well, opened and closed when |

## Production numbers

| Term | Meaning |
|---|---|
| Actual | What a well really produced on a day, in boe |
| boe | Barrels of oil equivalent: oil barrels + gas Mcf ÷ 6, so oil and gas can be added together |
| Forecast | The volume a well is expected to produce each day |
| Gap | (Forecast − Actual) ÷ Forecast, the share of the forecast that was missed |
| Gradual | A loss that starts small and grows over days or weeks |
| Loss window | The days from when the loss started to the last day the investigation can see |
| Lost boe | Forecast − Actual, the volume missed |
| Noise | Below forecast, but within the well's normal wobble |
| Phase | One of the three things a well produces: oil, gas or water |
| Production day | A day of production, named by the day it starts and running 7:00 AM to 7:00 AM |
| Shortfall | A gap over 10%, over twice the well's wobble, and over 20 boe a day |
| Stale forecast | A forecast made long ago or from a generic curve that is now too high, though the well is fine |
| Sudden | A loss that reaches most of its size within the first two days |
| Type curve | A generic decline shape used as a forecast when a well has too little history of its own |
| Watch | A smaller gap, but below forecast 5 days running or drifting down over 14 days |
| Wobble | How much a well's gap normally changes from day to day, from its previous 30 days |

## How the system works

| Term | Meaning |
|---|---|
| Best lead | The highest-scoring cause, named when no cause reached the keep line, and marked as not confirmed |
| Brief | The short report the engineer reads: causes, evidence, records to doubt, confidence and next steps |
| Cache | Saved model answers, so asking the same question again is instant, free and identical |
| Candidate | A cause still on the list after Stage 6 removed the impossible ones |
| Catalogue | The list of 21 causes in `catalog/causes.yaml` |
| Code checks | Rules in code that verify every model answer and every line of the brief |
| Confidence | High, Medium or Low, from a six-point checklist run by code |
| Context (evidence pack) | Every note, work order, event, test and neighbour record gathered for one investigation |
| Contradiction | Two records about the same well and day that cannot both be true |
| Engineer review | The optional pause where the engineer approves, corrects or rejects the brief |
| Evidence | A fact for or against a cause, marked strong, moderate or weak, with record IDs |
| Field check | The check in the field that would confirm a cause, such as an electrical test on an ESP |
| Findings | The block of facts and numbers code gathers before the brief is written; the model may use only these |
| Graph (LangGraph) | The way the 12 stages are connected, with three branches chosen by code |
| Group loss | The total loss of every well in a shared group, added when the whole group dropped |
| Investigation morning | The morning the investigation runs, at 7:00 AM; it sees only data up to the day before |
| Keep line | The score a cause needs to be kept: 4 points |
| Kept cause | A cause that scored 4 points or more |
| Loss split | How the lost volume is shared between the kept causes |
| Measured cause | A cause whose effect can be measured directly, such as an outage's hours, so it gets its share first |
| Morning list | Stage 0's list of every well labelled Shortfall, Watch or Noise for one day |
| Note fact | One observation read from a shift note, such as "would not restart" |
| Offline mode | Running with keyword stand-ins instead of the models, with no API key and no cost |
| Paper loss | A shortfall in the numbers with no oil actually lost: a stale forecast, allocation error or meter fault |
| Points | Strong evidence 3, moderate 2, weak 1; for adds and against subtracts |
| Prompt | The written instructions given to a model, kept in versioned files in `investigator/prompts/` |
| Real loss | Oil or gas that was truly not produced |
| Reality check | Stage 2: asking whether the loss is real or only on paper |
| Record ID | The ID of one record, such as N-2231 (note), P-112-20260314 (production) or EV-031 (event) |
| Records not to believe | Records proven wrong by a contradiction, listed in the brief |
| Roster | The list of wells and their nicknames given to the note reader |
| Scope | Whether the loss is one well's or a whole group's (feeder, battery, line or field) |
| Scoping | Stage 3: checking whether the well's groups dropped together |
| Second look | When confidence is Low, one more pass over 30 days of records instead of 14 |
| Set aside | Evidence that rests only on a record not to believe, so it counts for nothing |
| Shared route | The branch taken when the whole group dropped, which adds the group loss |
| Similar past case | A solved case that looked like this one, shown as a reminder and never scored |
| Stage | One of the 12 steps of an investigation |
| Stand-in | A simple keyword substitute for a model, used in tests and offline mode |
| Structured output | Making the model answer by filling in a fixed form, so code can check every field |
| Trace | The saved JSON record of every stage, model call, check and cost of one investigation |
| Trust rules | The five rules for deciding which of two clashing records to believe |
| Unexplained | The part of the loss no kept cause accounts for, reported rather than forced onto a cause |
| Validation | Stage 12: checking the brief against the findings before anyone reads it |

## Evaluation terms

| Term | Meaning |
|---|---|
| Answer key | The true causes, shares and other facts for each planted scenario, read only by the evaluation |
| Baseline (shortcut) | A simple method to compare against: most common cause, rule of thumb or nearest past case |
| Calibration | Whether the confidence labels match how often the answers are right |
| Held-back set | 20 scenarios never used for tuning, run only to report; the honest test |
| Main cause | The cause with the largest share of the loss |
| Main cause kept (stricter) | The main cause was right and cleared the keep line, not just named as a lead |
| Main cause right | The kept cause with the largest share, or the best lead, matches the true main cause |
| Multi cause | A scenario with two causes at once |
| No real loss | A scenario where the shortfall is only on paper |
| Planted contradiction | A false record put into a scenario on purpose, to test Stage 8 |
| Practice set | 40 scenarios used while building and tuning the rules |
| Red herring | A tempting clue planted near a problem that is not its cause |
| Scenario | One planted problem on one well with a known answer, such as SC-P07 |
| Split accuracy | How close the found shares are to the true ones; 1.0 is perfect |
| Synthetic data | Invented but realistic data, built by the generator |

## Tools and files

| Term | Meaning |
|---|---|
| Anthropic API | The service used to call the Claude models |
| Claude Haiku 5.5 | The smaller, cheaper model that reads the shift notes |
| Claude Sonnet 5.5 | The stronger model that checks contradictions and writes the brief |
| `config.yaml` | The file holding every threshold and setting |
| DuckDB | The database engine holding the synthetic field's tables |
| `.env` | The file holding your API key, never uploaded |
| fpdf2 | The small Python library that writes the brief as a PDF |
| Gradio | The tool used to build the four-tab app |
| LangGraph | The library that runs the stages as a graph with branches and a review pause |
| Mermaid | A text format for diagrams that GitHub draws as pictures |
| Pydantic | The library that defines the shape of every stage's result and model answer |
| pytest | The tool that runs the 166 code tests |
| Token | A small piece of text the models read or write; costs are charged per million tokens |
| `.venv` | The virtual environment holding this project's installed packages |
