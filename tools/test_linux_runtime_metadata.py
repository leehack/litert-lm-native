import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import build_upstream_runtime as build
from runtime_dependency_utils import elf_exported_symbols
from test_elf_symbol_visibility_policy import runtime_link_options


class LinuxRuntimeMetadataTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'linux', 'requires the real Linux loader')
    def test_globally_loaded_runtime_keeps_openssl_and_zlib_bindings_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / 'runtime.c'
            runtime.write_text("""
#include <dlfcn.h>
#include <stdlib.h>
#include <stddef.h>

void *EVP_MD_CTX_new(void) { abort(); }
int EVP_Digest(void) { abort(); }
int OPENSSL_init_crypto(void) { abort(); }
void *CRYPTO_malloc(void) { abort(); }
void *BIO_new(void) { abort(); }
void kai_run_matmul(void) {}
const char *zlibVersion(void) { return "BUNDLED_ZLIB"; }
const char *onig_version(void) { return "BUNDLED_ONIGURUMA"; }
__attribute__((section("pb_defaults"), used)) const char defaults[] = "fixture";
extern const char __start_pb_defaults[], __stop_pb_defaults[];
ptrdiff_t litert_lm_engine_create(void) {
    return __stop_pb_defaults - __start_pb_defaults;
}
void *stream_proxy_load_global(const char *path) {
    return dlopen(path, RTLD_NOW | RTLD_GLOBAL);
}
""")
            client = root / 'client.c'
            client.write_text("""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <openssl/ssl.h>
#include <stdio.h>
#include <string.h>
#include <zlib.h>

extern const char *onig_version(void);

static int bind_to(void *symbol, const char *library) {
    Dl_info info;
    if (!dladdr(symbol, &info)) return 0;
    puts(info.dli_fname);
    return strstr(info.dli_fname, library) != NULL;
}

int check_openssl(void) {
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int size;
    int ok = EVP_Digest("fixture", 7, digest, &size, EVP_sha256(), NULL);
    SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
    ok = ok == 1 && size == 32 && ctx && bind_to(EVP_MD_CTX_new, "libcrypto.so.3");
    SSL_CTX_free(ctx);
    return ok;
}

int check_zlib(void) {
    return zlibVersion() && bind_to(zlibVersion, "libz.so.1");
}

int check_oniguruma(void) {
    return strcmp(onig_version(), "APP_ONIGURUMA") == 0
        && bind_to(onig_version, "libonig_probe.so");
}
""")
            loader = root / 'loader.c'
            loader.write_text(r"""
#include <dlfcn.h>
#include <stdio.h>
#include <sys/resource.h>

int main(int argc, char **argv) {
    struct rlimit limit = {0, 0};
    if (argc != 4 || setrlimit(RLIMIT_CORE, &limit)) return 10;
    void *runtime = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!runtime) { fprintf(stderr, "%s\n", dlerror()); return 11; }
    void *(*load_global)(const char *) = dlsym(runtime, "stream_proxy_load_global");
    if (!load_global || !load_global(argv[1])) return 12;
    void *client = dlopen(argv[2], RTLD_NOW | RTLD_LOCAL);
    if (!client) { fprintf(stderr, "%s\n", dlerror()); return 13; }
    int (*probe)(void) = dlsym(client, argv[3]);
    return probe && probe() ? 0 : 14;
}
""")
            client_so = root / 'libclient.so'
            loader_exe = root / 'loader'
            onig = root / 'oniguruma.c'
            onig.write_text('const char *onig_version(void) { return "APP_ONIGURUMA"; }')
            subprocess.run(['cc', '-shared', '-fPIC', str(onig), '-o',
                            str(root / 'libonig_probe.so')], check=True)
            subprocess.run(['cc', '-shared', '-fPIC', str(client), '-lssl', '-lcrypto',
                            '-lz', '-ldl', '-L' + str(root), '-lonig_probe',
                            '-Wl,-rpath,$ORIGIN', '-o', str(client_so)], check=True)
            subprocess.run(['cc', str(loader), '-ldl', '-o', str(loader_exe)], check=True)
            unfiltered = root / 'unfiltered.so'
            filtered = root / 'libLiteRtLm.so'
            common = ['cc', '-shared', '-fPIC', str(runtime), '-ldl']
            options = runtime_link_options('linux', True)
            subprocess.run([*common, '-o', str(unfiltered)], check=True)
            subprocess.run([*common, *options, '-o', str(filtered)], check=True)
            env = {k: v for k, v in os.environ.items() if k not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}

            def probe(library, symbol):
                return subprocess.run([str(loader_exe), str(library), str(client_so), symbol],
                                      env=env, capture_output=True, text=True, timeout=30)

            self.assertEqual(probe(unfiltered, 'check_openssl').returncode, -signal.SIGABRT)
            self.assertEqual(probe(unfiltered, 'check_zlib').returncode, 14)
            self.assertEqual(probe(unfiltered, 'check_oniguruma').returncode, 14)
            libraries = [filtered]
            if os.environ.get('LITERT_LM_LINUX_RUNTIME'):
                libraries.append(Path(os.environ['LITERT_LM_LINUX_RUNTIME']).resolve())
            for library in libraries:
                for symbol, provider in (('check_openssl', 'libcrypto.so.3'),
                                         ('check_zlib', 'libz.so.1'),
                                         ('check_oniguruma', 'libonig_probe.so')):
                    for attempt in range(3):
                        with self.subTest(library=library.name, symbol=symbol, attempt=attempt):
                            result = probe(library, symbol)
                            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                            self.assertIn(provider, result.stdout)
            self.assertEqual(elf_exported_symbols(filtered, include_hidden=True),
                             {'litert_lm_engine_create', 'stream_proxy_load_global'})
            self.assertIn('-Wl,-z,start-stop-visibility=hidden', options)

    def test_non_linux_does_not_require_patchelf(self):
        with patch.object(build.shutil, 'which', return_value=None):
            build.normalize_linux_runtime_metadata('android', 'arm64')
            with self.assertRaisesRegex(RuntimeError, 'patchelf'):
                build.normalize_linux_runtime_metadata('linux', 'x64')

    def test_dlopen_only_prebuilt_is_staged_for_normalization_and_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / 'bin/linux/x64'
            bundle.mkdir(parents=True)
            host = bundle / build.RUNTIME_TARGETS[('linux', 'x64')]['library']
            host.write_bytes(b'\x7fELFhost')
            source = root / 'source'
            prebuilt = source / 'prebuilt' / build.PREBUILT_TARGETS[('linux', 'x64')]
            prebuilt.mkdir(parents=True)
            (prebuilt / 'libdlopen_only.so').write_bytes(b'\x7fELFraw')
            host.chmod(0o444)
            def normalize(command, cwd):
                self.assertTrue(Path(command[-1]).stat().st_mode & 0o200)
                if Path(command[-1]).name == host.name:
                    self.assertNotIn('--set-soname', command)
                Path(command[-1]).write_bytes(b'\x7fELFnormalized')
            with patch.object(build, 'BIN_DIR', root/'bin'), \
                 patch.object(build, 'elf_needed_libraries', return_value=[]), \
                 patch.object(build.shutil, 'which', return_value='/usr/bin/patchelf'), \
                 patch.object(build, 'run', side_effect=normalize):
                build.stage_runtime_dependencies(host, source, 'linux', 'x64')
                build.normalize_linux_runtime_metadata('linux', 'x64')
            self.assertEqual(host.stat().st_mode & 0o777, 0o444)
            # The package workflow stages raw prebuilts then overlays build output.
            merged = root / 'merged'
            shutil.copytree(prebuilt, merged)
            shutil.copytree(bundle, merged, dirs_exist_ok=True)
            self.assertEqual((merged/'libdlopen_only.so').read_bytes(), b'\x7fELFnormalized')

    @unittest.skipUnless(sys.platform == 'linux', 'requires the real Linux loader')
    def test_flat_bundle_loads_without_search_path(self):
        self.assertIsNotNone(shutil.which('patchelf'))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / 'linux' / 'x64'
            bundle.mkdir(parents=True)
            (root / 'dep.c').write_text('int answer(void) { return 42; }')
            (root / 'host.c').write_text('extern int answer(void); int result(void) { return answer(); }')
            subprocess.run(['cc', '-shared', '-fPIC', str(root/'dep.c'), '-o', str(bundle/'libwebgpu_dawn.so')], check=True)
            subprocess.run(['cc', '-shared', '-fPIC', str(root/'host.c'), '-L'+str(bundle), '-lwebgpu_dawn', '-Wl,-rpath,/missing/bazel/tree', '-o', str(bundle/'libhost.so')], check=True)
            env = {k:v for k,v in os.environ.items() if k not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}
            code = 'import ctypes,sys; lib=ctypes.CDLL(sys.argv[1]); assert lib.result()==42'
            command = [sys.executable, '-c', code, str(bundle/'libhost.so')]
            self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
            with patch.object(build, 'BIN_DIR', root):
                build.normalize_linux_runtime_metadata('linux', 'x64')
            subprocess.run(command, env=env, check=True)
            # Both metadata corrections survive a repeated packaging pass.
            with patch.object(build, 'BIN_DIR', root):
                build.normalize_linux_runtime_metadata('linux', 'x64')
            subprocess.run(command, env=env, check=True)
            for name in ('libwebgpu_dawn.so','libhost.so'):
                expected_soname = name if name == 'libwebgpu_dawn.so' else ''
                self.assertEqual(subprocess.check_output(['patchelf','--print-soname',str(bundle/name)],text=True).strip(),expected_soname)
                self.assertEqual(subprocess.check_output(['patchelf','--print-rpath',str(bundle/name)],text=True).strip(),'$ORIGIN')
