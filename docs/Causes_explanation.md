# Causes explanation: the 21 causes the system can find

A shortfall means a well produced less than its forecast. This document explains every cause the system knows, in plain words: what it is, which wells it can hit, what it looks like in the data, which records point to it, and what the brief tells the engineer to check in the field.

## How the system uses this list

- The list lives in `catalog/causes.yaml`. The data generator uses it to plant problems, the investigator uses it for the names and basic facts, and the evaluation uses it to compare answers.
- How the investigator **recognises** each cause is written separately, in `investigator/causes.py`. Keeping the two apart means the evaluation is not just the generator checking itself.
- Stage 6 removes the causes that cannot happen to the well being investigated, for example a rod pump failure on an ESP well, or liquid loading on an oil well. Everything else is weighed with evidence in stages 7 to 9.
- The four groups below matter for the answer. A problem inside one well needs a repair on that well. A shared cause needs a fix at the battery, feeder, line or field. A planned cause needs no fix. A paper loss means no oil was lost at all.

## All 21 at a glance

| # | Cause | Group | Which wells | Usual reach | Usual shape |
|---|---|---|---|---|---|
| 1 | ESP failure | Problems inside one well | Oil wells lifted by ESP | One well | Sudden |
| 2 | Rod pump failure | Problems inside one well | Oil wells lifted by rod pump | One well | Sudden or gradual |
| 3 | Gas lift problem | Problems inside one well | Oil and gas wells lifted by gas lift | One well | Sudden or gradual |
| 4 | Liquid loading | Problems inside one well | Gas wells, any lift | One well | Gradual |
| 5 | Water breakthrough | Problems inside one well | Oil wells, any lift | One well | Gradual |
| 6 | Scale buildup | Problems inside one well | Oil and gas wells, any lift | One well | Gradual |
| 7 | Paraffin (wax) | Problems inside one well | Oil wells, any lift | One well | Gradual |
| 8 | Sand or debris plugging | Problems inside one well | Oil and gas wells, any lift | One well | Sudden or gradual |
| 9 | Faster natural decline | Problems inside one well | Oil and gas wells, any lift | One well | Gradual |
| 10 | Battery or compressor trip | Shared equipment, weather and the buyer | Oil and gas wells, any lift | Every well on a battery | Sudden |
| 11 | Power outage | Shared equipment, weather and the buyer | Oil and gas wells lifted by ESP or rod pump | Every electric well on a power feeder | Sudden |
| 12 | Gathering line or separator constraint | Shared equipment, weather and the buyer | Oil and gas wells, any lift | Every well on a gathering line | Sudden or gradual |
| 13 | Hydrates or freezing | Shared equipment, weather and the buyer | Gas wells, any lift | Wells in one weather area | Sudden |
| 14 | Weather blocking access | Shared equipment, weather and the buyer | Oil and gas wells, any lift | Wells in one weather area | Sudden |
| 15 | Buyer curtailment | Shared equipment, weather and the buyer | Oil and gas wells, any lift | A whole field | Sudden |
| 16 | Planned shutdown | Planned or deliberate | Oil and gas wells, any lift | Every well on a battery | Sudden |
| 17 | Choke change | Planned or deliberate | Oil and gas wells, any lift | One well | Sudden |
| 18 | Offset frac shut-in | Planned or deliberate | Oil and gas wells, any lift | One well | Sudden |
| 19 | Stale or wrong forecast | Not a real loss (only on paper) | Oil and gas wells, any lift | One well | Gradual |
| 20 | Allocation error | Not a real loss (only on paper) | Oil and gas wells, any lift | Every well on a battery | Sudden |
| 21 | Meter or data fault | Not a real loss (only on paper) | Oil and gas wells, any lift | One well | Sudden |

**Usual shape:** sudden means the loss reaches most of its size within the first two days; gradual means it starts small and grows over days or weeks. **Usual reach:** how many wells it normally hits at once; stage 3 compares this with what actually dropped.

## Problems inside one well

### 1. ESP failure

**What it is:** The electric submersible pump deep in the well stops or fails to restart, so the well stops lifting fluid.

