// SPDX-License-Identifier: MIT
// Host-only model: scheduled calls on real threads, not driver race reproduction.
#include <charconv>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <exception>
#include <iostream>
#include <mutex>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>

namespace {

// Keep checks (and their side effects) active even with NDEBUG.
#define CHECK(expr) do {                                                         \
    if (!(expr)) throw std::runtime_error(std::to_string(__LINE__) + ": " #expr); \
} while (false)

class Transport {
public:
    static constexpr unsigned incarnation = 1;
    enum class Phase { empty, reserved, possibly_published };

    struct Observation {
        const unsigned id, epoch;
        const bool admission_closed, publishers_drained;

    private:
        friend class Transport;
        Observation(const Transport* owner, unsigned serial, unsigned queue_epoch,
                    bool closed, bool drained)
            : id(serial), epoch(queue_epoch), admission_closed(closed),
              publishers_drained(drained), owner_(owner) {}
        const Transport* const owner_;
    };

    struct State {
        Phase phase = Phase::empty;
        bool stopping = false, publisher_active = false;
        unsigned work = 0, bytes = 0, mappings = 0;
        unsigned markers = 0, releases = 0, consumed_proof = 0, wait_token = 0;

        bool can_destroy() const {
            return stopping && work == 0 && !publisher_active && wait_token == 0;
        }
    };

    bool admit() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state_.stopping || state_.work != 0) return false;
        state_.phase = Phase::reserved;
        state_.work = 1;
        state_.bytes = 4096; // Symbolic one-item capacity; no actual pin or map.
        state_.mappings = 1;
        return true;
    }

    bool begin_publication() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state_.stopping || state_.phase != Phase::reserved) return false;
        state_.phase = Phase::possibly_published;
        state_.publisher_active = true;
        return true;
    }

    void fake_publication_marker() {
        std::lock_guard<std::mutex> lock(mutex_);
        ++state_.markers; // No second admission check masking a bad grant.
    }

    void leave_publication() {
        std::lock_guard<std::mutex> lock(mutex_);
        CHECK(state_.publisher_active);
        state_.publisher_active = false;
    }

    bool request_stop() {
        std::lock_guard<std::mutex> lock(mutex_);
        state_.stopping = true;
        if (state_.phase == Phase::reserved) release();
        return state_.can_destroy();
    }

    Observation capture(unsigned epoch) {
        std::lock_guard<std::mutex> lock(mutex_);
        // Synthetic observation only: CPU publisher exit is not GPU evidence.
        return Observation(this, ++next_observation_, epoch, state_.stopping,
                           !state_.publisher_active);
    }

    bool accept(const Observation& observation) {
        std::lock_guard<std::mutex> lock(mutex_);
        // Use capture-time qualification, not the later state at first use or replay.
        if (observation.owner_ != this || observation.epoch != incarnation ||
            !observation.admission_closed || !observation.publishers_drained ||
            state_.consumed_proof != 0 || state_.phase != Phase::possibly_published) {
            return false;
        }
        state_.consumed_proof = observation.id;
        release();
        return true;
    }

    unsigned enter_wait() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state_.stopping || state_.wait_token != 0) return 0;
        return state_.wait_token = ++next_wait_;
    }

    bool leave_wait(unsigned token) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (token == 0 || token != state_.wait_token) return false;
        state_.wait_token = 0;
        return true;
    }

    State snapshot() {
        std::lock_guard<std::mutex> lock(mutex_);
        return state_;
    }

private:
    void release() { // Called only under mutex_.
        state_.phase = Phase::empty;
        state_.work = state_.bytes = state_.mappings = 0;
        ++state_.releases;
    }

    std::mutex mutex_;
    State state_;
    unsigned next_observation_ = 0, next_wait_ = 0;
};

using Phase = Transport::Phase;

