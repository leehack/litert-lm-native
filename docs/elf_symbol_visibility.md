# Android and Linux runtime symbol isolation

The Android and Linux `libLiteRtLm.so` source builds for the v0.21.0 baseline
export the `litert_lm_*` and `stream_proxy_*` ABI. The anonymous
`native/bridge/elf_public_symbols.lds` version script localizes other
definitions. `-z start-stop-visibility=hidden` also keeps linker-generated
section boundaries such as `__start_pb_defaults` out of `.dynsym`.

With v0.21.0-3, loading LiteRT-LM first could resolve a subsequently loaded
Android OpenSSL 3 library's imports against LiteRT-LM's bundled BoringSSL.
On Linux, the host has no `DF_1_GLOBAL`. The application can still promote
it with `stream_proxy_load_global`, exposing its bundled zlib and Oniguruma to
later loads. Android retains `DF_1_GLOBAL` and both platforms retain
`stream_proxy_load_global`. The link policy applies to ELF. Mach-O's
two-level namespace and PE's DLL-specific imports bind imports to their
recorded providers. [Issue #188](https://github.com/leehack/litert-lm-native/issues/188)

The build compares the checked-in C API inventory to the export-annotated
functions in the upstream headers. The runtime checks combine that inventory
with the owner bridge headers and stream proxy definitions. Android and
Linux require the same 336 names, including three existing carry helpers.
Extra defined nonlocal dynamic names fail even when marked hidden. Required
names must be visible. The Apple CoreAI declaration is required on Apple
builds only. The legacy Android protobuf check still applies when validating
v0.19 and v0.20. The earlier Android loader collision is tracked in
[#105](https://github.com/leehack/litert-lm-native/issues/105).

The Android checks verify defined OpenCL and WebGPU sampler functions in
`.symtab`. These functions register statically. Keep the regular symbol table
so the sampler and existing WebGPU teardown-order checks can still inspect the
binary. Android's API floor, 16 KB alignment, Dawn dependency and GLOBAL
checks still apply.

## Verification

```bash
ANDROID_NDK_HOME=/path/to/android-ndk ELF_VISIBILITY_REQUIRE_NDK=1 \
  python3 -m unittest discover -s tools -p test_elf_symbol_visibility_policy.py -v

# Linux with a C compiler, patchelf, OpenSSL 3 and zlib development packages.
python3 -m unittest discover -s tools -p test_linux_runtime_metadata.py -v

# Also exercise the staged library with the real Linux loader.
LITERT_LM_LINUX_RUNTIME=bin/linux/x64/libLiteRtLm.so \
  python3 -m unittest discover -s tools -p test_linux_runtime_metadata.py -v
```

The NDK fixtures link both architectures and check the export set,
relocations, sampler definitions and teardown order. The Linux fixtures load
a globally promoted runtime before an OpenSSL 3, zlib and Oniguruma client.
They exercise a leaking control and confirm the linked policy lets the client
reach its own providers. The Linux build jobs repeat that check with the
staged native library.

Before publication, repeat the Android-linker OpenSSL load-order and
llama.cpp binding checks on the exact candidate. Qualify Android OpenCL,
WebGPU and NPU execution on the candidate hardware and follow the separate
iOS GPU release gate. [v0.21.0 qualification](v0210_qualification.md)
