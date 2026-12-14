"""Read named PE sections (.linux, .initrd, .cmdline, ...) from a UKI binary."""
from __future__ import annotations

import argparse
from pathlib import Path
import struct
import sys


def read_pe_sections(path: Path) -> dict[str, tuple[int, int]]:
    """Return {section_name: (file_offset, byte_length)} for a PE/COFF image."""
    with path.open("rb") as f:
        dos = f.read(64)
        if len(dos) < 64 or dos[:2] != b"MZ":
            raise ValueError(f"{path}: not a PE image (missing MZ header)")
        (pe_offset,) = struct.unpack_from("<I", dos, 0x3C)
        f.seek(pe_offset)
        pe_hdr = f.read(24)
        if len(pe_hdr) < 24 or pe_hdr[:4] != b"PE\0\0":
            raise ValueError(f"{path}: invalid PE signature")
        _, num_sections, _, sym_off, num_syms, opt_size, _ = struct.unpack_from("<HHIIIHH", pe_hdr, 4)
        strtab_off = sym_off + num_syms * 18 if sym_off and num_syms else 0
        f.seek(pe_offset + 24 + opt_size)
        raw_headers = f.read(num_sections * 40)
        if len(raw_headers) < num_sections * 40:
            raise ValueError(f"{path}: truncated PE section table")

        sections: dict[str, tuple[int, int]] = {}
        for i in range(num_sections):
            hdr = raw_headers[i * 40:(i + 1) * 40]
            name_raw = hdr[:8].rstrip(b"\0")
            if name_raw.startswith(b"/") and strtab_off:
                offset = int(name_raw[1:].decode("ascii"))
                f.seek(strtab_off + offset)
                buf = bytearray()
                while (ch := f.read(1)) and ch != b"\0":
                    buf.extend(ch)
                name = buf.decode("utf-8", errors="replace")
            else:
                name = name_raw.decode("utf-8", errors="replace")
            virt_size, _, raw_size, raw_ptr = struct.unpack_from("<IIII", hdr, 8)
            size = min(virt_size, raw_size) if virt_size > 0 else raw_size
            sections[name] = (raw_ptr, size)
        return sections


def extract_section(path: Path, section: str) -> bytes:
    """Return the exact payload bytes of `section` from a UKI PE image."""
    sections = read_pe_sections(path)
    if section not in sections:
        raise KeyError(f"{path}: missing PE section {section!r}")
    offset, size = sections[section]
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read(size)
    if len(data) != size:
        raise ValueError(f"{path}: truncated PE section {section!r}")
    return data


def find_ukis(root: Path) -> list[Path]:
    """Return sorted non-addon UKI images under <root>/boot/EFI/Linux."""
    uki_dir = root / "boot/EFI/Linux"
    if not uki_dir.is_dir():
        return []
    return sorted(p for p in uki_dir.glob("*.efi") if not p.name.endswith(".addon.efi"))


def decode_section_text(data: bytes) -> str:
    """Decode a NUL-padded UTF-8 PE section payload (such as .cmdline)."""
    return data.rstrip(b"\0").decode("utf-8").strip()


def read_cmdline(path: Path) -> str:
    """Return the decoded .cmdline string from a UKI PE image."""
    return decode_section_text(extract_section(path, ".cmdline"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uki", type=Path)
    parser.add_argument("section")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args(argv)
    data = extract_section(args.uki, args.section)
    if args.text:
        text = decode_section_text(data)
        if args.output:
            args.output.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
    elif args.output:
        args.output.write_bytes(data)
    else:
        sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
