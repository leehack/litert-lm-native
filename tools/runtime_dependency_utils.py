from __future__ import annotations

import re
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

ELF_MAGIC = b"\x7fELF"
PT_LOAD = 1
PT_DYNAMIC = 2
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_NOTE = 7
SHT_DYNSYM = 11
SHT_GNU_VERNEED = 0x6FFFFFFE
NT_ANDROID_TYPE_IDENT = 1
SHN_UNDEF = 0
STB_LOCAL = 0
STB_GLOBAL = 1
STB_WEAK = 2
STB_GNU_UNIQUE = 10
STT_FUNC = 2
DT_NULL = 0
DT_NEEDED = 1
DT_STRTAB = 5
DT_STRSZ = 10
DT_FLAGS_1 = 0x6FFFFFFB
DF_1_GLOBAL = 0x2

ANDROID_SYSTEM_LIBRARIES = {
    "libandroid.so",
    "libdl.so",
    "libEGL.so",
    "libGLESv2.so",
    "libGLESv3.so",
    "libjnigraphics.so",
    "liblog.so",
    "libm.so",
    "libOpenSLES.so",
    "libz.so",
    "libc.so",
}

LINUX_SYSTEM_PATTERNS = [
    re.compile(r"^ld-linux.*\.so(?:\.\d+)*$"),
    re.compile(r"^libc\.so(?:\.\d+)*$"),
    re.compile(r"^libdl\.so(?:\.\d+)*$"),
    re.compile(r"^libgcc_s\.so(?:\.\d+)*$"),
    re.compile(r"^libm\.so(?:\.\d+)*$"),
    re.compile(r"^libpthread\.so(?:\.\d+)*$"),
    re.compile(r"^librt\.so(?:\.\d+)*$"),
    re.compile(r"^libstdc\+\+\.so(?:\.\d+)*$"),
]


def is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as file:
            return file.read(4) == ELF_MAGIC
    except OSError:
        return False


def elf_needed_libraries(path: Path) -> list[str]:
    data = path.read_bytes()
    if len(data) < 64 or not data.startswith(ELF_MAGIC):
        return []
    if data[4] != 2:
        raise ValueError(f"{path} is not a 64-bit ELF file")
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        raise ValueError(f"{path} has an unknown ELF endianness")

    header = struct.unpack_from(endian + "16sHHIQQQIHHHHHH", data, 0)
    program_header_offset = header[5]
    program_header_size = header[9]
    program_header_count = header[10]
    loads: list[tuple[int, int, int, int]] = []
    dynamic: tuple[int, int] | None = None

    for index in range(program_header_count):
        offset = program_header_offset + index * program_header_size
        fields = struct.unpack_from(endian + "IIQQQQQQ", data, offset)
        segment_type = fields[0]
        segment_offset = fields[2]
        virtual_address = fields[3]
        file_size = fields[5]
        memory_size = fields[6]
        if segment_type == PT_LOAD:
            loads.append((virtual_address, memory_size, segment_offset, file_size))
        elif segment_type == PT_DYNAMIC:
            dynamic = (segment_offset, file_size)

    if dynamic is None:
        return []

    dynamic_offset, dynamic_size = dynamic
    strtab_address: int | None = None
    strtab_size: int | None = None
    needed_offsets: list[int] = []
    for offset in range(dynamic_offset, dynamic_offset + dynamic_size, 16):
        tag, value = struct.unpack_from(endian + "qQ", data, offset)
        if tag == DT_NULL:
            break
        if tag == DT_NEEDED:
            needed_offsets.append(value)
        elif tag == DT_STRTAB:
            strtab_address = value
        elif tag == DT_STRSZ:
            strtab_size = value

    if strtab_address is None:
        return []
    strtab_offset = _virtual_address_to_file_offset(strtab_address, loads)
    if strtab_offset is None:
        raise ValueError(f"{path} has a DT_STRTAB outside loadable segments")

    names: list[str] = []
    max_string_offset = strtab_offset + (strtab_size or 0)
    for needed_offset in needed_offsets:
        start = strtab_offset + needed_offset
        end = data.find(b"\0", start)
        if end < 0:
            raise ValueError(f"{path} has an unterminated DT_NEEDED entry")
        if strtab_size is not None and end > max_string_offset:
            raise ValueError(f"{path} has a DT_NEEDED entry past DT_STRSZ")
        names.append(data[start:end].decode("utf-8"))
    return names


