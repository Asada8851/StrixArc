// SPDX-License-Identifier: MIT
// Host-only lifetime model. Target identity, close and destruction are symbolic.
#include <chrono>
#include <condition_variable>
#include <exception>
#include <future>
#include <iostream>
#include <mutex>
#include <stdexcept>
#include <string>

namespace {

#define CHECK(expr) do {                                                         \
    if (!(expr)) throw std::runtime_error(std::to_string(__LINE__) + ": " #expr); \
} while (false)

class Proxy {
public:
    struct State {
        bool attached = true;
        unsigned active = 0, completed = 0, closes = 0, destructions = 0;
    };

    unsigned unpinned_snapshot() {
        std::lock_guard<std::mutex> lock(mutex_);
        return state_.attached ? target_id : 0;
    }

    bool would_forward_to_destroyed_target(unsigned snapshot) {
        std::lock_guard<std::mutex> lock(mutex_);
        return snapshot == target_id && state_.destructions != 0;
    }

    template<class Body>
    bool forward(Body body) {
        {
            // Test eligibility and take the lease at the same point as detach.
            std::lock_guard<std::mutex> lock(mutex_);
            if (!state_.attached) return false;
            ++state_.active;
        }
        // Do not hold the admission lock across the forwarded call.
        try { body(); }
        catch (...) {
            end_forward();
            throw;
        }
        end_forward();
        return true;
    }

    bool drop() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!state_.attached) return false;
        state_.attached = false;
        finalize_if_drained();
        return true;
    }

    State snapshot() {
        std::lock_guard<std::mutex> lock(mutex_);
        return state_;
    }

private:
    void end_forward() {
        std::lock_guard<std::mutex> lock(mutex_);
        CHECK(state_.active != 0);
        --state_.active;
        ++state_.completed;
        finalize_if_drained();
    }

    void finalize_if_drained() { // Called only with mutex_ held; no real callbacks.
        if (state_.attached || state_.active != 0) return;
        CHECK(state_.closes == 0 && state_.destructions == 0);
        ++state_.closes;
        ++state_.destructions;
    }

    static constexpr unsigned target_id = 1;
    std::mutex mutex_;
    State state_;
};

void expect(Proxy& proxy, bool attached, unsigned active, unsigned completed,
            unsigned closes, unsigned destructions) {
    const auto state = proxy.snapshot();
    CHECK(state.attached == attached && state.active == active && state.completed == completed);
    CHECK(state.closes == closes && state.destructions == destructions);
}

// Only orders test milestones; never spans a Proxy call. All waits have deadlines
// so unwinding on either thread cannot leave the other waiting indefinitely here.
class Steps {
public:
    void advance(unsigned next) {
        std::lock_guard<std::mutex> lock(mutex_);
        CHECK(next == step_ + 1);
        step_ = next;
        changed_.notify_all();
    }

    void wait(unsigned wanted) {
        std::unique_lock<std::mutex> lock(mutex_);
        if (!changed_.wait_for(lock, std::chrono::seconds(3), [&] { return step_ >= wanted; })) {
            throw std::runtime_error("timeout at step " + std::to_string(wanted));
        }
    }

private:
    std::mutex mutex_;
    std::condition_variable changed_;
    unsigned step_ = 0;
};

void unpinned_snapshot_hazard() {
    Proxy proxy;
    Steps steps;
    auto forwarder = std::async(std::launch::async, [&] {
        const unsigned id = proxy.unpinned_snapshot();
        CHECK(id != 0 && !proxy.would_forward_to_destroyed_target(id));
        steps.advance(1);
        steps.wait(2);
        // Report the stale identity, never call through or dereference it.
        CHECK(proxy.would_forward_to_destroyed_target(id));
    });
    steps.wait(1);
    CHECK(proxy.drop());
    expect(proxy, false, 0, 0, 1, 1);
    steps.advance(2);
    forwarder.get();
}

