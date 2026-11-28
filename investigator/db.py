"""Read-only access to a DuckDB database, as it looked on the investigation morning.

Plain words: an investigation happens on a given morning, say 03/15 at 7:00 AM. On that
morning the engineer can see production up to the day that just closed (03/14), notes
written before 7:00 AM, work orders as they stood (a job closed on 03/17 is still open on
03/15), and the events calendar. Nothing from the future.

Every query here applies that cut-off, so no later stage can accidentally peek ahead.
This is what makes the evaluation honest.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from investigator.config import ROOT, load_config


def _ids(values) -> str:
    return ", ".join(f"'{v}'" for v in values) or "''"


class DataStore:
    """Queries against one database, cut off at the investigation morning."""

    def __init__(self, db_path: str | Path | None = None, as_of: date | None = None):
        path = Path(db_path) if db_path else ROOT / load_config()["data"]["practice_db"]
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run: python -m datagen.generate")
        self.path = path
        self.con = duckdb.connect(str(path), read_only=True)
        self.as_of = as_of                         # the investigation morning (a date)

    # ---- cut-off helpers ------------------------------------------------------

    @property
    def last_day(self) -> date:
        """The last production day the engineer can see: the day before the investigation."""
        return self.as_of - timedelta(days=1)

    @property
    def morning(self) -> datetime:
        return datetime.combine(self.as_of, time(7, 0))

    def _df(self, sql: str) -> pd.DataFrame:
        df = self.con.sql(sql).df()
        for col in ("date", "test_date", "opened_date", "closed_date", "first_production_date", "created_date"):
            if col in df:
                df[col] = pd.to_datetime(df[col]).dt.date
        return df

    # ---- tables ------------------------------------------------------------------

    def wells(self) -> pd.DataFrame:
        return self._df("SELECT * FROM wells ORDER BY well_id")

    def production(self, well_ids=None, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        end = min(end or self.last_day, self.last_day)
        where = [f"date <= DATE '{end}'"]
        if start:
            where.append(f"date >= DATE '{start}'")
        if well_ids is not None:
            where.append(f"well_id IN ({_ids(well_ids)})")
        return self._df(f"SELECT * FROM daily_production WHERE {' AND '.join(where)} ORDER BY well_id, date")

    def forecasts(self, well_ids=None, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        """Forecast rows for these wells and days. Only versions created before the morning exist."""
        end = min(end or self.last_day, self.last_day)
        where = [f"date <= DATE '{end}'", f"created_date < DATE '{self.as_of}'"]
        if start:
            where.append(f"date >= DATE '{start}'")
        if well_ids is not None:
            where.append(f"well_id IN ({_ids(well_ids)})")
        return self._df(f"SELECT * FROM forecasts WHERE {' AND '.join(where)}")

    def facility_daily(self, facility_ids, start: date, end: date | None = None) -> pd.DataFrame:
        end = min(end or self.last_day, self.last_day)
        return self._df(f"""SELECT * FROM facility_daily WHERE facility_id IN ({_ids(facility_ids)})
                            AND date BETWEEN DATE '{start}' AND DATE '{end}' ORDER BY facility_id, date""")

    def well_tests(self, well_ids, start: date | None = None) -> pd.DataFrame:
        where = [f"well_id IN ({_ids(well_ids)})", f"test_date <= DATE '{self.last_day}'"]
        if start:
            where.append(f"test_date >= DATE '{start}'")
        return self._df(f"SELECT * FROM well_tests WHERE {' AND '.join(where)} ORDER BY well_id, test_date")

    def work_orders(self, facility_ids=None, well_ids=None, start: date | None = None) -> pd.DataFrame:
        """Work orders opened before the morning, with their status as it stood then."""
        where = [f"opened_date <= DATE '{self.last_day}'"]
        if start:
            where.append(f"(closed_date IS NULL OR closed_date >= DATE '{start}' OR opened_date >= DATE '{start}')")
        scope = []
        if facility_ids is not None:
            scope.append(f"facility_id IN ({_ids(facility_ids)})")
        if well_ids is not None:
            scope.append(f"well_id IN ({_ids(well_ids)})")
        if scope:
            where.append("(" + " OR ".join(scope) + ")")
        df = self._df(f"SELECT * FROM work_orders WHERE {' AND '.join(where)} ORDER BY opened_date")
        later = df["closed_date"].notna() & (df["closed_date"] >= self.as_of)
        df.loc[later, "status"] = "in_progress"     # it had not been closed yet that morning
        df.loc[later, "closed_date"] = None
        return df

    def notes(self, facility_ids, start: date) -> pd.DataFrame:
        return self._df(f"""SELECT * FROM shift_notes WHERE facility_id IN ({_ids(facility_ids)})
                            AND timestamp >= TIMESTAMP '{datetime.combine(start, time(0))}'
                            AND timestamp < TIMESTAMP '{self.morning}' ORDER BY timestamp""")

    def events(self, start: date) -> pd.DataFrame:
        """Events that had started before the morning. Planned work is in the calendar ahead of time,
        so planned events starting in the next 3 days are visible too."""
        ahead = self.morning + timedelta(days=3)
        return self._df(f"""SELECT * FROM events
                            WHERE end_time >= TIMESTAMP '{datetime.combine(start, time(0))}'
                            AND (start_time < TIMESTAMP '{self.morning}'
                                 OR (is_planned AND start_time < TIMESTAMP '{ahead}'))
                            ORDER BY start_time""")

    def past_cases(self) -> pd.DataFrame:
        return self._df("SELECT * FROM past_cases ORDER BY date")

    def close(self) -> None:
        self.con.close()