def elf_has_global_flag(path: Path) -> bool:
    data = path.read_bytes()
    if len(data) < 64 or not data.startswith(ELF_MAGIC):
        return False
    if data[4] != 2:
        raise ValueError(f"{path} is not a 64-bit ELF file")
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        raise ValueError(f"{path} has an unknown ELF endianness")

    header = struct.unpack_from(endian + "16sHHIQQQIHHHHHH", data, 0)
    program_header_offset = header[5]
    program_header_size = header[9]
    program_header_count = header[10]

    for index in range(program_header_count):
        offset = program_header_offset + index * program_header_size
        fields = struct.unpack_from(endian + "IIQQQQQQ", data, offset)
        if fields[0] != PT_DYNAMIC:
            continue
        dynamic_offset = fields[2]
        dynamic_size = fields[5]
        for entry_offset in range(
            dynamic_offset,
            dynamic_offset + dynamic_size,
            16,
        ):
            tag, value = struct.unpack_from(endian + "qQ", data, entry_offset)
            if tag == DT_NULL:
                return False
            if tag == DT_FLAGS_1:
                return value & DF_1_GLOBAL != 0
        return False
    return False


class _ElfSection(NamedTuple):
    kind: int
    offset: int
    size: int
    link: int
    info: int
    entry_size: int


def _elf_sections(path: Path, data: bytes) -> tuple[str, list[_ElfSection]]:
    if len(data) < 64 or not data.startswith(ELF_MAGIC):
        return "<", []
    if data[4] != 2:
        raise ValueError(f"{path} is not a 64-bit ELF file")
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        raise ValueError(f"{path} has an unknown ELF endianness")

    header = struct.unpack_from(endian + "16sHHIQQQIHHHHHH", data, 0)
    section_header_offset = header[6]
    section_header_size = header[11]
    section_header_count = header[12]
    sections = []
    for index in range(section_header_count):
        offset = section_header_offset + index * section_header_size
        fields = struct.unpack_from(endian + "IIQQQQIIQQ", data, offset)
        sections.append(_ElfSection(fields[1], *fields[4:8], fields[9]))
    return endian, sections


def _elf_string(path: Path, data: bytes, table: _ElfSection, offset: int) -> str:
    start = table.offset + offset
    end = data.find(b"\0", start, table.offset + table.size)
    if end < 0:
        raise ValueError(f"{path} has an unterminated ELF string")
    return data[start:end].decode("utf-8")


def elf_android_api_level(path: Path) -> int | None:
    data = path.read_bytes()
    endian, sections = _elf_sections(path, data)
    for section in sections:
        if section.kind != SHT_NOTE:
            continue
        offset = section.offset
        end = offset + section.size
        while offset < end:
            if offset + 12 > end or end > len(data):
                raise ValueError(f"{path} has a truncated ELF note")
            name_size, desc_size, kind = struct.unpack_from(endian + "III", data, offset)
            name_offset = offset + 12
            desc_offset = name_offset + ((name_size + 3) & ~3)
            offset = desc_offset + ((desc_size + 3) & ~3)
            if desc_offset + desc_size > end:
                raise ValueError(f"{path} has a truncated ELF note descriptor")
            name = data[name_offset:name_offset + name_size].rstrip(b"\0")
            if name == b"Android" and kind == NT_ANDROID_TYPE_IDENT:
                if desc_size < 4:
                    raise ValueError(f"{path} has a truncated .note.android.ident")
                return struct.unpack_from("<I", data, desc_offset)[0]
    return None


def elf_version_needs(path: Path) -> dict[str, set[str]]:
    data = path.read_bytes()
    endian, sections = _elf_sections(path, data)
    needs: dict[str, set[str]] = {}
    for section in sections:
        if section.kind != SHT_GNU_VERNEED:
            continue
        if section.link >= len(sections) or sections[section.link].kind != SHT_STRTAB:
            raise ValueError(f"{path} has an ELF version need with an invalid string table")
        strings = sections[section.link]
        offset = section.offset
        end = offset + section.size
        for index in range(section.info):
            if offset + 16 > end or end > len(data):
                raise ValueError(f"{path} has a truncated ELF version need")
            _, count, name, aux, next_need = struct.unpack_from(endian + "HHIII", data, offset)
            versions = needs.setdefault(_elf_string(path, data, strings, name), set())
            aux_offset = offset + aux
            next_offset = offset + next_need if next_need else end
            if (next_need and not offset + 16 <= next_offset <= end
                    or not next_need and index + 1 < section.info):
                raise ValueError(f"{path} has an invalid ELF version need chain")
            # LLD stores the auxiliary records after the complete header list.
            for version_index in range(count):
                if not offset + 16 <= aux_offset <= end - 16:
                    raise ValueError(f"{path} has a truncated ELF version auxiliary entry")
                _, _, _, version, next_aux = struct.unpack_from(
                    endian + "IHHII", data, aux_offset,
                )
                versions.add(_elf_string(path, data, strings, version))
                if version_index + 1 < count and next_aux < 16:
                    raise ValueError(f"{path} has an invalid ELF version auxiliary chain")
                aux_offset += next_aux
            offset = next_offset
    return needs


