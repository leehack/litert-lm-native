# LiteRT-LM Native Release Protocol

Native release tags identify this repository's immutable artifact set. Upstream
source identity and native wrapper identity remain separate provenance fields.

## Release identities

| Purpose | Upstream identity | Native release tag | GitHub classification |
| --- | --- | --- | --- |
| Stable | exact upstream `vMAJOR.MINOR.PATCH` tag and commit | the same `vMAJOR.MINOR.PATCH` | release |
| Stable rebuild | same stable tag and exact commit, with qualified tag moves described below | `vMAJOR.MINOR.PATCH-N` | prerelease |
| Development | exact full upstream commit | `g` plus its first 12 hex characters | prerelease |
| Development rebuild | same exact full commit | `g<12hex>-N` | prerelease |
| Legacy stable rebuild | exact historical stable tag | `vMAJOR.MINOR.PATCH-native.N` | unchanged, read only |

`N` starts at 1 and increases numerically. Legacy `-native.N` releases count
in the same rebuild sequence. Because `v0.16.0-native.1` and
`v0.16.0-native.2` already exist, the next rebuild of that exact upstream line
would be `v0.16.0-3`. The workflow rejects `v0.16.0-1` and `v0.16.0-2` even
though those compact tag strings do not exist.

The development tag is deterministic but abbreviated for usability. The full
40-character upstream commit in `manifest.json` is authoritative. A
development input also names the latest stable `upstreamCompatibilityTag` whose
ABI and capability contract it is expected to satisfy. It does not claim that
the development commit has that stable tag.

## Runtime bytes and model evidence

A model smoke's library digest must identify the final packaged runtime. macOS
source builds normalize the dylib install name to `@rpath/libLiteRtLm.dylib`
during staging, before loading the library for the smoke. Apple packaging checks
the same identity and leaves an already-normalized dylib untouched. Any later
runtime byte change requires a fresh model smoke; never rewrite a recorded digest
to make older evidence match a different binary.

The macOS regression test compiles a real Mach-O dylib and runs the production
staging and packaging functions. It verifies successful strict manifest binding
and rejection after a post-smoke install-name change. This is packaging coverage;
its synthetic model fields are not real-model qualification evidence.

## Exact-input workflow

`.github/workflows/native_release.yml` accepts these independent identities:

- `release_tag`: immutable native artifact identity
- `upstream_tag`: exact stable upstream tag, or empty for development
- `upstream_commit`: exact 40-character upstream source commit
- `upstream_compatibility_tag`: stable ABI/capability baseline
- `native_commit`: exact 40-character commit containing the build and bridge
- `correlation_id`: caller-provided audit identifier shared with orchestration
- `publication_approval`: `prepare-only` or `publish`
- `candidate_source`: exact preparation run, attempt, artifact ID and digest
- `ios_gpu_device_evidence`: physical iOS GPU receipt bound to the prepared
  manifest and iOS arm64 runtime archive

The workflow checks that a stable tag resolves to the requested commit and that
the dispatched repository ref resolves exactly to `native_commit`, which must
also already be reachable from `main`. This binds the workflow definition and
the checked-out release tooling to the same source revision instead of silently
mixing a newer workflow with older scripts. It rejects tag or
release collisions, stable rollback, orphan rebuilds without the aligned base
and immediate lower same-line predecessor, reuse or decrease of a rebuild number,
legacy output forms, partial publication matrices, and publication without the
required real-model smoke evidence.

Source builds at the current ref use the v0.21.0 compatibility baseline.
`tools/fixtures/source_patches_v0200.json`, `source_patches_v0201.json` and
`source_patches_v0202.json` freeze each line's terminal carry inventory, from
`v0.20.0-2`, `v0.20.1-5` and `v0.20.2` respectively. Reproduce earlier builds and validate their
historical carry records at the native commit recorded in their manifest
and with that commit's release workflow.

Stable manual preflight applies the same consumability decision as upstream
detection before any of the eight platform builds start. A metadata-only tag at
an already packaged commit is rejected unless the requested native identity is
an explicitly ordered rebuild. Stable inputs must publish the official iOS and
macOS C-runtime XCFramework archives unless explicitly listed in
`SOURCE_ONLY_STABLE_TAGS`. Upstream v0.20.2 publishes CLI binaries and uses
source-built Apple runtimes in this repository. Its manifest declares
`officialUpstreamAssets: false` and omits the official-assets archive.
Upstream v0.21.0 publishes two Apple runtime archives, two CLI binaries and
`litert_lm_c_api-1.2.0.zip`, which contains C API headers and libraries for
seven targets, including `litert-lm.dll` and `litert-lm.lib` on Windows.
Its release requires and records all five
(`EXPECTED_OFFICIAL_RELEASE_ASSETS`).
Upstream v0.16.1 and unreviewed tags missing the required archives fail before
matrix allocation.

