#!/usr/bin/env python3
"""Grade remastered character textures and materials from Thief's thiefee.kpf."""

from __future__ import annotations

import argparse
import colorsys
import concurrent.futures
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

try:
    from PIL import Image
except ImportError as exc:
    raise SystemExit(
        "Missing dependency: Pillow is required (install with: pip install pillow)"
    ) from exc

MOD_NAME = "classic_character_contrast"

# Viewmodel / weapon / tool textures in mesh/txt16/ (included with --include-weapons)
WEAPON_STEMS = {
    "nd-blackjack",
    "nd-bow",
    "nd-bowsight",
    "nd-plsword",
    "nd-plcsword",
    "nd-playerarm",
    "nd-rope",
    "nd-ropevine",
    "nd-wepmace",
    "nd-ghammer",
    "nd-mshquiver",
}

# Non-character prop / FX textures in mesh/txt16/ (always skipped)
PROP_FX_STEMS = {
    "nd-servtray",
    "nd-frakglas",
    "nd-fshadow",
    "nd-unthglw",
}

KEY_REPORT_NAMES = {
    "mesh/txt16/ND-hamguard.dds",
    "mesh/txt16/ND-newguard.dds",
    "mesh/txt16/ND-thief.dds",
    "mesh/txt16/ND-mwoman.dds",
    "mesh/txt16/ND-zombie.dds",
}

