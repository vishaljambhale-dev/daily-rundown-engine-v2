"""Which results quarter the market is reporting on a given date.

Indian financial year: Q1 Apr–Jun, Q2 Jul–Sep, Q3 Oct–Dec, Q4 Jan–Mar.
Results for a quarter are reported in the months after it ends, so the
quarter "going on" in the market is the most recently completed one.
"""
from datetime import date


def reporting_quarter(d: date) -> tuple[int, int, int]:
    """Return (quarter, calendar year the quarter ended, FY start year)."""
    m = d.month
    if m <= 3:          # Jan–Mar: reporting Oct–Dec of last year
        q, end_year = 3, d.year - 1
    elif m <= 6:        # Apr–Jun: reporting Jan–Mar of this year
        q, end_year = 4, d.year
    elif m <= 9:        # Jul–Sep: reporting Apr–Jun
        q, end_year = 1, d.year
    else:               # Oct–Dec: reporting Jul–Sep
        q, end_year = 2, d.year
    fy_start = end_year - 1 if q == 4 else end_year
    return q, end_year, fy_start


def quarter_label(d: date, year_style: str = "quarter_end") -> str:
    q, end_year, fy_start = reporting_quarter(d)
    if year_style == "fy_start":
        year = fy_start
    elif year_style == "quarter_end":
        year = end_year
    else:
        raise ValueError(f"unknown quarter year_style: {year_style!r}")
    return f"Q{q} {year}"
