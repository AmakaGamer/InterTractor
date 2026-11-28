"""Synthetic media byte builders for upload tests (no real photos)."""

from __future__ import annotations


def jpeg_bytes() -> bytes:
    """Minimal JPEG-like bytes (SOI + JFIF marker); only the magic matters for upload tests."""
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 16 + b"\xff\xd9"


def png_bytes() -> bytes:
    """PNG signature followed by padding."""
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def ftyp(brand: bytes, size_bytes: int = 64) -> bytes:
    return (b"\x00\x00\x00\x18ftyp" + brand + b"\x00" * 8).ljust(size_bytes, b"\x00")


def heic_bytes() -> bytes:
    return ftyp(b"heic")


def mp4_bytes() -> bytes:
    return ftyp(b"isom")


def mov_bytes() -> bytes:
    return ftyp(b"qt  ")


def mov_atom_bytes() -> bytes:
    return b"\x00\x00\x00\x08moov" + b"\x00" * 32
