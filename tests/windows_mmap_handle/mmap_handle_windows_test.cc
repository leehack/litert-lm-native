#define NOMINMAX
#include <windows.h>

#include <array>
#include <climits>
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

DWORD HandleCount() {
  DWORD count = 0;
  if (!::GetProcessHandleCount(::GetCurrentProcess(), &count)) {
    throw std::runtime_error("GetProcessHandleCount failed");
  }
  return count;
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

void FailedViewClosesMapping() {
  const DWORD before = HandleCount();
  fail_map_view = true;
  for (unsigned i = 0; i < kIterations; ++i) {
    MMapHandle handle;
    const auto status = handle.Map(kPathA, 1);
    Require(!status.ok() && status.message().find("Could not map file") !=
                                std::string_view::npos,
            "injection did not reach the MapViewOfFile failure path");
    Require(
        !handle.IsMapped() && handle.data() == nullptr && handle.size() == 0,
        "failed Map did not reset the mapping state");
  }
  fail_map_view = false;
  ExpectCount("failed MapViewOfFile handle count", HandleCount(), before);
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
