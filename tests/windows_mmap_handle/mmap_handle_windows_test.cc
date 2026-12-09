#define NOMINMAX
#include <windows.h>

#include <array>
#include <climits>
#include <cstdarg>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

namespace {

bool fail_map_view = false;
unsigned invalid_close_calls = 0;
std::pair<DWORD, DWORD> format_message_counts;

DWORD HandleCount() {
  DWORD count = 0;
  if (!::GetProcessHandleCount(::GetCurrentProcess(), &count)) {
    throw std::runtime_error("GetProcessHandleCount failed");
  }
  return count;
}

DWORD WINAPI TestFormatMessageA(DWORD flags, LPCVOID source, DWORD message_id,
                                DWORD language_id, LPSTR buffer, DWORD size,
                                va_list* arguments) {
  const DWORD incoming_error = ::GetLastError();
  const DWORD before = HandleCount();
  ::SetLastError(incoming_error);
  const DWORD written = ::FormatMessageA(flags, source, message_id, language_id,
                                         buffer, size, arguments);
  const DWORD outgoing_error = ::GetLastError();
  format_message_counts = {before, HandleCount()};
  ::SetLastError(outgoing_error);
  return written;
}

LPVOID WINAPI TestMapViewOfFile(HANDLE mapping, DWORD access, DWORD offset_high,
                                DWORD offset_low, SIZE_T size) {
  if (fail_map_view) {
    ::SetLastError(ERROR_NOT_ENOUGH_MEMORY);
    return nullptr;
  }
  return ::MapViewOfFile(mapping, access, offset_high, offset_low, size);
}

BOOL WINAPI TestCloseHandle(HANDLE handle) {
  if (handle == nullptr || handle == INVALID_HANDLE_VALUE) {
    ++invalid_close_calls;
    return FALSE;
  }
  if (::CloseHandle(handle) == FALSE) {
    ++invalid_close_calls;
    return FALSE;
  }
  return TRUE;
}

}  // namespace

#define MapViewOfFile TestMapViewOfFile
#define CloseHandle TestCloseHandle
#include "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc"
#undef CloseHandle
#undef MapViewOfFile

#define FormatMessageA TestFormatMessageA
#include "ml_drift_delegate/delegate/serialization_weight_cache/windows_util.cc"
#undef FormatMessageA

