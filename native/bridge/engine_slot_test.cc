#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <new>
#include <thread>

#include "bridge/engine_slot.h"

struct LiteRtLmEngine {
  int id;
};

namespace {

std::atomic<long> live_allocations{0};

struct Fake {
  std::mutex mutex;
  std::condition_variable changed;
  bool entered = false;
  bool unblocked = true;
  bool blocks = false;
  LiteRtLmStatusCode status = kLiteRtLmStatusOk;
  bool returns_engine = true;
  int creates = 0;
  int deletes = 0;
  std::thread::id delete_thread;
};

Fake fake;
thread_local int last_error = 0;
LiteRtLmEngineSettings settings_value;
const LiteRtLmEngineSettings *settings = &settings_value;

void ResetFake() {
  std::lock_guard<std::mutex> lock(fake.mutex);
  fake.entered = false;
  fake.unblocked = true;
  fake.blocks = false;
  fake.status = kLiteRtLmStatusOk;
  fake.returns_engine = true;
  fake.creates = 0;
  fake.deletes = 0;
  fake.delete_thread = std::thread::id();
}

void WaitUntilEntered() {
  std::unique_lock<std::mutex> lock(fake.mutex);
  fake.changed.wait(lock, [] { return fake.entered; });
}

void Unblock() {
  {
    std::lock_guard<std::mutex> lock(fake.mutex);
    fake.unblocked = true;
  }
  fake.changed.notify_all();
}

int Deletes() {
  std::lock_guard<std::mutex> lock(fake.mutex);
  return fake.deletes;
}

int Creates() {
  std::lock_guard<std::mutex> lock(fake.mutex);
  return fake.creates;
}

#define CHECK(condition)                                                     \
  do {                                                                       \
    if (!(condition)) {                                                      \
      std::fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__,  \
                   #condition);                                              \
      std::exit(1);                                                          \
    }                                                                        \
  } while (0)

class Case {
 public:
  Case() : before_(live_allocations.load()) { ResetFake(); }
  ~Case() { CHECK(live_allocations.load() == before_); }

 private:
  long before_;
};

}  // namespace

extern "C" LiteRtLmStatusCode litert_lm_engine_create(
    const LiteRtLmEngineSettings *, LiteRtLmEngine **engine) {
  std::unique_lock<std::mutex> lock(fake.mutex);
  ++fake.creates;
  fake.entered = true;
  fake.changed.notify_all();
  fake.changed.wait(lock, [] { return fake.unblocked; });
  last_error = fake.status == kLiteRtLmStatusOk ? 0 : 42;
  *engine = fake.returns_engine ? new LiteRtLmEngine{fake.creates} : nullptr;
  return fake.status;
}

extern "C" void litert_lm_engine_delete(LiteRtLmEngine *engine) {
  CHECK(engine);
  {
    std::lock_guard<std::mutex> lock(fake.mutex);
    ++fake.deletes;
    fake.delete_thread = std::this_thread::get_id();
  }
  last_error = 0;
  delete engine;
}

void *operator new(std::size_t size) {
  void *memory = std::malloc(size);
  if (!memory)
    std::abort();
  live_allocations.fetch_add(1);
  return memory;
}

void *operator new(std::size_t size, const std::nothrow_t &) noexcept {
  void *memory = std::malloc(size);
  if (memory)
    live_allocations.fetch_add(1);
  return memory;
}

void operator delete(void *memory) noexcept {
  if (memory)
    live_allocations.fetch_sub(1);
  std::free(memory);
}

void operator delete(void *memory, std::size_t) noexcept {
  operator delete(memory);
}

void operator delete(void *memory, const std::nothrow_t &) noexcept {
  operator delete(memory);
}

namespace {

void NormalCreateIsForgottenWithoutDeleting() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(slot);
  CHECK(litert_lm_native_engine_slot_engine(slot) == nullptr);
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusOk);
  auto *engine = litert_lm_native_engine_slot_engine(slot);
  CHECK(engine);
  litert_lm_native_engine_slot_forget(slot);
  CHECK(Creates() == 1);
  CHECK(Deletes() == 0);
  litert_lm_engine_delete(engine);
  CHECK(Deletes() == 1);
}

void ReleaseDuringBlockedCreateDeletesBeforeCreateReturns() {
  Case scope;
  {
    std::lock_guard<std::mutex> lock(fake.mutex);
    fake.unblocked = false;
  }
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(slot);
  LiteRtLmStatusCode status = kLiteRtLmStatusInternal;
  int deletes_at_return = -1;
  std::thread creator([&] {
    status = litert_lm_native_engine_slot_create_engine(slot, settings);
    deletes_at_return = Deletes();
    CHECK(fake.delete_thread == std::this_thread::get_id());
  });
  WaitUntilEntered();
  CHECK(litert_lm_native_engine_slot_engine(slot) == nullptr);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 0);
  Unblock();
  creator.join();
  CHECK(status == kLiteRtLmStatusOk);
  CHECK(deletes_at_return == 1);
  CHECK(Deletes() == 1);
}

