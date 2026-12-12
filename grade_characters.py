#!/usr/bin/env python3
"""Grade remastered character textures and materials from Thief's thiefee.kpf."""

from __future__ import annotations

import argparse
import colorsys
import concurrent.futures
import json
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

MOD_NAME = "ae_c3"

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
}

# Canonical 1:1 mapping from remastered character DDS stem -> original thief.kpf GIF
CANONICAL_OG_TEXTURES: dict[str, str] = {
    "nd-actorm": "actor.gif",
    "nd-actorw": "actorw.gif",
    "nd-amage": "air.gif",
    "nd-bugbeast": "bug4.gif",
    "nd-burrick": "berrik3d.gif",
    "nd-crayman": "craytex.gif",
    "nd-cutty": "cutty3.gif",
    "nd-emage": "earth.gif",
    "nd-expbafdr": "druguard.gif",
    "nd-expbafes": "newguaes.gif",
    "nd-expbeneg": "benedg.gif",
    "nd-exphamz4": "spook2.gif",
    "nd-exppris1": "pris1.gif",
    "nd-exppris2": "pris2.gif",
    "nd-expris3": "pris3.gif",
    "nd-expserv2": "servent.gif",
    "nd-expwo3": "serventw.gif",
    "nd-fmage": "fire2.gif",
    "nd-frakus": "frakus.gif",
    "nd-frog": "newfrog.gif",
    "nd-hamguard": "hammer1.gif",
    "nd-hamnovi": "hamnov2.gif",
    "nd-hamold": "wizham.gif",
    "nd-hamzom": "benedz.gif",
    "nd-haunt": "spook3.gif",
    "nd-herm": "herm.gif",
    "nd-keeper": "keep.gif",
    "nd-kmser": "kmser.gif",
    "nd-magswgu": "magguar2.gif",
    "nd-mawcray": "craytex2.gif",
    "nd-merchant": "merchan2.gif",
    "nd-monkey": "monkey.gif",
    "nd-monkeyg": "monkeyg.gif",
    "nd-murus": "murus.gif",
    "nd-mwoman": "mwomanb3.gif",
    "nd-newguard": "newguard.gif",
    "nd-opguard": "opguard.gif",
    "nd-opguestm": "opguest.gif",
    "nd-opguestw": "opguestw.gif",
    "nd-ramgsw": "ramguar6.gif",
    "nd-ramirez": "merchan6.gif",
    "nd-ramsg": "ramsar.gif",
    "nd-spidera": "spidera.gif",
    "nd-spiderg": "spiderg.gif",
    "nd-spiderr": "spiderr.gif",
    "nd-swguard": "conguars.gif",
    "nd-thief": "garett2.gif",
    "nd-thiefbow": "garetbow.gif",
    "nd-thiefpsw": "thiefsw.gif",
    "nd-thiefpurp": "thiefbow.gif",
    "nd-trickster": "constain.gif",
    "nd-unthglw": "unthiefw.gif",
    "nd-unthm": "unthief.gif",
    "nd-wmage": "water.gif",
    "nd-zombie": "zombie.gif",
}

# Non-human creatures where human peach/skin-hue saturation damping is skipped
NON_HUMAN_STEMS = {
    "nd-bugbeast",
    "nd-burrick",
    "nd-burrick_h",
    "nd-crayman",
    "nd-frog",
    "nd-hamzom",
    "nd-haunt",
    "nd-mawcray",
    "nd-monkey",
    "nd-monkeyg",
    "nd-skeleton",
    "nd-spidera",
    "nd-spiderg",
    "nd-spiderr",
    "nd-zombie",
}

