#pragma once

#include <sstream>
#include <string>

namespace absl {

template <typename... Args>
std::string StrCat(const Args&... args) {
  std::ostringstream result;
  (result << ... << args);
  return result.str();
}

}  // namespace absl
