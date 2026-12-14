import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import load_config  # noqa: E402
from core.fno import FnoMatcher  # noqa: E402


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture
def matcher():
    symbols = {"ONGC": "Oil And Natural Gas Corporation Limited", "BHARTIARTL": "Bharti Airtel Limited",
               "M&MFIN": "Mahindra & Mahindra Financial Services Limited", "HDFCLIFE": "HDFC Life Insurance Company Limited",
               "BSE": "BSE Limited", "TATASTEEL": "Tata Steel Limited", "TATAMOTORS": "Tata Motors Limited",
               "SBIN": "State Bank of India"}
    return FnoMatcher(symbols, {"Mahindra & Mahindra Fin": "M&MFIN", "M&M Fin": "M&MFIN", "SBI": "SBIN"})


class FakeResp:
    def __init__(self, status=200, text="", json_data=None, url=""):
        self.status_code, self.text, self._json, self.url = status, text, json_data, url

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")
