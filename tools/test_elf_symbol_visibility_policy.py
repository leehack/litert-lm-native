from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_upstream_runtime as builder
import elf_symbol_visibility_policy as policy
from gpu_environment_teardown import validate_library
from litert_lm_symbols import (
    android_static_gpu_sampler_symbols,
    required_bridge_symbols,
    required_c_api_symbols,
)
from runtime_dependency_utils import (
    elf_defined_symtab_functions,
    elf_exported_symbols,
    elf_has_global_flag,
)
from test_runtime_dependency_utils import write_elf_with_exports
from validate_runtime_dependencies import validate_elf_dependencies

ROOT = Path(__file__).resolve().parents[1]
PROTOBUF_OBJECT = '_ZN6google8protobuf8internal26fixed_address_empty_stringE'


def runtime_link_options(platform: str, c_api_v1: bool) -> list[str]:
    """Evaluate the wrapper's selects with the selected platform/define pair."""
    settings = {}
    binaries = {}

    def select(choices):
        matches = []
        for label, value in choices.items():
            if label == '//conditions:default':
                continue
            if label == '@platforms//os:' + platform:
                matches.append(value)
            if label.startswith(':'):
                setting = settings[label[1:]]
                if (all(constraint == '@platforms//os:' + platform for constraint in setting.get('constraint_values', []))
                    and all(c_api_v1 and key == 'litert_lm_c_api_v1' and value == 'true'
                            for key, value in setting.get('define_values', {}).items())):
                    matches.append(value)
        if len(matches) > 1:
            raise AssertionError('ambiguous wrapper select')
        return matches[0] if matches else choices['//conditions:default']

    def config_setting(**kwargs):
        settings[kwargs['name']] = kwargs

    def cc_binary(**kwargs):
        binaries[kwargs['name']] = kwargs

    ignore = lambda **kwargs: None
    namespace = dict(package=ignore, cc_library=ignore, cc_test=ignore,
                     exports_files=lambda *args: None, config_setting=config_setting,
                     select=select, cc_binary=cc_binary)
    build = ROOT / 'native/bridge/BUILD.bazel'
    exec(compile(build.read_text(), str(build), 'exec'), namespace)
    binary = binaries['libLiteRtLm.so']
    inputs = binary['additional_linker_inputs']
    options = binary['linkopts']
    for option in options:
        location = re.search(r'\$\(location ([^)]+)\)', option)
        if location:
            if location[1] not in inputs:
                raise AssertionError('version script missing from linker inputs')
    return [re.sub(r'\$\(location ([^)]+)\)', lambda match: str(ROOT / 'native/bridge' / match[1]), option)
            for option in options]