void expect(Transport& model, Phase phase, bool stopping, bool publisher_active,
            unsigned markers, unsigned releases, unsigned wait_token = 0,
            unsigned consumed_proof = 0) {
    const auto s = model.snapshot();
    const bool retained = phase != Phase::empty;
    CHECK(s.phase == phase && s.stopping == stopping && s.publisher_active == publisher_active);
    CHECK(s.work == (retained ? 1u : 0u));
    CHECK(s.bytes == (retained ? 4096u : 0u));
    CHECK(s.mappings == (retained ? 1u : 0u));
    CHECK(s.markers == markers && s.releases == releases);
    CHECK(s.wait_token == wait_token && s.consumed_proof == consumed_proof);
    CHECK(s.can_destroy() == (stopping && !retained && !publisher_active && wait_token == 0));
}

// Only orders test milestones. No gate lock spans any Transport call.
class Steps {
public:
    Steps(bool varied, std::uint32_t seed) : varied_(varied), seed_(seed) {}

    void perturb(std::uint32_t point) const {
        if (!varied_) return;
        // Fixed unsigned mixing: each site gets the same yield budget on replay;
        // the OS can still schedule the threads differently.
        std::uint32_t x = seed_ + point * 0x9e3779b9u;
        x = (x ^ (x >> 16)) * 0x85ebca6bu;
        x = (x ^ (x >> 13)) * 0xc2b2ae35u;
        for (unsigned i = (x ^ (x >> 16)) & 7u; i != 0; --i) std::this_thread::yield();
    }

    void advance(unsigned step) {
        perturb(2 * step);
        std::lock_guard<std::mutex> lock(mutex_);
        CHECK(step == step_ + 1);
        step_ = step;
        changed_.notify_all();
    }

    void wait(unsigned step) {
        std::unique_lock<std::mutex> lock(mutex_);
        if (!changed_.wait_for(lock, std::chrono::seconds(3), [&] {
                return failure_ || step_ >= step;
            })) {
            throw std::runtime_error("timeout at step " + std::to_string(step));
        }
        if (failure_) std::rethrow_exception(failure_);
        lock.unlock();
        perturb(2 * step + 1);
    }

    void rendezvous() {
        std::unique_lock<std::mutex> lock(mutex_);
        if (++arrived_ == 2) changed_.notify_all();
        if (!changed_.wait_for(lock, std::chrono::seconds(3), [&] {
                return failure_ || arrived_ == 2;
            })) {
            throw std::runtime_error("timeout at accept rendezvous");
        }
        if (failure_) std::rethrow_exception(failure_);
    }

    void fail(std::exception_ptr error) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!failure_) failure_ = error;
        changed_.notify_all();
    }

    void rethrow_failure() const { // Only after both workers have joined.
        if (failure_) std::rethrow_exception(failure_);
    }

private:
    const bool varied_;
    const std::uint32_t seed_;
    std::mutex mutex_;
    std::condition_variable changed_;
    unsigned step_ = 0;
    unsigned arrived_ = 0;
    std::exception_ptr failure_;
};

template<class Publisher, class Controller>
void run_pair(bool varied, std::uint32_t seed, Publisher publisher, Controller controller) {
    Steps steps(varied, seed);
    const auto run = [&](auto& participant, unsigned point) {
        try {
            steps.perturb(point);
            participant(steps);
        }
        catch (...) { steps.fail(std::current_exception()); }
    };
    std::thread first([&] { run(publisher, 0); });
    std::thread second;
    try { second = std::thread([&] { run(controller, 1); }); }
    catch (...) { steps.fail(std::current_exception()); }
    first.join();
    if (second.joinable()) second.join();
    steps.rethrow_failure();
}