When an upstream stable tag moves, automated discovery rejects the candidate
with `upstream_tag_moved`. Published native releases keep their original tags,
assets, and source provenance. After full PR qualification of the new commit,
manual preflight admits an explicit ordered `vMAJOR.MINOR.PATCH-N` rebuild only
for an exact tag and old-to-new commit entry in `QUALIFIED_UPSTREAM_TAG_MOVES`.
The live tag must still resolve to the candidate commit. The workflow enforces
the tag's official-asset policy and the existing rebuild sequence.

`prepare-only` builds and uploads a 14-day release candidate without writing a
GitHub release. Leave `candidate_source` and `ios_gpu_device_evidence` empty for
preparation. For stable tags (`vMAJOR.MINOR.PATCH`) and stable rebuilds
(`vMAJOR.MINOR.PATCH-N`), prepare the candidate, qualify it on a physical iPhone,
then publish it with both inputs. One-shot publication is disabled for these
tags and remains available for development prereleases (`g<12hex>` and
`g<12hex>-N`). `publish` is an explicit manual boundary. The publish job
runs automatically after successful full qualification when a maintainer explicitly
dispatches `publication_approval=publish` on canonical repository `main`, with
`native_commit` equal to the dispatch SHA. This is the publication intent boundary;
there is no additional reviewer environment or PAT dependency. Other events,
repositories, refs, partial matrices, and disabled smokes cannot publish.
Only the isolated publication job receives `contents: write`; build jobs and
upstream code retain read permissions and no persisted checkout credentials.
Before any release mutation, trusted dispatch-SHA tools validate the candidate's
full manifest and all three CPU model smokes (Linux x64, Windows x64, macOS arm64),
and reconstruct its result against exact inputs, correlation ID and workflow run.
Failed-job retries may reuse a successful package artifact from an earlier attempt
of the same run; future attempts and cross-run artifacts fail closed. The job
shares a non-canceling repository-wide concurrency group with every other
publication job, so its final history recheck and all later mutations are
serialized across release tags. The job
rechecks provenance and history, creates a draft release, validates its assets
and downloaded manifest, and promotes the draft only after validation passes.
Draft state is deterministic: a retry may resume only a still-draft release
whose target commit, title, prerelease class, exact-input notes, and correlation
identity all match. The notes also bind the original GitHub workflow run ID, so
only a failed-job rerun of that exact run may replace partial assets; a new
dispatch cannot take over the draft even if its caller reuses the correlation
ID. The lightweight candidate tag must still target the exact native commit. A
matching retry removes partial draft assets and uploads the
candidate again. If draft promotion succeeded remotely but the client lost the
response, an exact retry revalidates the published release, tag target, complete
asset bytes, manifest, and stored transaction result, then exits without a
write. Any mismatch or unrelated published collision fails closed. Before
promotion, every GitHub asset name, uploaded state, byte size, and SHA-256 must
match the locally prepared candidate, and the release/tag identity is queried
and validated again after the final result upload. An
upload or validation failure therefore leaves a non-public draft that can be
safely retried without deleting or rewriting a published release.
Both paths emit `release-result.json`, which binds the caller correlation ID to
the exact workflow run, inputs, commits, validation counts, smoke targets, and
candidate identity. Published releases replace that record with the validated
draft release ID, URL, and GitHub SHA-256 digests before promotion.

Pull requests that change release tooling run the read-only
`.github/workflows/pr_release_qualification.yml` workflow. Its inputs are fixed
to the current compatible stable line; it checks out the exact pull-request
head, builds all eight platform targets, and requires pinned real-model evidence
on Linux x64, Windows x64, and macOS arm64. It contains no publication input,
write permission, release command, or call into the write-scoped publication
job.

The manually dispatched `.github/workflows/auto_upstream_release.yml` only detects a
consumable stable upstream candidate and uploads `preparation.json`. It has
read-only permissions and cannot dispatch the build or publish.

