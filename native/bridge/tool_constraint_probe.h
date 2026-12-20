#ifndef LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_H_
#define LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_H_

#include <stdint.h>

#include "c/engine.h"
#include "c/error_reporter.h"

#ifdef __cplusplus
extern "C" {
#endif

LITERT_LM_C_API_EXPORT
int32_t litert_lm_native_tool_constraint_probe_abi_version(void);

// Borrows a live engine for the call. The probe creates no session and runs no
// inference. tools_json is a nonempty array of flat function declarations or
// {"type":"function","function":{...}} entries. Names must be nonempty strings
// and unique. Flat declarations cannot use the wrapper keys type or function.
// tool_choice_json is NULL for the model default, or an upstream tool choice
// that permits tool calls. "none" returns kLiteRtLmStatusInvalidArgument.
//
// Ok means a non-null tool constraint was instantiated. Unimplemented means
// the processor has no implementation. FailedPrecondition covers an absent
// active constraint. Non-OK statuses set the calling thread's last error.
LITERT_LM_C_API_EXPORT LiteRtLmStatusCode
litert_lm_native_probe_tool_call_constraint(LiteRtLmEngine *engine,
                                            const char *tools_json,
                                            const char *tool_choice_json);

#ifdef __cplusplus
}
#endif
#endif // LITERT_LM_NATIVE_TOOL_CONSTRAINT_PROBE_H_
