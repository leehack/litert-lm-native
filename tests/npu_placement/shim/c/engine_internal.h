#pragma once
namespace litert::lm {
enum class Backend { NPU, CPU };
struct Settings {
  Backend backend;
  const Settings &GetMainExecutorSettings() const { return *this; }
  Backend GetBackend() const { return backend; }
};
} // namespace litert::lm
struct LiteRtLmEngineSettings {
  litert::lm::Settings *settings;
};