def elf_exported_symbols(path: Path, *, include_hidden: bool = False) -> set[str]:
    return _elf_dynamic_symbols(
        path, undefined=False, include_hidden=include_hidden,
        bindings=None if include_hidden else (STB_GLOBAL, STB_WEAK, STB_GNU_UNIQUE),
    )


def elf_defined_symtab_functions(path: Path) -> set[str] | None:
    """Returns defined .symtab functions of any binding, or None if stripped."""
    data = path.read_bytes()
    endian, sections = _elf_sections(path, data)
    for section in sections:
        if section.kind == SHT_SYMTAB:
            return {
                _elf_string(path, data, sections[section.link], name)
                for name, info, _, index in _elf_symbol_entries(path, data, endian, sections, section)
                if name and index != SHN_UNDEF and (info & 0xf) == STT_FUNC
            }
    return None


def _elf_symbol_entries(
    path: Path, data: bytes, endian: str, sections: list[_ElfSection], section: _ElfSection,
) -> Iterator[tuple[int, int, int, int]]:
    if section.link >= len(sections) or sections[section.link].kind != SHT_STRTAB:
        raise ValueError(f"{path} has an ELF symbol table with an invalid string table")
    if (
        section.entry_size != 24 or section.size % section.entry_size
        or section.offset + section.size > len(data)
    ):
        raise ValueError(f"{path} has an invalid ELF symbol table")
    for offset in range(section.offset, section.offset + section.size, section.entry_size):
        name, info, other, index, _, _ = struct.unpack_from(endian + "IBBHQQ", data, offset)
        yield name, info, other, index


def elf_imported_symbols(path: Path) -> set[str]:
    return _elf_dynamic_symbols(path, undefined=True, include_hidden=False)


def elf_global_imported_symbols(path: Path) -> set[str]:
    return _elf_dynamic_symbols(
        path, undefined=True, include_hidden=False, bindings=(STB_GLOBAL,),
    )


def _elf_dynamic_symbols(
    path: Path, *, undefined: bool, include_hidden: bool,
    bindings: tuple[int, ...] | None = (STB_GLOBAL, STB_WEAK, STB_GNU_UNIQUE),
) -> set[str]:
    data = path.read_bytes()
    endian, sections = _elf_sections(path, data)
    symbols: set[str] = set()
    for section in sections:
        if section.kind != SHT_DYNSYM or section.entry_size == 0:
            continue
        for name_offset, info, other, section_index in _elf_symbol_entries(
            path, data, endian, sections, section,
        ):
            binding = info >> 4
            if (
                name_offset == 0
                or (section_index == SHN_UNDEF) != undefined
                or binding == STB_LOCAL
                or (bindings is not None and binding not in bindings)
                or (not include_hidden and (other & 3) not in (0, 3))
            ):
                continue
            symbols.add(_elf_string(path, data, sections[section.link], name_offset))
    return symbols


def elf_load_alignments(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) < 64 or not data.startswith(ELF_MAGIC):
        return []
    if data[4] != 2:
        raise ValueError(f"{path} is not a 64-bit ELF file")
    endian = "<" if data[5] == 1 else ">"
    header = struct.unpack_from(endian + "16sHHIQQQIHHHHHH", data, 0)
    program_header_offset = header[5]
    program_header_size = header[9]
    program_header_count = header[10]

    alignments: list[int] = []
    for index in range(program_header_count):
        offset = program_header_offset + index * program_header_size
        fields = struct.unpack_from(endian + "IIQQQQQQ", data, offset)
        if fields[0] == PT_LOAD:
            alignments.append(fields[7])
    return alignments


def is_system_needed(platform: str, library_name: str) -> bool:
    if platform == "android":
        return library_name in ANDROID_SYSTEM_LIBRARIES
    if platform == "linux":
        return any(pattern.match(library_name) for pattern in LINUX_SYSTEM_PATTERNS)
    return False


def _virtual_address_to_file_offset(
    address: int,
    loads: list[tuple[int, int, int, int]],
) -> int | None:
    for virtual_address, memory_size, file_offset, file_size in loads:
        if virtual_address <= address < virtual_address + memory_size:
            relative = address - virtual_address
            if relative >= file_size:
                return None
            return file_offset + relative
    return None
