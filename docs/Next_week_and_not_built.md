# What I would do with another week, and what I chose not to build

## With another week

1. **Run the whole morning list automatically.** Investigate every Shortfall well at 7:00 AM, rank the briefs by lost volume and confidence, and use the Batch API, which halves the model cost.
2. **Keep every run.** Save briefs, traces and reviews in a database with a timestamp, instead of files a rerun overwrites.
3. **Prepare for real data.** Write a thin layer that maps a real production historian, work order system and shift log into the same nine tables, so the investigator itself does not change.

## What I chose not to build, and why

- **Letting the model decide the cause.** A free-running agent would be quicker to build, but its answer could not be traced point by point or repeated exactly. Engineers trust what they can check, so code decides and the models only read, check and write.
- **Connections to real systems, user accounts and deployment.** These depend on the operator's own systems. The data layer is kept separate so this can be added without touching the stages.
- **Making forecasts.** The system treats the forecast as given and only checks whether it looks stale. Building forecasts is a separate job for reservoir engineers.
- **Taking action.** The system recommends a field check; it does not raise work orders or send crews. A person stays in charge of anything that costs money.
