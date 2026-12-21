#include "bridge/tool_constraint_probe.h"

#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <variant>

#include "absl/status/status.h"
#include "absl/status/status_macros.h"
#include "absl/status/statusor.h"
#include "absl/strings/str_cat.h"
#include "bridge/tool_constraint_probe_internal.h"
#include "c/conversation_internal.h"
#include "c/engine_internal.h"
#include "c/error_reporter_internal.h"
#include "nlohmann/json.hpp"
#include "runtime/components/constrained_decoding/tool_choice.h"
#include "runtime/components/prompt_template.h"
#include "runtime/conversation/conversation.h"
#include "runtime/conversation/model_data_processor/model_data_processor.h"
#include "runtime/conversation/model_data_processor/model_data_processor_factory.h"
#include "runtime/engine/engine_settings.h"

namespace litert::lm::native {
namespace {

using Json = nlohmann::ordered_json;

const std::string *ToolName(const Json &tool) {
  if (!tool.is_object()) {
    return nullptr;
  }
  const Json *declaration = &tool;
  if (tool.contains("type") || tool.contains("function")) {
    const auto type = tool.find("type");
    const auto function = tool.find("function");
    if (type == tool.end() || *type != "function" || function == tool.end() ||
        !function->is_object()) {
      return nullptr;
    }
    declaration = &*function;
  }
  const auto name = declaration->find("name");
  if (name == declaration->end() || !name->is_string() ||
      name->get_ref<const std::string &>().empty()) {
    return nullptr;
  }
  return &name->get_ref<const std::string &>();
}

absl::Status ValidateToolEntries(const Json &tools) {
  std::unordered_set<std::string_view> names;
  for (size_t index = 0; index < tools.size(); ++index) {
    const std::string *name = ToolName(tools[index]);
    if (name == nullptr) {
      return absl::InvalidArgumentError(absl::StrCat(
          "tools[", index,
          "] must be a function declaration with a nonempty string name."));
    }
    if (!names.insert(*name).second) {
      return absl::InvalidArgumentError(
          absl::StrCat("tools[", index, "] duplicates a function name."));
    }
  }
  return absl::OkStatus();
}

absl::StatusOr<std::optional<ToolChoice>>
ParseProbeToolChoice(const char *tool_choice_json) {
  LiteRtLmConversationOptionalArgs args;
  if (litert_lm_conversation_optional_args_set_tool_choice(
          &args, tool_choice_json) != kLiteRtLmStatusOk) {
    return absl::InvalidArgumentError("tool_choice_json is invalid.");
  }
  if (args.tool_choice &&
      std::holds_alternative<ToolChoice::None>(args.tool_choice->choice)) {
    return absl::InvalidArgumentError(
        "tool_choice_json: probe requires a tool-calling mode.");
  }
  return std::move(args.tool_choice);
}

absl::StatusOr<bool> CompileEngineToolConstraint(
    Engine &engine, const JsonPreface &preface, std::optional<ToolChoice> choice) {
  // An empty override lets the probe select the model's processor even when the
  // bundle does not supply a prompt template. A grammar needs no rendering.
  ABSL_ASSIGN_OR_RETURN(auto config,
                        ConversationConfig::Builder()
                            .SetSessionConfig(SessionConfig::CreateDefault())
                            .SetPreface(preface)
                            .SetEnableConstrainedDecoding(true)
                            .SetOverwritePromptTemplate(PromptTemplate(""))
                            .Build(engine));
  ABSL_ASSIGN_OR_RETURN(
      auto processor,
      CreateModelDataProcessor(config.GetProcessorConfig(), config.GetPreface(),
                               &engine.GetTokenizer(),
                               config.GetSessionConfig().GetStopTokenIds(),
                               config.constrained_decoding_enabled()));
  return CompileToolConstraint(*processor, preface, std::move(choice));
}

} // namespace

absl::StatusOr<bool> CompileToolConstraint(const ModelDataProcessor &processor,
                                           const JsonPreface &preface,
                                           std::optional<ToolChoice> choice) {
  auto constraint =
      choice ? processor.CreateConstraint(preface.tools, std::move(choice))
             : processor.CreateConstraint(preface.tools);
  if (!constraint.ok()) {
    return constraint.status();
  }
  return *constraint != nullptr;
}

absl::Status ProbeToolCallConstraint(
    const char *tools_json, const char *tool_choice_json,
    absl::FunctionRef<absl::StatusOr<bool>(const JsonPreface &,
                                           std::optional<ToolChoice>)>
        compile) {
  if (tools_json == nullptr) {
    return absl::InvalidArgumentError("tools_json must not be NULL.");
  }
  auto tools = Json::parse(tools_json, nullptr, /*allow_exceptions=*/false);
  if (!tools.is_array() || tools.empty()) {
    return absl::InvalidArgumentError(
        "tools_json must be a nonempty JSON array.");
  }
  // LLGuidance skips nameless declarations and can compile a text-only grammar.
  ABSL_RETURN_IF_ERROR(ValidateToolEntries(tools));
  ABSL_ASSIGN_OR_RETURN(auto choice, ParseProbeToolChoice(tool_choice_json));
  ABSL_ASSIGN_OR_RETURN(
      bool active,
      compile(JsonPreface{.tools = std::move(tools)}, std::move(choice)));
  if (!active) {
    return absl::FailedPreconditionError(
        "Model data processor produced no active tool constraint.");
  }
  return absl::OkStatus();
}

} // namespace litert::lm::native

int32_t litert_lm_native_tool_constraint_probe_abi_version(void) { return 1; }

LiteRtLmStatusCode
litert_lm_native_probe_tool_call_constraint(LiteRtLmEngine *engine,
                                            const char *tools_json,
                                            const char *tool_choice_json) {
  if (engine == nullptr || engine->engine == nullptr) {
    return litert::lm::c::ReturnError(absl::StatusCode::kInvalidArgument,
                                      "Invalid engine.");
  }
  return litert::lm::c::ToCStatus(litert::lm::native::ProbeToolCallConstraint(
      tools_json, tool_choice_json,
      [&](const litert::lm::JsonPreface &preface,
          std::optional<litert::lm::ToolChoice> choice) {
        return litert::lm::native::CompileEngineToolConstraint(
            *engine->engine, preface, std::move(choice));
      }));
}
