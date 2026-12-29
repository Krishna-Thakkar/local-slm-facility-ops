from pathlib import Path

import pytest

from app.agent import Agent
from app.data import FacilityData
from app.sops import SopLibrary
from app.store import Store
from app.tools import Toolbox

DATA = Path(__file__).parent.parent / "data"


class FakeModel:
    """Plays back scripted replies and records the prompts it was given."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def chat(self, messages, tools):
        self.prompts.append(messages)
        return self.replies.pop(0)

    def load(self):
        pass

    def status(self):
        return {"server": True, "downloaded": True, "loaded": True}


def call(name, **args):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def say(text):
    return {"content": text}


@pytest.fixture(scope="session")
def data():
    return FacilityData(DATA)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "ops.db")


@pytest.fixture
def toolbox(data, store):
    return Toolbox(data, SopLibrary(DATA), store)


@pytest.fixture
def make_agent(toolbox, store):
    def make(*replies):
        model = FakeModel(*replies)
        return Agent(model, toolbox, store), model
    return make
