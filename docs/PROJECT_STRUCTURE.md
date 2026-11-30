# Project structure

Every folder and file in the project, top to bottom, grouped into code, settings and docs, and data and outputs.

- A `*` marks something made on your own machine (your `.env`, the virtual environment, the databases, the answer keys, the model cache, your briefs and traces). These are never in git or the zips; `python -m datagen.generate` and normal runs create them.
- Every code folder also has an `__init__.py`, left out to keep the picture readable.
- The same diagram is in `docs/project_structure.mmd` (open it at mermaid.live to edit) and as a picture in `docs/project_structure.png`.

```mermaid
flowchart TB
    %% Shortfall Investigator System: folders and files, top to bottom
    %% * = made on your machine, never in git or the zips. Every code folder also has __init__.py.

    ROOT["<b>shortfall-investigator-system/</b><br/>README.md, config.yaml, requirements.txt,<br/>pytest.ini, .gitignore, .env.example,<br/>.env *, .venv/ *"]

    CODE["<b>Code</b>"]
    SET["<b>Settings and docs</b>"]
    DATA["<b>Data and outputs</b>"]
    ROOT --> CODE
    ROOT --> SET
    ROOT --> DATA

    APP["<b>app/</b><br/>__main__.py<br/>ui.py<br/>views.py<br/>data.py"]
    INV["<b>investigator/</b><br/>intake.py, reality_check.py, scoping.py,<br/>context.py, note_reading.py, candidates.py,<br/>evidence.py, contradictions.py, scoring.py,<br/>confidence.py, brief.py, validate.py,<br/>brief_pdf.py, sources.py, graph.py, cli.py,<br/>__main__.py,<br/>detector.py, causes.py, costs.py, db.py,<br/>models.py, config.py, past_cases.py,<br/>pipeline.py, run_stages.py"]
    LLM["<b>llm/</b><br/>client.py<br/>prompts.py"]
    PRM["<b>prompts/</b><br/>note_reader.md<br/>contradiction_checker.md<br/>brief_writer.md"]
    GEN["<b>datagen/</b><br/>generate.py, world.py,<br/>production.py, forecasts.py,<br/>scenarios.py, records.py,<br/>notes.py, past_cases.py,<br/>phrase_bank.yaml"]
    EVAL["<b>evaluation/</b><br/>run.py<br/>metrics.py<br/>baselines.py"]
    TST["<b>tests/</b><br/>fakes.py and 19 test files:<br/>test_app, test_brief, test_brief_pdf,<br/>test_catalog, test_candidates_evidence,<br/>test_contradictions,<br/>test_detector, test_evaluation, test_forecasts,<br/>test_generate, test_graph, test_llm_and_notes,<br/>test_notes_and_past_cases, test_production,<br/>test_records, test_scoring_confidence,<br/>test_sources, test_stages_1_to_4, test_world"]

    CODE --> APP
    CODE --> INV
    INV --> LLM
    INV --> PRM
    CODE --> GEN
    CODE --> EVAL
    CODE --> TST

    CAT["<b>catalog/</b><br/>causes.yaml"]
    DOC["<b>docs/</b><br/>ARCHITECTURE.md<br/>architecture.mmd<br/>architecture.png"]
    SET --> CAT
    SET --> DOC

    DB["<b>data/</b><br/>practice.duckdb *<br/>heldout.duckdb *"]
    GT["<b>ground_truth/</b><br/>practice.json *<br/>heldout.json *"]
    CCH["<b>cache/</b><br/>saved model answers *"]
    OUT["<b>outputs/</b><br/>briefs/ *<br/>traces/ *<br/>sources/ *<br/>eval/: reports, CSV, summaries"]
    DATA --> DB
    DATA --> GT
    DATA --> CCH
    DATA --> OUT

    classDef root fill:#1B1F24,stroke:#1B1F24,color:#FFFFFF
    classDef group fill:#E8F3F2,stroke:#0E6B66,color:#1B1F24
    classDef folder fill:#FFFFFF,stroke:#0E6B66,color:#1B1F24,text-align:left
    classDef local fill:#F1F1EC,stroke:#6B717B,color:#1B1F24,stroke-dasharray: 4 3
    class ROOT root
    class CODE,SET,DATA group
    class APP,INV,LLM,PRM,GEN,EVAL,TST,CAT,DOC folder
    class DB,GT,CCH,OUT local
```
