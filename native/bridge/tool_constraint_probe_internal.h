#ifndef LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_
#define LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_

#include <optional>

#include "absl/functional/function_ref.h"
#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "runtime/components/constrained_decoding/tool_choice.h"
#include "runtime/conversation/io_types.h"

namespace litert::lm {

class ModelDataProcessor;

namespace native {

absl::StatusOr<bool> CompileToolConstraint(const ModelDataProcessor &processor,
                                           const JsonPreface &preface,
                                           std::optional<ToolChoice> choice);

absl::Status ProbeToolCallConstraint(
    const char *tools_json, const char *tool_choice_json,
    absl::FunctionRef<absl::StatusOr<bool>(const JsonPreface &,
                                           std::optional<ToolChoice>)>
        compile);

} // namespace native
} // namespace litert::lm

#endif // LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_INTERNAL_H_