void publish_vs_stop(bool publisher_wins, bool varied, std::uint32_t seed) {
    Transport model;
    CHECK(model.admit());
    CHECK(!model.admit());
    expect(model, Phase::reserved, false, false, 0, 0);
    run_pair(varied, seed, [&](Steps& steps) {
        if (!publisher_wins) steps.wait(1); // Stop has cancelled the reservation.
        const bool entered = model.begin_publication();
        if (entered) {
            if (publisher_wins) {
                expect(model, Phase::possibly_published, false, true, 0, 0);
                steps.advance(1);
                steps.wait(2); // Stop after the publication boundary, before the marker.
            }
            model.fake_publication_marker();
            model.leave_publication();
        }
        CHECK(entered == publisher_wins);
    }, [&](Steps& steps) {
        if (publisher_wins) steps.wait(1);
        CHECK(model.request_stop() == !publisher_wins);
        CHECK(!model.admit());
        if (publisher_wins) {
            expect(model, Phase::possibly_published, true, true, 0, 0);
            steps.advance(2);
        } else {
            expect(model, Phase::empty, true, false, 0, 1);
            steps.advance(1);
        }
    });
    if (publisher_wins) {
        expect(model, Phase::possibly_published, true, false, 1, 0);
        const auto proof = model.capture(Transport::incarnation);
        CHECK(model.accept(proof));
        expect(model, Phase::empty, true, false, 1, 1, 0, proof.id);
    } else {
        expect(model, Phase::empty, true, false, 0, 1); // Marker never reached.
    }
}

void capture_before_publisher_exit_vs_replay(bool varied, std::uint32_t seed) {
    Transport model;
    CHECK(model.admit());
    run_pair(varied, seed, [&](Steps& steps) {
        CHECK(model.begin_publication());
        model.fake_publication_marker();
        steps.advance(1);
        steps.wait(2); // Controller captures both early observations before publisher exit.
        model.leave_publication();
        steps.advance(3);
    }, [&](Steps& steps) {
        steps.wait(1);
        const unsigned wait_token = model.enter_wait();
        CHECK(wait_token != 0);
        expect(model, Phase::possibly_published, false, true, 1, 0, wait_token);
        CHECK(!model.request_stop());
        CHECK(!model.admit() && model.enter_wait() == 0);
        expect(model, Phase::possibly_published, true, true, 1, 0, wait_token);
        const auto early = model.capture(Transport::incarnation);
        const auto deferred = model.capture(Transport::incarnation);
        CHECK(early.admission_closed && !early.publishers_drained);
        CHECK(deferred.admission_closed && !deferred.publishers_drained && deferred.id != early.id);
        CHECK(!model.accept(early)); // Attempt the accept API while the publisher is active.
        expect(model, Phase::possibly_published, true, true, 1, 0, wait_token);
        steps.advance(2);
        steps.wait(3);
        expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);
        CHECK(!model.accept(early)); // Replay the pre-exit attempt.
        expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);
        CHECK(!model.accept(deferred)); // First attempt now; rejection cannot depend on replay.
        expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);
        CHECK(!model.accept(model.capture(Transport::incarnation + 1)));
        expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);
        const auto fresh = model.capture(Transport::incarnation);
        CHECK(fresh.admission_closed && fresh.publishers_drained);
        expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);
        CHECK(model.accept(fresh));
        expect(model, Phase::empty, true, false, 1, 1, wait_token, fresh.id);
        CHECK(!model.accept(fresh));
        CHECK(!model.request_stop()); // Empty GPU ledger is insufficient with a live CPU wait.
        expect(model, Phase::empty, true, false, 1, 1, wait_token, fresh.id);
        CHECK(model.leave_wait(wait_token));
        CHECK(!model.leave_wait(wait_token));
        expect(model, Phase::empty, true, false, 1, 1, 0, fresh.id);
    });
}

