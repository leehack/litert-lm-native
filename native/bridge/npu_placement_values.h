#ifndef LITERT_LM_NATIVE_NPU_PLACEMENT_VALUES_H_
#define LITERT_LM_NATIVE_NPU_PLACEMENT_VALUES_H_

enum LiteRtLmNativeNpuCompatibility {
  kNpuUnavailable = 0,
  kNpuCompatible = 1,
  kNpuUnsupportedProtocol = 2,
  kNpuIncompatibleModelOrEnvironment = 3,
  kNpuCompatibilityUnknown = 4,
};

enum LiteRtLmNativeNpuSettlement {
  kNpuSettlementUnknown = 0,
  kNpuPartitionAdmitted = 1,
  kNpuResolvedElsewhere = 2,
};

enum LiteRtLmNativeNpuTurnResult {
  kNpuTurnNoEvidence = 0,
  kNpuTurnParticipated = 1,
  kNpuTurnCpuFallback = 2,
  kNpuTurnPending = 3,
  kNpuTurnAborted = 4,
  kNpuTurnReleased = 5,
};

#endif