ENV_PASS_RE = re.compile(
    r"(render_pass\s*\{[^{}]*?texture\s+env/env_def\b[^{}]*?\})",
    re.IGNORECASE | re.DOTALL,
)
BLEND_ENV_RE = re.compile(
    r"^([ \t]*)blend\s+DST_COLOR\s+SRC_COLOR\b(.*)$",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class GradeConfig:
    """Color-grading and material tuning parameters."""

    saturation: float = 2.0
    contrast: float = 3.8
    midpoint: float = 0.40
    gamma: float = 1.06
    black_pull: float = 0.55
    max_black_cut: float = 11.0
    hi_target: float = 172.0
    env_rgb: float = 0.65
    patch_mtl: bool = True
    include_weapons: bool = False


@dataclass(frozen=True)
class ImageStats:
    """Summary luminance and saturation metrics for opaque pixels."""

    p5: float
    med: float
    p95: float
    mean_sat: float


def get_pixels_rgba(im: Image.Image) -> list[tuple[int, int, int, int]]:
    """Return RGBA pixel tuples without triggering Pillow deprecation warnings."""
    if hasattr(im, "get_flattened_data"):
        return list(im.get_flattened_data())
    return list(im.getdata())


def compute_stats(pixels: list[tuple[int, int, int, int]]) -> ImageStats:
    """Compute p5/median/p95 luminance and mean HSV saturation over opaque pixels."""
    opaque = [(r, g, b) for r, g, b, a in pixels if a > 128]
    if not opaque:
        return ImageStats(0.0, 0.0, 0.0, 0.0)
    lums = sorted(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in opaque)
    sats = [colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)[1] for r, g, b in opaque]
    n = len(lums)
    return ImageStats(
        p5=lums[int(n * 0.05)],
        med=lums[n // 2],
        p95=lums[int(n * 0.95)],
        mean_sat=sum(sats) / n * 100.0,
    )


def build_sigmoid_lut(strength: float, midpoint: float, gamma: float, size: int = 1024) -> list[float]:
    """Build a normalized 0..1 sigmoidal contrast + gamma luminance LUT."""
    if strength <= 0.0:
        return [(i / size) ** gamma for i in range(size + 1)]

    def sig(t: float) -> float:
        return 1.0 / (1.0 + math.exp(-strength * (t - midpoint)))

    lo, hi = sig(0.0), sig(1.0)
    span = hi - lo
    return [(((sig(i / size) - lo) / span) ** gamma) for i in range(size + 1)]


def grade_rgba_image(im: Image.Image, cfg: GradeConfig, lut: list[float]) -> tuple[Image.Image, ImageStats, ImageStats]:
    """Apply OG-matched black-floor, contrast, and vibrance grading while preserving alpha."""
    rgba = im.convert("RGBA")
    pixels = get_pixels_rgba(rgba)
    before = compute_stats(pixels)

    if before.p95 <= 0.0:
        return rgba, before, before

    # Dampen black-floor pull on already-dark textures (e.g. Thief) so shadows do not crush
    dark_damp = min(1.0, max(0.2, (before.p95 - 40.0) / 80.0))
    cut = min(max(0.0, (before.p5 - 5.5) * cfg.black_pull * dark_damp), cfg.max_black_cut) / 255.0
    hi_scale = min(1.18, max(1.0, cfg.hi_target / max(before.p95, 115.0))) if before.p95 > 90.0 else 1.0

    lut_max = len(lut) - 1
    inv_cut = 1.0 / max(1e-6, 1.0 - cut)
    graded: list[tuple[int, int, int, int]] = []

    for r, g, b, a in pixels:
        if a == 0:
            graded.append((r, g, b, a))
            continue

        rf = min(1.0, max(0.0, (r / 255.0 - cut) * inv_cut) * hi_scale)
        gf = min(1.0, max(0.0, (g / 255.0 - cut) * inv_cut) * hi_scale)
        bf = min(1.0, max(0.0, (b / 255.0 - cut) * inv_cut) * hi_scale)

        luma = 0.299 * rf + 0.587 * gf + 0.114 * bf
        if luma > 1e-6:
            scale = lut[int(min(1.0, luma) * lut_max)] / luma
            rf = min(1.0, rf * scale)
            gf = min(1.0, gf * scale)
            bf = min(1.0, bf * scale)

        hue, sat, val = colorsys.rgb_to_hsv(rf, gf, bf)
        if sat > 0.01 and cfg.saturation != 1.0:
            eff_boost = cfg.saturation
            # Moderate boost on peach/skin hues so faces do not turn overly orange
            if 0.045 <= hue <= 0.115 and val > 0.35 and sat < 0.55:
                eff_boost = 1.0 + (cfg.saturation - 1.0) * 0.45
            sat = max(0.0, min(1.0, 1.0 - (1.0 - sat) ** eff_boost))
            rf, gf, bf = colorsys.hsv_to_rgb(hue, sat, val)

        graded.append((int(round(rf * 255)), int(round(gf * 255)), int(round(bf * 255)), a))

    out_im = Image.new("RGBA", rgba.size)
    out_im.putdata(graded)
    return out_im, before, compute_stats(graded)


def is_target_asset(arcname: str, include_weapons: bool) -> bool:
    """Return True if a mesh/txt16 texture or material belongs to the target character set."""
    stem = Path(arcname).stem.lower()
    if stem in PROP_FX_STEMS:
        return False
    if not include_weapons and stem in WEAPON_STEMS:
        return False
    return True


def patch_mtl_env_pass(text: str, env_rgb: float) -> tuple[str, bool]:
    """Tone down the env/env_def reflection pass while leaving rim-light passes intact."""
    changed = False

    def repl_block(match: re.Match[str]) -> str:
        nonlocal changed
        block = match.group(1)

        def repl_blend(bm: re.Match[str]) -> str:
            nonlocal changed
            indent, trailing = bm.group(1), bm.group(2)
            changed = True
            line = f"{indent}blend DST_COLOR ZERO{trailing}"
            if env_rgb < 0.999:
                line += f"\n{indent}RGB {env_rgb:.2f} {env_rgb:.2f} {env_rgb:.2f}"
            return line

        return BLEND_ENV_RE.sub(repl_blend, block, count=1)

    patched = ENV_PASS_RE.sub(repl_block, text)
    return patched, changed


def process_dds_entry(
    arcname: str,
    raw_dds: bytes,
    cfg: GradeConfig,
    lut: list[float],
    workdir: Path,
) -> tuple[str, bytes, ImageStats, ImageStats]:
    """Decode a BC7 DDS via magick, grade RGB in Pillow, and re-encode as DXT5 with mipmaps."""
    stem = Path(arcname).stem
    src_dds = workdir / f"{stem}_src.dds"
    src_png = workdir / f"{stem}_src.png"
    dst_png = workdir / f"{stem}_dst.png"
    dst_dds = workdir / f"{stem}_dst.dds"

    src_dds.write_bytes(raw_dds)
    subprocess.run(["magick", str(src_dds), str(src_png)], check=True)

    with Image.open(src_png) as im:
        graded_im, before, after = grade_rgba_image(im, cfg, lut)
        w, h = graded_im.size
        graded_im.save(dst_png)

    mip_levels = max(1, int(math.log2(max(w, h))))
    subprocess.run(
        [
            "magick",
            str(dst_png),
            "-define",
            "dds:compression=dxt5",
            "-define",
            f"dds:mipmaps={mip_levels}",
            str(dst_dds),
        ],
        check=True,
    )
    return arcname, dst_dds.read_bytes(), before, after


def resolve_thiefee_path(thiefee_arg: Path | None, game_dir_arg: Path | None) -> Path:
    """Resolve mods/thiefee.kpf from --thiefee or --game-dir."""
    if thiefee_arg is not None:
        p = thiefee_arg.expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"thiefee.kpf not found: {p}")
        return p
    if game_dir_arg is not None:
        p = game_dir_arg.expanduser().resolve() / "mods" / "thiefee.kpf"
        if not p.is_file():
            raise FileNotFoundError(f"mods/thiefee.kpf not found under game dir: {p}")
        return p
    raise SystemExit("Provide either --thiefee <path/to/thiefee.kpf> or --game-dir <Thief install dir>")


