import re
import unittest
from pathlib import Path

from litert_gpu_buffer_limit_patch import PATCH_PATH


class GpuBufferLimitPatchTest(unittest.TestCase):
    def test_terminal_delegate_status_reaches_the_compiled_model_return(self):
        patch = (Path(__file__).resolve().parents[1] / PATCH_PATH).read_text(encoding="utf-8")
        hunks = {}
        for file, diff in re.findall(r"^diff --git a/(\S+) b/\S+\n(.*?)(?=^diff --git|\Z)",
                                     patch, re.MULTILINE | re.DOTALL):
            hunks[file] = "\n".join(line[1:] for line in diff.splitlines()
                                    if line.startswith((" ", "+")) and not line.startswith("+++"))
        delegate = hunks["ml_drift_delegate/delegate/delegate_kernel_litert.cc"]
        delegate = re.sub(r"/\*.*?\*/|//[^\n]*", "", delegate, flags=re.DOTALL)
        self.assertRegex(delegate, r"(?ms)auto status = delegate_kernel->Initialize\(context, delegate_params\);"
                         r".*status = delegate_kernel->InitTensorConverters\(context\);"
                         r".*^[ \t]*::litert::internal::GpuBufferLimitScope::Record\(status\);[ \t]*$"
                         r"\n[ \t]*ABSL_RETURN_IF_ERROR\(status\);")
        compile_model = hunks["litert/c/litert_compiled_model.cc"]
        self.assertRegex(compile_model, r"(?s)GpuBufferLimitScope buffer_limit;\s*"
                         r"auto created_compiled_model = LiteRtCompiledModelT::Create\(.*?"
                         r"if \(!created_compiled_model\)\s*\{\s*const auto error =\s*"
                         r"buffer_limit\.PreferCause\(created_compiled_model.Error\(\)\);.*?"
                         r"return litert::ToLiteRtStatus\(error.StatusCC\(\)\);")
