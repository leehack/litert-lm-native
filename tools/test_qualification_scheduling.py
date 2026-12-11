from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from litert_source_pins import LITERT_REF
from qualification_scope import MATRIX, select


WORKFLOW_PATH = Path(__file__).resolve().parents[1] / '.github/workflows/pr_release_qualification.yml'
WORKFLOW = WORKFLOW_PATH.read_text()


def job(name: str, workflow: str = WORKFLOW) -> str:
    return re.search(rf'^  {name}:\n(.*?)(?=^  [\w-]+:|\Z)',
                     workflow, re.M | re.S).group(1)


def step(name: str, lane: str) -> str:
    return lane.split(f'      - name: {name}\n', 1)[1].split('      - ', 1)[0].rstrip()


class QualificationSchedulingTest(unittest.TestCase):
    def test_builds_require_successful_tooling_and_tokenizer_jobs(self) -> None:
        # GitHub's default job condition is success(): failed, cancelled or
        # skipped dependencies cannot start these jobs. Guard against bypasses.
        for name, needs in (
            ('tokenizer-compatibility', '[preflight, scope]'),
            ('asr-compatibility', '[preflight, scope]'),
            ('build', '[preflight, scope, tokenizer-compatibility, asr-compatibility]'),
        ):
            with self.subTest(job=name):
                metadata = job(name).split('    steps:', 1)[0]
                self.assertIn(f'    needs: {needs}\n', metadata)
                self.assertIn("if: needs.scope.outputs.native == 'true'", metadata)
                self.assertNotIn('always()', metadata)
                self.assertNotIn('continue-on-error:', metadata)
        preflight = job('preflight')
        self.assertIn('uses: ./.github/workflows/validate.yml', preflight)
        shared = WORKFLOW_PATH.parent.joinpath('validate.yml').read_text()
        self.assertIn('  workflow_call:', shared)
        self.assertNotIn('  pull_request:', shared)
        self.assertEqual(shared.count("unittest discover -s tools -p 'test_*.py'"), 1)
        self.assertEqual(shared.count("unittest discover -s diagnostics -p 'test_*.py'"), 1)
        self.assertEqual(shared.count('python3 tests/test_release_tag_lifecycle.py'), 1)
        self.assertIn('test_linux_runtime_metadata.py', shared)
        self.assertNotIn('continue-on-error:', preflight)

    def test_build_restores_the_release_bazel_cache_without_saving(self) -> None:
        release = WORKFLOW_PATH.with_name('native_release.yml').read_text()
        qualification = job('build')
        release_build = job('build-upstream-runtime', release)
        step_name = '      - name: Cache Bazel\n'
        cache = qualification.split(step_name, 1)[1].split('      - ', 1)[0]
        release_cache = release_build.split(step_name, 1)[1].split('      - ', 1)[0]
        expected = release_cache.replace('inputs.upstream_commit', 'env.QUALIFICATION_UPSTREAM_COMMIT')
        expected = expected.replace('actions/cache@', 'actions/cache/restore@')
        self.assertEqual(cache, expected)
        self.assertNotIn('uses: actions/cache@', qualification)
        self.assertNotIn('uses: actions/cache/save@', qualification)

    def test_bazel_cache_warmer_is_manual_main_only_and_matches_pr_key(self) -> None:
        warmer = WORKFLOW_PATH.with_name('warm_bazel_cache.yml').read_text()
        events = re.search(r'^on:\n(.*?)(?=^\w)', warmer, re.M | re.S).group(1)
        self.assertEqual(re.findall(r'^  ([\w-]+):', events, re.M), ['workflow_dispatch'])
        owners = WORKFLOW_PATH.parents[1].joinpath('CODEOWNERS').read_text().splitlines()
        self.assertIn('/.github/workflows/warm_bazel_cache.yml @leehack', owners)

        resolve = job('resolve', warmer)
        guard_name = 'Require main branch'
        resolver_name = 'Resolve qualification target and macOS matrix'
        self.assertEqual(step(guard_name, resolve), '        run: \'[ "$GITHUB_REF" = "refs/heads/main" ]\'')
        self.assertLess(resolve.index(guard_name), resolve.index(resolver_name))
        self.check_warmer_resolver(step(resolver_name, resolve))

        warm = job('warm', warmer)
        self.assertIn('    needs: resolve\n', warm)
        self.assertNotIn('uses: actions/cache@', warm)
        self.assertNotIn('restore-keys:', warm)
        self.assertNotIn('continue-on-error:', warm)
        pr_cache = step('Cache Bazel', job('build'))
        expected = pr_cache.split('        with:\n', 1)[1].replace(
            'env.QUALIFICATION_UPSTREAM_COMMIT', 'needs.resolve.outputs.upstream_commit',
        )
        on_miss = "if: steps.bazel-cache.outputs.cache-hit != 'true'"
        restore = step('Check Bazel cache', warm)
        self.assertIn('id: bazel-cache', restore)
        self.assertIn('uses: actions/cache/restore@v4', restore)
        self.assertEqual(restore.split('        with:\n', 1)[1], expected)
        for name in ('Set up Node.js for Bazelisk fallback',
                     'Build exact upstream LiteRT-LM runtime', 'Save Bazel cache'):
            self.assertIn(on_miss, step(name, warm))
        save = step('Save Bazel cache', warm)
        self.assertIn('uses: actions/cache/save@v4', save)
        self.assertEqual(save.split('        with:\n', 1)[1], expected)

        lookup_name = 'Look up the saved Bazel cache'
        require_name = 'Require an exact cache hit after saving'
        self.assertLess(warm.index('Save Bazel cache'), warm.index(lookup_name))
        self.assertLess(warm.index(lookup_name), warm.index(require_name))
        lookup = step(lookup_name, warm)
        self.assertIn('id: saved-cache', lookup)
        self.assertIn('uses: actions/cache/restore@v4', lookup)
        self.assertIn(on_miss, lookup)
        self.assertEqual(lookup.split('        with:\n', 1)[1], f'{expected}\n          lookup-only: true')
        require = step(require_name, warm)
        self.assertIn(on_miss, require)
        self.assertIn('SAVED_CACHE_HIT: ${{ steps.saved-cache.outputs.cache-hit }}', require)
        script = require.split('        run: ', 1)[1]
        for hit in ('true', 'false', ''):
            with self.subTest(saved_cache_hit=hit):
                result = subprocess.run(['bash', '-ec', script], env={**os.environ, 'SAVED_CACHE_HIT': hit})
                self.assertEqual(result.returncode == 0, hit == 'true')

    def check_warmer_resolver(self, resolver: str) -> None:
        script = textwrap.dedent(resolver.split('        run: |\n', 1)[1])
        tag, commit = 'v9.8.7', 'f' * 40
        qualification = re.sub(r'(?m)^(  QUALIFICATION_UPSTREAM_TAG: ).+$', rf'\g<1>{tag}', WORKFLOW)
        qualification = re.sub(r'(?m)^(  QUALIFICATION_UPSTREAM_COMMIT: ).+$', rf'\g<1>{commit}', qualification)
        by_target = {
            f'{row["platform"]}-{row["arch"]}': row for row in MATRIX if row['os'] == 'macos-latest'
        }
        self.assertEqual(set(by_target), {'macos-arm64', 'ios-arm64', 'ios-arm64-sim'})

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = root / '.github/workflows' / WORKFLOW_PATH.name
            workflow.parent.mkdir(parents=True)
            workflow.write_text(qualification)
            tools_dir = root / 'tools'
            tools_dir.mkdir()
            tools_dir.joinpath('qualification_scope.py').write_bytes(
                Path(__file__).with_name('qualification_scope.py').read_bytes(),
            )
            tools_dir.joinpath('verify_qualification_source.py').write_text(
                'import os, sys\n'
                f'assert sys.argv[1:] == ["--tag", "{tag}", "--commit", "{commit}"]\n'
                'sys.exit(int(os.environ["VERIFY_STATUS"]))\n',
            )
            output = root / 'github-output'
            cases = {'all': list(by_target.values()), **{name: [row] for name, row in by_target.items()}}
            env = {**os.environ, 'GITHUB_OUTPUT': str(output)}
            for target, rows in cases.items():
                with self.subTest(target=target):
                    output.write_text('')
                    subprocess.run(
                        ['bash', '-ec', script], cwd=root,
                        env={**env, 'TARGET': target, 'VERIFY_STATUS': '0'}, check=True,
                    )
                    values = dict(line.split('=', 1) for line in output.read_text().splitlines())
                    self.assertEqual(values.pop('upstream_tag'), tag)
                    self.assertEqual(values.pop('upstream_commit'), commit)
                    self.assertEqual({'include': rows}, json.loads(values.pop('matrix')))
                    self.assertEqual(values, {})

            output.write_text('')
            result = subprocess.run(
                ['bash', '-ec', script], cwd=root,
                env={**env, 'TARGET': 'all', 'VERIFY_STATUS': '1'}, capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_text(), '')

    def test_asr_job_executes_real_source_and_negative_mutations(self) -> None:
        asr = job('asr-compatibility')
        self.assertIn('ref: ${{ env.QUALIFICATION_UPSTREAM_COMMIT }}', asr)
        self.assertIn('            omni\n', asr)
        rerun = asr.split('      - name: Qualify source-root carry reruns\n', 1)[1].split('      - ', 1)[0]
        self.assertIn('LITERT_LM_CARRY_SOURCE: asr-upstream', rerun)
        self.assertIn('python3 -m unittest discover -s tools -p test_build_upstream_runtime.py', rerun)
        self.assertIn('python3 tools/qualify_asr_omni_input.py', asr)
        self.assertIn('LITERT_GPU_SAFETY_SOURCE: asr-upstream', asr)
        self.assertIn('python3 -m unittest discover -s tools -p test_android_gpu_safety.py', asr)
        self.assertIn('pkg-config --exists openssl', asr)
        self.assertIn('tools/qualify_asr_untimed_overlap.py', asr)
        self.assertIn('--source-root asr-upstream --work-dir asr-qualification', asr)
        self.assertIn('--upstream-tag "$QUALIFICATION_UPSTREAM_TAG" --mutations', asr)
        self.assertNotIn('continue-on-error:', asr)

    def test_asr_job_tests_select_native_qualification(self) -> None:
        tests = set(re.findall(
            r"(?:tools/|-p\s+)[\x27\x22]?(test_\w+\.py)\b", job('asr-compatibility'),
        ))
        self.assertTrue({'test_build_upstream_runtime.py', 'test_android_gpu_safety.py'} <= tests)
        for name in sorted(tests):
            with self.subTest(test=name):
                self.assertEqual(select([f'tools/{name}'])['native'], 'true')

    def test_build_requires_windows_mmap_handle_mutations_before_bazel(self) -> None:
        build = job('build')
        checkout_name = '      - name: Check out pinned LiteRT MMapHandle sources\n'
        qualify_name = '      - name: Qualify Windows MMapHandle swap and leak fix\n'
        bazel_name = '      - name: Build exact upstream LiteRT-LM runtime\n'
        self.assertLess(build.index(checkout_name), build.index(qualify_name))
        self.assertLess(build.index(qualify_name), build.index(bazel_name))
        for name in (checkout_name, qualify_name):
            step = build.split(name, 1)[1].split('      - ', 1)[0]
            self.assertIn("if: matrix.platform == 'windows' && matrix.arch == 'x64'\n", step)
            self.assertNotIn('continue-on-error:', step)
            if name == checkout_name:
                self.assertIn('repository: google-ai-edge/LiteRT\n', step)
                self.assertIn(f'ref: {LITERT_REF}\n', step)
                self.assertIn('path: litert-mmap-upstream\n', step)
                self.assertIn('ml_drift_delegate/delegate/serialization_weight_cache\n', step)
                self.assertIn('persist-credentials: false\n', step)
            else:
                script = step.split('        run: |\n', 1)[1].replace('\\\n', '')
                self.assertEqual(script.split(), [
                    'python3', 'tools/qualify_windows_mmap_handle.py',
                    '--source-root', 'litert-mmap-upstream',
                    '--work-dir', 'mmap-handle-qualification', '--mutations',
                ])

    def test_text_lora_smoke_is_required_for_qualification(self) -> None:
        release = WORKFLOW_PATH.with_name('native_release.yml').read_text()
        step_name = '      - name: Verify text LoRA capability and session refusal\n'
        for workflow, job_name in ((WORKFLOW, 'qwen-inference'),
                                   (release, 'build-upstream-runtime')):
            with self.subTest(job=job_name):
                lane = job(job_name, workflow)
                self.assertNotIn('continue-on-error:', lane.split('    steps:', 1)[0])
                step = lane.split(step_name, 1)[1].split('      - ', 1)[0]
                self.assertIn('tools/litert_lm_text_lora_smoke.py', step)
                self.assertIn('--model qwen-smoke-assets/Qwen3-0.6B.litertlm', step)
                self.assertNotIn('continue-on-error:', step)
                self.assertNotIn('run_asr_smoke', step)
                if workflow == release:
                    for platform, arch in (('linux', 'x64'), ('windows', 'x64'),
                                           ('macos', 'arm64')):
                        self.assertIn(
                            f"(matrix.platform == '{platform}' && matrix.arch == '{arch}')",
                            step)
        package = job('package', release).split('    steps:', 1)[0]
        self.assertIn('needs: [preflight, build-upstream-runtime]', package)
        self.assertNotIn('always()', package)
        self.assertIn("needs.package.result == 'success'", job('publish', release))
        self.assertIn("needs.reuse-candidate.result == 'success'", job('publish', release))

    def test_usage_smoke_is_required_for_qualification(self) -> None:
        release = WORKFLOW_PATH.with_name('native_release.yml').read_text()
        for workflow, job_name, step_name in (
            (WORKFLOW, 'qwen-inference', 'Verify exact per-turn token usage'),
            (release, 'build-upstream-runtime', 'Verify text LoRA capability and session refusal'),
        ):
            with self.subTest(job=job_name):
                step = job(job_name, workflow).split(
                    f'      - name: {step_name}\n', 1)[1].split('      - ', 1)[0]
                self.assertIn('tools/litert_lm_usage_smoke.py', step)
                self.assertIn('--model qwen-smoke-assets/Qwen3-0.6B.litertlm', step)
                self.assertNotIn('continue-on-error:', step)
        build = job('build')
        self.assertEqual(build.count('tools/litert_lm_usage_smoke.py'), 2)
        self.assertEqual(build.count('--abi-only'), 4)

    def test_candidate_check_reports_every_unsuccessful_prerequisite(self) -> None:
        verify = job('verify')
        metadata, steps = verify.split('    steps:\n', 1)
        self.assertIn('Verify full-platform candidate', metadata)
        self.assertIn('needs: [preflight, scope, tokenizer-compatibility, asr-compatibility, build]', metadata)
        self.assertIn("    if: always() && needs.scope.outputs.native == 'true'\n", metadata)
        self.assertNotIn('continue-on-error:', verify)
        guard = steps.split('\n      - uses:', 1)[0]
        self.assertTrue(guard.startswith('      - name: Require successful qualification prerequisites\n'))
        self.assertIn('        shell: bash\n', guard)
        for env, dependency in (('PREFLIGHT', 'preflight'),
                                ('TOKENIZER', 'tokenizer-compatibility'),
                                ('ASR', 'asr-compatibility'),
                                ('BUILD', 'build')):
            self.assertIn(f'{env}_RESULT: ${{{{ needs.{dependency}.result }}}}', guard)
        script = textwrap.dedent(guard.split('        run: |\n', 1)[1])
        results = ('success', 'failure', 'cancelled', 'skipped')
        for states in itertools.product(results, repeat=4):
            with self.subTest(results=states):
                process = subprocess.run(
                    ['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', script],
                    env={**os.environ, **dict(zip(
                        ('PREFLIGHT_RESULT', 'TOKENIZER_RESULT', 'ASR_RESULT', 'BUILD_RESULT'), states))},
                    capture_output=True, text=True,
                )
                self.assertEqual(process.returncode == 0, states == ('success',) * 4)
        self.assertIn('    needs: [scope, verify]\n', job('qwen-inference'))


if __name__ == '__main__':
    unittest.main()
