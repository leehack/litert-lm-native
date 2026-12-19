"""Verbatim LiteRT-LM v0.21.0 WORKSPACE excerpts shared by the workspace patcher tests."""

from pathlib import Path

UPSTREAM_WORKSPACE = (
    Path(__file__).parent / "fixtures/litert_lm_v0210_workspace_excerpt.txt"
).read_text(encoding="utf-8")
