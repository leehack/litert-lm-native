#ifndef LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_
#define LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_

#include <optional>

#include "absl/functional/function_ref.h"
#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "runtime/components/constrained_decoding/tool_choice.h"
#include "runtime/conversation/io_types.h"

namespace litert::lm::native {

absl::Status ProbeToolCallConstraint(
    const char *tools_json, const char *tool_choice_json,
    absl::FunctionRef<absl::StatusOr<bool>(const JsonPreface &,
                                           std::optional<ToolChoice>)>
        compile);

} // namespace litert::lm::native

#endif // LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_
