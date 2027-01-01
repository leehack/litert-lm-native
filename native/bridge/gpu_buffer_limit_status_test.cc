#include <future>
#include <string_view>
#include <thread>

#include "absl/status/status.h"
#include "c/error_reporter_internal.h"
#include "gtest/gtest.h"
#include "litert/c/internal/litert_logging.h"
#include "litert/c/litert_common.h"
#include "litert/cc/litert_common.h"
#include "litert/cc/litert_expected.h"
#include "litert/cc/litert_macros.h"

namespace {

using litert::Error;
using litert::Status;
using litert::internal::GpuBufferLimitScope;

constexpr char kLimit[] =
    "Buffer with size - 155582464 bytes can not be created. "
    "Max buffer size for this GPU - 134217728 bytes.";
constexpr char kOtherLimit[] =
    "Buffer with size - 300 bytes can not be created. "
    "Max buffer size for this GPU - 200 bytes.";

Error DelegateGraphError() {
  return Error::FromExistingMessage(Status::kErrorRuntimeFailure,
                                    "Failed to modify graph with delegate");
}

absl::Status ForwardThroughLiteRt(LiteRtStatus compiled_model_status) {
  LITERT_RETURN_IF_ERROR(compiled_model_status);
  return absl::OkStatus();
}

absl::Status ForwardExecutorStatus(const absl::Status& failure) {
  LITERT_RETURN_IF_ERROR(failure);
  return absl::OkStatus();
}

LiteRtStatus SimulateFailedCompilation(std::string_view delegate_message) {
  GpuBufferLimitScope scope;
  GpuBufferLimitScope::Record(delegate_message);
  return litert::ToLiteRtStatus(
      scope.PreferCause(DelegateGraphError()).StatusCC());
}

TEST(GpuBufferLimitStatusTest, ReachesCEngineStatusAtEitherLogLevel) {
  LiteRtLogger logger = LiteRtGetDefaultLogger();
  LiteRtLogSeverity previous;
  ASSERT_EQ(LiteRtGetMinLoggerSeverity(logger, &previous), kLiteRtStatusOk);
  for (auto level : {kLiteRtLogSeverityError, kLiteRtLogSeveritySilent}) {
    ASSERT_EQ(LiteRtSetMinLoggerSeverity(logger, level), kLiteRtStatusOk);
    const auto code = litert::lm::c::ToCStatus(ForwardExecutorStatus(
        ForwardThroughLiteRt(SimulateFailedCompilation(kLimit))));
    EXPECT_EQ(LiteRtSetMinLoggerSeverity(logger, previous), kLiteRtStatusOk);
    EXPECT_EQ(code, kLiteRtLmStatusResourceExhausted);
    EXPECT_STREQ(
        litert_lm_get_last_error_message(),
        "RESOURCE_EXHAUSTED: Buffer with size - 155582464 bytes can not "
        "be created. Max buffer size for this GPU - 134217728 bytes.");
    const auto next_code = litert::lm::c::ToCStatus(ForwardThroughLiteRt(
        SimulateFailedCompilation("No buffer limit cause")));
    EXPECT_EQ(next_code, kLiteRtLmStatusInternal);
    const char* next_error = litert_lm_get_last_error_message();
    EXPECT_NE(next_error, nullptr);
    if (next_error) {
      EXPECT_EQ(std::string_view(next_error).find(kLimit),
                std::string_view::npos);
    }
    litert_lm_clear_last_error();
  }
}

TEST(GpuBufferLimitStatusTest, PreservesOtherFailuresAndDiscardsPreviousCause) {
  {
    GpuBufferLimitScope scope;
    GpuBufferLimitScope::Record(kLimit);
    const auto other_error = Error::FromExistingMessage(
        Status::kErrorRuntimeFailure, "Failed to allocate tensors");
    const auto error = scope.PreferCause(other_error);
    EXPECT_EQ(error.StatusValue(), other_error.StatusValue());
    EXPECT_EQ(error.Message(), other_error.Message());
  }
  GpuBufferLimitScope::Record(kLimit);
  const auto code = litert::lm::c::ToCStatus(ForwardThroughLiteRt(
      SimulateFailedCompilation("Requested allocation exceeds device memory")));
  EXPECT_EQ(code, kLiteRtLmStatusInternal);
  ASSERT_NE(litert_lm_get_last_error_message(), nullptr);
  EXPECT_NE(std::string_view(litert_lm_get_last_error_message())
                .find("Failed to modify graph with delegate"),
            std::string_view::npos);
  litert_lm_clear_last_error();
}

TEST(GpuBufferLimitStatusTest, IsolatesNestedScopesAndRetainsFirstCause) {
  GpuBufferLimitScope outer;
  GpuBufferLimitScope::Record(kLimit);
  {
    GpuBufferLimitScope inner;
    EXPECT_EQ(inner.PreferCause(DelegateGraphError()).StatusValue(),
              Status::kErrorRuntimeFailure);
    GpuBufferLimitScope::Record(kOtherLimit);
    EXPECT_EQ(inner.PreferCause(DelegateGraphError()).Message(), kOtherLimit);
  }
  GpuBufferLimitScope::Record(kOtherLimit);
  EXPECT_EQ(outer.PreferCause(DelegateGraphError()).Message(), kLimit);
}

TEST(GpuBufferLimitStatusTest, IsolatesConcurrentCompilations) {
  std::promise<void> worker_entered;
  std::promise<void> main_recorded;
  auto entered = worker_entered.get_future();
  auto recorded = main_recorded.get_future();
  std::thread worker([&] {
    GpuBufferLimitScope scope;
    worker_entered.set_value();
    recorded.wait();
    GpuBufferLimitScope::Record(kOtherLimit);
    EXPECT_EQ(scope.PreferCause(DelegateGraphError()).Message(), kOtherLimit);
  });
  entered.wait();
  GpuBufferLimitScope scope;
  EXPECT_EQ(scope.PreferCause(DelegateGraphError()).StatusValue(),
            Status::kErrorRuntimeFailure);
  GpuBufferLimitScope::Record(kLimit);
  main_recorded.set_value();
  worker.join();
  EXPECT_EQ(scope.PreferCause(DelegateGraphError()).Message(), kLimit);
}

}  // namespace
