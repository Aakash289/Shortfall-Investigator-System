"""A stand-in for the note reader, used ONLY by tests and offline diagnostics.

It plays Haiku's part with simple keyword rules, so stages 6 to 9 can be tested on all
40 scenarios without an API key or any cost. It is cruder than the real model (it splits
notes on commas and full stops and looks for fixed words), which makes it a fair
lower bound: if the later stages work with this reader, they work with Haiku.

It is not a "mock mode" for the product: the investigator itself always calls Claude.
"""

import re

KEYWORDS = [  # (observation, words) checked in order; first hit wins
    ("would_not_restart", ["wont restart", "won't restart", "faulted on restart"]),
    ("waiting_on_rig", ["waiting on rig", "rig", "rods parted", "no fluid"]),
    ("power_outage", ["power out", "power otuage", "power outage", "power blip"]),
    ("compressor_down", ["comp down", "compressor down", "comp sd"]),
    ("high_line_pressure", ["high line press", "line press"]),
    ("planned_shut_in", ["loto", "planned work", "for offset frac", "si for"]),
    ("roads_or_weather", ["roads closed", "couldnt get", "storms", "roads muddy"]),
    ("frozen_or_methanol", ["froze", "methanol", "freeze"]),
    ("sales_cutback", ["pipeline asked", "less gas", "cutting back"]),
    ("paraffin_or_hot_oil", ["wax", "paraffin", "hot oil"]),
    ("sand_or_solids", ["sand"]),
    ("choke_change", ["choked", "choke to", "/64"]),
    ("high_water", ["more wtr", "more water", "tanks filling"]),
    ("gas_change", ["heading", "blew down"]),
    ("low_rate", ["pumping off", "low fluid", "rate down", "raet down", "rate donw", "looks slow", "rate looks off"]),
    ("trip_or_alarm", ["trip", "alarm", "sd on hi level"]),
    ("restarted", ["back on", "back up", "restarted"]),
    ("stopped", ["down", "sd", "si "]),
    ("well_test", ["on test", "test"]),
    ("other", ["meter", "inj", "erratic"]),
]


def _observation(text):
    t = text.lower()
    for obs, words in KEYWORDS:
        if any(w in t for w in words):
            return obs
    return "routine"


def keyword_reader():
    def send(**kw):
        user = kw["messages"][0]["content"]
        roster = {w: [a.strip().strip("'") for a in al.split(", ")]
                  for w, al in re.findall(r"^(W-\d+) \| .*? \| crews write: (.*)$", user, re.M)}
        facts = []
        for nid, text in re.findall(r"^(N-\d+) \| .*? \| .*? \| .*? \| (.*)$", user, re.M):
            carry = []
            text = re.sub(r",\s*(back on|back up|restarted|running)", r" and \1", text)   # one remark, as Haiku reads it
            for clause in [c.strip() for c in re.split(r"[.,]\s", text) if c.strip()]:
                ids = [w for w, al in roster.items()
                       if any(re.search(rf"(?<![\w-]){re.escape(a)}(?!\w)", clause, re.I) for a in al)]
                # "112 down, unit running but no fluid": the second clause is still about 112.
                if ids:
                    carry = ids
                elif carry and not any(w in clause.lower() for w in ("batt", "all wells", "rest of", "wells")):
                    ids = carry
                obs = _observation(clause)
                if obs == "routine" and any(w in clause.lower() for w in ("hauled", "loads", "gauged", "truck")):
                    continue
                low = clause.lower()
                if obs in ("stopped", "would_not_restart", "waiting_on_rig", "planned_shut_in") and "back" not in low:
                    status = "down"
                elif any(w in low for w in ("back on", "back up", "running", "normal", "flowing", "all up", "everything up")):
                    status = "running"
                else:
                    status = "unknown"
                facts.append({"note_id": nid, "well_ids": ids, "subject": "well" if ids else "battery",
                              "observation": obs, "detail": clause[:120], "status_after": status,
                              "well_match": "certain"})
        return {"input": {"facts": facts}, "input_tokens": 0, "output_tokens": 0}
    return send
