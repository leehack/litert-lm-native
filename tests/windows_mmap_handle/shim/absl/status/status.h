#pragma once

#include <string>
#include <string_view>

namespace absl {

class Status {
 public:
  Status() = default;
  explicit Status(std::string_view message) : message_(message) {}

  bool ok() const { return message_.empty(); }
  std::string_view message() const { return message_; }

 private:
  std::string message_;
};

inline Status OkStatus() { return Status(); }
inline Status InvalidArgumentError(std::string_view message) {
  return Status(message);
}
inline Status InternalError(std::string_view message) {
  return Status(message);
}

}  // namespace absl