def build_mod_kpf(thiefee_path: Path, output_path: Path, cfg: GradeConfig, workers: int, dry_run: bool) -> None:
    """Read target textures and MTLs from thiefee.kpf, grade them, and write output .kpf."""
    repo_root = Path(__file__).resolve().parent
    modinfo_path = repo_root / "src" / "modinfo.json"
    if not modinfo_path.is_file():
        raise FileNotFoundError(f"Missing {modinfo_path}")

    with zipfile.ZipFile(thiefee_path, "r") as zf:
        all_names = zf.namelist()
        dds_names = sorted(
            n
            for n in all_names
            if n.lower().startswith("mesh/txt16/")
            and n.lower().endswith(".dds")
            and not n.lower().endswith("_s.dds")
            and is_target_asset(n, cfg.include_weapons)
        )
        mtl_entries: list[tuple[str, bytes]] = []
        if cfg.patch_mtl:
            for n in sorted(all_names):
                if n.lower().startswith("mesh/txt16/") and n.lower().endswith(".mtl"):
                    if not is_target_asset(n, cfg.include_weapons):
                        continue
                    raw_txt = zf.read(n).decode("utf-8", errors="replace")
                    patched_txt, changed = patch_mtl_env_pass(raw_txt, cfg.env_rgb)
                    if changed:
                        mtl_entries.append((n, patched_txt.encode("utf-8")))

        if dry_run:
            print(f"Source: {thiefee_path}")
            print(f"Would grade {len(dds_names)} diffuse DDS files and patch {len(mtl_entries)} MTL files.")
            return

        raw_dds_map = {n: zf.read(n) for n in dds_names}

    lut = build_sigmoid_lut(cfg.contrast, cfg.midpoint, cfg.gamma)
    results: dict[str, tuple[bytes, ImageStats, ImageStats]] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(process_dds_entry, name, raw_dds_map[name], cfg, lut, tmp_path)
                for name in dds_names
            ]
            for fut in concurrent.futures.as_completed(futures):
                name, encoded_bytes, before, after = fut.result()
                results[name] = (encoded_bytes, before, after)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as out_zf:
        out_zf.write(modinfo_path, "modinfo.json")
        for name in dds_names:
            out_zf.writestr(name, results[name][0])
        for name, mtl_bytes in mtl_entries:
            out_zf.writestr(name, mtl_bytes)

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"Built {output_path} ({size_mb:.2f} MB)")
    print(f"  Graded diffuse textures : {len(dds_names)}")
    print(f"  Patched MTL materials   : {len(mtl_entries)}")
    print("\nSample before -> after (p5 / med / p95 lum | mean sat):")
    for name in sorted(KEY_REPORT_NAMES):
        if name not in results:
            continue
        _, b, a = results[name]
        print(
            f"  {Path(name).name:18s} "
            f"{b.p5:4.1f}/{b.med:5.1f}/{b.p95:5.1f} ({b.mean_sat:4.1f}%) -> "
            f"{a.p5:4.1f}/{a.med:5.1f}/{a.p95:5.1f} ({a.mean_sat:4.1f}%)"
        )


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Grade remastered Thief character textures & materials from thiefee.kpf."
    )
    parser.add_argument("--thiefee", type=Path, default=None, help="Path to mods/thiefee.kpf")
    parser.add_argument("--game-dir", type=Path, default=None, help="Thief Remastered install directory")
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "dist" / f"{MOD_NAME}.kpf",
        help=f"Output .kpf path (default: dist/{MOD_NAME}.kpf)",
    )
    parser.add_argument("--install", type=Path, default=None, help="Optional game directory to copy the .kpf into mods/")
    parser.add_argument("--saturation", type=float, default=2.0, help="Vibrance saturation boost exponent (default: 2.0)")
    parser.add_argument("--contrast", type=float, default=3.8, help="Sigmoidal luminance contrast strength (default: 3.8)")
    parser.add_argument("--midpoint", type=float, default=0.40, help="Sigmoidal contrast midpoint 0..1 (default: 0.40)")
    parser.add_argument("--gamma", type=float, default=1.06, help="Luminance gamma exponent (default: 1.06)")
    parser.add_argument("--black-pull", type=float, default=0.55, help="Adaptive black-floor lift removal 0..1 (default: 0.55)")
    parser.add_argument("--env-rgb", type=float, default=0.65, help="Environment reflection pass RGB multiplier 0..1 (default: 0.65)")
    parser.add_argument("--no-mtl", action="store_true", help="Skip patching character .mtl environment reflection passes")
    parser.add_argument("--include-weapons", action="store_true", help="Also grade first-person viewmodel & weapon textures")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(8, os.cpu_count() or 4),
        help="Parallel worker count for DDS grading/encoding",
    )
    parser.add_argument("--dry-run", action="store_true", help="List target file counts without writing output")
    return parser.parse_args()


