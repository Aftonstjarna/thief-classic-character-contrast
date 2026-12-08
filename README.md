# Classic Character Contrast (`classic_character_contrast.kpf`)

**Author:** Aftonstjarna

Deepens character shadow contrast, restores rich cloth and armor saturation,
and tones down the cool environment-map reflection washout on **Remastered
Graphics** character models so they match the look of the original *Thief*
models. Install the prebuilt `classic_character_contrast.kpf` directly, or use
the included `grade_characters.py` script to rebuild it locally with custom
settings.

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

## What It Changes

- Grades the 58 remastered character diffuse textures under `mesh/txt16/*.dds`
  (preserving alpha channels and generating full DXT5 mipmaps; specular maps
  `*_s.dds` and props/FX are left unchanged).
- Replaces `blend DST_COLOR SRC_COLOR` with `blend DST_COLOR ZERO` and `RGB
  0.65 0.65 0.65` in the `env/env_def` pass of the 48 `specular_special`
  character `.mtl` files while leaving the rim-light passes untouched.

## Rebuilding & Custom Tuning

### Prerequisites

- **Python 3.10+** with **Pillow** (`pip install pillow`)
- **ImageMagick** (`magick` on `PATH`, used to decode BC7 `.dds` textures and
  encode DXT5 `.dds` textures with full mipmaps)

### Building Locally

1. Locate your *Thief: The Dark Project Remastered* install folder (`$GAME_DIR`)
   (In Steam: right-click the game → **Manage** → **Browse local files**).
2. Generate `dist/classic_character_contrast.kpf` from your local
   `mods/thiefee.kpf`:
   ```sh
   python3 grade_characters.py --game-dir "$GAME_DIR"
   ```
   To also copy the generated `.kpf` directly into `$GAME_DIR/mods/`:
   ```sh
   python3 grade_characters.py --game-dir "$GAME_DIR" --install "$GAME_DIR"
   ```

### Tuning Options

All color-grading and material parameters can be customized on the command line:

- `--saturation 2.0`: Vibrance-style saturation boost (`1.0` = unchanged). Skin
  hues receive a moderated boost so faces stay natural while reds, blues, and
  golds pop.
- `--contrast 3.8`: Sigmoidal luminance contrast strength.
- `--midpoint 0.40`: Luminance midpoint for the S-curve (`0..1`).
- `--gamma 1.06`: Luminance gamma adjustment.
- `--black-pull 0.55`: Adaptive removal of the raised black floor (`0..1`),
  damped on already-dark textures so shadow detail is preserved.
- `--env-rgb 0.65`: Multiplier for the `env/env_def` reflection pass in
  character `.mtl` files (`0.0` disables env reflections; `--no-mtl` skips `.mtl`
  edits completely).
- `--include-weapons`: Also grade first-person viewmodels and weapon textures.

## Changelog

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
