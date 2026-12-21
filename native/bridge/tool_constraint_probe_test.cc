#include "bridge/tool_constraint_probe.h"

#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <variant>
#include <vector>

#include "absl/status/status.h"
#include "absl/status/statusor.h"
#include "bridge/tool_constraint_probe_internal.h"
#include "c/error_reporter.h"
#include "gmock/gmock.h"
#include "gtest/gtest.h"
#include "runtime/components/constrained_decoding/tool_choice.h"
#include "runtime/conversation/model_data_processor/model_data_processor.h"

namespace litert::lm::native {
namespace {

using ::testing::HasSubstr;
using ::testing::NotNull;
using ::testing::StrictMock;

constexpr char kTool[] = R"([{"type":"function","function":{"name":"ping"}}])";

class MockConstraintCompiler {
public:
  MOCK_METHOD(absl::StatusOr<bool>, Compile,
              (const JsonPreface &, std::optional<ToolChoice>));
};

class RecordingConstraintProcessor : public ModelDataProcessor {
public:
  using ModelDataProcessor::CreateConstraint;

  absl::StatusOr<std::vector<InputData>>
  ToInputDataVector(const std::string &, const nlohmann::ordered_json &,
                    const DataProcessorArguments &) const override {
    return absl::UnimplementedError("Not used by the probe.");
  }

  absl::StatusOr<Message>
  ToMessage(const Responses &, const DataProcessorArguments &) const override {
    return absl::UnimplementedError("Not used by the probe.");
  }

  absl::Status CloneState(const ModelDataProcessor &) override {
    return absl::UnimplementedError("Not used by the probe.");
  }

  absl::StatusOr<std::unique_ptr<Constraint>>
  CreateConstraint(const nlohmann::ordered_json &,
                   std::optional<ToolChoice> choice) const override {
    received_choice = std::move(choice);
    return absl::InvalidArgumentError("Forced tool is missing.");
  }

