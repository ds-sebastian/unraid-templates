#!/usr/bin/env python3
"""Validate Unraid Community Applications templates, icons, README, and URLs."""

from __future__ import annotations

import glob
import os
import struct
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RAW_PREFIX = "https://raw.githubusercontent.com/ds-sebastian/unraid-templates/main/"
MAX_ICON_BYTES = 153600  # 150 KB
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def png_dimensions(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def check_url(url: str) -> tuple[str, str]:
    """Return (level, message) where level is 'ok', 'warn', or 'error'."""
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if 200 <= resp.status < 400:
                return "ok", f"HTTP {resp.status}"
            return "error", f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            return "warn", f"HTTP {exc.code} (likely bot protection)"
        return "error", f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return "error", str(exc)


def main() -> int:
    repo = Path(__file__).resolve().parents[2]
    errors: list[str] = []
    warnings: list[str] = []

    readme_path = repo / "README.md"
    if not readme_path.is_file():
        errors.append("Missing README.md")
        readme_text = ""
    else:
        readme_text = readme_path.read_text(encoding="utf-8")

    # 1. Validate icons/
    icons_dir = repo / "icons"
    pngs = sorted(icons_dir.glob("*.png"))
    if not pngs:
        errors.append("No PNG files found in icons/")
    for png in pngs:
        rel = png.relative_to(repo)
        size = png.stat().st_size
        dims = png_dimensions(png)
        if dims is None:
            errors.append(f"{rel}: not a valid PNG")
            continue
        w, h = dims
        if w != h:
            errors.append(f"{rel}: not square ({w}x{h})")
        if not (128 <= w <= 512):
            errors.append(f"{rel}: width {w}px outside 128..512")
        if size > MAX_ICON_BYTES:
            errors.append(f"{rel}: size {size} bytes exceeds {MAX_ICON_BYTES}")

    # 2. Validate XML files
    xml_files = sorted(Path(p) for p in glob.glob(str(repo / "*" / "*.xml")))
    ca_profile = repo / "ca_profile.xml"
    if ca_profile.is_file():
        xml_files.append(ca_profile)
    else:
        errors.append("Missing ca_profile.xml")

    urls_to_check: dict[str, list[str]] = {}

    for xml_path in xml_files:
        rel = xml_path.relative_to(repo).as_posix()
        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError as exc:
            errors.append(f"{rel}: XML parse error: {exc}")
            continue

        if xml_path == ca_profile:
            if root.tag != "Maintainer":
                errors.append(f"{rel}: expected <Maintainer> root, got <{root.tag}>")
            icon_url = (root.findtext("Icon") or "").strip()
            if icon_url:
                if not icon_url.startswith(RAW_PREFIX):
                    errors.append(f"{rel}: <Icon> must start with {RAW_PREFIX}, got {icon_url}")
                else:
                    local = repo / icon_url.removeprefix(RAW_PREFIX)
                    if not local.is_file():
                        errors.append(f"{rel}: <Icon> target does not exist locally: {local.relative_to(repo)}")
            webpage = (root.findtext("WebPage") or "").strip()
            if webpage:
                urls_to_check.setdefault(webpage, []).append(f"{rel} <WebPage>")
            continue

        # Template XML checks
        if rel not in readme_text:
            errors.append(f"{rel}: not referenced in README.md")

        for tag in ("TemplateURL", "Icon"):
            val = (root.findtext(tag) or "").strip()
            if not val:
                errors.append(f"{rel}: missing <{tag}>")
                continue
            if not val.startswith(RAW_PREFIX):
                errors.append(f"{rel}: <{tag}> must start with {RAW_PREFIX}, got {val}")
                continue
            local = repo / val.removeprefix(RAW_PREFIX)
            if not local.is_file():
                errors.append(f"{rel}: <{tag}> target does not exist locally: {local.relative_to(repo)}")

        for tag in ("Registry", "Project", "ReadMe", "Support"):
            val = (root.findtext(tag) or "").strip()
            if val:
                urls_to_check.setdefault(val, []).append(f"{rel} <{tag}>")

        # Validate pipe-delimited dropdown defaults contain the selected value
        for cfg in root.findall("Config"):
            ctype = cfg.attrib.get("Type")
            cdef = cfg.attrib.get("Default", "")
            cval = cfg.text or ""
            cname = cfg.attrib.get("Name", "?")
            if ctype == "Variable" and "|" in cdef:
                opts = cdef.split("|")
                if cval not in opts:
                    errors.append(f"{rel}: Config {cname!r} value {cval!r} not in options {opts}")

    # 3. HTTP reachability checks for external links
    print(f"Validated {len(xml_files)} XML files and {len(pngs)} icons; checking {len(urls_to_check)} external URLs...")
    for url, refs in sorted(urls_to_check.items()):
        level, msg = check_url(url)
        ref_str = ", ".join(refs)
        if level == "warn":
            warnings.append(f"{ref_str}: {url} -> {msg}")
        elif level == "error":
            errors.append(f"{ref_str}: {url} -> {msg}")

    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR: {e}")

    print(f"Summary: {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
