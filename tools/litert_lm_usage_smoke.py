#!/usr/bin/env python3
"""Real-model check of the per-turn token usage bridge ABI (#91).

With greedy sampling, a natural turn's completion count N must reproduce as a
natural stop at a cap of N + 1 and as a cutoff at a cap of N, and its prompt
count must equal the tokenized rendered turn plus the session's start token. Streaming, blocking, cancelled
and failed sends are checked against those counts. With --abi-only it only
checks the usage ABI version and struct size a built runtime reports.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from litert_lm_c_api import CApi
from source_patch_utils import active_source_carries

COUNT_PROMPT = "Count from 1 to 20, separated by commas. Output only the numbers."
STORY_PROMPT = "Write a very long story about a lighthouse keeper."
TURN_TIMEOUT_SECONDS = 600
FINISH_REASONS = {0: "unknown", 1: "stop", 2: "length", 3: "context_exhausted",
                  4: "cancelled", 5: "error"}
_SAMPLER_TOP_P = 2
FLAG_AVAILABLE = 1

DartCallback = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p
)


class NativeUsage(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("prompt_tokens", ctypes.c_int64),
        ("completion_tokens", ctypes.c_int64),
        ("cached_prompt_tokens", ctypes.c_int64),
    ]


@dataclass(frozen=True)
class Usage:
    status: int
    flags: int
    prompt: int
    completion: int
    cached: int

    @property
    def available(self) -> bool:
        return self.status == 1 and self.flags == FLAG_AVAILABLE and self.cached == -1

    @property
    def unavailable(self) -> bool:
        return (self.status, self.flags, self.prompt, self.completion,
                self.cached) == (0, 0, -1, -1, -1)


@dataclass(frozen=True)
class Turn:
    finish_reason: str
    usage: Usage
    conversation_usage: Usage
    text: str
    errors: tuple[str, ...]


def expected_usage_abi_version(upstream_tag: str) -> int:
    return 1 if upstream_tag in {"v0.20.1", "v0.20.2"} or active_source_carries(upstream_tag) else 0


def bind(library_path: Path) -> CApi:
    api = CApi(library_path)
    usage_pointer = ctypes.POINTER(NativeUsage)
    signatures = {
        "litert_lm_native_usage_abi_version": (ctypes.c_int32, []),
        "litert_lm_native_usage_struct_size": (ctypes.c_uint32, []),
        "stream_proxy_get_usage": (ctypes.c_int32, [ctypes.c_void_p, usage_pointer]),
        "litert_lm_native_conversation_get_last_usage": (
            ctypes.c_int32, [ctypes.c_void_p, usage_pointer]),
        "stream_proxy_get_finish_reason": (ctypes.c_int32, [ctypes.c_void_p]),
        "stream_proxy_has_allocation_failure": (ctypes.c_int32, [ctypes.c_void_p]),
        "stream_proxy_create": (
            ctypes.c_void_p,
            [DartCallback, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
        ),
        "stream_proxy_delete": (None, [ctypes.c_void_p]),
        "stream_proxy_free_string": (None, [ctypes.c_void_p]),
        "litert_lm_conversation_send_message_stream": (
            ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
             ctypes.c_void_p, ctypes.c_void_p],
        ),
        "litert_lm_conversation_send_message": (
            ctypes.c_int,
            [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
             ctypes.POINTER(ctypes.c_void_p)],
        ),
        "litert_lm_json_response_get_string": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]),
        "litert_lm_json_response_delete": (None, [ctypes.c_void_p]),
        "litert_lm_conversation_render_message_to_string": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p,
                           ctypes.POINTER(ctypes.c_char_p)]),
        "litert_lm_engine_tokenize": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p,
                           ctypes.POINTER(ctypes.c_void_p)]),
        "litert_lm_tokenize_result_get_num_tokens": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]),
        "litert_lm_tokenize_result_delete": (None, [ctypes.c_void_p]),
        "litert_lm_engine_get_start_token": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]),
        "litert_lm_token_union_get_type": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]),
        "litert_lm_token_union_get_string": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]),
        "litert_lm_token_union_get_ids": (
            ctypes.c_int, [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_int)),
                           ctypes.POINTER(ctypes.c_size_t)]),
        "litert_lm_token_union_delete": (None, [ctypes.c_void_p]),
    }
    for name, (restype, argtypes) in signatures.items():
        function = getattr(api.library, name)
        function.restype = restype
        function.argtypes = argtypes
    return api


def read_usage(getter, handle) -> Usage:
    usage = NativeUsage(struct_size=ctypes.sizeof(NativeUsage))
    status = getter(handle, ctypes.byref(usage))
    return Usage(status, usage.flags, usage.prompt_tokens, usage.completion_tokens,
                 usage.cached_prompt_tokens)


def message_json(prompt: str) -> bytes:
    return json.dumps({
        "role": "user", "content": [{"type": "text", "text": prompt}],
    }).encode("utf-8")


class Conversation:
    def __init__(self, api: CApi, engine: int) -> None:
        self.api = api
        self.engine = engine
        library = api.library
        sampler = api.sampler_params_create(_SAMPLER_TOP_P, top_k=1, top_p=0.95)
        try:
            config = api.conversation_config_create(sampler)
        finally:
            library.litert_lm_sampler_params_delete(sampler)
        try:
            self.handle = api.conversation_create(engine, config)
        finally:
            library.litert_lm_conversation_config_delete(config)

    def __enter__(self) -> "Conversation":
        return self

    def __exit__(self, *_exc) -> None:
        self.api.library.litert_lm_conversation_delete(self.handle)

    def last_usage(self) -> Usage:
        return read_usage(self.api.library.litert_lm_native_conversation_get_last_usage,
                          self.handle)

    def first_turn_prompt_tokens(self, prompt: str) -> int:
        """Tokens a fresh conversation's first turn prefills for `prompt`."""
        library = self.api.library
        text = ctypes.c_char_p()
        self.api._check(library.litert_lm_conversation_render_message_to_string(
            self.handle, message_json(prompt), ctypes.byref(text)),
            "litert_lm_conversation_render_message_to_string")
        result = ctypes.c_void_p()
        self.api._check(library.litert_lm_engine_tokenize(
            self.engine, text.value, ctypes.byref(result)), "litert_lm_engine_tokenize")
        try:
            count = ctypes.c_size_t()
            self.api._check(library.litert_lm_tokenize_result_get_num_tokens(
                result, ctypes.byref(count)), "litert_lm_tokenize_result_get_num_tokens")
        finally:
            library.litert_lm_tokenize_result_delete(result)
        # The session prefills the model's start token before a first turn.
        return count.value + (1 if self.has_start_token() else 0)

    def has_start_token(self) -> bool:
        library = self.api.library
        token = ctypes.c_void_p()
        if library.litert_lm_engine_get_start_token(self.engine, ctypes.byref(token)) != 0:
            return False
        try:
            kind = ctypes.c_int()
            self.api._check(library.litert_lm_token_union_get_type(token, ctypes.byref(kind)),
                            "litert_lm_token_union_get_type")
            if kind.value == 0:
                text = ctypes.c_char_p()
                self.api._check(library.litert_lm_token_union_get_string(
                    token, ctypes.byref(text)), "litert_lm_token_union_get_string")
                return bool(text.value)
            ids = ctypes.POINTER(ctypes.c_int)()
            count = ctypes.c_size_t()
            self.api._check(library.litert_lm_token_union_get_ids(
                token, ctypes.byref(ids), ctypes.byref(count)), "litert_lm_token_union_get_ids")
            return count.value > 0 and ids[0] >= 0
        finally:
            library.litert_lm_token_union_delete(token)

    def stream(self, prompt: str, max_output_tokens: int, *,
               cancel_after_first_chunk: bool = False) -> Turn:
        library = self.api.library
        first_chunk = threading.Event()
        finished = threading.Event()
        chunks: list[str] = []
        errors: list[str] = []
        in_callback: list[Usage] = []
        proxy_box: list[int] = []

        def take(pointer: int | None) -> str | None:
            if not pointer:
                return None
            value = ctypes.string_at(pointer).decode("utf-8", errors="replace")
            library.stream_proxy_free_string(pointer)
            return value

        def on_chunk(_data, chunk, is_final, error) -> None:
            text = take(chunk)
            message = take(error)
            if text is not None:
                chunks.append(text)
                first_chunk.set()
            if message is not None:
                errors.append(message)
            if is_final:
                in_callback.append(read_usage(library.stream_proxy_get_usage, proxy_box[0]))
                finished.set()

        callback = DartCallback(on_chunk)
        upstream_callback = ctypes.c_void_p()
        proxy = library.stream_proxy_create(callback, None, ctypes.byref(upstream_callback))
        optional_args = self.api.conversation_optional_args_create(max_output_tokens)
        try:
            if not proxy or not upstream_callback.value:
                raise RuntimeError("stream_proxy_create failed")
            proxy_box.append(proxy)
            status = library.litert_lm_conversation_send_message_stream(
                self.handle, message_json(prompt), None, optional_args,
                upstream_callback, proxy)
            if status != 0:
                raise RuntimeError(f"send_message_stream returned {status}")
            if cancel_after_first_chunk:
                if not first_chunk.wait(TURN_TIMEOUT_SECONDS):
                    raise RuntimeError("no chunk to cancel after")
                self.api.conversation_cancel_process(self.handle)
            if not finished.wait(TURN_TIMEOUT_SECONDS):
                raise RuntimeError("no final callback")
            if library.stream_proxy_has_allocation_failure(proxy) != 0:
                raise RuntimeError("callback copy allocation failed")
            usage = read_usage(library.stream_proxy_get_usage, proxy)
            if in_callback != [usage]:
                raise RuntimeError(f"usage read in the final callback {in_callback} "
                                   f"differs from usage after it {usage}")
            reason = library.stream_proxy_get_finish_reason(proxy)
        finally:
            library.litert_lm_conversation_optional_args_delete(optional_args)
            if proxy:
                library.stream_proxy_delete(proxy)
        return Turn(FINISH_REASONS.get(reason, f"invalid({reason})"), usage,
                    self.last_usage(), "".join(chunks), tuple(errors))

    def send(self, message: bytes, max_output_tokens: int) -> tuple[int, Usage]:
        library = self.api.library
        optional_args = self.api.conversation_optional_args_create(max_output_tokens)
        response = ctypes.c_void_p()
        try:
            status = library.litert_lm_conversation_send_message(
                self.handle, message, None, optional_args, ctypes.byref(response))
        finally:
            library.litert_lm_conversation_optional_args_delete(optional_args)
            if response.value:
                library.litert_lm_json_response_delete(response)
        return status, self.last_usage()


