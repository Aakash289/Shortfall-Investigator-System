# Evaluation: Held-back set (never tuned on)

20 scenarios, live models. 128 model calls (7 from the cache), 947,340 tokens, 1736 seconds.

## Headline

| Check | Investigator | Most common cause | Rule of thumb | Nearest past case |
|---|---|---|---|---|
| Main cause right | 14/20 (70%) | 2/20 (10%) | 5/20 (25%) | 9/20 (45%) |
| Real or paper loss right | 19/20 (95%) | 17/20 (85%) | 17/20 (85%) | 17/20 (85%) |
| Scope right | 20/20 (100%) | 16/20 (80%) | 16/20 (80%) | 16/20 (80%) |

## Everything the investigator is checked on

| Check | Result |
|---|---|
| Main cause right (kept, or as the lead when nothing is kept) | 14/20 (70%) |
| Main cause kept (stricter) | 9/20 (45%) |
| Every cause with 10% or more of the loss kept | 10/20 (50%) |
| Loss split accuracy (1.0 = perfect) | 0.49 |
| Scope right | 20/20 (100%) |
| Real or paper loss right | 19/20 (95%) |
| Red herrings not kept as a cause | 4/4 (100%) |
| Red herrings named in "ruled out" | 4/4 (100%) |
| Planted contradictions caught | 2/2 (100%) |
| Record IDs the model invented (all removed by stage 12) | 0 |
| Briefs with an unresolved flag | 1 |
| Loss start within 2 days | 14/20 (70%) |
| Sudden or gradual right | 13/20 (65%) |
| Second look taken | 10 of 20 |

## Is the confidence honest?

If the confidence level means anything, High answers should almost always be right and Low answers often wrong.

| Confidence | Scenarios | Main cause right |
|---|---|---|
| High | 5 | 5/5 (100%) |
| Medium | 5 | 3/5 (60%) |
| Low | 10 | 6/10 (60%) |

## By kind of scenario

| Kind | Main cause right |
|---|---|
| clean | 4/6 (67%) |
| multi cause | 2/4 (50%) |
| no real loss | 3/3 (100%) |
| red herring | 2/4 (50%) |
| shared | 3/3 (100%) |

## Every scenario

| Scenario | Kind | Truth | Found | Confidence | Main | Split | Scope | Real/paper |
|---|---|---|---|---|---|---|---|---|
| SC-H01 | clean | paraffin 100% | (lead: scale) | Low | no | 0.00 | yes | yes |
| SC-H02 | clean | offset_frac_shutin 100% | offset_frac_shutin 100% | Medium | yes | 1.00 | yes | yes |
| SC-H03 | clean | fast_decline 100% | (lead: fast_decline) | Low | yes | 0.00 | yes | yes |
| SC-H04 | clean | liquid_loading 100% | (nothing) | Low | no | 0.00 | yes | yes |
| SC-H05 | clean | choke_change 100% | choke_change 100% | Medium | yes | 1.00 | yes | yes |
| SC-H06 | clean | esp_failure 100% | esp_failure 100% | High | yes | 1.00 | yes | yes |
| SC-H07 | red herring | water_breakthrough 100% | (lead: water_breakthrough) | Low | yes | 0.00 | yes | yes |
| SC-H08 | red herring | paraffin 100% | (nothing) | Low | no | 0.00 | yes | yes |
| SC-H09 | red herring | water_breakthrough 100% | (lead: water_breakthrough) | Low | yes | 0.00 | yes | yes |
| SC-H10 | red herring | liquid_loading 100% | (nothing) | Low | no | 0.00 | yes | yes |
| SC-H11 | multi cause | esp_failure 82%, power_outage 18% | esp_failure 82%, power_outage 18% | High | yes | 1.00 | yes | yes |
| SC-H12 | multi cause | water_breakthrough 97%, scale 3% | (lead: water_breakthrough) | Low | yes | 0.00 | yes | yes |
| SC-H13 | multi cause | battery_trip 50%, rod_pump_failure 50% | rod_pump_failure 62%, battery_trip 38% | Medium | no | 0.88 | yes | yes |
| SC-H14 | multi cause | liquid_loading 74%, hydrates_freeze 26% | hydrates_freeze 100% | Medium | no | 0.26 | yes | yes |
| SC-H15 | shared | line_constraint 100% | line_constraint 79% | High | yes | 0.79 | yes | yes |
| SC-H16 | shared | battery_trip 100% | battery_trip 96% | High | yes | 0.96 | yes | yes |
| SC-H17 | shared | power_outage 100% | power_outage 93% | Medium | yes | 0.93 | yes | yes |
| SC-H18 | no real loss | stale_forecast 100% | (lead: stale_forecast) | Low | yes | 0.00 | yes | no |
| SC-H19 | no real loss | allocation_error 100% | allocation_error 100% | High | yes | 1.00 | yes | yes |
| SC-H20 | no real loss | meter_fault 100% | meter_fault 100% | Low | yes | 1.00 | yes | yes |

## The misses

- **SC-H01** (clean): truth paraffin 100%; found (lead: scale); confidence Low.
- **SC-H04** (clean): truth liquid_loading 100%; found (nothing); confidence Low.
- **SC-H08** (red herring): truth paraffin 100%; found (nothing); confidence Low.
- **SC-H10** (red herring): truth liquid_loading 100%; found (nothing); confidence Low.
- **SC-H13** (multi cause): truth battery_trip 50%, rod_pump_failure 50%; found rod_pump_failure 62%, battery_trip 38%; confidence Medium.
- **SC-H14** (multi cause): truth liquid_loading 74%, hydrates_freeze 26%; found hydrates_freeze 100%; confidence Medium.

4 of the 6 misses came with Low confidence, so the brief already told the engineer not to rely on them.
