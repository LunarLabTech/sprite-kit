# sprite-kit

Turn **one picture of a character** into a full visual-novel expression set: 15 expressions as transparent PNGs,
plus an overview sheet. It runs on your own GPU through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (a
popular app for making images with AI). By default it uses only **Apache-2.0** models (Qwen-Image-Edit-2511 for the
edits, Z-Image-Turbo if you want it to draw the starting picture too), so the sprites can be used commercially.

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
| GPU memory | about 32 GB of VRAM or unified memory while it runs |
| Disk space | about 31 GB for the edit models (+21 GB more for the optional `base` command), plus about 30 MB per character |
| Internet | only to download the models once |
| Speed here | about 60 s per expression with `--turbo` (15 expressions in about 15 min); a base picture in about 20 s |

The script itself is small: it needs only Python and Pillow. ComfyUI does the heavy work, on this machine or on
another one on your network.

## What you need first
1. **ComfyUI**, installed and starting: see [its install guide](https://github.com/comfyanonymous/ComfyUI#installing).
   Only built-in nodes are used; no custom nodes needed. Tested with ComfyUI 0.49; if ComfyUI says a node "does not
   exist", update it (`git pull` in its folder). On AMD Strix Halo, also copy the one-file crash fix from
   [strix-halo-fixes](https://github.com/LunarLabTech/strix-halo-fixes) (fix 1) into `ComfyUI/custom_nodes/`, or
   ComfyUI crashes on picture edits.
2. **The models**, put into ComfyUI's `models/` folders. For the expressions (about 31 GB):
   ```bash
   cd /path/to/ComfyUI/models
   H=https://huggingface.co
   wget -P diffusion_models   $H/Comfy-Org/Qwen-Image-Edit_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors
   wget -P text_encoders      $H/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors
   wget -P vae                $H/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors
   wget -P loras              $H/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors
   wget -P background_removal $H/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors
   ```
   Only if you want the `base` command to draw a starting picture for you (about 21 GB more):
   ```bash
   wget -P diffusion_models   $H/Comfy-Org/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_bf16.safetensors
   wget -P text_encoders      $H/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors
   wget -P vae                $H/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors
   ```
   No `wget`? Use `curl -L --create-dirs -o <folder>/<file> <url>`, or `sudo apt install wget`.
   The Lightning file is only needed for `--turbo`. Other file names? Edit `MODEL_SETS` and `BASE_MODELS` at the top
   of `sprite_kit.py`. The older Qwen-Image 2.1 setup (non-commercial licence) still works with `--model qwen21`;
   its files are listed in `MODEL_SETS`.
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

**0. (Optional) Let it draw the starting picture.** Describe the character and the clothes; the script adds the
framing (half-body, facing the camera, plain background) that works best for expressions:
```bash
python3 sprite_kit.py base "a young woman with short red hair and a green cardigan, soft anime illustration" --out alice.png
```
It prints the seed it used. Don't like it? Run it again with `--force` for a new one, or `--seed N` to get one back.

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
- Without `--turbo` it takes 40 steps per expression (better detail, about 10 times slower).
- **Best of several tries:** `--takes 4` makes 4 versions of each expression and and keeps the first one that
  still looks like your character. A face check scores every try against the base picture; tries below
  `--min-likeness` (default 0.65) have drifted to another face and are skipped. The score can't tell which expression is
  best (in tests the closest face was a wink instead of a smile), so look at the tries in `cast/Alice/raw/` and keep
  others by name: `--takes 4 --use smile=2,sorry=1` (makes no new pictures, only redoes the upscale and cut-out). It needs OpenCV (`python3 -m pip install opencv-python-headless`); the first run downloads two
  small face models from OpenCV Zoo (YuNet, MIT; SFace, Apache-2.0) to `~/.cache/sprite-kit`. The likeness of every try
  is saved in `cast/Alice/scores.json`, and all tries stay in `cast/Alice/raw/`, so you can pick another one by hand.
  It takes that many times longer.
- **More detail:** `--upscale` makes each picture 4 times larger with Real-ESRGAN before the cut-out. Put
  `RealESRGAN_x4plus_anime_6B.pth` in ComfyUI's `models/upscale_models` (or name another file with `--upscaler`).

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
| `ComfyUI refused the job: … does not exist` (a node name) | ComfyUI is too old for Qwen-Image-Edit-2511 | update ComfyUI (`git pull` in its folder) |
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
- **The script:** MIT (see [LICENSE](LICENSE)).
- **The demo pictures in `demo/`:** released under Apache-2.0, and made only with Apache-2.0 models. The demo
  character Mira is made up: her base picture was drawn by this tool's `base` command (Z-Image-Turbo, `--seed 55`),
  and her expressions were made with the default `expressions … --turbo` (Qwen-Image-Edit-2511).
- **The models keep their own licences.** The default ones are all Apache-2.0:
  [Qwen-Image-Edit-2511](https://huggingface.co/Qwen/Qwen-Image-Edit-2511),
  [Qwen2.5-VL-7B](https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct) (its text encoder),
  [Qwen-Image-Edit-2511-Lightning](https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning),
  [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) with its Qwen3-4B text encoder, and the Flux
  autoencoder (`ae.safetensors`) it uses. BiRefNet (the cutout) is MIT.
- **Optional, for `--takes` and `--upscale`:** the [OpenCV Zoo](https://github.com/opencv/opencv_zoo) face models
  YuNet (MIT) and SFace (Apache-2.0), and Real-ESRGAN `RealESRGAN_x4plus_anime_6B` (BSD-3-Clause).
- **`--model qwen21`** uses Qwen-Image 2.1 under the
  [Qwen Research licence](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE), which is **non-commercial**:
  check it before you use those sprites in anything you sell.
