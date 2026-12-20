# Changelog

## Unreleased

- Export a versioned tool-call constraint probe that checks the loaded model, tool declarations and choice before enabling constrained decoding ([llamadart#2996](https://github.com/leehack/llamadart/issues/2996)).
- Require candidate promotion and a digest-bound physical iOS GPU (`chat-litert-gpu`) device-evidence receipt before publishing stable or stable-rebuild releases (#175).
- Carry the upstream ML Drift initialization fix for fp16 GPU engine creation on Apple10 iPhones (#175).

- Advance the source-built LiteRT-LM baseline to v0.21.0 with C API 1.2.0 (#171).
- Remove the FST constraint provider from the iOS and macOS runtimes, prebuilts, XCFrameworks and manifest now that upstream deleted it.
- Move the LiteRT, TensorFlow, ML Drift and XNNPACK pins with v0.21.0 and rework the WORKSPACE patcher for the upstream-declared XNNPACK.
- Run TensorFlow's Bazel repository-rule shell commands through `BAZEL_SH` on Windows instead of the WSL launcher.
- Stop declaring the System Boot Time privacy reason for the iOS LiteRtLm framework, whose v0.21.0 binary no longer references it.
- Freeze the v0.20.2 carry inventory and require the C API 1.2 symbols from v0.21.0.
- Admit v0.21.0 with its official upstream Apple and C API archives; v0.20.2 stays the last source-only stable tag.
- Advance the source-built LiteRT-LM baseline to v0.20.2 with C API 1.1.0 (#168).
- Retire the Windows file-descriptor carry now that upstream builds the C API with MSVC (#19).
- Verify the upstream ML Drift Metal buffer-limit patch and its materialized postimages in Windows and Apple builds.
- Admit v0.20.2 as a source-only stable tag and exclude the official upstream archive from its release assets.
- Fix Windows ML Drift MMapHandle swap ownership and file-mapping handle leak on MapViewOfFile failure (#159).
- Let build_upstream_runtime.py --source-root reuse a tree it already prepared for the same platform, and refuse partially patched or other-platform trees with a fresh --source-root error (#147).
- Use anonymous Windows file mappings so ML Drift can read a grown weight cache while an earlier engine still holds a mapping (#154).
- Clarify that NPU resolved-settings masks require the availability flag (#146).
- Refuse the exact Qwen3.5-0.8B int8 model on Pixel 9 Pro Mali-G715 GPUs (Vulkan 0x13B5/0xB8A20000, any driver) in the Android GPU safety preflight instead of aborting during engine creation (#152).
- Re-pin LiteRT-LM v0.20.1 qualification to `e88157cd`, retire the superseded Windows ML Drift patch, and allow explicit rebuilds for qualified upstream tag moves.
- Export a versioned engine slot so an engine whose creation outlives its owner is deleted instead of left alive at process exit (#150).
- Report exact per-turn prompt and completion token counts, with an availability flag, through a versioned usage export (#91).
- Move native build qualification to LiteRT-LM v0.20.1 and LiteRT 2.4.1 while keeping the pinned Android Dawn rollback.
- Use LiteRT 2.4.1's spatial tensor staging after the macOS Metal sampler-lookahead controls passed.
- Restore ML Drift's explicit unsigned Vulkan version sentinels for Windows MSVC builds.
- Add a versioned Android NPU turn-progress export that reports observed dispatch during streaming.
- Add an optional Android NPU preflight and per-turn placement signal for the primary text model.

- Export a versioned text LoRA capability probe so consumers can refuse unsupported adapters before creating a session.

- Restore sampler-managed lookahead for macOS linear-attention models after the v0.20.0 CPU and Metal comparison passed.
- Drop the iOS dynamic Metal accelerator path workaround for v0.20.0, whose iOS runtimes link Metal acceleration in-process.
- Use the recorded native release refs to reproduce builds before LiteRT-LM v0.20.0.
- Avoid an ext4 writeback stall when deleting a Linux CPU engine that created a new XNNPACK weight cache.