namespace {

using ml_drift::MMapHandle;

constexpr unsigned kIterations = 64;
constexpr char kPathA[] = "mmap-a.bin";
constexpr char kPathB[] = "mmap-b.bin";
constexpr char kMissingPath[] = "missing.bin";
constexpr std::string_view kPayloadA = "cache a";
constexpr std::string_view kPayloadB = "cache payload b";
bool regression_found = false;

void Require(bool condition, std::string_view message) {
  if (!condition) {
    throw std::runtime_error(std::string(message));
  }
}

void ExpectCount(std::string_view test, DWORD actual, DWORD expected) {
  if (actual != expected) {
    std::cerr << "REGRESSION " << test << ": expected " << expected
              << ", observed " << actual << '\n';
    regression_found = true;
  }
}

void WritePayload(const char* path, std::string_view payload) {
  std::ofstream file(path, std::ios::binary | std::ios::trunc);
  file.write(payload.data(), payload.size());
  file.close();
  Require(file.good(), "could not write the mapping fixture");
}

void MapFile(MMapHandle& handle, const char* path) {
  const auto status = handle.Map(path);
  if (!status.ok()) {
    throw std::runtime_error(std::string(status.message()));
  }
}

void RequirePayload(MMapHandle& handle, std::string_view payload) {
  Require(handle.IsMapped() && handle.size() == payload.size() &&
              std::memcmp(handle.data(), payload.data(), payload.size()) == 0,
          "mapped payload differs from the fixture");
}

void MoveConstructDestinationDiesFirst() {
  std::array<MMapHandle, kIterations> sources;
  const DWORD before = HandleCount();
  for (auto& source : sources) {
    MapFile(source, kPathA);
    MMapHandle destination(std::move(source));
    Require(!source.IsMapped(), "move construction did not reset the source");
    RequirePayload(destination, kPayloadA);
  }
  // The moved-from objects still exist, so closing their handles later cannot
  // hide a failure to transfer ownership to the destinations.
  ExpectCount("move-construction handle count", HandleCount(), before);
}

void MoveAssignSourceDiesFirst() {
  std::array<MMapHandle, kIterations> destinations;
  const DWORD before = HandleCount();
  for (auto& destination : destinations) {
    MMapHandle source;
    MapFile(source, kPathA);
    destination = std::move(source);
  }
  ExpectCount("move-assignment live handle count", HandleCount(),
              before + kIterations);
  for (auto& destination : destinations) {
    RequirePayload(destination, kPayloadA);
    destination.UnMap();
  }
  ExpectCount("move-assignment released handle count", HandleCount(), before);
}

void SwapMoveAssignAndTakeOwnership() {
  const DWORD before = HandleCount();
  for (unsigned i = 0; i < kIterations; ++i) {
    MMapHandle a;
    MMapHandle b;
    MapFile(a, kPathA);
    MapFile(b, kPathB);
    using std::swap;
    swap(a, b);
    RequirePayload(a, kPayloadB);
    RequirePayload(b, kPayloadA);

    MMapHandle c;
    MapFile(c, kPathA);
    c = std::move(a);
    RequirePayload(c, kPayloadB);
    b = MMapHandle{};
    Require(!b.IsMapped(), "move assignment from an empty handle left a view");
    auto& self = c;
    c = std::move(self);
    RequirePayload(c, kPayloadB);

    MMapHandle d(std::move(c));
    auto release = d.TakeOwnership();
    Require(!d.IsMapped() && release,
            "TakeOwnership did not transfer the view");
    (*release)();
  }
  ExpectCount("swap and ownership callback handle count", HandleCount(),
              before);
}

void WarmUpFailedViewErrorReporting() {
  struct HandleSample {
    DWORD before;
    std::pair<DWORD, DWORD> format_message;
    DWORD after_error_string;
    DWORD after_status;
  };
  std::array<HandleSample, 2> samples;
  for (auto& sample : samples) {
    sample.before = HandleCount();
    ::SetLastError(ERROR_NOT_ENOUGH_MEMORY);
    const auto error = ml_drift::GetLastErrorString();
    sample.format_message = format_message_counts;
    sample.after_error_string = HandleCount();
    const auto status = absl::InternalError(
        absl::StrCat("Could not map file ('", kPathA, "'): ", error));
    Require(!status.ok(), "error reporting warm-up did not produce an error");
    sample.after_status = HandleCount();
  }
  for (const auto& sample : samples) {
    std::cout << "Error reporting handles: " << sample.before
              << ", FormatMessageA " << sample.format_message.first << " -> "
              << sample.format_message.second << ", after GetLastErrorString "
              << sample.after_error_string << ", after status "
              << sample.after_status << '\n';
  }
  ExpectCount("repeated error reporting handle count",
              samples.back().after_status, samples.back().before);
}

void RequireFailedView() {
  MMapHandle handle;
  const auto status = handle.Map(kPathA, 1);
  Require(!status.ok() && status.message().find("Could not map file") !=
                              std::string_view::npos,
          "injection did not reach the MapViewOfFile failure path");
  Require(!handle.IsMapped() && handle.data() == nullptr && handle.size() == 0,
          "failed Map did not reset the mapping state");
}

void FailedViewClosesMapping() {
  // Initialize error reporting without opening a mapping so the first actual
  // Map failure is included in the leak check.
  WarmUpFailedViewErrorReporting();
  const DWORD before = HandleCount();
  fail_map_view = true;
  RequireFailedView();
  const DWORD after_first = HandleCount();
  for (unsigned i = 1; i < kIterations; ++i) {
    RequireFailedView();
  }
  fail_map_view = false;
  const DWORD after_all = HandleCount();
  std::cout << "Failed view handles: before " << before << ", after first "
            << after_first << ", after " << kIterations << " attempts "
            << after_all << '\n';
  ExpectCount("first failed MapViewOfFile handle count", after_first, before);
  ExpectCount("failed MapViewOfFile handle count", after_all, before);
}

void NullAndDoubleUnMap() {
  const DWORD before = HandleCount();
  MMapHandle handle;
  handle.UnMap();
  MapFile(handle, kPathA);
  handle.UnMap();
  handle.UnMap();
  Require(!handle.Map(kMissingPath).ok(),
          "mapping the missing fixture succeeded");
  ExpectCount("empty and double UnMap handle count", HandleCount(), before);
}

}  // namespace

int main() {
  try {
    WritePayload(kPathA, kPayloadA);
    WritePayload(kPathB, kPayloadB);
    {
      MMapHandle warmup;
      MapFile(warmup, kPathA);
    }
    MoveConstructDestinationDiesFirst();
    MoveAssignSourceDiesFirst();
    SwapMoveAssignAndTakeOwnership();
    FailedViewClosesMapping();
    NullAndDoubleUnMap();
    ExpectCount("invalid CloseHandle calls", invalid_close_calls, 0);
    if (regression_found) {
      return 1;
    }
    std::cout << "Windows MMapHandle controls passed\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "Test setup or mapping failed: " << error.what() << '\n';
    return 2;
  }
}