KEY_REPORT_NAMES = {
    "mesh/txt16/ND-hamguard.dds",
    "mesh/txt16/ND-newguard.dds",
    "mesh/txt16/ND-swguard.dds",
    "mesh/txt16/ND-burrick.dds",
    "mesh/txt16/ND-thief.dds",
    "mesh/txt16/ND-mwoman.dds",
    "mesh/txt16/ND-unthglw.dds",
    "mesh/txt16/ND-spiderg.dds",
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

    mode: str = "og-match"
    match_strength: float = 0.85
    sat_scale: float = 1.0
    max_sat_boost: float = 2.8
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


# Tailored gentle fallback curves for character textures without a 1:1 full-body OG sheet
FALLBACK_CURVES: dict[str, GradeConfig] = {
    "nd-ghead": GradeConfig(
        mode="global", saturation=1.12, contrast=1.6, midpoint=0.45, gamma=1.02, black_pull=0.25, hi_target=172.0
    ),
    "nd-teeth": GradeConfig(
        mode="global", saturation=1.0, contrast=1.4, midpoint=0.45, gamma=1.0, black_pull=0.20, hi_target=172.0
    ),
    "nd-skeleton": GradeConfig(
        mode="global", saturation=1.15, contrast=2.6, midpoint=0.45, gamma=1.04, black_pull=0.45, hi_target=185.0
    ),
    "nd-burrick_h": GradeConfig(
        mode="global", saturation=1.65, contrast=2.2, midpoint=0.40, gamma=1.02, black_pull=0.35, hi_target=130.0
    ),
}


@dataclass(frozen=True)
class QuantileStats:
    """Distribution quantiles and HSV saturation summary over foreground pixels."""

    p5: float
    p25: float
    med: float
    p75: float
    p95: float
    mean_sat: float
    p85_sat: float


@dataclass(frozen=True)
class GradeResult:
    """Encoded output asset together with summary metrics for reporting."""

    arcname: str
    encoded_bytes: bytes
    og: QuantileStats | None
    before: QuantileStats
    after: QuantileStats
    sat_k: float
    strategy: str


def get_pixels_rgba(im: Image.Image) -> list[tuple[int, int, int, int]]:
    """Return RGBA pixel tuples without triggering Pillow deprecation warnings."""
    if hasattr(im, "get_flattened_data"):
        return list(im.get_flattened_data())
    return list(im.getdata())


def extract_clean_rgb(pixels: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int]]:
    """Extract foreground opaque RGB pixels, ignoring >3% pure-black UV-atlas padding."""
    opaque = [(r, g, b) for r, g, b, a in pixels if a > 128]
    if not opaque:
        return []
    nonzero = [(r, g, b) for r, g, b in opaque if (r | g | b) != 0]
    if nonzero and (len(opaque) - len(nonzero)) > len(opaque) * 0.03:
        return nonzero
    return opaque


