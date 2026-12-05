"""Write `leads.csv`, the upload fixture of `e2e/csv.spec.ts`.

The CSV is committed; run this again only to change it, then update the numbers in the spec:

    cd backend && uv run python ../frontend/e2e/fixtures/make_leads_csv.py

Planted for the Lens checks: a right-skewed `deal_value`, a `channel` group under 30 rows,
missing `response_hours`, and a `signup_date` column for the time-series module.
"""

from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261203
N_ROWS = 600
CHANNEL_ROWS = {"Email": 220, "Paid Search": 200, "Referral": 168, "Trade Show": 12}
N_MISSING_HOURS = 36  # 6% of rows


def build() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    channel = rng.permutation(np.repeat(list(CHANNEL_ROWS), list(CHANNEL_ROWS.values())))
    plan = rng.choice(["Basic", "Pro"], size=N_ROWS, p=[0.6, 0.4])
    days = np.sort(rng.integers(0, 180, size=N_ROWS))
    deal_value = rng.lognormal(mean=6.0, sigma=1.1, size=N_ROWS) * np.where(plan == "Pro", 1.4, 1.0)
    hours = pd.array(np.round(rng.normal(24.0, 5.0, size=N_ROWS), 1), dtype="Float64")
    hours[rng.choice(N_ROWS, size=N_MISSING_HOURS, replace=False)] = pd.NA
    converted = (rng.random(N_ROWS) < np.where(channel == "Referral", 0.34, 0.24)).astype(int)
    return pd.DataFrame(
        {
            "lead_id": np.arange(1, N_ROWS + 1),
            "signup_date": pd.Timestamp("2026-01-05") + pd.to_timedelta(days, unit="D"),
            "channel": channel,
            "plan": plan,
            "deal_value": np.round(deal_value, 2),
            "response_hours": hours,
            "converted": converted,
        }
    )


if __name__ == "__main__":
    target = Path(__file__).with_name("leads.csv")
    build().to_csv(target, index=False, date_format="%Y-%m-%d", lineterminator="\n")
    print(f"Wrote {target}")
