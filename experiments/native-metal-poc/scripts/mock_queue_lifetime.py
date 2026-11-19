# SPDX-License-Identifier: MIT
"""Pure model of required lifetime guarantees; not an implementation of PhxBringup ABI."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Work:
    client: str
    queue: str
    epoch: int
    sequence: int


@dataclass(frozen=True)
class MockLifetime:
    work: Work
    detached: bool = False
    confirmed: bool = False

    def observe(self, observed, *, independent, busy, timed_out):
        if (observed == self.work and independent is True and busy is False and
                timed_out is False and self.work.queue == "compute" and
                type(self.work.epoch) is int and self.work.epoch > 0 and
                type(self.work.sequence) is int and self.work.sequence > 0):
            return MockLifetime(self.work, self.detached, True)
        return self

    def close_client(self):
        return MockLifetime(self.work, True, self.confirmed)

    def disposition(self):
        if self.confirmed:
            return "mock_completion_allows_release"
        return "mock_quarantine_required" if self.detached else "mock_retain_required"