def compute_quantile_stats(rgb_pixels: list[tuple[int, int, int]]) -> tuple[QuantileStats, list[float]]:
    """Compute p5/p25/med/p75/p95 luminance, HSV saturation quantiles, and sorted sats (0..1)."""
    if not rgb_pixels:
        return QuantileStats(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), []
    lums = sorted(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in rgb_pixels)
    sats = sorted(colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)[1] for r, g, b in rgb_pixels)
    n = len(lums)
    stats = QuantileStats(
        p5=lums[int(n * 0.05)],
        p25=lums[int(n * 0.25)],
        med=lums[n // 2],
        p75=lums[int(n * 0.75)],
        p95=lums[int(n * 0.95)],
        mean_sat=sum(sats) / n * 100.0,
        p85_sat=sats[int(n * 0.85)] * 100.0,
    )
    return stats, sats


def build_sigmoid_lut(strength: float, midpoint: float, gamma: float, size: int = 1024) -> list[float]:
    """Build a normalized 0..1 sigmoidal contrast + gamma luminance LUT."""
    if strength <= 0.0:
        return [(i / size) ** gamma for i in range(size + 1)]

    def sig(t: float) -> float:
        return 1.0 / (1.0 + math.exp(-strength * (t - midpoint)))

    lo, hi = sig(0.0), sig(1.0)
    span = hi - lo
    return [(((sig(i / size) - lo) / span) ** gamma) for i in range(size + 1)]


def build_pchip_lut(xs: list[float], ys: list[float], size: int = 1024) -> list[float]:
    """Build a monotone Fritsch-Carlson cubic Hermite (PCHIP) luminance LUT over [0, 1]."""
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / max(1e-6, h[i]) for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]

    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0.0:
            w1 = 2.0 * h[i] + h[i - 1]
            w2 = h[i] + 2.0 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])

    for i in range(n - 1):
        if d[i] == 0.0:
            m[i] = 0.0
            m[i + 1] = 0.0
        else:
            r = math.hypot(m[i] / d[i], m[i + 1] / d[i])
            if r > 3.0:
                scale = 3.0 / r
                m[i] *= scale
                m[i + 1] *= scale

    lut: list[float] = []
    seg = 0
    for k in range(size + 1):
        x = k / size
        while seg < n - 2 and x > xs[seg + 1]:
            seg += 1
        dx = max(1e-6, h[seg])
        t = max(0.0, min(1.0, (x - xs[seg]) / dx))
        t2 = t * t
        t3 = t2 * t
        y = (
            (2.0 * t3 - 3.0 * t2 + 1.0) * ys[seg]
            + (t3 - 2.0 * t2 + t) * dx * m[seg]
            + (-2.0 * t3 + 3.0 * t2) * ys[seg + 1]
            + (t3 - t2) * dx * m[seg + 1]
        )
        lut.append(max(0.0, min(1.0, y)))
    return lut


def solve_og_anchors(
    rm: QuantileStats, og: QuantileStats, strength: float
) -> tuple[list[float], list[float]]:
    """Compute monotone luminance control points aligning RM toward OG without shadow lift."""

    def blend(a: float, b: float) -> float:
        return a + (b - a) * strength

    t5 = min(rm.p5, max(2.0, blend(rm.p5, og.p5)))
    t50 = max(rm.med * 0.55, min(rm.med * 1.35, blend(rm.med, og.med)))
    t95 = max(rm.p95 * 0.88, min(252.0, min(rm.p95 * 1.45, blend(rm.p95, og.p95))))
    t25 = max(rm.p25 * 0.45, min(rm.p25 * 1.35, blend(rm.p25, og.p25)))
    t75 = max(rm.p75 * 0.65, min(rm.p75 * 1.40, blend(rm.p75, og.p75)))

    t25 = max(t5 + 3.0, min(t50 - 3.0, t25))
    t50 = max(t25 + 3.0, t50)
    t75 = max(t50 + 4.0, min(t95 - 4.0, t75))
    t95 = max(t75 + 4.0, min(252.0, t95))

    p5x, p25x, medx, p75x, p95x = (
        rm.p5 / 255.0,
        rm.p25 / 255.0,
        rm.med / 255.0,
        rm.p75 / 255.0,
        rm.p95 / 255.0,
    )
    t5y, t25y, t50y, t75y, t95y = (
        t5 / 255.0,
        t25 / 255.0,
        t50 / 255.0,
        t75 / 255.0,
        t95 / 255.0,
    )

    # Core anchors (p5, med, p95) always take priority; q25/q75 are inserted only with clear separation
    anchors: list[tuple[float, float]] = [(0.0, 0.0)]
    if 0.005 < p5x < 0.92:
        anchors.append((p5x, max(0.004, min(0.95, t5y))))

    core_med_ok = anchors[-1][0] + 0.015 < medx < p95x - 0.015
    if (anchors[-1][0] + 0.025) < p25x < (medx - 0.025 if core_med_ok else p95x - 0.025):
        anchors.append((p25x, max(anchors[-1][1] + 0.005, min(0.96, t25y))))

    if core_med_ok:
        anchors.append((medx, max(anchors[-1][1] + 0.005, min(0.97, t50y))))

    if (anchors[-1][0] + 0.025) < p75x < (p95x - 0.025):
        anchors.append((p75x, max(anchors[-1][1] + 0.005, min(0.985, t75y))))

    if (anchors[-1][0] + 0.015) < p95x < 0.985:
        anchors.append((p95x, max(anchors[-1][1] + 0.005, min(0.992, t95y))))

    anchors.append((1.0, 1.0))
    return [p[0] for p in anchors], [p[1] for p in anchors]


