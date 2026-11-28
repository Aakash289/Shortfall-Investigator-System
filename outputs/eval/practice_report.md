# Evaluation: Practice set (used for tuning)

40 scenarios, live models. 250 model calls (165 from the cache), 725,763 tokens, 1425 seconds.

## Headline

| Check | Investigator | Most common cause | Rule of thumb | Nearest past case |
|---|---|---|---|---|
| Main cause right | 33/40 (82%) | 4/40 (10%) | 14/40 (35%) | 21/40 (52%) |
| Real or paper loss right | 38/40 (95%) | 34/40 (85%) | 34/40 (85%) | 34/40 (85%) |
| Scope right | 40/40 (100%) | 31/40 (78%) | 31/40 (78%) | 31/40 (78%) |

## Everything the investigator is checked on

| Check | Result |
|---|---|
| Main cause right (kept, or as the lead when nothing is kept) | 33/40 (82%) |
| Main cause kept (stricter) | 29/40 (72%) |
| Every cause with 10% or more of the loss kept | 29/40 (72%) |
| Loss split accuracy (1.0 = perfect) | 0.71 |
| Scope right | 40/40 (100%) |
| Real or paper loss right | 38/40 (95%) |
| Red herrings not kept as a cause | 8/8 (100%) |
| Red herrings named in "ruled out" | 8/8 (100%) |
| Planted contradictions caught | 6/6 (100%) |
| Record IDs the model invented (all removed by stage 12) | 0 |
| Briefs with an unresolved flag | 0 |
| Loss start within 2 days | 32/40 (80%) |
| Sudden or gradual right | 34/40 (85%) |
| Second look taken | 18 of 40 |

## Is the confidence honest?

If the confidence level means anything, High answers should almost always be right and Low answers often wrong.

| Confidence | Scenarios | Main cause right |
|---|---|---|
| High | 7 | 7/7 (100%) |
| Medium | 15 | 13/15 (87%) |
| Low | 18 | 13/18 (72%) |

## By kind of scenario

| Kind | Main cause right |
|---|---|
| clean | 10/12 (83%) |
| multi cause | 6/8 (75%) |
| no real loss | 5/6 (83%) |
| red herring | 6/8 (75%) |
| shared | 6/6 (100%) |

## Every scenario