- **Which wells:** oil wells lifted by ESP
- **Reach and shape:** usually one well, sudden
- **What it looks like in the data:** Volumes: all drop to near zero together; hours run: falls to zero or near zero; tubing pressure: falls toward line pressure; casing pressure: rises slowly as fluid level climbs
- **Records that point to it:** Notes about trips, overload or no restart, corrective work order to pull the pump
- **How it recovers:** Only after the pump is pulled and replaced, usually 2 to 5 days
- **What the brief suggests checking:** An electrical test on the ESP motor and cable, or pulling the pump

### 2. Rod pump failure

**What it is:** The surface pumping unit's rods part or the downhole pump wears out, so lift fails suddenly or fades over weeks.

- **Which wells:** oil wells lifted by rod pump
- **Reach and shape:** usually one well, sudden or gradual
- **What it looks like in the data:** Volumes: oil and water drop, gas may hold up; hours run: zero after a rod part, normal during gradual wear; tubing pressure: falls toward line pressure when stopped; casing pressure: rises slowly as fluid builds up
- **Records that point to it:** Notes about the unit, a down well or waiting on a rig, corrective work order
- **How it recovers:** After a rig repairs the rods or pump, usually 2 to 7 days
- **What the brief suggests checking:** A dynamometer card and fluid level shot, or pulling the rods

### 3. Gas lift problem

**What it is:** The gas injected to lighten the fluid column is lost or a downhole valve fails, so liquid production falls.

- **Which wells:** oil and gas wells lifted by gas lift
- **Reach and shape:** usually one well, sudden or gradual
- **What it looks like in the data:** Volumes: liquid drops, produced gas may jump or fall; hours run: usually normal; tubing pressure: becomes erratic; casing pressure: drops if injection is lost, stays high if a valve is stuck
- **Records that point to it:** Notes about injection gas or erratic flow, work order on the gas lift system
- **How it recovers:** After injection is restored or the valve is replaced
- **What the brief suggests checking:** Checking the injection gas rate and pressure, and the gas lift valves

### 4. Liquid loading

**What it is:** A gas well slows until liquid collects at the bottom and chokes off the flow.

- **Which wells:** gas wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: gas declines and turns erratic, water may stop coming up; hours run: normal, sometimes the well dies and is restarted; tubing pressure: falls and swings; casing pressure: rises steadily, widening the gap with tubing
- **Records that point to it:** Notes about the well heading, dying or being blown down, work order to swab
- **How it recovers:** After unloading, swabbing or adding lift
- **What the brief suggests checking:** A fluid level shot, or unloading the well and watching it recover

### 5. Water breakthrough

**What it is:** Water reaches the well and takes the place of oil in the flow.

- **Which wells:** oil wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: water cut climbs, oil falls, total liquid stays roughly flat; hours run: normal; tubing pressure: roughly unchanged; casing pressure: roughly unchanged
- **Records that point to it:** Well test showing higher water, notes about more water hauling
- **How it recovers:** No quick fix, may need a water shut-off job
- **What the brief suggests checking:** A well test with a water cut sample

### 6. Scale buildup

**What it is:** Minerals from the produced water build up inside the pipe or pump and narrow the flow path.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: all phases slide down 1 to 3 percent a day; hours run: normal; tubing pressure: sags slowly; casing pressure: roughly unchanged or creeps up
- **Records that point to it:** Few or no notes at first, later a work order for acid or chemical treatment
- **How it recovers:** After an acid job or scale inhibitor treatment
- **What the brief suggests checking:** A scale sample or a trial acid treatment

### 7. Paraffin (wax)

**What it is:** Wax from the oil coats the tubing, worse in cold weather, and restricts flow.

- **Which wells:** oil wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: oil and gas slide down; hours run: normal; tubing pressure: sags slowly, may rise upstream of the restriction; casing pressure: roughly unchanged
- **Records that point to it:** Notes about cold weather or wax, work order for hot oil
- **How it recovers:** After a hot oil job or wax cutting
- **What the brief suggests checking:** A wax sample or a hot oil run

### 8. Sand or debris plugging

**What it is:** Sand from the rock or debris plugs the pump, choke or flowline.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, sudden or gradual
- **What it looks like in the data:** Volumes: all drop, sometimes sharply; hours run: normal or falls if the pump sticks; tubing pressure: erratic; casing pressure: roughly unchanged
- **Records that point to it:** Notes about sand at the choke or a stuck pump, cleanout work order
- **How it recovers:** After a cleanout
- **What the brief suggests checking:** Checking the choke and flowline for sand, and a cleanout

