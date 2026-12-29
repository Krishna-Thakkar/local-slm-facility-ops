from pathlib import Path

import pytest

from app.data import FacilityData

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="session")
def data():
    return FacilityData(DATA)
