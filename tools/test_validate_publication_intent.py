from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from release_result import build_result
import test_release_result
from test_device_evidence import receipt
from test_release_result import NATIVE, UPSTREAM
from validate_publication_intent import validate_candidate, validate_context


class PublicationIntentTest(unittest.TestCase):
    def setUp(self):
        self.env = dict(
            GITHUB_EVENT_NAME="workflow_dispatch",
            GITHUB_REPOSITORY="leehack/litert-lm-native",
            GITHUB_REF="refs/heads/main",
            GITHUB_SHA=NATIVE,
            NATIVE_COMMIT=NATIVE,
            PUBLICATION_APPROVAL="publish",
            TARGET_PLATFORM="all",
            TARGET_ARCH="all",
            RUN_ASR_SMOKE="true",
            GITHUB_RUN_ID="42",
            GITHUB_RUN_ATTEMPT="2",
            CORRELATION_ID="release-42",
            RELEASE_TAG=f"g{UPSTREAM[:12]}",
            UPSTREAM_TAG="",
            UPSTREAM_COMMIT=UPSTREAM,
            COMPATIBILITY_TAG="v0.16.0",
        )
        self.manifest = test_release_result.ReleaseResultTest().manifest()
        self.manifest["upstream"]["tag"] = None
        self.manifest["release"]["tag"] = self.env["RELEASE_TAG"]
        self.result = build_result(
            manifest=self.manifest,
            correlation_id="release-42",
            repository=self.env["GITHUB_REPOSITORY"],
            run_id=42,
            run_attempt=1,
            run_url="https://github.com/leehack/litert-lm-native/actions/runs/42",
            approval="publish",
            outcome="prepared",
            release_tag=self.env["RELEASE_TAG"],
            upstream_tag=None,
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact=f"release-candidate-{self.env['RELEASE_TAG']}-release-42",
        )

    def test_same_run_failed_job_retry_and_current_attempt(self):
        validate_candidate(self.result, self.manifest, self.env)
        self.result["workflow"]["runAttempt"] = 2
        validate_candidate(self.result, self.manifest, self.env)

    def test_untrusted_or_partial_context_rejected(self):
        for key, value in self.env.items():
            if key not in {
                "GITHUB_EVENT_NAME",
                "GITHUB_REPOSITORY",
                "GITHUB_REF",
                "GITHUB_SHA",
                "NATIVE_COMMIT",
                "PUBLICATION_APPROVAL",
                "TARGET_PLATFORM",
                "TARGET_ARCH",
                "RUN_ASR_SMOKE",
            }:
                continue
            for bad in ("", "untrusted"):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    validate_context({**self.env, key: bad})

    def test_every_result_field_is_bound(self):
        for section, values in self.result.items():
            if isinstance(values, dict):
                for key in values:
                    altered = copy.deepcopy(self.result)
                    altered[section][key] = "skew"
                    with self.subTest(section=section, key=key), self.assertRaises(
                        ValueError
                    ):
                        validate_candidate(altered, self.manifest, self.env)
            else:
                altered = copy.deepcopy(self.result)
                altered[section] = "skew"
                with self.subTest(section=section), self.assertRaises(ValueError):
                    validate_candidate(altered, self.manifest, self.env)

    def test_future_attempt_cross_run_and_prepare_only_rejected(self):
        for section, key, value in (
            ("workflow", "runAttempt", 3),
            ("workflow", "runAttempt", True),
            ("workflow", "runId", 41),
            ("request", "publicationApproval", "prepare-only"),
        ):
            altered = copy.deepcopy(self.result)
            altered[section][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_candidate(altered, self.manifest, self.env)

    def test_cli_runs_validation_and_rejects_skew(self):
        script = Path(__file__).with_name("validate_publication_intent.py")
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / "candidate"
            candidate.mkdir()
            (candidate / "manifest.json").write_text(json.dumps(self.manifest))
            (candidate / "release-result.json").write_text(json.dumps(self.result))
            for run_id, expected in (("42", 0), ("99", 1)):
                result = subprocess.run(
                    [sys.executable, str(script)],
                    cwd=directory,
                    env={**os.environ, **self.env, "GITHUB_RUN_ID": run_id},
                    capture_output=True,
                )
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_stable_and_rebuild_require_promotion_and_passing_evidence(self):
        for tag in ("v0.16.0", "v0.16.0-3"):
            valid = dict(
                self.env,
                RELEASE_TAG=tag,
                UPSTREAM_TAG="v0.16.0",
                CANDIDATE_SOURCE="source",
                IOS_GPU_DEVICE_EVIDENCE=json.dumps(receipt()),
            )
            validate_context(valid)
            for overrides in (
                {"CANDIDATE_SOURCE": ""},
                {"IOS_GPU_DEVICE_EVIDENCE": ""},
                {"IOS_GPU_DEVICE_EVIDENCE": "invalid"},
                {"IOS_GPU_DEVICE_EVIDENCE": json.dumps(dict(receipt(), passedCases=1))},
                {"UPSTREAM_TAG": ""},
            ):
                with (
                    self.subTest(tag=tag, overrides=overrides),
                    self.assertRaises(ValueError),
                ):
                    validate_context({**valid, **overrides})
        with self.assertRaises(ValueError):
            validate_context(dict(self.env, UPSTREAM_TAG="v0.16.0"))

    def test_production_callsites_fail_closed_before_writes(self):
        source = (
            Path(__file__).parents[1] / ".github/workflows/native_release.yml"
        ).read_text()
        publish = source.split("  publish:\n", 1)[1]
        # Evaluate the actual job expression across failure/skipped combinations.
        from itertools import product
        from types import SimpleNamespace as NS

        def job_condition(block):
            from itertools import takewhile

            first, *rest = block.split("    if:", 1)[1].splitlines()
            condition = first.strip()
            if condition == ">-":
                condition = "\n".join(
                    takewhile(lambda line: line.startswith("      "), rest)
                )
            expression = (
                " ".join(condition.split()).replace("&&", " and ").replace("||", " or ")
            )
            for job in ("runtime-matrix", "build-upstream-runtime", "reuse-candidate"):
                expression = expression.replace(
                    f"needs.{job}", f"needs.{job.replace('-', '_')}"
                )
            return compile(expression, "<workflow job condition>", "eval")

        publish_condition = job_condition(publish)
        matrix_condition = job_condition(source.split("  runtime-matrix:\n", 1)[1])
        github = NS(
            event_name="workflow_dispatch",
            repository="leehack/litert-lm-native",
            ref="refs/heads/main",
            sha="head",
        )
        jobs = (
            "preflight",
            "runtime_matrix",
            "build_upstream_runtime",
            "package",
            "reuse_candidate",
        )
        for channel, promotion in product(("stable", "development"), (False, True)):
            inputs = NS(
                native_commit="head",
                publication_approval="publish",
                candidate_source="source" if promotion else "",
            )
            for approval in ("prepare-only", "publish"):
                inputs.publication_approval = approval
                needs = NS(preflight=NS(outputs=NS(channel=channel)))
                self.assertEqual(
                    eval(matrix_condition, {}, dict(inputs=inputs, needs=needs)),
                    not promotion
                    and (approval == "prepare-only" or channel == "development"),
                    (channel, promotion, approval),
                )
            for results in product(
                ("success", "skipped", "failure", "cancelled"), repeat=5
            ):
                needs = NS(
                    **{job: NS(result=result) for job, result in zip(jobs, results)}
                )
                needs.preflight.outputs = NS(channel=channel)
                actual = eval(
                    publish_condition,
                    {},
                    dict(
                        github=github, inputs=inputs, always=lambda: True, needs=needs
                    ),
                )
                expected = (
                    promotion
                    and results
                    == ("success", "skipped", "skipped", "skipped", "success")
                    or not promotion
                    and channel == "development"
                    and results
                    == ("success", "success", "success", "success", "skipped")
                )
                self.assertEqual(actual, expected, (channel, promotion, results))
        preflight = source.split("  preflight:\n", 1)[1].split(
            "  reuse-candidate:\n", 1
        )[0]
        self.assertIn("python3 tools/device_evidence.py --check-policy", preflight)
        self.assertEqual(
            publish.count('--ios-gpu-device-evidence "$IOS_GPU_DEVICE_EVIDENCE"'), 2
        )
        self.assertEqual(publish.count('"${device_evidence_args[@]}"'), 3)
        for required in (
            "github.event_name == 'workflow_dispatch'",
            "github.repository == 'leehack/litert-lm-native'",
            "github.ref == 'refs/heads/main'",
            "github.sha == inputs.native_commit",
            "inputs.publication_approval == 'publish'",
            "ref: ${{ github.sha }}",
            "persist-credentials: false",
        ):
            self.assertIn(required, publish)
        for job in (
            "preflight",
            "runtime-matrix",
            "build-upstream-runtime",
            "package",
            "reuse-candidate",
        ):
            self.assertIn(f"needs.{job}.result == 'success'", publish)
        self.assertNotIn("environment:", publish)
        self.assertEqual(source.count("contents: write"), 1)
        self.assertLess(
            publish.index("python3 tools/validate_publication_intent.py"),
            publish.index("python3 tools/reconcile_release_tag.py --mode prepare"),
        )
        self.assertLess(
            publish.index("candidate/manifest.json"),
            publish.index("python3 tools/reconcile_release_tag.py --mode prepare"),
        )
        self.assertIn("--candidate-dir candidate", publish)
        self.assertIn("python3 tools/publication_state.py", publish)


if __name__ == "__main__":
    unittest.main()
