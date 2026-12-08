# Classic Character Contrast (`classic_character_contrast.kpf`)

**Author:** Aftonstjarna

Deepens character shadow contrast, restores rich cloth and armor saturation,
and tones down the cool environment-map reflection washout on **Remastered
Graphics** character models so they match the look of the original *Thief*
models. Each character is calibrated individually against its own original
texture in `thief.kpf` rather than using a single global preset. Install the
prebuilt `classic_character_contrast.kpf` directly, or use the included
`grade_characters.py` script to rebuild it locally with custom settings.

## Installation

1. Download `classic_character_contrast.kpf` from the
   [latest GitHub release](https://github.com/Aftonstjarna/thief-classic-character-contrast/releases/latest).
2. Open your *Thief: The Dark Project Remastered* install folder
   (In Steam: right-click the game → **Manage** → **Browse local files**).
3. Copy `classic_character_contrast.kpf` into the `mods/` folder.
4. Launch the game, open **Extras** → **Mods**, enable **Classic Character
   Contrast**, make sure it is sorted **above Remastered Graphics**, and click
   **Apply**.
   - Fully composable with **No Enemy Dark Glow** (`no_enemy_glow.kpf`).

### Alternative: Extract into `res/` (avoids load-order issues)

The game's default `uber_mod_path` (`./res+kpf:/ubermod`) loads
`$GAME_DIR/res/` at highest priority (above **Remastered Graphics**, Fan
Missions, and `mods/`), requiring no `cam_mod.ini` edits or `-local` launch
flag:

1. Open `classic_character_contrast.kpf` as a `.zip` archive (for example with
   7-Zip, WinRAR, or `unzip`) and extract its `mesh/` folder into
   `$GAME_DIR/res/` (producing `$GAME_DIR/res/mesh/txt16/...`; `modinfo.json`
   is not needed in `res/`).
2. Make sure `classic_character_contrast.kpf` is not also enabled in
   **Extras** → **Mods** (remove it from `$GAME_DIR/mods/` if previously copied
   there).
3. To uninstall or disable later, delete the extracted files under
   `$GAME_DIR/res/mesh/txt16/`.

## What It Changes

- Grades all **59** remastered character diffuse textures under
  `mesh/txt16/*.dds` using per-character monotone cubic Hermite (PCHIP)
  luminance matching and vibrance saturation matching calibrated against each
  character's paired original `.gif` texture in `thief.kpf` (with UV-padding
  filtering, skin-hue moderation on humans, gentle fallback curves for
  unpaired textures `ND-ghead`, `ND-teeth`, `ND-skeleton`, and `ND-burrick_h`,
  preserved alpha channels, and full DXT5 mipmaps; specular maps `*_s.dds` and
  props/FX are left unchanged).
- Replaces `blend DST_COLOR SRC_COLOR` with `blend DST_COLOR ZERO` and `RGB
  0.65 0.65 0.65` in the `env/env_def` pass of the **49** `specular_special`
  character `.mtl` files while leaving the rim-light passes untouched.

## Rebuilding & Custom Tuning

### Prerequisites

- **Python 3.10+** with **Pillow** (`pip install pillow`)
- **ImageMagick** (`magick` on `PATH`, used to decode BC7 `.dds` textures and
  encode DXT5 `.dds` textures with full mipmaps)

### Building Locally

1. Locate your *Thief: The Dark Project Remastered* install folder (`$GAME_DIR`)
   (In Steam: right-click the game → **Manage** → **Browse local files**).
2. Generate `dist/classic_character_contrast.kpf` from your local `thief.kpf`
   and `mods/thiefee.kpf`:
   ```sh
   python3 grade_characters.py --game-dir "$GAME_DIR"
   ```
   To also copy the generated `.kpf` directly into `$GAME_DIR/mods/`:
   ```sh
   python3 grade_characters.py --game-dir "$GAME_DIR" --install "$GAME_DIR"
   ```

### Tuning Options

All calibration and material parameters can be customized on the command line:

- `--mode og-match`: Calibration mode: `og-match` (default, per-character PCHIP
  luminance + vibrance calibration against `thief.kpf`) or `global` (single
  global sigmoid + black-pull preset).
- `--thief <path/to/thief.kpf>`: Explicit path to base `thief.kpf` (detected
  automatically under `--game-dir` or alongside `mods/thiefee.kpf`).
- `--match-strength 0.85`: Blend strength (`0..1`) toward each character's
  original quantiles in `og-match` mode.
- `--sat-scale 1.0`: Multiplier on the per-character saturation delta above
  `1.0` in `og-match` mode.
- `--max-sat-boost 2.8`: Maximum vibrance exponent cap in `og-match` mode.
- `--full-report`: Print the full OG vs. Before → After table for all graded
  textures.
- `--env-rgb 0.65`: Multiplier for the `env/env_def` reflection pass in
  character `.mtl` files (`0.0` disables env reflections; `--no-mtl` skips `.mtl`
  edits completely).
- `--include-weapons`: Also grade first-person viewmodels and weapon textures.
- Global-mode tuning flags (`--mode global`): `--saturation 2.0`, `--contrast
  3.8`, `--midpoint 0.40`, `--gamma 1.06`, `--black-pull 0.55`.

## Changelog

### v1.1.0
- Replaced the single global grading curve with per-character OG calibration:
  55 paired characters match their individual original `.gif` textures in
  `thief.kpf` using monotone PCHIP luminance curves and luminance-preserving
  vibrance saturation matching (with UV-padding exclusion and skin-hue
  protection).
- Fixed Undead Thief Woman (`ND-unthglw.dds` and `ND-unthglw.mtl`) being skipped,
  bringing coverage to all 59 remastered character diffuse textures and 49
  `specular_special` `.mtl` files, with tailored gentle fallbacks for
  `ND-ghead`, `ND-teeth`, `ND-skeleton`, and `ND-burrick_h`.
- Added `--mode`, `--thief`, `--match-strength`, `--sat-scale`,
  `--max-sat-boost`, and `--full-report` options to `grade_characters.py`.
- Documented alternative `res/` (`uber_mod_path`) loose-file extraction
  install to avoid Mods menu load-order resets.

### v1.0.0
- Initial release: prebuilt `classic_character_contrast.kpf` grading the 58
  remastered character diffuse textures (`mesh/txt16/*.dds`) for deeper shadow
  contrast and richer cloth/armor saturation, and toning down the `env/env_def`
  metallic reflection pass across 48 character `.mtl` files to match the
  original *Thief* character look.
- Includes `grade_characters.py` for rebuilding the `.kpf` locally with custom
  grading and material parameters.

## AI Notice

This mod and its documentation were created with AI assistance; the maintainer
reviews and playtests all output.