class ElfSymbolVisibilityPolicyTest(unittest.TestCase):
    def test_v021_link_policy_uses_both_elf_platforms(self):
        expected = [
            '-Wl,--version-script=' + str(ROOT / 'native/bridge/elf_public_symbols.lds'),
            '-Wl,-z,start-stop-visibility=hidden',
        ]
        for platform in ('android', 'linux', 'ios', 'macos', 'windows'):
            with self.subTest(platform=platform):
                self.assertEqual(runtime_link_options(platform, True),
                                 expected if platform in ('android', 'linux') else [])
                self.assertEqual(runtime_link_options(platform, False), [])

    def test_v021_rejects_extra_exports_for_both_platforms(self):
        extras = (
            ('EVP_MD_CTX_new', 1, 0),
            ('CRYPTO_STATIC_MUTEX_lock_write', 1, 2),
            ('kai_run_matmul', 2, 0),
            (PROTOBUF_OBJECT, 1, 0),
            ('crc32', 10, 0),
            ('onig_version', 1, 0),
            ('xnn_initialize', 1, 0),
            ('__start_pb_defaults', 1, 0),
            ('stream_proxy_unknown', 1, 0),
        )
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            for platform in ('android', 'linux'):
                for symbol, binding, visibility in extras:
                    with self.subTest(platform=platform, symbol=symbol):
                        write_elf_with_exports(library, [symbol])
                        data = bytearray(library.read_bytes())
                        data[-20] = (binding << 4) | 2
                        data[-19] = visibility
                        library.write_bytes(data)
                        with self.assertRaisesRegex(RuntimeError, 'unexpected dynamic exports.*' + symbol):
                            policy.validate_elf_symbol_visibility(library, platform, 'v0.21.0')

    def test_v021_checks_public_c_declarations_beyond_the_legacy_subset(self):
        required = [
            name.decode() for name in required_c_api_symbols('v0.21.0')
            + required_bridge_symbols('v0.21.0')
        ]
        omitted = 'litert_lm_clear_last_error'
        self.assertNotIn(omitted, required)
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            write_elf_with_exports(library, required)
            for platform in ('android', 'linux'):
                with self.subTest(platform=platform), self.assertRaisesRegex(
                    RuntimeError, 'missing required public.*' + omitted,
                ):
                    policy.validate_elf_symbol_visibility(library, platform, 'v0.21.0')

    def test_v021_build_and_package_require_full_visible_linux_abi(self):
        required = policy.expected_elf_exports()
        hidden = 'stream_proxy_load_global'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / 'bin/linux/x64/libLiteRtLm.so'
            library.parent.mkdir(parents=True)
            write_elf_with_exports(library, sorted(required - {hidden}) + [hidden])
            builder.validate_runtime(library, 'linux', 'v0.21.0', 'x64')
            self.assertEqual(validate_elf_dependencies(root, 'v0.21.0'), 1)

            data = bytearray(library.read_bytes())
            data[-19] = 2
            library.write_bytes(data)
            with self.assertRaisesRegex(RuntimeError, 'missing required public.*' + hidden):
                builder.validate_runtime(library, 'linux', 'v0.21.0', 'x64')
            with self.assertRaisesRegex(SystemExit, 'missing required public.*' + hidden):
                validate_elf_dependencies(root, 'v0.21.0')

            write_elf_with_exports(library, sorted(required), imports=('crc32',))
            self.assertEqual(validate_elf_dependencies(root, 'v0.21.0'), 1)
            write_elf_with_exports(library, sorted(required) + ['crc32'])
            with self.assertRaisesRegex(RuntimeError, 'unexpected dynamic exports.*crc32'):
                builder.validate_runtime(library, 'linux', 'v0.21.0', 'x64')
            with self.assertRaisesRegex(SystemExit, 'unexpected dynamic exports.*crc32'):
                validate_elf_dependencies(root, 'v0.21.0')
            self.assertEqual(validate_elf_dependencies(root, 'v0.20.2'), 1)

    def test_header_export_inventory_detects_additions_and_removals(self):
        with tempfile.TemporaryDirectory() as tmp:
            headers = Path(tmp)
            api = headers / 'engine.h'
            names = policy.C_API_1_2_EXPORTS.read_text().splitlines()
            declarations = [f'LITERT_LM_C_API_EXPORT\nvoid {name}(void);' for name in names]
            declarations[-1] = declarations[-1].replace(
                '\nvoid', '\nLITERT_LM_C_API_DEPRECATED("Use the replacement instead.")\nvoid',
            )
            api.write_text('\n'.join(declarations))
            policy.validate_source_c_api_exports(headers)
            api.write_text('\n'.join(declarations[1:]) + '\n// ' + declarations[0].replace('\n', ' ')
                           + '\nLITERT_LM_C_API_EXPORT void new_api_name(void);\n')
            with self.assertRaisesRegex(
                RuntimeError, 'New declarations: new_api_name.*Missing declarations: ' + names[0],
            ):
                policy.validate_source_c_api_exports(headers)

    def test_public_abi_accounts_for_platform_and_legacy_error_probe(self):
        for platform in ('android', 'linux', 'ios', 'macos', 'windows'):
            with self.subTest(platform=platform):
                names = policy.required_public_exports(platform)
                self.assertIn('litert_lm_get_last_error_message', names)
                self.assertNotIn('litert_lm_get_last_error_code', names)
                self.assertEqual(policy.APPLE_COREAI_EXPORT in names, platform in ('ios', 'macos'))

    def test_stripped_v021_android_runtime_cannot_pass_sampler_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            write_elf_with_exports(library, android_static_gpu_sampler_symbols('v0.21.0'))
            with self.assertRaisesRegex(RuntimeError, 'no .symtab.*#120'):
                builder.validate_android_gpu_samplers(library, 'android', 'v0.21.0')
            builder.validate_android_gpu_samplers(library, 'android', 'v0.20.2')

    def test_compatibility_context_cannot_silently_skip_policy(self):
        for tag in ('', 'g' + 'a' * 12, 'v0.19.0-1'):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'compatibility tag'):
                policy.validate_compatibility_tag(tag)

    def test_defined_global_weak_unique_and_hidden_protobuf_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            for binding, visibility in ((1, 0), (2, 0), (10, 0), (1, 2)):
                with self.subTest(binding=binding, visibility=visibility):
                    write_elf_with_exports(library, [PROTOBUF_OBJECT])
                    data = bytearray(library.read_bytes())
                    # The last fixture entry is the one defined symbol (Elf64_Sym).
                    data[-20] = (binding << 4) | 1
                    data[-19] = visibility
                    library.write_bytes(data)
                    with self.assertRaisesRegex(RuntimeError, 'exposes bundled protobuf'):
                        policy.validate_elf_symbol_visibility(library, 'android', 'v0.19.0')
                    policy.validate_elf_symbol_visibility(library, 'android', 'v0.18.0')
                    policy.validate_elf_symbol_visibility(library, 'linux', 'v0.19.0')

    def test_undefined_protobuf_imports_and_local_definitions_are_not_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            required = [symbol.decode() for symbol in required_c_api_symbols('v0.19.0') + required_bridge_symbols('v0.19.0')]
            for binding, section in ((1, 0), (0, 1)):
                with self.subTest(binding=binding, section=section):
                    write_elf_with_exports(library, required + [PROTOBUF_OBJECT])
                    data = bytearray(library.read_bytes())
                    data[-20] = (binding << 4) | 1
                    data[-18:-16] = section.to_bytes(2, 'little')
                    library.write_bytes(data)
                    policy.validate_elf_symbol_visibility(library, 'android', 'v0.19.0')

    def test_hidden_required_public_symbol_is_not_an_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            required = [symbol.decode() for symbol in required_c_api_symbols('v0.19.0') + required_bridge_symbols('v0.19.0')]
            write_elf_with_exports(library, required)
            data = bytearray(library.read_bytes())
            data[-19] = 2
            library.write_bytes(data)
            with self.assertRaisesRegex(RuntimeError, required[-1]):
                policy.validate_elf_symbol_visibility(library, 'android', 'v0.19.0')

    def test_public_names_in_a_string_table_do_not_satisfy_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / 'libLiteRtLm.so'
            write_elf_with_exports(library, [])
            library.write_bytes(library.read_bytes() + b'\0'.join(required_c_api_symbols('v0.19.0') + required_bridge_symbols('v0.19.0')))
            with self.assertRaisesRegex(RuntimeError, 'missing required public'):
                policy.validate_elf_symbol_visibility(library, 'android', 'v0.19.0')


class AndroidElfVisibilityLinkerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        roots = [Path(os.environ[key]) for key in ('ANDROID_NDK_HOME', 'ANDROID_NDK_ROOT') if os.environ.get(key)]
        if not roots:
            roots = sorted((Path.home() / 'Library/Android/sdk/ndk').glob('*'), reverse=True)
        candidates = [path for root in roots for path in (root / 'toolchains/llvm/prebuilt').glob('*/bin/clang++')]
        if not candidates:
            if os.environ.get('ELF_VISIBILITY_REQUIRE_NDK') == '1':
                raise RuntimeError('Android ELF visibility linker tests require the configured NDK')
            raise unittest.SkipTest('Android NDK required for model-free link fixtures')
        cls.compiler = candidates[0]
        cls.readelf = cls.compiler.with_name('llvm-readelf')

    def compile(self, directory, arch, *, private=True, global_flag=True, missing=None,
                alignment=None, dependency=None):
        directory.mkdir(parents=True, exist_ok=True)
        functions = (policy.expected_elf_exports() | set(android_static_gpu_sampler_symbols('v0.21.0'))
                     | {'LiteRtAcceleratorImpl', 'EVP_MD_CTX_new', 'CRYPTO_STATIC_MUTEX_lock_write',
                        'OPENSSL_init_crypto', 'kai_run_matmul', 'xnn_initialize', 'zlibVersion'})
        source = directory / 'fixture.cc'
        source.write_text('''namespace google { namespace protobuf { namespace internal {
extern const char fixed_address_empty_string[24] = {};
int mutable_counter;
int helper() { return mutable_counter; }
}}}
extern "C" { const void* own_pointer = google::protobuf::internal::fixed_address_empty_string; }
extern "C" const void* own_object() { return google::protobuf::internal::fixed_address_empty_string; }
extern "C" int own_helper() { return google::protobuf::internal::helper(); }
namespace unrelated { int cpp_plugin_helper() { return 17; } }
extern "C" {
__attribute__((section("pb_defaults"), used)) extern const char defaults[] = "fixture";
extern const char __start_pb_defaults[], __stop_pb_defaults[];
}
struct LiteRtEnvironmentOptionsT {};
namespace litert::internal {
volatile int record;
void CreateGpuEnvironmentOptions(const LiteRtEnvironmentOptionsT&) { record = 1; }
struct GpuEnvironment {
    void Initialize(const LiteRtEnvironmentOptionsT&);
    void InitializeOpenClLocked();
};
void GpuEnvironment::InitializeOpenClLocked() { record = 2; }
void GpuEnvironment::Initialize(const LiteRtEnvironmentOptionsT& options) {
    CreateGpuEnvironmentOptions(options);
    InitializeOpenClLocked();
}
}
extern "C" int litert_lm_engine_create() {
    litert::internal::GpuEnvironment env;
    env.Initialize({});
    return __stop_pb_defaults - __start_pb_defaults;
}
''' + '\n'.join('extern "C" void ' + symbol + '() {}' for symbol in sorted(functions)
                if symbol not in {missing, 'litert_lm_engine_create'}))
        output = directory / 'libLiteRtLm.so'
        configured = builder.RUNTIME_TARGETS['android', arch]['bazel_options']
        link_options = []
        for option in configured:
            if option.startswith('--linkopt='):
                flag = option.removeprefix('--linkopt=')
                if flag == '-Wl,-z,global' and not global_flag:
                    continue
                if alignment is not None and '-page-size=' in flag:
                    flag = flag.split('=')[0] + '=' + str(alignment)
                link_options.append(flag)
        command = [str(self.compiler), '--target=' + {'arm64': 'aarch64', 'x64': 'x86_64'}[arch] + '-linux-android28',
                   '-shared', '-fPIC', '-static-libstdc++', '-Wl,--pack-dyn-relocs=none',
                   *link_options, str(source), '-o', str(output)]
        if private:
            command += runtime_link_options('android', True)
        if dependency:
            command += ['-Wl,--no-as-needed', str(dependency)]
        subprocess.run(command, check=True, capture_output=True, text=True)
        return output

    def test_linker_localizes_bundled_symbols_and_preserves_gpu_functions(self):
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                old = self.compile(root / 'old', arch, private=False)
                private = self.compile(root / 'bin/android' / arch, arch)
                old_exports = elf_exported_symbols(old, include_hidden=True)
                new_exports = elf_exported_symbols(private, include_hidden=True)
                self.assertTrue({PROTOBUF_OBJECT, 'EVP_MD_CTX_new', 'kai_run_matmul',
                                 'xnn_initialize', 'zlibVersion', '__start_pb_defaults',
                                 '__stop_pb_defaults'}.issubset(old_exports))
                self.assertEqual(new_exports, policy.expected_elf_exports())
                self.assertTrue(elf_has_global_flag(private))
                symbols = subprocess.check_output([str(self.readelf), '--symbols', str(private)], text=True)
                self.assertRegex(symbols, r'LOCAL\s+DEFAULT\s+\d+\s+' + PROTOBUF_OBJECT)
                samplers = set(android_static_gpu_sampler_symbols('v0.21.0'))
                self.assertLessEqual(samplers, elf_defined_symtab_functions(private))
                for sampler in sorted(samplers):
                    self.assertRegex(symbols, r'FUNC\s+LOCAL\s+DEFAULT\s+\d+\s+' + sampler + r'\b')
                relocations = subprocess.check_output([str(self.readelf), '--relocations', str(private)], text=True)
                for symbol in old_exports - new_exports:
                    self.assertNotRegex(relocations, r'(?<!\w)' + re.escape(symbol) + r'(?!\w)')
                self.assertIn('RELATIVE', relocations)
                with self.assertRaisesRegex(RuntimeError, 'unexpected dynamic exports'):
                    policy.validate_elf_symbol_visibility(old, 'android', 'v0.21.0')
                policy.validate_elf_symbol_visibility(private, 'android', 'v0.21.0')
                validate_library(private, self.compiler.with_name('llvm-objdump'))
                self.assertEqual(validate_elf_dependencies(root, 'v0.21.0'), 1)
                private.write_bytes(old.read_bytes())
                with self.assertRaisesRegex(SystemExit, 'unexpected dynamic exports'):
                    validate_elf_dependencies(root, 'v0.21.0')
                self.assertEqual(validate_elf_dependencies(root, 'v0.18.0'), 1)

    def test_build_entry_points_enforce_policy_before_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = self.compile(root / 'old', 'arm64', private=False)
            private = self.compile(root / 'private', 'arm64')
            for source_root in (True, False):
                for tag, output, rejected in (('v0.21.0', old, True),
                                              ('v0.21.0', private, False)):
                    with self.subTest(source_root=source_root, tag=tag, rejected=rejected):
                        args = ['build_upstream_runtime.py', '--upstream-tag', tag,
                                '--platform', 'android', '--arch', 'arm64']
                        if source_root:
                            args += ['--source-root', str(root)]
                        ndk_home = str(self.compiler.parents[5])
                        with patch('sys.argv', args), \
                             patch.dict(os.environ, {'ANDROID_NDK_HOME': ndk_home}), \
                             patch.object(builder, 'download_upstream', return_value=root), \
                             patch.object(builder, 'build_runtime', return_value=output), \
                             patch.object(builder, 'validate_source_c_api_exports'), \
                             patch.object(builder, 'validate_android_gpu_environment_teardown'), \
                             patch.object(builder, 'validate_android_opencl_device_record'), \
                             patch.object(builder, 'stage_runtime') as stage, \
                             patch.object(builder, 'stage_runtime_dependencies'), \
                             patch.object(builder, 'stage_runtime_overrides'), \
                             patch.object(builder, 'stage_windows_vc_runtime'):
                            if rejected:
                                with self.assertRaisesRegex(RuntimeError, 'unexpected dynamic exports'):
                                    builder.main()
                                stage.assert_not_called()
                            else:
                                self.assertEqual(builder.main(), 0)
                                stage.assert_called_once_with(output, 'android', 'arm64')

    def test_export_loss_global_alignment_and_closure_guards_remain_effective(self):
        for kwargs, diagnostic in (({'missing': 'stream_proxy_load_global'}, 'missing required public'),
                                   ({'missing': 'LiteRtTopKWebGpuSampler_Create'}, 'LiteRtTopKWebGpuSampler_Create'),
                                   ({'global_flag': False}, 'DF_1_GLOBAL'),
                                   ({'alignment': 4096}, 'alignment below 16 KB')):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.compile(root / 'bin/android/arm64', 'arm64', **kwargs)
                with self.assertRaisesRegex(SystemExit, diagnostic):
                    validate_elf_dependencies(root, 'v0.21.0')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dependency = self.compile(root / 'outside', 'arm64')
            self.compile(root / 'bin/android/arm64', 'arm64', dependency=dependency)
            dependency.unlink()
            with self.assertRaisesRegex(SystemExit, 'missing from the same runtime directory'):
                validate_elf_dependencies(root, 'v0.21.0')


if __name__ == '__main__':
    unittest.main()
