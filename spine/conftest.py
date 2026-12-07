"""Shared test set-up for the spine tests."""

import pytest

import spine.release as release


@pytest.fixture(autouse=True)
def no_known_case_list(monkeypatch):
    """The tests validate miniature made-up releases, which cannot contain
    the real organisations listed in spine/checks/known_cases.csv. Switch the
    known-case check off by default; the tests of that check (and of the real
    list) point ``release.KNOWN_CASES_PATH`` at the file they need."""
    monkeypatch.setattr(release, "KNOWN_CASES_PATH", None)