def solve_sat_exponent(
    rm_sats: list[float],
    og_mean_pct: float,
    og_p85_pct: float,
    strength: float,
    sat_scale: float,
    max_sat_boost: float,
) -> float:
    """Solve upward-only HSV vibrance exponent matching OG mean and p85 saturation."""
    if not rm_sats:
        return 1.0
    rm_mean = sum(rm_sats) / len(rm_sats)
    rm_p85 = rm_sats[int(len(rm_sats) * 0.85)]
    og_mean = og_mean_pct / 100.0
    og_p85 = og_p85_pct / 100.0

    tgt_mean = rm_mean + max(0.0, og_mean - rm_mean) * strength
    tgt_p85 = rm_p85 + max(0.0, og_p85 - rm_p85) * strength
    tgt_score = 0.55 * tgt_mean + 0.45 * tgt_p85
    rm_score = 0.55 * rm_mean + 0.45 * rm_p85
    if tgt_score <= rm_score + 0.005:
        return 1.0

    step = max(1, len(rm_sats) // 4096)
    sample = rm_sats[::step]
    lo, hi = 1.0, max(1.0, max_sat_boost)
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        tr = sorted(1.0 - (1.0 - s) ** mid for s in sample)
        score = 0.55 * (sum(tr) / len(tr)) + 0.45 * tr[int(len(tr) * 0.85)]
        if score < tgt_score:
            lo = mid
        else:
            hi = mid

    base_k = 0.5 * (lo + hi)
    scaled_k = 1.0 + (base_k - 1.0) * sat_scale
    return max(1.0, min(max_sat_boost, scaled_k))


def apply_grade_lut(
    rgba: Image.Image,
    pixels: list[tuple[int, int, int, int]],
    lut: list[float],
    sat_k: float,
    apply_skin_guard: bool,
    black_cut: float = 0.0,
    hi_scale: float = 1.0,
    preserve_luma: bool = False,
) -> tuple[Image.Image, QuantileStats]:
    """Apply luminance LUT + vibrance saturation boost while preserving alpha."""
    lut_max = len(lut) - 1
    inv_cut = 1.0 / max(1e-6, 1.0 - black_cut)
    graded: list[tuple[int, int, int, int]] = []

    for r, g, b, a in pixels:
        if a == 0:
            graded.append((r, g, b, a))
            continue

        rf = min(1.0, max(0.0, (r / 255.0 - black_cut) * inv_cut) * hi_scale)
        gf = min(1.0, max(0.0, (g / 255.0 - black_cut) * inv_cut) * hi_scale)
        bf = min(1.0, max(0.0, (b / 255.0 - black_cut) * inv_cut) * hi_scale)

        luma = 0.299 * rf + 0.587 * gf + 0.114 * bf
        tgt_l = lut[int(min(1.0, luma) * lut_max)]
        if luma > 1e-6:
            scale = tgt_l / luma
            rf = min(1.0, rf * scale)
            gf = min(1.0, gf * scale)
            bf = min(1.0, bf * scale)

        hue, sat, val = colorsys.rgb_to_hsv(rf, gf, bf)
        if sat > 0.01 and sat_k != 1.0:
            eff_boost = sat_k
            # Moderate boost on human peach/skin hues so faces stay natural
            if apply_skin_guard and 0.045 <= hue <= 0.115 and val > 0.35 and sat < 0.55:
                eff_boost = 1.0 + (sat_k - 1.0) * 0.45
            sat = max(0.0, min(1.0, 1.0 - (1.0 - sat) ** eff_boost))
            rf, gf, bf = colorsys.hsv_to_rgb(hue, sat, val)
            if preserve_luma:
                luma2 = 0.299 * rf + 0.587 * gf + 0.114 * bf
                mx = max(rf, gf, bf)
                if luma2 > 1e-6 and mx > 1e-6:
                    lsc = min(1.30, tgt_l / luma2, 1.0 / mx)
                    if lsc > 1.0:
                        rf *= lsc
                        gf *= lsc
                        bf *= lsc

        graded.append((int(round(rf * 255)), int(round(gf * 255)), int(round(bf * 255)), a))

    out_im = Image.new("RGBA", rgba.size)
    out_im.putdata(graded)
    after_stats, _ = compute_quantile_stats(extract_clean_rgb(graded))
    return out_im, after_stats


def grade_with_config(
    rgba: Image.Image,
    pixels: list[tuple[int, int, int, int]],
    before: QuantileStats,
    cfg: GradeConfig,
    lut: list[float],
    apply_skin_guard: bool,
) -> tuple[Image.Image, QuantileStats, float]:
    """Apply adaptive black-floor pull + sigmoidal curve + vibrance for global/fallback targets."""
    if before.p95 <= 0.0:
        return rgba, before, cfg.saturation
    dark_damp = min(1.0, max(0.2, (before.p95 - 40.0) / 80.0))
    cut = min(max(0.0, (before.p5 - 5.5) * cfg.black_pull * dark_damp), cfg.max_black_cut) / 255.0
    hi_scale = (
        min(1.18, max(1.0, cfg.hi_target / max(before.p95, 115.0))) if before.p95 > 90.0 else 1.0
    )
    out_im, after = apply_grade_lut(
        rgba,
        pixels,
        lut,
        cfg.saturation,
        apply_skin_guard=apply_skin_guard,
        black_cut=cut,
        hi_scale=hi_scale,
        preserve_luma=False,
    )
    return out_im, after, cfg.saturation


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
    raw_og: bytes | None,
    cfg: GradeConfig,
    global_lut: list[float],
    workdir: Path,
) -> GradeResult:
    """Decode a BC7 DDS via magick, calibrate against OG or fallback, and encode DXT5 with mipmaps."""
    stem_orig = Path(arcname).stem
    stem = stem_orig.lower()
    src_dds = workdir / f"{stem}_src.dds"
    src_png = workdir / f"{stem}_src.png"
    dst_png = workdir / f"{stem}_dst.png"
    dst_dds = workdir / f"{stem}_dst.dds"

    src_dds.write_bytes(raw_dds)
    subprocess.run(["magick", str(src_dds), str(src_png)], check=True)

    apply_skin_guard = stem not in NON_HUMAN_STEMS
    og_stats: QuantileStats | None = None

    with Image.open(src_png) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
        pixels = get_pixels_rgba(rgba)
        before, rm_sats = compute_quantile_stats(extract_clean_rgb(pixels))

        if cfg.mode == "og-match" and raw_og is not None and before.p95 > 0.0:
            og_path = workdir / f"{stem}_og.gif"
            og_path.write_bytes(raw_og)
            with Image.open(og_path) as im_og:
                og_stats, _ = compute_quantile_stats(extract_clean_rgb(get_pixels_rgba(im_og.convert("RGBA"))))
            fx, fy = solve_og_anchors(before, og_stats, cfg.match_strength)
            pchip_lut = build_pchip_lut(fx, fy)
            sat_k = solve_sat_exponent(
                rm_sats,
                og_stats.mean_sat,
                og_stats.p85_sat,
                cfg.match_strength,
                cfg.sat_scale,
                cfg.max_sat_boost,
            )
            graded_im, after = apply_grade_lut(
                rgba,
                pixels,
                pchip_lut,
                sat_k,
                apply_skin_guard=apply_skin_guard,
                preserve_luma=True,
            )
            strategy = "og-match"
        elif cfg.mode == "og-match" and stem in FALLBACK_CURVES:
            fb_cfg = FALLBACK_CURVES[stem]
            fb_lut = build_sigmoid_lut(fb_cfg.contrast, fb_cfg.midpoint, fb_cfg.gamma)
            graded_im, after, sat_k = grade_with_config(
                rgba, pixels, before, fb_cfg, fb_lut, apply_skin_guard=apply_skin_guard
            )
            strategy = "fallback"
        else:
            graded_im, after, sat_k = grade_with_config(
                rgba, pixels, before, cfg, global_lut, apply_skin_guard=apply_skin_guard
            )
            strategy = "global"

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
    return GradeResult(
        arcname=arcname,
        encoded_bytes=dst_dds.read_bytes(),
        og=og_stats,
        before=before,
        after=after,
        sat_k=sat_k,
        strategy=strategy,
    )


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


