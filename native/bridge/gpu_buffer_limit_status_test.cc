#include <future>
#include <string>
#include <thread>

#include "absl/status/status.h"
#include "absl/strings/cord.h"
#include "c/error_reporter_internal.h"
#include "gtest/gtest.h"
#include "litert/c/internal/litert_logging.h"
#include "litert/c/litert_common.h"
#include "litert/cc/litert_common.h"
#include "litert/cc/litert_expected.h"
#include "litert/cc/litert_macros.h"
#include "ml_drift/common/data_type.h"
#include "ml_drift/common/gpu_info.h"
#include "ml_drift/common/shape.h"
#include "ml_drift/common/task/tensor_desc.h"

namespace {

using litert::Error;
using litert::Status;
using litert::internal::GpuBufferLimitScope;
using ml_drift::BHWC;
using ml_drift::BHWDC;
using ml_drift::DataType;
using ml_drift::GpuApi;
using ml_drift::GpuInfo;
using ml_drift::Layout;
using ml_drift::TensorDescriptor;
using ml_drift::TensorStorageType;

constexpr char kGraphError[] = "Failed to modify graph with delegate";

Error DelegateGraphError() {
  return Error::FromExistingMessage(Status::kErrorRuntimeFailure, kGraphError);
}

litert::Expected<int> ForwardThroughLiteRt(LiteRtStatus compiled_model_status) {
  LITERT_RETURN_IF_ERROR(compiled_model_status);
  return 0;
}

absl::Status ForwardCompilerResult(const litert::Expected<int>& result) {
  LITERT_RETURN_IF_ERROR(result);
  return absl::OkStatus();
}

absl::Status ForwardCompilerStatus(LiteRtStatus compiled_model_status) {
  return ForwardCompilerResult(ForwardThroughLiteRt(compiled_model_status));
}

absl::Status ForwardExecutorStatus(const absl::Status& failure) {
  LITERT_RETURN_IF_ERROR(failure);
  return absl::OkStatus();
}

LiteRtStatus SimulateFailedCompilation(const absl::Status& failure,
                                       const Error& graph_error) {
  GpuBufferLimitScope scope;
  GpuBufferLimitScope::Record(failure);
  return litert::ToLiteRtStatus(scope.PreferCause(graph_error).StatusCC());
}

void ExpectCEngineError(const absl::Status& failure, const Error& graph_error) {
  ASSERT_TRUE(absl::IsResourceExhausted(failure)) << failure;
  const auto result = ForwardExecutorStatus(
      ForwardCompilerStatus(SimulateFailedCompilation(failure, graph_error)));
  EXPECT_EQ(litert::lm::c::ToCStatus(result), kLiteRtLmStatusResourceExhausted);
  EXPECT_EQ(litert_lm_get_last_error_message(),
            failure.ToString(absl::StatusToStringMode::kWithNoExtraData));
  litert_lm_clear_last_error();
}

TEST(GpuBufferLimitStatusTest, ReportsPinnedMlDriftBackendLimits) {
  GpuInfo webgpu;
  webgpu.gpu_api = GpuApi::kWebGpu;
  webgpu.webgpu_info.max_storage_buffer_binding_size = 512;
  webgpu.webgpu_info.max_buffer_size = 2048;
  GpuInfo metal;
  metal.gpu_api = GpuApi::kMetal;
  metal.metal_info.buffer_max_size = 512;
  GpuInfo opencl;
  opencl.gpu_api = GpuApi::kOpenCl;
  opencl.opencl_info.buffer_max_size = 512;
  opencl.opencl_info.max_allocation_size = 512;
  const TensorDescriptor desc(DataType::kFloat32, TensorStorageType::kBuffer,
                              Layout::kBHWC);
  LiteRtLogger logger = LiteRtGetDefaultLogger();
  LiteRtLogSeverity previous;
  ASSERT_EQ(LiteRtGetMinLoggerSeverity(logger, &previous), kLiteRtStatusOk);
  for (auto level : {kLiteRtLogSeverityError, kLiteRtLogSeveritySilent}) {
    ASSERT_EQ(LiteRtSetMinLoggerSeverity(logger, level), kLiteRtStatusOk);
    for (const auto& device : {webgpu, metal, opencl}) {
      EXPECT_TRUE(
          desc.CanCreateTensorWithShape(device, BHWC(1, 1, 32, 4)).ok());
      ExpectCEngineError(
          desc.CanCreateTensorWithShape(device, BHWC(1, 1, 64, 4)),
          DelegateGraphError());
    }
    ExpectCEngineError(
        desc.CanCreateTensorWithShape(webgpu, BHWC(1, 1, 256, 4)),
        DelegateGraphError());
    EXPECT_EQ(LiteRtSetMinLoggerSeverity(logger, previous), kLiteRtStatusOk);
  }
}

TEST(GpuBufferLimitStatusTest, ReportsWrappedFileAndBufferCompileFailures) {
  const auto failure = absl::ResourceExhaustedError("GPU allocation limit");
  LiteRtLogger logger = LiteRtGetDefaultLogger();
  LiteRtLogSeverity previous;
  ASSERT_EQ(LiteRtGetMinLoggerSeverity(logger, &previous), kLiteRtStatusOk);
  for (auto level : {kLiteRtLogSeverityError, kLiteRtLogSeveritySilent}) {
    SCOPED_TRACE(static_cast<int>(level));
    ASSERT_EQ(LiteRtSetMinLoggerSeverity(logger, level), kLiteRtStatusOk);
    // The file and buffer overloads use the same compile-error wrapper.
    for (const char* context :
         {"Failed to compile model",
          "ASR setup failed\n└ Failed to compile model"}) {
      SCOPED_TRACE(context);
      const auto status =
          SimulateFailedCompilation(failure, DelegateGraphError());
      // Both CompiledModel::Create overloads add this context through
      // Unexpected.
      const auto result = ForwardExecutorStatus(ForwardCompilerResult(
          litert::Unexpected(litert::ToStatus(status), context)));
      EXPECT_EQ(result.code(), absl::StatusCode::kResourceExhausted);
      EXPECT_EQ(result.message(), failure.message());
      EXPECT_EQ(litert::lm::c::ToCStatus(result),
                kLiteRtLmStatusResourceExhausted);
      EXPECT_EQ(litert_lm_get_last_error_message(),
                failure.ToString(absl::StatusToStringMode::kWithNoExtraData));
      litert_lm_clear_last_error();
    }
    EXPECT_EQ(LiteRtSetMinLoggerSeverity(logger, previous), kLiteRtStatusOk);
  }
}

TEST(GpuBufferLimitStatusTest, ReportsImageAndTextureDimensionLimits) {
  GpuInfo gpu;
  gpu.gpu_api = GpuApi::kOpenCl;
  gpu.opencl_info.cl_version = ml_drift::OpenClVersion::kCl1_2;
  gpu.opencl_info.max_allocation_size = 1 << 20;
  gpu.opencl_info.supports_images = true;
  gpu.opencl_info.image_buffer_max_size = 1;
  gpu.opencl_info.image2d_max_width = 1;
  gpu.opencl_info.image_array_max_layers = 1;
  gpu.opencl_info.image2d_max_height = 64;
  gpu.opencl_info.image3d_max_width = 64;
  gpu.opencl_info.image3d_max_height = 64;
  gpu.opencl_info.image3d_max_depth = 1;
  for (auto storage :
       {TensorStorageType::kImageBuffer, TensorStorageType::kTexture2D,
        TensorStorageType::kTextureArray, TensorStorageType::kTexture3D}) {
    SCOPED_TRACE(static_cast<int>(storage));
    const TensorDescriptor desc(DataType::kFloat32, storage, Layout::kBHWDC);
    ExpectCEngineError(desc.CanCreateTensorWithShape(gpu, BHWDC(1, 1, 2, 2, 8)),
                       DelegateGraphError());
  }
}

TEST(GpuBufferLimitStatusTest, HandlesDecoratedErrorAndUnrecognizedWording) {
  litert::internal::expected_detail::SaveLastError(
      kLiteRtStatusErrorRuntimeFailure, "Earlier runtime error context");
  const Error decorated(Status::kErrorRuntimeFailure, kGraphError);
  ASSERT_NE(decorated.Message().find("Earlier runtime error context"),
            std::string::npos);
  ExpectCEngineError(absl::ResourceExhaustedError("GPU heap exhausted"),
                     decorated);
}

TEST(GpuBufferLimitStatusTest, PreservesOtherFailuresAndRecovery) {
  const auto failure = absl::ResourceExhaustedError("GPU heap exhausted");
  for (const Error& other : {
           Error::FromExistingMessage(Status::kErrorInvalidArgument,
                                      kGraphError),
           Error::FromExistingMessage(
               Status::kErrorRuntimeFailure,
               "Failed to modify graph with delegate options"),
           Error::FromExistingMessage(
               Status::kErrorRuntimeFailure,
               "Failed to modify graph with delegate\nUnrelated context"),
           Error::FromExistingMessage(Status::kErrorRuntimeFailure,
                                      "Failed to allocate tensors"),
       }) {
    GpuBufferLimitScope scope;
    GpuBufferLimitScope::Record(failure);
    const auto error = scope.PreferCause(other);
    EXPECT_EQ(error.StatusValue(), other.StatusValue());
    EXPECT_EQ(error.Message(), other.Message());
  }
  {
    GpuBufferLimitScope recovered;
    GpuBufferLimitScope::Record(failure);
  }
  GpuBufferLimitScope::Record(failure);
  for (const auto& other :
       {absl::OkStatus(), absl::UnavailableError("GPU heap exhausted")}) {
    const auto result = ForwardExecutorStatus(ForwardCompilerStatus(
        SimulateFailedCompilation(other, DelegateGraphError())));
    EXPECT_EQ(litert::lm::c::ToCStatus(result), kLiteRtLmStatusUnknown);
    ASSERT_NE(litert_lm_get_last_error_message(), nullptr);
    EXPECT_EQ(
        std::string(litert_lm_get_last_error_message()).find(failure.message()),
        std::string::npos);
    litert_lm_clear_last_error();
  }
  const auto unrelated = ForwardExecutorStatus(failure);
  EXPECT_EQ(unrelated.code(), absl::StatusCode::kInternal);
  const Error unrelated_memory_error = Error::FromExistingMessage(
      Status::kErrorMemoryAllocationFailure,
      "Unrelated error\n" +
          litert::internal::GpuDelegateResourceError(failure.message())
              .Message());
  EXPECT_FALSE(
      litert::internal::GpuDelegateResourceMessage(unrelated_memory_error));
}

TEST(GpuBufferLimitStatusTest, KeepsUnrelatedCErrorPayloads) {
  auto unrelated = absl::InternalError("Unrelated engine failure");
  unrelated.SetPayload("litert.dev/test/unrelated", absl::Cord("details"));
  EXPECT_EQ(litert::lm::c::ToCStatus(unrelated), kLiteRtLmStatusInternal);
  EXPECT_EQ(litert_lm_get_last_error_message(), unrelated.ToString());
  litert_lm_clear_last_error();
}

TEST(GpuBufferLimitStatusTest, RestoresEmptyOuterScopeAndRetainsFirstCause) {
  const auto outer_failure = absl::ResourceExhaustedError("Outer allocation");
  const auto inner_failure = absl::ResourceExhaustedError("Inner allocation");
  GpuBufferLimitScope outer;
  {
    GpuBufferLimitScope inner;
    GpuBufferLimitScope::Record(inner_failure);
    const auto result = ForwardCompilerStatus(litert::ToLiteRtStatus(
        inner.PreferCause(DelegateGraphError()).StatusCC()));
    EXPECT_EQ(result.message(), inner_failure.message());
  }
  GpuBufferLimitScope::Record(outer_failure);
  GpuBufferLimitScope::Record(inner_failure);
  const auto result = ForwardCompilerStatus(litert::ToLiteRtStatus(
      outer.PreferCause(DelegateGraphError()).StatusCC()));
  EXPECT_EQ(result.message(), outer_failure.message());
}

TEST(GpuBufferLimitStatusTest, IsolatesConcurrentCompilations) {
  const auto main_failure = absl::ResourceExhaustedError("Main allocation");
  const auto worker_failure = absl::ResourceExhaustedError("Worker allocation");
  std::promise<void> worker_entered;
  std::promise<void> main_recorded;
  auto entered = worker_entered.get_future();
  auto recorded = main_recorded.get_future();
  std::thread worker([&] {
    GpuBufferLimitScope scope;
    worker_entered.set_value();
    recorded.wait();
    GpuBufferLimitScope::Record(worker_failure);
    const auto result = ForwardCompilerStatus(litert::ToLiteRtStatus(
        scope.PreferCause(DelegateGraphError()).StatusCC()));
    EXPECT_EQ(result.message(), worker_failure.message());
  });
  entered.wait();
  GpuBufferLimitScope scope;
  GpuBufferLimitScope::Record(main_failure);
  main_recorded.set_value();
  worker.join();
  const auto result = ForwardCompilerStatus(litert::ToLiteRtStatus(
      scope.PreferCause(DelegateGraphError()).StatusCC()));
  EXPECT_EQ(result.message(), main_failure.message());
}

}  // namespace