def qualify(api: CApi, engine: int) -> tuple[dict[str, object], list[str]]:
    failures: list[str] = []
    record: dict[str, object] = {}

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    with Conversation(api, engine) as conversation:
        expected_prompt = conversation.first_turn_prompt_tokens(COUNT_PROMPT)
        natural = conversation.stream(COUNT_PROMPT, 1024)
    record["natural"] = asdict(natural)
    record["firstTurnPromptTokens"] = expected_prompt
    check(natural.finish_reason == "stop", f"natural: finish {natural.finish_reason}")
    check(natural.usage.available, f"natural: usage unavailable {natural.usage}")
    check(natural.conversation_usage == natural.usage,
          f"natural: conversation usage {natural.conversation_usage} != {natural.usage}")
    check(natural.usage.prompt == expected_prompt,
          f"natural: prompt {natural.usage.prompt} != first turn {expected_prompt}")
    completion = natural.usage.completion
    check(completion > 1, f"natural: completion {completion}")
    if failures:
        return record, failures

    for name, cap, reason in (("exact-cap natural stop", completion + 1, "stop"),
                              ("cutoff at cap", completion, "length"),
                              ("small cap", 3, "length")):
        with Conversation(api, engine) as conversation:
            turn = conversation.stream(COUNT_PROMPT, cap)
        record[name] = asdict(turn)
        expected = completion if cap >= completion else cap
        check(turn.finish_reason == reason, f"{name}: finish {turn.finish_reason}")
        check(turn.usage.available and turn.usage.prompt == expected_prompt
              and turn.usage.completion == expected,
              f"{name}: usage {turn.usage}, expected ({expected_prompt}, {expected})")
        if cap >= completion:
            check(turn.text == natural.text, f"{name}: greedy text diverged")

    with Conversation(api, engine) as conversation:
        status, blocking = conversation.send(message_json(COUNT_PROMPT), 1024)
        record["blocking"] = asdict(blocking)
        check(status == 0 and blocking == natural.usage,
              f"blocking: status {status}, usage {blocking} != {natural.usage}")
        status, failed = conversation.send(b"{not json", 1024)
        record["invalid message"] = asdict(failed)
        check(status != 0 and failed.unavailable,
              f"invalid message: status {status}, usage {failed}")

    with Conversation(api, engine) as conversation:
        story_prompt = conversation.first_turn_prompt_tokens(STORY_PROMPT)
        cancelled = conversation.stream(STORY_PROMPT, 4096, cancel_after_first_chunk=True)
    record["cancelled"] = asdict(cancelled)
    check(cancelled.finish_reason == "cancelled",
          f"cancelled: finish {cancelled.finish_reason}")
    check(cancelled.usage.available and cancelled.usage.prompt == story_prompt
          and 1 <= cancelled.usage.completion < 4096,
          f"cancelled: usage {cancelled.usage}, prompt {story_prompt}")
    check(cancelled.conversation_usage == cancelled.usage,
          f"cancelled: conversation usage {cancelled.conversation_usage}")
    return record, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--backend", default="cpu")
    parser.add_argument("--abi-only", action="store_true")
    parser.add_argument("--upstream-tag",
                        help="Compatibility tag whose usage ABI --abi-only expects.")
    args = parser.parse_args()
    if args.abi_only != bool(args.upstream_tag):
        parser.error("--abi-only and --upstream-tag go together")
    if not args.abi_only and args.model is None:
        parser.error("--model is required unless --abi-only is set")

    try:
        api = bind(args.library.resolve())
    except AttributeError as error:
        print(f"{error}; this runtime does not report usage", file=sys.stderr)
        return 1
    library = api.library
    version = library.litert_lm_native_usage_abi_version()
    size = library.litert_lm_native_usage_struct_size()
    expected = expected_usage_abi_version(args.upstream_tag) if args.abi_only else 1
    print(f"litert_lm_native_usage_abi_version() = {version}; expected {expected}")
    print(f"litert_lm_native_usage_struct_size() = {size}; expected "
          f"{ctypes.sizeof(NativeUsage)}")
    if version != expected or size != ctypes.sizeof(NativeUsage):
        return 1
    if args.abi_only:
        return 0

    # Windows keeps the XNNPACK weight cache open until the process exits.
    with tempfile.TemporaryDirectory(prefix="litert-lm-usage-",
                                     ignore_cleanup_errors=True) as cache:
        settings = api.engine_settings_create(str(args.model.resolve()), args.backend)
        engine = None
        try:
            api.engine_settings_set_cache_dir(settings, cache)
            engine = api.engine_create(settings)
            record, failures = qualify(api, engine)
        finally:
            if engine:
                library.litert_lm_engine_delete(engine)
            library.litert_lm_engine_settings_delete(settings)

    print(json.dumps(record, indent=2))
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
