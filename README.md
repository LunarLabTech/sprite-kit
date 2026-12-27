# sprite-kit

Turn **one picture of a character** into a full visual-novel expression set: 15 expressions as transparent PNGs,
plus an overview sheet. It runs on your own GPU through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (a
popular app for making images with AI) and the Qwen-Image 2.1 image model.

![15 expressions of the demo character Mira](demo/Mira/sheet.png)

Each expression is an **edit of the same base picture**, not a new picture. The face, outfit, pose and framing stay
identical, so the sprites swap cleanly in a game, a chat app or a visual novel. A second model (BiRefNet) then cuts
the background out.

## Will it work on my machine?
| | |
|---|---|
| Tested on | Ubuntu 26.04 with ComfyUI 0.49 on an AMD Ryzen AI MAX+ 395 (Radeon 8060S, 128 GB unified memory), ROCm 7.2 |
| Script tested on | Python 3.9, 3.10, 3.11, 3.12, 3.13 and 3.14 (clean containers) |
| Should work on | any OS where ComfyUI runs, including NVIDIA GPUs. **Not tested** there. |
| GPU memory | about 40 GB of VRAM or unified memory while it runs |
| Disk space | about 34 GB for the models, plus about 30 MB per character |
| Internet | only to download the models once |
| Speed here | about 90 s per expression with `--turbo` (15 expressions in 23 min) |

The script itself is small: it needs only Python and Pillow. ComfyUI does the heavy work, on this machine or on
another one on your network.

