# n0ir - checkm8/PongoOS boot framework for the iPod touch 6G.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading an IPSW: the BuildManifest and the firmware components in it.

A restore IPSW is a zip with a ``BuildManifest.plist`` describing, per board,
where each component lives (iBSS, iBEC, DeviceTree, kernelcache, …). This module
parses that manifest and hands back the raw component bytes, whether the source
is a ``.ipsw`` file or an already-extracted directory. No Apple firmware is
bundled or redistributed — the user supplies their own IPSW.
"""
from __future__ import annotations

import os
import plistlib
import zipfile
from dataclasses import dataclass

from .errors import N0irError

# Manifest component keys n0ir prepares for a tethered boot.
IBSS = "iBSS"
IBEC = "iBEC"
DEVICETREE = "DeviceTree"
KERNELCACHE = "KernelCache"
RESTORE_RAMDISK = "RestoreRamDisk"


@dataclass
class BuildIdentity:
    """One board's slice of the BuildManifest (the Restore variant)."""
    board: str              # Info.DeviceClass, e.g. n102ap
    chip_id: int            # ApChipID, e.g. 0x7000
    board_id: int           # ApBoardID, e.g. 0x10
    _paths: dict            # component key -> path inside the IPSW

    def path(self, component: str) -> str:
        p = self._paths.get(component, "")
        if not p:
            raise N0irError(f"component {component!r} has no path in this manifest")
        return p


class BuildManifest:
    """Parsed BuildManifest.plist."""

    def __init__(self, data: bytes):
        self._plist = plistlib.loads(data)

    @property
    def product_types(self) -> list[str]:
        return list(self._plist.get("SupportedProductTypes", []))

    def identity_for(self, board: str) -> BuildIdentity:
        """The build identity matching a board (e.g. n102ap), preferring the
        'Erase'/Restore behavior identity."""
        want = board.lower()
        best = None
        for bi in self._plist.get("BuildIdentities", []):
            info = bi.get("Info", {})
            if info.get("DeviceClass", "").lower() != want:
                continue
            paths = {
                key: comp.get("Info", {}).get("Path", "")
                for key, comp in bi.get("Manifest", {}).items()
            }
            ident = BuildIdentity(
                board=want,
                chip_id=int(str(bi.get("ApChipID", "0x0")), 16),
                board_id=int(str(bi.get("ApBoardID", "0x0")), 16),
                _paths=paths,
            )
            # Prefer the Erase (full restore) identity; otherwise take the first.
            if info.get("RestoreBehavior") == "Erase":
                return ident
            best = best or ident
        if best is None:
            raise N0irError(f"no build identity for board {board!r} in the manifest")
        return best


class Firmware:
    """A firmware source: a .ipsw zip or an extracted directory.

    ``component(key)`` returns the raw bytes of a manifest component; ``extract``
    writes it to a file. Paths come from the BuildManifest, so the same code
    works for any device's IPSW.
    """

    def __init__(self, source: str):
        if not os.path.exists(source):
            raise N0irError(f"firmware source not found: {source}")
        self.source = source
        self.is_zip = os.path.isfile(source) and zipfile.is_zipfile(source)
        self.manifest = BuildManifest(self._read("BuildManifest.plist"))

    def _read(self, rel_path: str) -> bytes:
        if self.is_zip:
            with zipfile.ZipFile(self.source) as z:
                try:
                    return z.read(rel_path)
                except KeyError:
                    raise N0irError(f"{rel_path} not found in {os.path.basename(self.source)}")
        # Directory source: the component may sit at its manifest path or flat.
        for candidate in (os.path.join(self.source, rel_path),
                          os.path.join(self.source, os.path.basename(rel_path))):
            if os.path.isfile(candidate):
                return open(candidate, "rb").read()
        raise N0irError(f"{rel_path} not found under {self.source}")

    def component(self, key: str, board: str) -> bytes:
        rel = self.manifest.identity_for(board).path(key)
        return self._read(rel)

    def local_path(self, key: str, board: str, dest_dir: str) -> str:
        """Where ``extract`` would write this component — no I/O, for planning."""
        rel = self.manifest.identity_for(board).path(key)
        return os.path.join(dest_dir, os.path.basename(rel))

    def extract(self, key: str, board: str, dest_dir: str) -> str:
        out = self.local_path(key, board, dest_dir)
        os.makedirs(dest_dir, exist_ok=True)
        with open(out, "wb") as f:
            f.write(self._read(self.manifest.identity_for(board).path(key)))
        return out