### 9. Faster natural decline

**What it is:** The rock simply gives less than the forecast assumed. Nothing is broken.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: smooth decline steeper than forecast; hours run: normal; tubing pressure: declines slowly with rate; casing pressure: declines slowly
- **Records that point to it:** No events or work orders, recent well tests trend down
- **How it recovers:** None, the forecast needs updating
- **What the brief suggests checking:** A new well test and a refit of the decline curve

## Shared equipment, weather and the buyer

### 10. Battery or compressor trip

**What it is:** Shared equipment at the battery stops, so pressure backs up into every well behind it.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually every well on a battery, sudden
- **What it looks like in the data:** Volumes: all wells on the battery drop the same day; hours run: may stay reported as normal while wells are held back; tubing pressure: rises as back pressure builds; casing pressure: rises slightly
- **Records that point to it:** Battery compressor status tripped, notes about the compressor, sometimes a work order
- **How it recovers:** Hours to a day after the equipment restarts
- **What the brief suggests checking:** The compressor and battery alarm logs

### 11. Power outage

**What it is:** A power line goes down and every electrically lifted well on it stops.

- **Which wells:** oil and gas wells lifted by ESP or rod pump
- **Reach and shape:** usually every electric well on a power feeder, sudden
- **What it looks like in the data:** Volumes: all drop together on affected wells; hours run: falls by the outage hours; tubing pressure: falls toward line pressure while stopped; casing pressure: rises slightly while stopped
- **Records that point to it:** Event on the feeder, shift notes about power, sometimes a restart work order
- **How it recovers:** Most wells restart within hours of power returning
- **What the brief suggests checking:** The utility's outage report for the feeder

### 12. Gathering line or separator constraint

**What it is:** The shared pipe or vessel collecting the flow is full or restricted, so wells are held back.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually every well on a gathering line, sudden or gradual
- **What it looks like in the data:** Volumes: several wells on the line drop by a similar share; hours run: normal; tubing pressure: rises along with line pressure; casing pressure: rises slightly
- **Records that point to it:** Notes about high line pressure, work order to pig or clear the line
- **How it recovers:** After the restriction is cleared or the line is pigged
- **What the brief suggests checking:** A gathering line pressure survey

### 13. Hydrates or freezing

**What it is:** Ice-like plugs form in gas wells and lines during a cold snap.

- **Which wells:** gas wells, any lift
- **Reach and shape:** usually wells in one weather area, sudden
- **What it looks like in the data:** Volumes: gas drops sharply on several gas wells in one area; hours run: may fall if wells are shut in; tubing pressure: rises behind the plug; casing pressure: rises
- **Records that point to it:** Weather event in the area, notes about freezing or methanol
- **How it recovers:** When it warms up or methanol is injected, usually 1 to 2 days
- **What the brief suggests checking:** Checking for freezing at the wellhead and the methanol injection

### 14. Weather blocking access

**What it is:** A storm or snow stops crews reaching wells, so small problems stay unfixed for days.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually wells in one weather area, sudden
- **What it looks like in the data:** Volumes: several wells in the area stay down longer than usual; hours run: lower than usual for a few days; tubing pressure: depends on the underlying small problem; casing pressure: depends on the underlying small problem
- **Records that point to it:** Weather event in the area, notes about roads or access
- **How it recovers:** Slow, as crews catch up after the storm
- **What the brief suggests checking:** Confirming with the crew which wells they could not reach

### 15. Buyer curtailment

**What it is:** The pipeline company buying the gas cannot take it all, so gas is cut across a field.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually a whole field, sudden
- **What it looks like in the data:** Volumes: gas cut across the field, oil may be fine; hours run: wells choked back or partly shut in; tubing pressure: rises on choked-back gas wells; casing pressure: rises
- **Records that point to it:** Curtailment event for the field, notes about choking back
- **How it recovers:** When the buyer lifts the restriction
- **What the brief suggests checking:** The gas buyer's cutback notice

## Planned or deliberate

### 16. Planned shutdown

**What it is:** Maintenance scheduled in advance takes a well or a battery offline for a set time.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually every well on a battery, sudden
- **What it looks like in the data:** Volumes: zero or near zero for the planned days; hours run: zero for the planned days; tubing pressure: oil wells fall, gas wells build up when shut in; casing pressure: builds up
- **Records that point to it:** Planned event in the calendar, notes about the shutdown, preventive work order
- **How it recovers:** On the planned end date
- **What the brief suggests checking:** The shutdown permit and when it really started and ended

