#!/usr/bin/env python3
"""Pack src/ into a .kpf archive, build root-extract & res release zips, and optionally install."""

import argparse
import json
import shutil
import zipfile
from pathlib import Path

MOD_NAME = 'ae_c3'
README_NAME = 'ae_c3-README.md'
NON_EXTERNAL_DIRS = {"src", "dist", "build", "scripts", "tests", "docs", "images", "__pycache__"}


def find_external_dirs(repo_root: Path) -> list[Path]:
    dirs: list[Path] = []
    for child in sorted(repo_root.iterdir()):
        if child.name.startswith(".") or not child.is_dir():
            continue
        if child.name in NON_EXTERNAL_DIRS:
            continue
        if any(p.is_file() for p in child.rglob("*")):
            dirs.append(child)
    return dirs


def build_kpf(repo_root: Path, output_path: Path) -> Path:
    src_dir = repo_root / "src"
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Missing src/ directory at {src_dir}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(output_path.name + ".tmp")
    files = sorted(p for p in src_dir.rglob("*") if p.is_file())
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for file_path in files:
                arcname = file_path.relative_to(src_dir).as_posix()
                zf.write(file_path, arcname)
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    return output_path


def read_mod_version(repo_root: Path) -> str:
    modinfo_path = repo_root / "src" / "modinfo.json"
    data = json.loads(modinfo_path.read_text(encoding="utf-8"))
    version = str(data.get("version", "")).strip()
    if not version:
        raise ValueError(f"Missing version in {modinfo_path}")
    return version


def build_release_zip(repo_root: Path, kpf_path: Path, output_dir: Path) -> Path:
    version = read_mod_version(repo_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / f"{MOD_NAME}-{version}.zip"
    tmp_path = zip_path.with_name(zip_path.name + ".tmp")
    ext_dirs = find_external_dirs(repo_root)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(kpf_path, f"mods/{MOD_NAME}.kpf")
            for ext_dir in ext_dirs:
                for file_path in sorted(p for p in ext_dir.rglob("*") if p.is_file()):
                    arcname = file_path.relative_to(repo_root).as_posix()
                    zf.write(file_path, arcname)
        tmp_path.replace(zip_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    return zip_path


def build_res_zip(repo_root: Path, output_dir: Path) -> Path | None:
    src_dir = repo_root / "src"
    asset_files = [
        p
        for p in sorted(src_dir.rglob("*"))
        if p.is_file() and p.relative_to(src_dir).as_posix() != "modinfo.json"
    ]
    if not asset_files:
        return None
    version = read_mod_version(repo_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / f"{MOD_NAME}-{version}-res.zip"
    tmp_path = zip_path.with_name(zip_path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in asset_files:
                arcname = f"res/{file_path.relative_to(src_dir).as_posix()}"
                zf.write(file_path, arcname)
        tmp_path.replace(zip_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    return zip_path


def install_to_game(repo_root: Path, kpf_path: Path, game_dir: Path) -> None:
    mods_dir = game_dir / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(kpf_path, mods_dir / f"{MOD_NAME}.kpf")

    readme_path = repo_root / "README.md"
    if readme_path.is_file():
        shutil.copy2(readme_path, mods_dir / README_NAME)

    for ext_dir in find_external_dirs(repo_root):
        for src_file in sorted(p for p in ext_dir.rglob("*") if p.is_file()):
            rel = src_file.relative_to(ext_dir)
            dest = game_dir / ext_dir.name / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dest)


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=f"Build {MOD_NAME}.kpf from src/")
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "dist" / f"{MOD_NAME}.kpf",
        help="Output .kpf path (default: dist/<mod>.kpf)",
    )
    parser.add_argument(
        "--install",
        type=Path,
        default=None,
        help="Optional Thief game directory to copy built files into",
    )
    args = parser.parse_args()

    out = build_kpf(repo_root, args.output.resolve())
    print(f"Built {out}")

    release_zip = build_release_zip(repo_root, out, out.parent)
    print(f"Built {release_zip}")

    res_zip = build_res_zip(repo_root, out.parent)
    if res_zip is not None:
        print(f"Built {res_zip}")

    if args.install is not None:
        install_to_game(repo_root, out, args.install.resolve())
        print(f"Installed {MOD_NAME} into {args.install.resolve()}")


if __name__ == "__main__":
    main()