void lease_wins() {
    Proxy proxy;
    Steps steps;
    auto forwarder = std::async(std::launch::async, [&] {
        CHECK(proxy.forward([&] {
            // Two overlapping forward scopes; ending the inner one must not finalize.
            CHECK(proxy.forward([&] {
                steps.advance(1);
                steps.wait(2);
                expect(proxy, false, 2, 0, 0, 0);
            }));
            steps.advance(3);
            steps.wait(4);
            expect(proxy, false, 1, 1, 0, 0);
        }));
    });
    steps.wait(1);
    expect(proxy, true, 2, 0, 0, 0);
    CHECK(proxy.drop());
    CHECK(!proxy.drop());
    CHECK(!proxy.forward([] { CHECK(false); }));
    expect(proxy, false, 2, 0, 0, 0);
    steps.advance(2);
    steps.wait(3);
    CHECK(!proxy.drop());
    expect(proxy, false, 1, 1, 0, 0);
    steps.advance(4);
    forwarder.get();
    expect(proxy, false, 0, 2, 1, 1);
    CHECK(!proxy.drop());
    expect(proxy, false, 0, 2, 1, 1);
}

void detach_wins() {
    Proxy proxy;
    Steps steps;
    auto forwarder = std::async(std::launch::async, [&] {
        steps.wait(1);
        CHECK(!proxy.forward([] { CHECK(false); }));
    });
    CHECK(proxy.drop());
    expect(proxy, false, 0, 0, 1, 1);
    steps.advance(1);
    forwarder.get();
    CHECK(!proxy.drop());
    expect(proxy, false, 0, 0, 1, 1);
}

void two_forwarders_drain() {
    Proxy proxy;
    Steps steps;
    auto first = std::async(std::launch::async, [&] {
        CHECK(proxy.forward([&] {
            steps.advance(1);
            steps.wait(3);
        }));
    });
    auto second = std::async(std::launch::async, [&] {
        steps.wait(1);
        CHECK(proxy.forward([&] {
            steps.advance(2);
            steps.wait(4);
        }));
    });
    steps.wait(2);
    expect(proxy, true, 2, 0, 0, 0);
    CHECK(proxy.drop());
    CHECK(!proxy.forward([] { CHECK(false); }));
    expect(proxy, false, 2, 0, 0, 0);

    steps.advance(3);
    first.get();
    CHECK(!proxy.drop());
    expect(proxy, false, 1, 1, 0, 0);

    steps.advance(4);
    second.get();
    expect(proxy, false, 0, 2, 1, 1);
    CHECK(!proxy.drop());
    expect(proxy, false, 0, 2, 1, 1);
}

void two_forwarders_last_body_throws() {
    Proxy proxy;
    Steps steps;
    auto first = std::async(std::launch::async, [&] {
        CHECK(proxy.forward([&] {
            steps.advance(1);
            steps.wait(3);
        }));
    });
    auto last = std::async(std::launch::async, [&] {
        steps.wait(1);
        CHECK(proxy.forward([&] {
            steps.advance(2);
            steps.wait(4);
            throw std::runtime_error("last body failure");
        }));
    });

    steps.wait(2);
    expect(proxy, true, 2, 0, 0, 0);
    CHECK(proxy.drop());
    CHECK(!proxy.drop());
    expect(proxy, false, 2, 0, 0, 0);

    steps.advance(3);
    first.get();
    CHECK(!proxy.drop());
    expect(proxy, false, 1, 1, 0, 0);

    steps.advance(4);
    bool propagated = false;
    try {
        last.get();
    } catch (const std::runtime_error& error) {
        if (std::string(error.what()) != "last body failure") throw;
        propagated = true;
    }
    CHECK(propagated);
    expect(proxy, false, 0, 2, 1, 1);
    CHECK(!proxy.drop());
    expect(proxy, false, 0, 2, 1, 1);
}

} // namespace

int main() {
    const char* scenario = "unpinned snapshot (symbolic stale target)";
    try {
        unpinned_snapshot_hazard();
        std::cout << "PASS " << scenario << '\n';
        scenario = "lease wins (close and destruction deferred to last forward)";
        lease_wins();
        std::cout << "PASS " << scenario << '\n';
        scenario = "detach wins (new forward refused, repeated drop is a no-op)";
        detach_wins();
        std::cout << "PASS " << scenario << '\n';
        scenario = "two forwarders drain (only the last exit closes and destroys)";
        two_forwarders_drain();
        std::cout << "PASS " << scenario << '\n';
        scenario = "two forwarders, last body throws (exception still drains and finalizes once)";
        two_forwarders_last_body_throws();
        std::cout << "PASS " << scenario << '\n';
    } catch (const std::exception& error) {
        std::cerr << "FAIL " << scenario << ": " << error.what() << '\n';
        return 1;
    }
}
