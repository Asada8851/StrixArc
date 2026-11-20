# SPDX-License-Identifier: MIT
"""Sequential CPU ownership model. No hardware, transport or production ABI."""
from dataclasses import dataclass, replace
from weakref import WeakKeyDictionary, ref


@dataclass(frozen=True, eq=False)
class Ticket:
    """Identity of admitted work; the fields do not authorize a transition."""
    client: str
    epoch: int
    serial: int


@dataclass(frozen=True)
class Pending:
    pins: tuple
    retained_bytes: int
    mapping_count: int
    phase: str = "reserved"
    detached: bool = False


@dataclass(frozen=True, eq=False)
class HostWait:
    """Identity of a fabricated host call; not a GPU completion ticket."""
    client: str


@dataclass(frozen=True, eq=False)
class QuiescenceObservation:
    """Synthetic capture snapshot; its fields alone confer no authority."""
    epoch: int
    admission_closed: bool
    publishers_drained: bool


class MockTransport:
    def __init__(self, capacity=2, *, byte_limit=4096, mapping_limit=4):
        if any(type(value) is not int or value < 1 for value in (capacity, byte_limit, mapping_limit)):
            raise ValueError("invalid capacity")
        self.capacity = capacity
        self.byte_limit = byte_limit
        self.mapping_limit = mapping_limit
        self.epoch = 1
        self.identity_lost = False
        self.stopping = False
        self.serial = 0
        self.pending = {}
        self.detached_clients = set()
        self.active_waits = set()
        self.active_publishers = set()
        # Only live, qualified, unconsumed observations are tracked, by identity.
        self._quiescence = WeakKeyDictionary()

    def admit(self, client, report_epoch, pins, *, ready, mapped_after_ready, retained_bytes=1, mapping_count=1):
        if (self.stopping or self.identity_lost or ready is not True or mapped_after_ready is not True or
                type(report_epoch) is not int or type(retained_bytes) is not int or retained_bytes < 1 or
                type(mapping_count) is not int or mapping_count < 1 or
                retained_bytes + sum(w.retained_bytes for w in self.pending.values()) > self.byte_limit or
                mapping_count + sum(w.mapping_count for w in self.pending.values()) > self.mapping_limit or
                report_epoch != self.epoch or type(client) is not str or not client or
                client in self.detached_clients or type(pins) is not tuple or not pins or
                any(type(pin) is not str or not pin for pin in pins) or len(set(pins)) != len(pins) or
                len(self.pending) >= self.capacity or any(
                    set(pins).intersection(work.pins) for work in self.pending.values())):
            raise ValueError("admission refused")
        self.serial += 1
        ticket = Ticket(client, self.epoch, self.serial)
        self.pending[ticket] = Pending(pins, retained_bytes, mapping_count)
        return ticket

    def begin_publication(self, ticket):
        if type(ticket) is not Ticket:
            raise ValueError("publication refused")
        work = self.pending[ticket]
        if self.stopping or work.phase != "reserved" or work.detached or ticket.epoch != self.epoch:
            raise ValueError("publication refused")
        # One mock transition: enter uncertainty and track the caller before any side effect.
        self.pending[ticket] = replace(work, phase="publication_unknown")
        self.active_publishers.add(ticket)

    def leave_publication(self, ticket):
        """End the host publisher's lifetime without changing work or releasing pins."""
        if type(ticket) is not Ticket or ticket not in self.active_publishers:
            return False
        self.active_publishers.remove(ticket)
        return True

    def mark_published(self, ticket):
        if type(ticket) is not Ticket:
            raise ValueError("unexpected publication observation")
        work = self.pending[ticket]
        if work.phase != "publication_unknown" or ticket.epoch != self.epoch:
            raise ValueError("unexpected publication observation")
        self.pending[ticket] = replace(work, phase="published")

    def cancel_reservation(self, ticket):
        work = self.pending.get(ticket) if type(ticket) is Ticket else None
        if work is None or work.phase != "reserved":
            return False
        del self.pending[ticket]
        return True

    def detach(self, client):
        self.detached_clients.add(client)
        for ticket, work in list(self.pending.items()):
            if ticket.client == client:
                if not self.cancel_reservation(ticket):
                    self.pending[ticket] = replace(work, detached=True)

    def lose_epoch(self):
        """Model unexpected loss of identity, not queue adoption or recovery."""
        self.identity_lost = True
        self.epoch += 1
        for ticket in list(self.pending):
            self.cancel_reservation(ticket)

    def request_stop(self):
        """Block new admissions and report whether the mock service can be destroyed."""
        self.stopping = True
        for ticket in list(self.pending):
            self.cancel_reservation(ticket)
        return self.can_destroy()

    def enter_wait(self, client):
        if (self.stopping or self.identity_lost or type(client) is not str or
                not client or client in self.detached_clients):
            raise ValueError("host wait refused")
        wait = HostWait(client)
        self.active_waits.add(wait)
        return wait

    def leave_wait(self, wait):
        if type(wait) is not HostWait or wait not in self.active_waits:
            return False
        self.active_waits.remove(wait)
        return True

    def can_destroy(self):
        return self.stopping and not self.pending and not self.active_waits and not self.active_publishers

    def capture_quiescence(self, epoch):
        """Capture a model-only observation without releasing any holds."""
        if type(epoch) is not int or not 0 < epoch <= self.epoch:
            return None
        closed = self.stopping or self.identity_lost
        drained = not any(t.epoch == epoch for t in self.active_publishers)
        observation = QuiescenceObservation(epoch, closed, drained)
        # In this sequential model closure is permanent. Once closed and drained,
        # no publisher for this incarnation can enter again. This is synthetic,
        # not a hardware assertion inferred from the exit of CPU publishers.
        if closed and drained and any(t.epoch == epoch for t in self.pending):
            self._quiescence[observation] = (ref(self), epoch)
        return observation

    def accept_quiescence(self, observation):
        """Consume qualified evidence once; release GPU holds, not CPU waits or results."""
        if type(observation) is not QuiescenceObservation:
            return ()
        issued = self._quiescence.get(observation)
        if issued is None or issued[0]() is not self:
            return ()
        del self._quiescence[observation]
        _, epoch = issued
        retired = tuple(t for t in self.pending if t.epoch == epoch)
        for ticket in retired:
            del self.pending[ticket]
        return retired

    def backing_releasable(self, pin):
        """Mock answer shared by free and unmap; no resource operation is performed."""
        return all(pin not in work.pins for work in self.pending.values())

    def observe_completion(self, ticket, *, independent, timed_out=False, busy=False):
        if (type(ticket) is not Ticket or type(ticket.client) is not str or
                type(ticket.epoch) is not int or type(ticket.serial) is not int):
            return False
        work = self.pending.get(ticket)
        if (independent is not True or timed_out is not False or busy is not False or work is None or
                work.phase == "reserved" or ticket.epoch != self.epoch or ticket in self.active_publishers):
            return False
        del self.pending[ticket]
        return True