Cross-repository orchestration should resolve all commits first, dispatch this
workflow against a ref that resolves to `native_commit`, and use
`publication_approval=prepare-only`. A maintainer must separately approve a
publish dispatch. Publication never updates `llamadart` pins.

## Exact candidate promotion

Promote a successful `prepare-only` candidate by dispatching `native_release.yml`
on canonical `main` with the same release inputs and `publication_approval=publish`.
Promotion is required for stable releases and stable rebuilds. Supply this
`candidate_source` JSON object:

```json
{"runId": 123, "runAttempt": 1, "artifactId": 456, "digest": "sha256:<64 lowercase hex characters>"}
```

Read the ID and digest from GitHub's artifact metadata for the named preparation
run; never choose an artifact by name alone. The source must be a completed,
successful `workflow_dispatch` of this repository's `native_release.yml` on
`main`, at the exact same native commit as the publication dispatch. Its current
run attempt must equal the named attempt and its preparation receipt must bind
that attempt, native/upstream commits, compatibility/channel/release identity,
correlation ID, and `prepare-only` approval. The artifact must belong to that
source run, have the exact candidate name, match the explicit SHA-256, and remain
unexpired. Prepare a new candidate at the current `main` commit when an earlier
candidate is ineligible.

The read-only reuse job authenticates the complete GitHub artifact ZIP before
extraction, rejects traversal, duplicates, symlinks, special files, unexpected
entries and oversized archives, validates the full manifest and the three pinned
CPU model smokes, and records every original payload digest. Only a verified
candidate is passed to the existing isolated publisher. The publisher checks
source metadata again and verifies the entire payload inventory before any
mutation. The rebuild jobs are skipped during promotion. A failed promotion
stops publication.

For stable promotion, run the full `chat-litert-gpu` profile on a physical
DDP iPhone such as `iphone18pro-27-2`. Use the exact CI-built candidate and a
consumer build that admits its C API. All cases must pass, with at least 17
cases and zero failures, errors or cases left unrun. Local Xcode builds can
behave differently. The [v0.21.0 device evidence](v0210_device_evidence.md)
records the Apple10 fp16 regression that reproduced against the CI binary.

Supply `ios_gpu_device_evidence` as a JSON object with exactly these fields:

```json
{
  "device": "iphone18pro-27-2",
  "profile": "chat-litert-gpu",
  "passedCases": 17,
  "totalCases": 17,
  "sessionId": "session-1fb2e549-75e1-4ce7-8c31-0cb07f64ccce",
  "consumerCommit": "5e643e9bb3983ad064d6d901526f42e25ddc213f",
  "manifestSha256": "sha256:b51d83765273f23c0beb53649f0f94bebba1f7fab2086cb3a02c70816158f4c7",
  "iosArm64ArchiveSha256": "sha256:d5362e906cc3035ec40422826815141133ae75c0eff8eb7bd1d8e0704818e9d5"
}
```

Use the DDP `session-<lowercase UUID>` identifier alone. Keep credentials,
storage URLs and project IDs out of the receipt. Use the full lowercase consumer
commit and the lowercase SHA-256 digests of the candidate's `manifest.json` and
`release/litert-lm-native-runtime-ios-arm64-<tag>.tar.gz`. The manifest binds
the XCFrameworks and framework binaries. The runtime archive digest binds the
separately packaged iOS arm64 tarball. The workflow compares both digests
against the prepared files and GitHub's uploaded asset digests. Development
promotion accepts the same optional receipt and verifies it when supplied.
Leave both inputs empty for a one-shot development publish.

Release archives, manifest, checksums and model evidence remain byte-identical.
The published `release-result.json` retains its existing schema-1 fields and adds
`candidate.preparation` for this path: the source run/attempt/artifact/digest,
unchanged original preparation result, and original payload digests. Its top-level
workflow identifies the new publication run. When supplied, the physical iOS
GPU receipt is recorded in `validation.iosGpuDeviceEvidence`. Final uploaded
GitHub payload digests
must match the original candidate; only the publication receipt changes. Failed-job
retries preserve this evidence, and exact published retries remain read-only.
Another dispatch cannot take over a published release or a draft belonging to a
different publication run. Changing the tag, correlation, channel or native inputs
cannot rebind a prepared candidate.

The existing serialized history, collision, tag, rollback, draft, readback and
credential boundaries remain in force. This is workflow-level collision/replay
protection, separate from GitHub's optional release immutability setting. The
workflow does not enable that platform setting. Source and consumer PR review
remain required; it does not automatically update consumer pins.

