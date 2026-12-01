"""Fixtures for the care home tests: the sample homes in memory, and the fake CQC API."""

import pytest
from support.cqc import FakeCqc

from app.carehomes.store import MemoryCareHomeStore, sample_snapshot


@pytest.fixture
async def store() -> MemoryCareHomeStore:
    memory = MemoryCareHomeStore()
    await memory.replace(sample_snapshot())
    return memory


@pytest.fixture
def cqc() -> FakeCqc:
    return FakeCqc()