## What you need first
1. **ComfyUI**, installed and starting: see [its install guide](https://github.com/comfyanonymous/ComfyUI#installing).
   Only built-in nodes are used; no custom nodes needed. Tested with ComfyUI 0.49; if ComfyUI says a node "does not
   exist", update it (`git pull` in its folder). On AMD Strix Halo, also copy the one-file crash fix from
   [strix-halo-fixes](https://github.com/LunarLabTech/strix-halo-fixes) (fix 1) into `ComfyUI/custom_nodes/`, or
   ComfyUI crashes on picture edits.
2. **The models**, put into ComfyUI's `models/` folders (about 34 GB in total):
   ```bash
   cd /path/to/ComfyUI/models
   Q=https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main
   wget -P diffusion_models   $Q/diffusion_models/qwen_image_2.1_bf16.safetensors
   wget -P text_encoders      $Q/text_encoders/qwen3vl_8b_bf16.safetensors
   wget -P vae                $Q/vae/qwen_image_2.1_vae_bf16.safetensors
   wget -P loras              $Q/loras/qwen_image_2.1_turbo_lora_avg_rank_178_bf16.safetensors
   wget -P background_removal https://huggingface.co/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors
   ```
   No `wget`? Use `curl -L --create-dirs -o <folder>/<file> <url>`, or `sudo apt install wget`.
   The turbo file is only needed for `--turbo`. Other file names? Edit `MODELS` at the top of `sprite_kit.py`.
3. **Python 3.9 or newer with Pillow:**
   ```bash
   git clone https://github.com/LunarLabTech/sprite-kit && cd sprite-kit
   sudo apt install python3-pil          # Ubuntu/Debian; other systems: python3 -m pip install pillow
   ```
   (On Ubuntu 23.04+ and Debian 12+, plain `pip install` outside a virtual environment is refused. Use the apt
   package, or `python3 -m venv .venv && .venv/bin/pip install pillow` and run the script with `.venv/bin/python`.)

## How to use it
Start ComfyUI first, in its own terminal (it listens on port 8188):
```bash
cd /path/to/ComfyUI && .venv/bin/python main.py      # or however you normally start it
```
Check it answers: `curl -s http://127.0.0.1:8188/system_stats` prints some JSON. Then, in another terminal in the
`sprite-kit` folder:

**1. Make the expressions for one character.** `alice.png` is your picture (any path works). It should show one
person, ideally from mid-thigh up:
```bash
python3 sprite_kit.py expressions alice.png --out cast/Alice --turbo
```
It prints one line per expression and writes `cast/Alice/neutral.png`, `smile.png`, … and `sheet.png`.
- **Resumable:** run it again and it skips what's done and retries what failed.
- Redo two expressions you don't like: `python3 sprite_kit.py expressions alice.png --out cast/Alice --only smile,laugh --force`
  (`--only` picks them, `--force` overwrites them). `--no-cutout` keeps the background.
- `--comfy http://other-pc:8188` uses ComfyUI on another machine. Pictures travel over ComfyUI's HTTP API.
- `python3 sprite_kit.py expressions --list` shows the 15 expressions and what each asks for.

**2. Rebuild the overview sheet** after you delete or replace a sprite:
```bash
python3 sprite_kit.py sheet cast/Alice
```

**3. Pick favourites in the browser** when you made several versions of a character:
```bash
python3 sprite_kit.py pick cast/          # then open http://127.0.0.1:8199
```
It shows one sub-folder per character and saves your choices to `cast/picks.json` (character name → chosen file),
which your game or app can read. It merges new choices in and never removes old ones. `--port 8200` if 8199 is
taken. Stop it with Ctrl+C.

## What it changes on your computer
Nothing outside the folders you give it: the `--out` folder (the 15 transparent sprites, `base.png` (a copy of your picture), `raw/` copies before the cutout, `sheet.png`)
and `picks.json` in the picker's folder. ComfyUI keeps its usual copies of inputs and outputs in its own
`input/` and `output/` folders. **To remove it,** delete the `sprite-kit` folder and the model files.

## Troubleshooting
| You see | Cause | Fix |
|---|---|---|
| `ComfyUI is not answering at http://127.0.0.1:8188` | ComfyUI isn't running, or runs on another port or machine | start it, or pass `--comfy URL` |
| `Pillow is missing` | Pillow isn't installed for this Python | `python3 -m pip install pillow` |
| `give a base picture and --out DIR` | an argument is missing | see step 1 above |
| `ComfyUI refused the job: UNETLoader: Value not in list: unet_name: '…' not in [...]` | a model file is missing, or is in the wrong folder | check the folders in "What you need first", then restart ComfyUI so it sees new files |
| ComfyUI crashes or exits on AMD | the Conv3d crash | [strix-halo-fixes](https://github.com/LunarLabTech/strix-halo-fixes) fix 1 |
| `Address already in use` from the picker | something else uses port 8199 | `--port 8200` |
| An expression looks the same as the base | the edit was too weak for a small face | use a closer base picture, then `--only <name> --force` |

## Tips learned the hard way
- **Start from a good base.** Every expression inherits its flaws. Spend your time on the base picture.
- **Faces need pixels.** In a full-body picture the face is small, and expressions come out weaker. A mid-thigh-up
  framing works best.
- **Making a new base with an edit model?** If it just copies your reference, your prompt is too close to the
  picture: ask for a new pose, angle or lighting. The expression edits *should* copy, and they do.
- **To keep an identity and change everything else,** give the model only a face crop as the reference.

## Known limits
- Expressions only. It doesn't change pose, outfit or angle, and it doesn't animate.
- One person per picture. Group pictures give unpredictable results.
- Subtle expressions work best; big cartoon faces are not what the prompts ask for.

## Licence
The script is MIT (see [LICENSE](LICENSE)). The models keep their own licences:
- Qwen-Image 2.1 and its text encoder: [Qwen Research licence](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE),
  **non-commercial**. Check it before you use sprites in anything you sell.
- BiRefNet: MIT.

The demo character Mira is made up and was made with this tool. The demo pictures in `demo/` were made
with Qwen-Image 2.1, so they are **not** covered by the MIT licence: treat them as samples under the
Qwen Research licence (research and evaluation only), not as art to reuse.