def main() -> None:
    if shutil.which("magick") is None:
        raise SystemExit(
            "Missing dependency: ImageMagick ('magick') is required on PATH to decode BC7 and encode DXT5 DDS textures."
        )

    args = parse_args()
    thiefee_path = resolve_thiefee_path(args.thiefee, args.game_dir)
    cfg = GradeConfig(
        saturation=args.saturation,
        contrast=args.contrast,
        midpoint=args.midpoint,
        gamma=args.gamma,
        black_pull=args.black_pull,
        env_rgb=max(0.0, min(1.0, args.env_rgb)),
        patch_mtl=not args.no_mtl,
        include_weapons=args.include_weapons,
    )

    out_path = args.output.expanduser().resolve()
    build_mod_kpf(thiefee_path, out_path, cfg, max(1, args.workers), args.dry_run)

    if not args.dry_run and args.install is not None:
        game_dir = args.install.expanduser().resolve()
        mods_dir = game_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        dest = mods_dir / f"{MOD_NAME}.kpf"
        shutil.copy2(out_path, dest)
        readme = Path(__file__).resolve().parent / "README.md"
        if readme.is_file():
            shutil.copy2(readme, mods_dir / f"{MOD_NAME}-README.md")
        print(f"Installed into {dest}")


if __name__ == "__main__":
    main()