def resolve_thief_path(
    thief_arg: Path | None, game_dir_arg: Path | None, thiefee_path: Path, required: bool
) -> Path | None:
    """Resolve base thief.kpf from --thief, --game-dir, or alongside mods/thiefee.kpf."""
    candidates: list[Path] = []
    if thief_arg is not None:
        p = thief_arg.expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"thief.kpf not found: {p}")
        return p
    if game_dir_arg is not None:
        candidates.append(game_dir_arg.expanduser().resolve() / "thief.kpf")
    # If thiefee is <game_dir>/mods/thiefee.kpf, look for <game_dir>/thief.kpf
    if thiefee_path.parent.name.lower() == "mods":
        candidates.append(thiefee_path.parent.parent / "thief.kpf")
    candidates.append(thiefee_path.parent / "thief.kpf")

    for cand in candidates:
        if cand.is_file():
            return cand
    if required:
        raise FileNotFoundError(
            "thief.kpf is required for --mode og-match; pass --thief <path/to/thief.kpf> "
            "or --game-dir <Thief install dir>, or use --mode global."
        )
    return None


def load_og_texture_bytes(thief_path: Path) -> dict[str, bytes]:
    """Read paired OG character .gif textures from thief.kpf keyed by remastered stem."""
    with zipfile.ZipFile(thief_path, "r") as og_zf:
        og_lookup: dict[str, str] = {}
        # Prefer mesh/txt16/ over mesh/txt/ when both exist
        for n in og_zf.namelist():
            nl = n.lower()
            if nl.startswith("mesh/txt/"):
                og_lookup.setdefault(Path(n).name.lower(), n)
        for n in og_zf.namelist():
            nl = n.lower()
            if nl.startswith("mesh/txt16/"):
                og_lookup[Path(n).name.lower()] = n

        og_bytes: dict[str, bytes] = {}
        missing: list[str] = []
        for nd_stem, gif_name in CANONICAL_OG_TEXTURES.items():
            entry = og_lookup.get(gif_name.lower())
            if entry is None:
                missing.append(f"{nd_stem} -> {gif_name}")
            else:
                og_bytes[nd_stem] = og_zf.read(entry)
        if missing:
            raise FileNotFoundError(
                f"Missing expected OG texture(s) in {thief_path}: {', '.join(missing[:5])}"
            )
    return og_bytes


