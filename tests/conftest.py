"""No test may reach the real router or ask anyone for this home's address."""

import pytest

from phone_print import remote, upnp


@pytest.fixture(autouse=True)
def no_real_router(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach the network outside this PC")

    monkeypatch.setattr(upnp, "_search", refuse)
    monkeypatch.setattr(remote, "lookup_public_address", refuse)