### 17. Choke change

**What it is:** An operator deliberately makes the well's surface choke smaller.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, sudden
- **What it looks like in the data:** Volumes: a step down the day the choke changes; hours run: normal; tubing pressure: steps up as the choke closes; casing pressure: rises slightly
- **Records that point to it:** Choke value changes in daily data, a note saying choked back
- **How it recovers:** None needed, it is intentional
- **What the brief suggests checking:** Confirming the choke setting at the wellhead

### 18. Offset frac shut-in

**What it is:** A well is shut in on purpose to protect it while a nearby new well is fracked.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, sudden
- **What it looks like in the data:** Volumes: zero for days to weeks; hours run: zero; tubing pressure: builds up while shut in; casing pressure: builds up
- **Records that point to it:** Notes about shut in for offset frac, sometimes a planned event
- **How it recovers:** Put back on production after the frac
- **What the brief suggests checking:** Confirming the shut-in with the completions team

## Not a real loss (only on paper)

### 19. Stale or wrong forecast

**What it is:** The forecast was set long ago, or from a generic curve, and is now too high. The well is producing what it should.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, gradual
- **What it looks like in the data:** Volumes: gap to forecast grows smoothly, actual decline looks normal; hours run: normal; tubing pressure: normal; casing pressure: normal
- **Records that point to it:** Old forecast creation date, healthy recent well tests
- **How it recovers:** None needed, the forecast needs updating
- **What the brief suggests checking:** A new well test and a refit of the forecast

### 20. Allocation error

**What it is:** A battery's total is split among its wells wrongly, often because a neighbour's downtime was not recorded, so healthy wells look short.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually every well on a battery, sudden
- **What it looks like in the data:** Volumes: healthy wells on the battery look short by a similar share; hours run: normal on the healthy wells, wrongly reported as normal on the down well; tubing pressure: normal on healthy wells, at line pressure on the down well; casing pressure: normal
- **Records that point to it:** Note about the down neighbour, healthy well tests, battery total that no single well explains
- **How it recovers:** When the downtime is recorded and allocation is rerun
- **What the brief suggests checking:** A well test on the wells at the battery, and the downtime records

### 21. Meter or data fault

**What it is:** A broken meter or a stuck sensor reports a drop that never happened.

- **Which wells:** oil and gas wells, any lift
- **Reach and shape:** usually one well, sudden
- **What it looks like in the data:** Volumes: reported volume drops to zero or freezes at one value; hours run: normal; tubing pressure: normal, showing the well is flowing; casing pressure: normal
- **Records that point to it:** Notes about the meter, a work order on the meter, healthy well test
- **How it recovers:** When the meter is fixed
- **What the brief suggests checking:** A meter check or calibration

## Causes that are easy to confuse

These pairs look alike from the outside. The system tells them apart with the evidence below, and they are where most of its mistakes happen.

| These two | Look alike because | What separates them |
|---|---|---|
| ESP failure and power outage | Both stop the well suddenly, with tubing pressure falling | An outage hits every electric well on the feeder at once and they restart within hours; an ESP failure hits one well and it stays down until the pump is pulled. Both can happen together, as in W-112 |
| Scale and paraffin | Both build up inside the pipe and make production slide slowly | Paraffin is an oil-well problem that gets worse in cold weather and is fixed by hot oil; scale comes from produced water and is fixed by acid or inhibitor. The evaluation shows this pair is the hardest |
| Liquid loading and hydrates or freezing | Both hit gas wells and cut gas | Freezing hits several gas wells in one area during a cold snap and clears in a day or two; liquid loading is one well slowly dying as casing pressure pulls away from tubing |
| Faster natural decline and a stale forecast | Both show a smooth, steady gap that grows | A stale forecast is old or generic and recent well tests look healthy, so no oil is lost; a faster decline is real and recent tests trend down |
| Allocation error and a real loss | The well's reported volume really is lower | At an allocated battery, healthy wells all look short by a similar share while a neighbour that stopped still reports 24 hours; well tests on the healthy wells show nothing is wrong |
| Meter fault and a well that stopped | Reported volume drops to zero | With a meter fault, the well's pressures and hours stay normal, showing it is still flowing |