def print_report(results: dict[str, GradeResult], dds_names: list[str], full_report: bool) -> None:
    """Print before/after summary metrics for either all textures or key character samples."""
    print("\nCalibration summary (p5 / med / p95 lum | mean sat):")
    print(f"  {'TEXTURE':18s} | {'SRC':8s} | {'OG':23s} | {'BEFORE':23s} | {'AFTER':23s} | {'satK':4s}")
    print("  " + "-" * 111)
    selected = dds_names if full_report else [n for n in sorted(KEY_REPORT_NAMES) if n in results]
    for name in selected:
        r = results[name]
        og_str = (
            f"{r.og.p5:4.1f}/{r.og.med:5.1f}/{r.og.p95:5.1f} ({r.og.mean_sat:4.1f}%)"
            if r.og is not None
            else "n/a".center(23)
        )
        b_str = f"{r.before.p5:4.1f}/{r.before.med:5.1f}/{r.before.p95:5.1f} ({r.before.mean_sat:4.1f}%)"
        a_str = f"{r.after.p5:4.1f}/{r.after.med:5.1f}/{r.after.p95:5.1f} ({r.after.mean_sat:4.1f}%)"
        print(f"  {Path(name).name:18s} | {r.strategy:8s} | {og_str} | {b_str} | {a_str} | {r.sat_k:4.2f}")