void accept_vs_accept_same_proof(bool varied, std::uint32_t seed) {
    Transport model;
    CHECK(model.admit());
    CHECK(model.begin_publication());
    model.fake_publication_marker();
    const unsigned wait_token = model.enter_wait();
    CHECK(wait_token != 0);
    CHECK(!model.request_stop());
    model.leave_publication();
    const Transport::Observation proof = model.capture(Transport::incarnation);
    CHECK(proof.admission_closed && proof.publishers_drained);
    expect(model, Phase::possibly_published, true, false, 1, 0, wait_token);

    bool accepted[2] = {};
    const auto attempt = [&](Steps& steps, unsigned worker) {
        steps.rendezvous(); // Both have arrived; no gate lock spans accept().
        steps.perturb(2 + worker);
        accepted[worker] = model.accept(proof);
    };
    run_pair(varied, seed, [&](Steps& steps) { attempt(steps, 0); },
             [&](Steps& steps) { attempt(steps, 1); });

    CHECK(accepted[0] != accepted[1]);
    CHECK(!model.admit() && model.enter_wait() == 0);
    expect(model, Phase::empty, true, false, 1, 1, wait_token, proof.id);
    CHECK(model.leave_wait(wait_token));
    CHECK(!model.admit() && model.enter_wait() == 0);
    expect(model, Phase::empty, true, false, 1, 1, 0, proof.id);
}

constexpr std::uint32_t max_iterations = 1000;

bool parse_decimal(std::string_view text, std::uint32_t& value) {
    const auto end = text.data() + text.size();
    const auto result = std::from_chars(text.data(), end, value);
    return result.ec == std::errc{} && result.ptr == end;
}

} // namespace

int main(int argc, char** argv) {
    std::uint32_t seed = 0, iterations = 1;
    bool seed_seen = false, iterations_seen = false;
    for (int i = 1; i < argc; ++i) {
        const std::string_view flag = argv[i];
        if (i + 1 < argc) {
            if (flag == "--seed" && !seed_seen && parse_decimal(argv[i + 1], seed)) {
                seed_seen = true;
                ++i;
                continue;
            }
            if (flag == "--iterations" && !iterations_seen &&
                parse_decimal(argv[i + 1], iterations) && iterations >= 1 &&
                iterations <= max_iterations) {
                iterations_seen = true;
                ++i;
                continue;
            }
        }
        std::cerr << "Usage: " << argv[0]
                  << " [--seed 0..4294967295] [--iterations 1.." << max_iterations << "]\n";
        return 2;
    }

    const bool varied = seed_seen || iterations_seen;
    if (varied) std::cout << "RUN seed=" << seed << " iterations=" << iterations << std::endl;
    const char* scenario = "publish-vs-stop (publication wins)";
    std::uint32_t iteration = 1;
    try {
        for (; iteration <= iterations; ++iteration) {
            const std::uint32_t case_seed = seed + 3 * (iteration - 1);
            scenario = "publish-vs-stop (publication wins)";
            publish_vs_stop(true, varied, case_seed);
            if (!varied) std::cout << "PASS " << scenario << '\n';
            scenario = "publish-vs-stop (stop wins)";
            publish_vs_stop(false, varied, case_seed + 1);
            if (!varied) std::cout << "PASS " << scenario << '\n';
            scenario = "capture-before-publisher-exit-vs-replay";
            capture_before_publisher_exit_vs_replay(varied, case_seed + 2);
            if (!varied) std::cout << "PASS " << scenario << '\n';
            scenario = "accept-vs-accept-same-proof";
            // Keep the original scenarios' per-iteration seeds unchanged.
            accept_vs_accept_same_proof(varied, case_seed + 0x9e3779b9u);
            if (!varied) std::cout << "PASS " << scenario << '\n';
        }
    } catch (const std::exception& error) {
        std::cerr << "FAIL " << scenario;
        if (varied) std::cerr << " seed=" << seed << " iteration=" << iteration;
        else std::cerr << " (unperturbed smoke)";
        std::cerr << ": " << error.what() << '\n';
        return 1;
    }
    if (varied) std::cout << "PASS all transport scenarios seed=" << seed
                          << " iterations=" << iterations << '\n';
}
