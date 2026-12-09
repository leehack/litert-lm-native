#pragma once

#include <functional>
#include <memory>

namespace litert::ml_drift {
using ReleaseDataCallback = std::unique_ptr<std::function<void()>>;
}