| Scenario | Kind | Truth | Found | Confidence | Main | Split | Scope | Real/paper |
|---|---|---|---|---|---|---|---|---|
| SC-P07 | multi cause | esp_failure 66%, power_outage 34% | esp_failure 69%, power_outage 31% | High | yes | 0.97 | yes | yes |
| SC-P15 | red herring | scale 100% | scale 100% | Medium | yes | 1.00 | yes | yes |
| SC-P31 | no real loss | allocation_error 100% | allocation_error 100% | High | yes | 1.00 | yes | yes |
| SC-P01 | clean | esp_failure 100% | esp_failure 100% | High | yes | 1.00 | yes | yes |
| SC-P02 | clean | gas_lift_problem 100% | gas_lift_problem 100% | Medium | yes | 1.00 | yes | yes |
| SC-P03 | clean | sand_plugging 100% | sand_plugging 100% | Medium | yes | 1.00 | yes | yes |
| SC-P04 | clean | liquid_loading 100% | (lead: liquid_loading) | Low | yes | 0.00 | yes | yes |
| SC-P05 | clean | offset_frac_shutin 100% | offset_frac_shutin 100% | Medium | yes | 1.00 | yes | yes |
| SC-P06 | clean | choke_change 100% | choke_change 74% | Low | yes | 0.74 | yes | yes |
| SC-P08 | clean | rod_pump_failure 100% | rod_pump_failure 100% | Medium | yes | 1.00 | yes | yes |
| SC-P09 | clean | scale 100% | (nothing) | Low | no | 0.00 | yes | yes |
| SC-P10 | clean | paraffin 100% | scale 100% | Medium | no | 0.00 | yes | yes |
| SC-P11 | clean | rod_pump_failure 100% | rod_pump_failure 100% | Medium | yes | 1.00 | yes | yes |
| SC-P12 | clean | water_breakthrough 100% | water_breakthrough 56%, battery_trip 44% | Low | yes | 0.56 | yes | yes |
| SC-P13 | clean | fast_decline 100% | (lead: fast_decline) | Low | yes | 0.00 | yes | yes |
| SC-P14 | red herring | rod_pump_failure 100% | rod_pump_failure 100% | Medium | yes | 1.00 | yes | yes |
| SC-P16 | red herring | scale 100% | choke_change 64% | Low | no | 0.00 | yes | yes |
| SC-P17 | red herring | scale 100% | scale 100% | Low | yes | 1.00 | yes | yes |
| SC-P18 | red herring | liquid_loading 100% | (nothing) | Low | no | 0.00 | yes | yes |
| SC-P19 | red herring | scale 100% | scale 100% | Low | yes | 1.00 | yes | yes |
| SC-P20 | red herring | scale 100% | scale 100% | Low | yes | 1.00 | yes | yes |
| SC-P21 | red herring | water_breakthrough 100% | (lead: water_breakthrough) | Low | yes | 0.00 | yes | yes |
| SC-P22 | multi cause | esp_failure 70%, power_outage 30% | esp_failure 72%, power_outage 28% | High | yes | 0.98 | yes | yes |
| SC-P23 | multi cause | water_breakthrough 93%, scale 7% | water_breakthrough 100% | Low | yes | 0.93 | yes | yes |
| SC-P24 | multi cause | battery_trip 50%, rod_pump_failure 50% | battery_trip 68%, rod_pump_failure 32% | Medium | yes | 0.82 | yes | yes |
| SC-P25 | multi cause | liquid_loading 64%, hydrates_freeze 36% | hydrates_freeze 100% | Medium | no | 0.36 | yes | yes |
| SC-P26 | multi cause | rod_pump_failure 65%, power_outage 35% | rod_pump_failure 65%, power_outage 35% | Low | yes | 1.00 | yes | yes |
| SC-P27 | multi cause | scale 75%, choke_change 25% | choke_change 38% | Low | no | 0.25 | yes | yes |
| SC-P28 | multi cause | esp_failure 64%, power_outage 36% | esp_failure 64%, power_outage 36% | Medium | yes | 1.00 | yes | yes |
| SC-P29 | shared | planned_shutdown 100% | planned_shutdown 100% | High | yes | 1.00 | yes | yes |
| SC-P30 | shared | line_constraint 100% | line_constraint 73% | Low | yes | 0.73 | yes | yes |
| SC-P32 | shared | curtailment 100% | curtailment 98% | High | yes | 0.98 | yes | yes |
| SC-P33 | shared | weather_access 100% | weather_access 100% | Medium | yes | 1.00 | yes | yes |
| SC-P34 | shared | battery_trip 100% | battery_trip 100% | Medium | yes | 1.00 | yes | yes |
| SC-P35 | shared | power_outage 100% | power_outage 96% | Medium | yes | 0.96 | yes | yes |
| SC-P36 | no real loss | stale_forecast 100% | (lead: stale_forecast) | Low | yes | 0.00 | yes | no |
| SC-P37 | no real loss | allocation_error 100% | allocation_error 100% | Medium | yes | 1.00 | yes | yes |
| SC-P38 | no real loss | meter_fault 100% | meter_fault 100% | Low | yes | 1.00 | yes | yes |
| SC-P39 | no real loss | scale 60%, stale_forecast 40% | (lead: stale_forecast) | Low | no | 0.00 | yes | no |
| SC-P40 | no real loss | allocation_error 100% | allocation_error 100% | High | yes | 1.00 | yes | yes |

## The misses

- **SC-P09** (clean): truth scale 100%; found (nothing); confidence Low.
- **SC-P10** (clean): truth paraffin 100%; found scale 100%; confidence Medium.
- **SC-P16** (red herring): truth scale 100%; found choke_change 64%; confidence Low.
- **SC-P18** (red herring): truth liquid_loading 100%; found (nothing); confidence Low.
- **SC-P25** (multi cause): truth liquid_loading 64%, hydrates_freeze 36%; found hydrates_freeze 100%; confidence Medium.
- **SC-P27** (multi cause): truth scale 75%, choke_change 25%; found choke_change 38%; confidence Low.
- **SC-P39** (no real loss): truth scale 60%, stale_forecast 40%; found (lead: stale_forecast); confidence Low.

5 of the 7 misses came with Low confidence, so the brief already told the engineer not to rely on them.