void ReleaseAfterCreateReturnedDeletesTheEngine() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusOk);
  CHECK(Deletes() == 0);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 1);
}

void FailedCreateKeepsThePartialOwnerAndTheError() {
  Case scope;
  fake.status = kLiteRtLmStatusInternal;
  auto *slot = litert_lm_native_engine_slot_create();
  last_error = 0;
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusInternal);
  CHECK(last_error == 42);
  CHECK(litert_lm_native_engine_slot_engine(slot) != nullptr);
  CHECK(Deletes() == 0);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 1);
}

void FailedCreateWithoutAPartialOwnerHoldsNothing() {
  Case scope;
  fake.status = kLiteRtLmStatusInternal;
  fake.returns_engine = false;
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusInternal);
  CHECK(litert_lm_native_engine_slot_engine(slot) == nullptr);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 0);
}

void FailedCreateAlreadyReleasedDeletesThePartialOwner() {
  Case scope;
  {
    std::lock_guard<std::mutex> lock(fake.mutex);
    fake.unblocked = false;
    fake.status = kLiteRtLmStatusInternal;
  }
  auto *slot = litert_lm_native_engine_slot_create();
  LiteRtLmStatusCode status = kLiteRtLmStatusOk;
  std::thread creator([&] {
    status = litert_lm_native_engine_slot_create_engine(slot, settings);
  });
  WaitUntilEntered();
  litert_lm_native_engine_slot_release(slot);
  Unblock();
  creator.join();
  CHECK(status == kLiteRtLmStatusInternal);
  CHECK(Deletes() == 1);
}

void ReleasedSlotRefusesToCreate() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  litert_lm_native_engine_slot_release(slot);
  CHECK(litert_lm_native_engine_slot_engine(slot) == nullptr);
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusInvalidArgument);
  CHECK(Creates() == 0);
  CHECK(Deletes() == 0);
}

void InvalidArgumentsDoNotConsumeTheSlot() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(litert_lm_native_engine_slot_create_engine(nullptr, settings) ==
        kLiteRtLmStatusInvalidArgument);
  CHECK(litert_lm_native_engine_slot_create_engine(slot, nullptr) ==
        kLiteRtLmStatusInvalidArgument);
  CHECK(Creates() == 0);
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusOk);
  CHECK(Creates() == 1);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 1);
}

void SlotIsSingleUse() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusOk);
  auto *engine = litert_lm_native_engine_slot_engine(slot);
  CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
        kLiteRtLmStatusInvalidArgument);
  CHECK(Creates() == 1);
  CHECK(litert_lm_native_engine_slot_engine(slot) == engine);
  litert_lm_native_engine_slot_release(slot);
  CHECK(Deletes() == 1);
}

void ReleaseBeforeTheCreateThreadStartsIsSafe() {
  Case scope;
  auto *slot = litert_lm_native_engine_slot_create();
  std::thread owner([&] { litert_lm_native_engine_slot_release(slot); });
  owner.join();
  std::thread creator([&] {
    CHECK(litert_lm_native_engine_slot_create_engine(slot, settings) ==
          kLiteRtLmStatusInvalidArgument);
  });
  creator.join();
  CHECK(Creates() == 0);
}

void NullArgumentsAreIgnored() {
  Case scope;
  litert_lm_native_engine_slot_release(nullptr);
  litert_lm_native_engine_slot_forget(nullptr);
  CHECK(litert_lm_native_engine_slot_engine(nullptr) == nullptr);
  CHECK(litert_lm_native_engine_slot_abi_version() == 1);
}

void ConcurrentReleaseNeverDoubleDeletes() {
  for (int round = 0; round < 200; ++round) {
    Case scope;
    auto *slot = litert_lm_native_engine_slot_create();
    std::thread creator([&] {
      litert_lm_native_engine_slot_create_engine(slot, settings);
    });
    std::thread releaser([&] { litert_lm_native_engine_slot_release(slot); });
    creator.join();
    releaser.join();
    CHECK(Creates() <= 1);
    CHECK(Deletes() == Creates());
  }
}

}  // namespace

int main() {
  settings_value = {};
  NormalCreateIsForgottenWithoutDeleting();
  ReleaseDuringBlockedCreateDeletesBeforeCreateReturns();
  ReleaseAfterCreateReturnedDeletesTheEngine();
  FailedCreateKeepsThePartialOwnerAndTheError();
  FailedCreateWithoutAPartialOwnerHoldsNothing();
  FailedCreateAlreadyReleasedDeletesThePartialOwner();
  ReleasedSlotRefusesToCreate();
  InvalidArgumentsDoNotConsumeTheSlot();
  SlotIsSingleUse();
  ReleaseBeforeTheCreateThreadStartsIsSafe();
  NullArgumentsAreIgnored();
  ConcurrentReleaseNeverDoubleDeletes();
  std::puts("engine slot tests passed");
  return 0;
}