  mutable std::optional<ToolChoice> received_choice;
};

TEST(ToolConstraintProbeTest, NullEngineReportsInvalidArgument) {
  EXPECT_EQ(
      litert_lm_native_probe_tool_call_constraint(nullptr, kTool, nullptr),
      kLiteRtLmStatusInvalidArgument);
  ASSERT_THAT(litert_lm_get_last_error_message(), NotNull());
  EXPECT_THAT(litert_lm_get_last_error_message(), HasSubstr("engine"));
}

TEST(ToolConstraintProbeTest, RejectsMalformedToolsBeforeCallingCompiler) {
  StrictMock<MockConstraintCompiler> compiler;
  const struct {
    const char *tools;
    const char *error;
  } cases[] = {
      {nullptr, "tools_json"},
      {"[", "tools_json"},
      {"{}", "tools_json"},
      {"[]", "tools_json"},
      {"[{}]", "tools[0]"},
      {R"([{"name":"ping"},{}])", "tools[1]"},
      {R"([{"name":42}])", "tools[0]"},
      {R"([{"name":""}])", "tools[0]"},
      {R"([{"type":"other","name":"ping"}])", "tools[0]"},
      {R"([{"name":"ping","function":{}}])", "tools[0]"},
      {R"([{"type":"function","function":{"name":false}}])", "tools[0]"},
      {R"([{"type":"function","function":{"name":"ping"}},{"name":"ping"}])",
       "tools[1]"},
  };
  for (const auto &test : cases) {
    const auto status = ProbeToolCallConstraint(
        test.tools, nullptr, [&](const auto &preface, auto choice) {
          return compiler.Compile(preface, choice);
        });
    EXPECT_EQ(status.code(), absl::StatusCode::kInvalidArgument);
    EXPECT_THAT(status.message(), HasSubstr(test.error));
  }
}

TEST(ToolConstraintProbeTest, RejectsInvalidChoiceBeforeCallingCompiler) {
  StrictMock<MockConstraintCompiler> compiler;
  for (
      const char *choice : {
          "auto",
          R"("invalid")",
          R"("none")",
          R"({"type":"function","function":{"name":""}})",
          R"({"type":"allowed_tools","allowed_tools":{"mode":"none","tools":[{"type":"function","function":{"name":"ping"}}]}})",
          R"({"type":"allowed_tools","allowed_tools":{"mode":"required","tools":[]}})",
      }) {
    SCOPED_TRACE(choice);
    const auto status = ProbeToolCallConstraint(
        kTool, choice, [&](const auto &preface, auto parsed_choice) {
          return compiler.Compile(preface, parsed_choice);
        });
    EXPECT_EQ(status.code(), absl::StatusCode::kInvalidArgument);
    EXPECT_THAT(status.message(), HasSubstr("tool_choice"));
  }
}

TEST(ToolConstraintProbeTest, PreservesToolsAndPropagatesUnimplemented) {
  constexpr char kTools[] =
      R"([{"type":"function","function":{"name":"ping"}},{"name":"pong"}])";
  int compile_count = 0;
  const auto status = ProbeToolCallConstraint(
      kTools, R"("required")",
      [&](const JsonPreface &preface,
          std::optional<ToolChoice> choice) -> absl::StatusOr<bool> {
        ++compile_count;
        EXPECT_EQ(preface.tools.dump(), kTools);
        EXPECT_TRUE(preface.messages.is_null());
        EXPECT_TRUE(choice.has_value());
        if (choice) {
          EXPECT_TRUE(
              std::holds_alternative<ToolChoice::Required>(choice->choice));
        }
        return absl::UnimplementedError(
            "test processor does not support tools");
      });
  EXPECT_EQ(compile_count, 1);
  EXPECT_EQ(status.code(), absl::StatusCode::kUnimplemented);
  EXPECT_THAT(status.message(), HasSubstr("test processor"));
}

TEST(ToolConstraintProbeTest, AcceptsAnActiveConstraintForAllowedTools) {
  constexpr char kChoice[] =
      R"({"type":"allowed_tools","allowed_tools":{"mode":"auto","tools":[{"type":"function","function":{"name":"ping"}}]}})";
  const auto status = ProbeToolCallConstraint(
      R"([{"name":"ping"}])", kChoice,
      [](const JsonPreface &preface, std::optional<ToolChoice> choice) {
        EXPECT_EQ(preface.tools.at(0).at("name"), "ping");
        if (!choice) {
          return false;
        }
        const auto *allowed =
            std::get_if<ToolChoice::AllowedTools>(&choice->choice);
        if (allowed == nullptr) {
          return false;
        }
        EXPECT_FALSE(allowed->required);
        EXPECT_THAT(allowed->names, ::testing::ElementsAre("ping"));
        return true;
      });
  EXPECT_TRUE(status.ok()) << status;
}

TEST(ToolConstraintProbeTest, ForwardsForcedToolChoiceToProcessor) {
  RecordingConstraintProcessor processor;
  const auto status = ProbeToolCallConstraint(
      kTool, R"({"type":"function","function":{"name":"missing"}})",
      [&](const JsonPreface &preface, std::optional<ToolChoice> choice) {
        return CompileToolConstraint(processor, preface, std::move(choice));
      });
  ASSERT_TRUE(processor.received_choice.has_value());
  const auto *forced =
      std::get_if<ToolChoice::ForcedFunction>(&processor.received_choice->choice);
  ASSERT_THAT(forced, NotNull());
  EXPECT_EQ(forced->name, "missing");
  EXPECT_EQ(status.code(), absl::StatusCode::kInvalidArgument);
}

TEST(ToolConstraintProbeTest, RejectsNullConstraint) {
  int compile_count = 0;
  const auto status = ProbeToolCallConstraint(
      kTool, nullptr,
      [&](const JsonPreface &,
          std::optional<ToolChoice> choice) -> absl::StatusOr<bool> {
        ++compile_count;
        EXPECT_FALSE(choice.has_value());
        return false;
      });
  EXPECT_EQ(compile_count, 1);
  EXPECT_EQ(status.code(), absl::StatusCode::kFailedPrecondition);
  EXPECT_THAT(status.message(), HasSubstr("no active tool constraint"));
}

} // namespace
} // namespace litert::lm::native