def build_mod_kpf(
    thiefee_path: Path,
    thief_path: Path | None,
    output_path: Path,
    cfg: GradeConfig,
    workers: int,
    dry_run: bool,
    full_report: bool,
) -> None:
    """Read target textures and MTLs from thiefee.kpf, grade them, and write output .kpf."""
    repo_root = Path(__file__).resolve().parent
    modinfo_path = repo_root / "src" / "modinfo.json"
    if not modinfo_path.is_file():
        raise FileNotFoundError(f"Missing {modinfo_path}")

    og_bytes_map: dict[str, bytes] = {}
    if cfg.mode == "og-match":
        assert thief_path is not None
        og_bytes_map = load_og_texture_bytes(thief_path)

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
            paired = sum(1 for n in dds_names if Path(n).stem.lower() in og_bytes_map)
            print(f"Source thiefee : {thiefee_path}")
            print(f"Source thief   : {thief_path or 'unused (--mode global)'}")
            print(
                f"Would grade {len(dds_names)} diffuse DDS files ({paired} OG-paired) "
                f"and patch {len(mtl_entries)} MTL files."
            )
            return

        raw_dds_map = {n: zf.read(n) for n in dds_names}

    global_lut = build_sigmoid_lut(cfg.contrast, cfg.midpoint, cfg.gamma)
    results: dict[str, GradeResult] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(
                    process_dds_entry,
                    name,
                    raw_dds_map[name],
                    og_bytes_map.get(Path(name).stem.lower()),
                    cfg,
                    global_lut,
                    tmp_path,
                )
                for name in dds_names
            ]
            for fut in concurrent.futures.as_completed(futures):
                res = fut.result()
                results[res.arcname] = res

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as out_zf:
        out_zf.write(modinfo_path, "modinfo.json")
        for name in dds_names:
            out_zf.writestr(name, results[name].encoded_bytes)
        for name, mtl_bytes in mtl_entries:
            out_zf.writestr(name, mtl_bytes)

    size_mb = output_path.stat().st_size / (1024 * 1024)
    og_count = sum(1 for r in results.values() if r.strategy == "og-match")
    fb_count = sum(1 for r in results.values() if r.strategy == "fallback")
    print(f"Built {output_path} ({size_mb:.2f} MB)")

    version = str(json.loads(modinfo_path.read_text(encoding="utf-8")).get("version", "")).strip()
    if version:
        release_zip = output_path.parent / f"{MOD_NAME}-{version}.zip"
        tmp_release = release_zip.with_name(release_zip.name + ".tmp")
        try:
            with zipfile.ZipFile(tmp_release, "w", compression=zipfile.ZIP_DEFLATED) as rzf:
                rzf.write(output_path, f"mods/{MOD_NAME}.kpf")
            tmp_release.replace(release_zip)
        finally:
            if tmp_release.exists():
                tmp_release.unlink()
        print(f"Built {release_zip}")

        res_zip = output_path.parent / f"{MOD_NAME}-{version}-res.zip"
        tmp_res = res_zip.with_name(res_zip.name + ".tmp")
        try:
            with zipfile.ZipFile(tmp_res, "w", compression=zipfile.ZIP_DEFLATED) as res_zf:
                for name in dds_names:
                    res_zf.writestr(f"res/{name}", results[name].encoded_bytes)
                for name, mtl_bytes in mtl_entries:
                    res_zf.writestr(f"res/{name}", mtl_bytes)
            tmp_res.replace(res_zip)
        finally:
            if tmp_res.exists():
                tmp_res.unlink()
        print(f"Built {res_zip}")

    print(f"  Graded diffuse textures : {len(dds_names)} ({og_count} OG-matched, {fb_count} fallback)")
    print(f"  Patched MTL materials   : {len(mtl_entries)}")
    print_report(results, dds_names, full_report)


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Grade remastered Thief character textures & materials from thiefee.kpf."
    )
    parser.add_argument("--thiefee", type=Path, default=None, help="Path to mods/thiefee.kpf")
    parser.add_argument(
        "--thief",
        type=Path,
        default=None,
        help="Path to base thief.kpf (auto-detected under --game-dir for --mode og-match)",
    )
    parser.add_argument("--game-dir", type=Path, default=None, help="Thief Remastered install directory")
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "dist" / f"{MOD_NAME}.kpf",
        help=f"Output .kpf path (default: dist/{MOD_NAME}.kpf)",
    )
    parser.add_argument("--install", type=Path, default=None, help="Optional game directory to copy the .kpf into mods/")
    parser.add_argument(
        "--mode",
        choices=("og-match", "global"),
        default="og-match",
        help="Calibration mode: per-character OG matching (default) or single global preset",
    )
    parser.add_argument(
        "--match-strength",
        type=float,
        default=0.85,
        help="Blend strength 0..1 toward each character's OG quantiles in og-match mode (default: 0.85)",
    )
    parser.add_argument(
        "--sat-scale",
        type=float,
        default=1.0,
        help="Multiplier on the per-character saturation delta above 1.0 in og-match mode (default: 1.0)",
    )
    parser.add_argument(
        "--max-sat-boost",
        type=float,
        default=2.8,
        help="Maximum vibrance exponent cap in og-match mode (default: 2.8)",
    )
    parser.add_argument("--saturation", type=float, default=2.0, help="Global mode saturation boost (default: 2.0)")
    parser.add_argument("--contrast", type=float, default=3.8, help="Global mode sigmoidal contrast (default: 3.8)")
    parser.add_argument("--midpoint", type=float, default=0.40, help="Global mode contrast midpoint 0..1 (default: 0.40)")
    parser.add_argument("--gamma", type=float, default=1.06, help="Global mode gamma exponent (default: 1.06)")
    parser.add_argument("--black-pull", type=float, default=0.55, help="Global mode black-floor pull 0..1 (default: 0.55)")
    parser.add_argument("--env-rgb", type=float, default=0.65, help="Environment reflection pass RGB multiplier 0..1 (default: 0.65)")
    parser.add_argument("--no-mtl", action="store_true", help="Skip patching character .mtl environment reflection passes")
    parser.add_argument("--include-weapons", action="store_true", help="Also grade first-person viewmodel & weapon textures")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(8, os.cpu_count() or 4),
        help="Parallel worker count for DDS grading/encoding",
    )
    parser.add_argument("--full-report", action="store_true", help="Print stats for every graded texture")
    parser.add_argument("--dry-run", action="store_true", help="List target file counts without writing output")
    return parser.parse_args()


def main() -> None:
    if shutil.which("magick") is None:
        raise SystemExit(
            "Missing dependency: ImageMagick ('magick') is required on PATH to decode BC7 and encode DXT5 DDS textures."
        )

    args = parse_args()
    thiefee_path = resolve_thiefee_path(args.thiefee, args.game_dir)
    thief_path = resolve_thief_path(
        args.thief, args.game_dir, thiefee_path, required=(args.mode == "og-match")
    )
    cfg = GradeConfig(
        mode=args.mode,
        match_strength=max(0.0, min(1.0, args.match_strength)),
        sat_scale=max(0.0, args.sat_scale),
        max_sat_boost=max(1.0, args.max_sat_boost),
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
    build_mod_kpf(
        thiefee_path,
        thief_path,
        out_path,
        cfg,
        max(1, args.workers),
        args.dry_run,
        args.full_report,
    )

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
