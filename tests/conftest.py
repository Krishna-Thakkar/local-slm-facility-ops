from pathlib import Path

import pytest

from app.data import FacilityData
from app.sops import SopLibrary
from app.store import Store
from app.tools import Toolbox

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="session")
def data():
    return FacilityData(DATA)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "ops.db")


@pytest.fixture
def toolbox(data, store):
    return Toolbox(data, SopLibrary(DATA), store)
