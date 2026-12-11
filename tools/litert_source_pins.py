"""Pinned LiteRT sources used by LiteRT-LM v0.20.2."""

from pathlib import Path

LITERT_REF = "28e1e805d5abc7ecd1951f8cf0fbde739cd6f709"
LITERT_ARCHIVE_SHA256 = "1d82af88d24446bd78e672846738f210415ee07e61e1e5d4ba826f2ad07f14ca"
UPSTREAM_LITERT_PATCH = Path("third_party/litert/litert.patch")
UPSTREAM_LITERT_PATCH_SHA256 = "a6a85173e01d32f42bd342901702bdee986811d6ffcb927335fa14c0a44faa60"
NORMALIZED_LITERT_PATCH_SHA256 = "559adf987ad52266a0180e378a080cbe7010bdee7a0f3a3d60665971cab3403c"
LITERT_UPSTREAM_POSTIMAGES = {
    "ml_drift_delegate/delegate/composite/fused_sdpa_cache_update_kernel.cc": "969dc36b095d9ef01ce56fdce68557bf3dca8a62237b7d4d44d7f7646faf877c",
    "ml_drift_delegate/delegate/gpu_backend_vulkan.cc": "165bdffafdc139cc6e6eae9324617fdde81ebbc760d6a83e52fb99bdc949dbc2",
    "ml_drift_delegate/delegate/gpu_backend_vulkan.h": "09a62a53a8efc6c4c4a24aa610f0b422a0fd95f22ab294fb0361dc99441e420d",
    "ml_drift_delegate/delegate/gpu_backend_webgpu.cc": "11ea2264f445a4a40113e2be58f1d56e177ab0ca6669f22b53f74f046bd22ad1",
    "ml_drift_delegate/delegate/gpu_backend_webgpu.h": "48623b85cbd8b515f3fb6b5578e5cd3af63137733d191a02f61309735e9735ab",
}