After actual publication readback, a handoff summary and
`consumer-sync-preview.json` reference the exact published manifest and asset
digests, recorded CPU model/backend rows, original preparation and publication
runs, and a read-only consumer sync command. An attached receipt appears in
`iosGpuDeviceEvidence` and covers only its recorded iPhone and GPU profile.
Independent review, other affected devices and iOS 16.4 execution have separate
evidence requirements.

The summary records a snapshot of completed runner-job time for the exact
publication attempt. It labels the still-running publication job and never calls
that snapshot final wall time. Compare final GitHub run wall/runner-job time and
operator actions with the #63 v0.17.0-7 baseline after a comparable hosted release.
No before/after performance claim is made by local synthetic tests.

Local validation uses `python3 -m unittest discover -s tools -p 'test_*.py'`,
`python3 tests/test_release_tag_lifecycle.py` with Bash 4+, and `actionlint`.
Lifecycle fixtures exercise both publisher routes, failed promotion/resume,
read-only published recovery, and source/payload/expiry rejection before writes.
A hosted candidate-to-publication exercise and independent blocking QA are still
required before marking this release-policy change ready. Cache boundary changes,
Python readiness evidence (#940), device deadlines/retries, account reservations,
and provider collection/cleanup remain separately tracked by #63.

## Manifest contract

Schema 2 keeps the following sections distinct:

- `release`: native tag, channel, kind, rebuild number, and prerelease class
- `upstream`: repository, stable tag or null, exact commit, compatibility
  baseline, development identity, and any pinned prebuilt overrides
- `native`: repository and exact native build commit
- `abi`: upstream C boundary and bridge ABI versions
- `capabilities`: release-wide behavioral claims
- `platforms`: explicit platform/architecture entries and artifact paths
- `artifacts`: SHA-256 digest and provenance for every packaged file
- `realModelSmokes`: model, tokenizer, fixture, and runtime hashes; immutable
  source URLs/release asset; exact commits; ABI/backend; transcript expectation;
  platform; and passing transcript recorded by the release run

Schema 2 requires the exact package identity, all eight platform records, every
native artifact bound to one platform with digest and provenance, and complete
release/ABI/capability declarations. The owner-generated canonical fixture is
checked at `tools/fixtures/schema2_contract_manifest.json`.

New candidates derive `abi.streamProxyCallback` from the same compatibility
policy that selects the bridge compile mode: ABI 1 before LiteRT-LM 0.15,
ABI 2 for the 0.15+ opaque stream-chunk adapter. The C getter's selected branch
must agree with that declaration. This version is separate from the
finish-reason, allocation-failure, usage, ASR and upstream C API versions.

The published `v0.19.0` manifest incorrectly declared callback ABI 1 while its
runtime reports 2 ([#107](https://github.com/leehack/litert-lm-native/issues/107)).
Existing manifests, archives and tags remain immutable. The strict candidate
validator rejects that wrong declaration for newly prepared schema-2 candidates;
it is not a historical-artifact repair or a consumer migration. The regenerated
canonical contract fixture is synthetic, not a rewritten published manifest.
Before publishing corrected metadata, verify the actual callback getter against
the manifest across packaged platform runtimes and Apple framework slices, and
coordinate downstream sync fixtures and runtime probes separately. Python
metadata and captured build-command tests do not qualify packaged getter values.

Schema-2 releases up to `v0.18.0` carry a ninth `macos/x64` record and runtime
archive whose library cannot load
([#72](https://github.com/leehack/litert-lm-native/issues/72)). They remain
immutable; this tooling validates new candidates and rejects that record.

Schema 1 manifests and all existing archives remain valid for explicit legacy
consumption; they never require the schema-2-only `release-result.json` asset.
New releases emit schema 2 only. Consumers must not infer upstream
source, capability, platform support, or rebuild order from the release tag or
filename alone.

## Current upstream boundary

As of 2026-08-22, upstream `v0.16.1` and `v0.16.0` resolve to the same commit,
`924e79c91542761242244e4f1651851f822e4cbb`. The `v0.16.1` release publishes
only `litert_lm_main.macos_arm64`; it does not publish the required official C
runtime XCFramework assets. It is therefore not a new consumable native source
line. `v0.16.0-native.2` stayed the latest consumable native artifact until
`v0.17.0` was published on 2026-09-15 from upstream `v0.17.0`
(`e9fd8c53ff968071774206163027dd84bedfe925`), followed by rebuilds `v0.17.0-1`
through `v0.17.0-6` of the same upstream commit.

### Draft tags and interrupted publication

Creating a GitHub draft does not necessarily create its Git tag. Read-only
preflight and publication-history checks accept a genuine tag API 404 only for
one reconciled exact draft transaction. Published releases always require the
exact lightweight tag; permission, rate-limit, server, transport, malformed
response, wrong-target, and annotated-tag failures are not missing-tag evidence.

After full qualification, the serialized publication job reconciles the draft
again and verifies any existing partial assets against the retained candidate.
Only this writer may create a missing lightweight ref, using the create endpoint
and the exact native commit. It never updates, force-pushes, or deletes a ref.
A conflict or uncertain create response requires independent exact ref readback
and unchanged release identity and assets before any asset replacement. Later
promotion checks remain strict. An interrupted exact draft/ref is retained for
safe same-run recovery; no automatic tag rollback is attempted.

Release receipts use the canonical repository/tag URL derived from exact inputs.
GitHub can give drafts an ephemeral `untagged-...` URL even when the tag exists;
publishing changes that presentation URL without changing transaction identity.
The receipt still binds the exact release ID and complete asset digests.

A retry may also encounter the final validated receipt uploaded just before a
failed promotion. This receipt is accepted only with the complete byte-exact
candidate, its recorded GitHub digest, and a reconstructed exact same-run result
from a prior or current attempt. Foreign receipts and mismatched partial assets
fail before any deletion or upload.

Merging a lifecycle fix does not change code pinned to an existing failed run.
A draft remains bound to its original workflow run, native commit, upstream
identity, and correlation ID. Recovery of a transaction created by older code
requires a separate explicit decision about bounded continuation or retirement
before a new qualified transaction. Never adopt or relabel its retained candidate
as a new run or native commit.

Run the maintained stateful workflow suite with
`python3 tests/test_release_tag_lifecycle.py`. It requires Bash 4 or newer;
set `LIFECYCLE_BASH=/path/to/bash` when the default shell binary is older.
The `Publication lifecycle` Ubuntu CI job runs this suite separately from the
macOS `tools/` unit-test discovery. It uses a local fake GitHub service and
never dispatches or mutates a real release.


### ASR smoke asset downloads

The three immutable Moonshine smoke assets keep their pinned source URLs and
SHA-256 values. Each uncached asset download has at most three attempts, a
30-second socket timeout, and a 300-second elapsed budget. The elapsed budget
includes process startup, DNS, connection/redirect/header handling, body reads,
backoff and checksum verification. A supervised worker writes only temporary
staging files; timeout kills and waits for that worker, and only the parent may
atomically replace the cached asset after verified success within the budget.

HTTP 429, 500, 502, 503, 504 and transport failures may retry. Permanent HTTP
errors and checksum mismatches fail immediately. Retry-After accepts bounded
seconds or HTTP dates, caps waits at 30 seconds, and never extends the remaining
budget; malformed, negative or oversized values use bounded exponential backoff.
Errors identify the asset and failure class without remote URLs or raw exception
text. Failed transfers remove temporary files and leave an existing cache file
unchanged; every cache hit still requires its exact checksum, so an existing
corrupt file is never treated as verified.

Other shared-downloader consumers retain their existing in-process timeout
behavior unless they explicitly request the elapsed budget. Shared retries now
reject permanent HTTP failures immediately and use safe diagnostics. The tests in
`tools/test_download_utils.py` use a local HTTP server and the real worker path,
including 429 recovery, truncated/stalled/trickling responses, redirects, header
bounds, checksum rejection, cache preservation and worker cleanup.

### Exact draft readback

The publisher captures the positive numeric ID returned by its single draft
creation request, then verifies that exact ID through tag reconciliation and
promotion. A delayed listing may omit that ID, but visible conflicting releases
still fail closed. Exact-ID reads retry only genuine HTTP 404 responses: at most
three requests, 10 seconds per request, one- then two-second backoff, and a
30-second elapsed budget. Late success, malformed responses, authentication and
server errors fail closed. Creation is never blindly retried after an uncertain
outcome. Existing drafts must retain the exact transaction identity.

Stage messages distinguish preparation, tag reconciliation, asset upload and
promotion. The GitHub CLI upload and edit commands retain their own tag lookup;
this repair does not promise retries for those mutating commands. A merged
workflow cannot replace the source pinned by an older run, and no old candidate
may be relabeled or adopted into a different transaction.
