"""Build the Windows x64 standalone executable with the installed Python and Pillow."""

import argparse
import os
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from catalog import Catalog
import PIL


PROJECT = Path(__file__).resolve().parent
APP_FILES = (
    "appearance.py", "battle_plan.py", "catalog.py", "chrome.py", "interface.py",
    "overlay.py", "portraits.py", "quest_view.py", "quests.py", "vision.py", "wizard404.py",
    "ocr.ps1", "quests.json", "SpiralBossOverlay.ico", "astral.webp", "dossier.webp",
    "headmaster.webp", "parchment.webp",
)
OMIT_STDLIB = {"ensurepip", "idlelib", "site-packages", "test", "tkinter/test", "turtledemo"}


def add_tree(archive, path, target, *, omit=()):
    if not path.is_dir():
        raise FileNotFoundError(path)
    for file in sorted(path.rglob("*")):
        relative = file.relative_to(path)
        if ("__pycache__" in relative.parts or not file.is_file()
                or any(parent.as_posix() in omit for parent in (relative, *relative.parents))):
            continue
        archive.write(file, (target / relative).as_posix())


def make_bundle(folder, boss_catalog):
    runtime = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    stdlib = folder / f"{version}.zip"
    with ZipFile(stdlib, "w", ZIP_DEFLATED) as archive:
        add_tree(archive, runtime / "Lib", Path(), omit=OMIT_STDLIB)

    bundle = folder / "bundle.zip"
    with ZipFile(bundle, "w", ZIP_DEFLATED) as archive:
        for name in ("python.exe", f"{version}.dll", "python3.dll", "LICENSE.txt"):
            archive.write(runtime / name, name)
        for file in sorted(runtime.glob("vcruntime*.dll")):
            archive.write(file, file.name)
        for file in sorted((runtime / "DLLs").iterdir()):
            if file.suffix == ".dll" or (file.suffix == ".pyd" and not file.name.startswith("_test")):
                archive.write(file, f"DLLs/{file.name}")
        archive.write(stdlib, stdlib.name)
        archive.writestr(f"{version}._pth", f"{stdlib.name}\nDLLs\n.\nLib/site-packages\napp\n")
        for directory in ("tcl8.6", "tk8.6", "tcl8"):
            add_tree(archive, runtime / "tcl" / directory, Path("tcl") / directory, omit={"demos"})

        pillow = Path(PIL.__file__).parent
        add_tree(archive, pillow, Path("Lib/site-packages/PIL"))
        pillow_metadata = next(pillow.parent.glob("pillow-*.dist-info"))
        add_tree(archive, pillow_metadata, Path("Lib/site-packages") / pillow_metadata.name)

        for name in APP_FILES:
            archive.write(PROJECT / name, f"app/{name}")
        add_tree(archive, PROJECT / "game_icons", Path("app/game_icons"))
        if boss_catalog is not None:
            Catalog.load(boss_catalog)
            archive.write(boss_catalog, "app/bosses.json")
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT.parent / "SpiralOverlay.exe")
    parser.add_argument("--boss-catalog", type=Path, help="Optional public Codex snapshot for offline use.")
    args = parser.parse_args()
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        parser.error("Build with a 64-bit Python installation on Windows.")

    output = args.output.resolve()
    framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
    with TemporaryDirectory(prefix="spiral-build-", dir=output.parent) as temporary:
        folder = Path(temporary)
        bundle = make_bundle(folder, args.boss_catalog)
        executable = folder / output.name
        subprocess.run([
            str(framework / "csc.exe"), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
            "/reference:System.Windows.Forms.dll",
            f"/reference:{framework / 'System.IO.Compression.dll'}",
            f"/reference:{framework / 'System.IO.Compression.FileSystem.dll'}",
            f"/win32icon:{PROJECT / 'SpiralBossOverlay.ico'}",
            f"/resource:{bundle},SpiralOverlay.bundle", f"/out:{executable}",
            str(PROJECT / "PortableLauncher.cs"),
        ], check=True)
        executable.replace(output)
    print(f"{output} ({output.stat().st_size / 1024 ** 2:.1f} MiB)")


if __name__ == "__main__":
    main()
