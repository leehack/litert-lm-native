"""Verbatim LiteRT-LM v0.21.0 WORKSPACE excerpts shared by the workspace patcher tests."""

from pathlib import Path

UPSTREAM_WORKSPACE = (
    Path(__file__).parent / "fixtures/litert_lm_v0210_workspace_excerpt.txt"
).read_text(encoding="utf-8")

ML_DRIFT_SHA_LINE = "    sha256 = ML_DRIFT_SHA256,\n"
ML_DRIFT_PATCH_DECLARATION = (
    '    patch_args = ["-p1"],\n'
    '    patches = ["@//bridge:ml_drift_weights_description_init_v021.patch"],\n'
)
