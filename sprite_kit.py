#!/usr/bin/env python3
"""sprite-kit: visual-novel expression sets from ONE character picture, with a local ComfyUI.
Default models are Apache-2.0: Qwen-Image-Edit-2511 for the edits, Z-Image-Turbo for making a base picture.

Every expression is an *edit* of the same base picture, so face, outfit, pose and framing stay identical and the
sprites swap cleanly in a game or chat UI. Each result is cut out (BiRefNet) to a transparent PNG.

  python3 sprite_kit.py base "a young woman with short red hair, green cardigan" --out alice.png   # make a base picture
  python3 sprite_kit.py expressions base.png --out Alice/          # 15 expressions + sheet.png (resumable)
  python3 sprite_kit.py expressions base.png --out Alice/ --only smile,laugh
  python3 sprite_kit.py sheet Alice/                              # rebuild the overview sheet
  python3 sprite_kit.py pick cast/                                # browser page to pick one picture per character
  python3 sprite_kit.py expressions --list                        # show the expression list
  python3 sprite_kit.py expressions base.png --out Alice/ --takes 4 --upscale   # best of 4 takes per expression, 4x detail

Needs only the Python standard library and Pillow. Optional: opencv-python-headless for --takes (face check, below). ComfyUI can run on this machine or another one (--comfy URL):
pictures go in and out through ComfyUI's HTTP API.
"""
import argparse, json, mimetypes, random, sys, time, urllib.error, urllib.parse, urllib.request, uuid, http.server, socketserver
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("Pillow is missing:  pip install pillow")

# File names as ComfyUI sees them (models/diffusion_models, text_encoders, vae, loras, background_removal).
# steps/cfg: normal run; turbo_steps: with the speed LoRA (--turbo), which always runs at cfg 1.
MODEL_SETS = {
    "edit2511": {   # Qwen-Image-Edit-2511 (Apache-2.0) + Lightning 4-step LoRA (Apache-2.0). The default.
        "unet": "qwen_image_edit_2511_fp8mixed.safetensors", "clip": "qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "vae": "qwen_image_vae.safetensors", "turbo": "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
        "steps": 40, "cfg": 4.0, "turbo_steps": 4},
    "qwen21": {     # Qwen-Image 2.1 (Qwen Research licence: NON-commercial). The original model of this tool.
        "unet": "qwen_image_2.1_bf16.safetensors", "clip": "qwen3vl_8b_bf16.safetensors",
        "vae": "qwen_image_2.1_vae_bf16.safetensors", "turbo": "qwen_image_2.1_turbo_lora_avg_rank_178_bf16.safetensors",
        "steps": 25, "cfg": 1.0, "turbo_steps": 8},
}
BASE_MODELS = {   # Z-Image-Turbo (Apache-2.0), for the `base` command
    "unet": "z_image_turbo_bf16.safetensors", "clip": "qwen_3_4b.safetensors", "vae": "ae.safetensors"}
CUTOUT = "birefnet.safetensors"   # BiRefNet (MIT)

EXPR = [  # id, what the face does (subtle and believable works better than big cartoon faces)
    ("neutral", "a calm, relaxed neutral expression, mouth closed"),
    ("talk", "a calm friendly expression while speaking: mouth slightly open mid-word"),
    ("smile", "a warm gentle closed-mouth smile, relaxed eyes"),
    ("smile_talk", "a warm smile while speaking: mouth open mid-word, cheerful eyes"),
    ("laugh", "a genuine light laugh: eyes slightly squinted with joy, open smiling mouth"),
    ("excited", "an excited bright expression: eyes wide and sparkling, a big open smile, eyebrows raised"),
    ("thinking", "a thoughtful expression: eyes looking up and to the side, lips pressed slightly, one eyebrow a little raised"),
    ("curious", "a curious interested expression: head tilted very slightly, eyebrows raised a little, a small smile"),
    ("surprised", "a lightly surprised expression: eyes wider than normal, eyebrows raised, lips slightly parted"),
    ("proud", "a proud, impressed expression: a confident warm smile and an approving look"),
    ("encouraging", "a supportive encouraging expression: a soft kind smile, gentle eyes, a reassuring look"),
    ("concerned", "a caring, concerned expression: eyebrows drawn slightly together and raised at the inner ends, a small soft frown"),
    ("concerned_talk", "a caring concerned expression while speaking: brows slightly drawn together, mouth open mid-word"),
    ("confused", "a puzzled expression: one eyebrow raised, the other lowered, mouth slightly pulled to one side"),
    ("sorry", "an apologetic expression: an awkward small smile, eyebrows tilted up in the middle, eyes glancing slightly down"),
]

EDIT = ("Edit <image1>: keep the exact same person, the same face, face shape and identity, eye colour, hair, clothing, body, "
        "pose, camera framing, size and position in the frame, lighting and the background completely unchanged. Change ONLY "
        "the facial expression to {what}. Subtle and natural, not exaggerated, same rendering style. Exactly one person, no text.")


def _explain(body):
    """turn ComfyUI's error JSON into one readable line, e.g. 'UNETLoader: unet_name: Value not in list: ...'"""
    try: d = json.loads(body)
    except ValueError: return body[:300].decode(errors="replace")
    msgs = [f"{n.get('class_type', '?')}: " + "; ".join(f"{x.get('message', '')}: {x.get('details', '')}".strip(": ")
                                                         for x in n.get("errors", []))
            for n in (d.get("node_errors") or {}).values()]
    return " | ".join(msgs) or d.get("error", {}).get("message", "") or str(d)[:300]


class Comfy:
    def __init__(self, url): self.url = url.rstrip("/")

    def _req(self, path, data=None, headers=None, timeout=60):
        r = urllib.request.Request(self.url + path, data=data, headers=headers or {})
        try:
            return urllib.request.urlopen(r, timeout=timeout).read()
        except urllib.error.HTTPError as e:   # ComfyUI explains a refused job (e.g. a missing model) in the body
            raise RuntimeError(f"ComfyUI refused the job: {_explain(e.read())}") from None

    def check(self):
        try: self._req("/system_stats", timeout=5)
        except Exception: sys.exit(f"ComfyUI is not answering at {self.url}. Start it first (or pass --comfy URL).")

    def upload(self, path):
        """Send a picture to ComfyUI's input folder; returns the name to use in LoadImage."""
        b = uuid.uuid4().hex; name = f"spritekit_{uuid.uuid4().hex[:8]}{Path(path).suffix}"
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
                f"Content-Type: {mimetypes.guess_type(name)[0] or 'image/png'}\r\n\r\n").encode() + Path(path).read_bytes() + \
               f"\r\n--{b}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{b}--\r\n".encode()
        return json.loads(self._req("/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={b}"}))["name"]

    def run(self, graph, out, timeout=1800):
        pid = json.loads(self._req("/prompt", json.dumps({"prompt": graph, "client_id": str(uuid.uuid4())}).encode(),
                                   {"Content-Type": "application/json"}))["prompt_id"]
        t = time.time()
        while time.time() - t < timeout:
            h = json.loads(self._req(f"/history/{pid}", timeout=30))
            if pid in h:
                st = h[pid].get("status", {})
                if st.get("status_str") == "error":
                    raise RuntimeError("ComfyUI error: " + json.dumps(st.get("messages", []))[-1200:])
                for node in h[pid]["outputs"].values():
                    for im in node.get("images", []):
                        q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                        Path(out).parent.mkdir(parents=True, exist_ok=True)
                        Path(out).write_bytes(self._req(f"/view?{q}", timeout=120))
                        return out
            time.sleep(2)
        raise TimeoutError("ComfyUI took too long")


def edit_graph(img, prompt, w, h, seed, model, turbo, steps=None):
    M = MODEL_SETS[model]
    steps = steps or (M["turbo_steps"] if turbo else M["steps"])
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": M["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": M["clip"], "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": M["vae"]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "spritekit"}},
        "10": {"class_type": "LoadImage", "inputs": {"image": img}},
    }
    model_out = ["1", 0]
    if turbo:
        g["19"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model_out, "lora_name": M["turbo"], "strength_model": 1.0}}
        model_out = ["19", 0]
    if model == "qwen21":
        g["5"] = {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "negative_prompt": "",
                                                                      "resolution": 1024, "images.image_1": ["10", 0]}}
        g["6"] = {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}}
        g["4"] = {"class_type": "QwenImage21Cache", "inputs": {"model": model_out, "device": "auto", "dtype": "default"}}
        pos, neg, latent, cfg = ["5", 0], ["5", 1], ["6", 0], M["cfg"]
    else:   # Qwen-Image-Edit-2511, wired like ComfyUI's own 2511 template
        g["11"] = {"class_type": "ImageScale", "inputs": {"image": ["10", 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"}}
        g["12"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "image1": ["11", 0]}}
        g["13"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": "", "image1": ["11", 0]}}
        g["14"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["12", 0], "reference_latents_method": "index_timestep_zero"}}
        g["15"] = {"class_type": "FluxKontextMultiReferenceLatentMethod", "inputs": {"conditioning": ["13", 0], "reference_latents_method": "index_timestep_zero"}}
        g["16"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": model_out, "shift": 3.1}}
        g["4"] = {"class_type": "CFGNorm", "inputs": {"model": ["16", 0], "strength": 1.0}}
        g["6"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["11", 0], "vae": ["3", 0]}}
        pos, neg, latent, cfg = ["14", 0], ["15", 0], ["6", 0], 1.0 if turbo else M["cfg"]
    g["7"] = {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": pos, "negative": neg, "latent_image": latent,
              "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}}
    return g


def base_graph(prompt, w, h, seed):
    """Z-Image-Turbo text-to-image, settings from ComfyUI's own Z-Image-Turbo workflow (8 steps, cfg 1)."""
    B = BASE_MODELS
    return {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": B["unet"], "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": B["clip"], "type": "lumina2", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": B["vae"]}},
            "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
            "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "low quality, bad anatomy, extra fingers, extra limbs, text, watermark"}},
            "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "8": {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0],
                  "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1.0}},
            "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
            "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "spritekit_base"}}}


BASE = ("{what}. Half-body portrait: one person only, framed from the head down to the hips, the face large and clear in the "
        "upper third of the picture, facing the camera, shoulders straight, arms relaxed, "
        "calm neutral expression, mouth closed, looking at the viewer. Plain light grey studio background, soft even lighting. "
        "Clean, detailed character art for a visual novel. No text.")


def cutout_graph(img):
    return {"1": {"class_type": "LoadImage", "inputs": {"image": img}},
            "2": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": CUTOUT}},
            "3": {"class_type": "RemoveBackground", "inputs": {"image": ["1", 0], "bg_removal_model": ["2", 0], "resolution": 1024}},
            "4": {"class_type": "InvertMask", "inputs": {"mask": ["3", 0]}},
            "5": {"class_type": "JoinImageWithAlpha", "inputs": {"image": ["1", 0], "alpha": ["4", 0]}},
            "6": {"class_type": "SaveImage", "inputs": {"images": ["5", 0], "filename_prefix": "spritekit_cut"}}}


# ---------------- face check for --takes (optional: pip install opencv-python-headless) ----------------
# OpenCV Zoo models, downloaded once to ~/.cache/sprite-kit: YuNet face detector (MIT) + SFace face recognizer (Apache-2.0).
FACE_MODELS = {"face_detection_yunet_2023mar.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
               "face_recognition_sface_2021dec.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"}
UPSCALER = "RealESRGAN_x4plus_anime_6B.pth"   # ComfyUI models/upscale_models (BSD-3-Clause); --upscaler for another one


class FaceCheck:
    """How much a picture's face looks like the base picture's face (cosine, about 0.6-1.0 for the same character)."""
    def __init__(self):
        try: import cv2, numpy  # noqa: F401
        except ImportError: sys.exit("--takes needs OpenCV to compare faces:  pip install opencv-python-headless   (or use --takes 1)")
        import cv2
        d = Path.home() / ".cache" / "sprite-kit"; d.mkdir(parents=True, exist_ok=True)
        for name, url in FACE_MODELS.items():
            if not (d / name).exists():
                print(f"downloading {name} (OpenCV Zoo) ...", flush=True); tmp = d / (name + ".part")
                tmp.write_bytes(urllib.request.urlopen(url, timeout=120).read()); tmp.rename(d / name)
        self.cv2, self.dir = cv2, d
        self.rec = cv2.FaceRecognizerSF.create(str(d / "face_recognition_sface_2021dec.onnx"), "")

    def vec(self, path):
        import numpy as np
        cv2 = self.cv2; im = Image.open(path).convert("RGBA"); bg = Image.new("RGBA", im.size, (128, 128, 132, 255)); bg.alpha_composite(im)
        img = cv2.cvtColor(np.asarray(bg.convert("RGB")), cv2.COLOR_RGB2BGR); h, w = img.shape[:2]; s = 640 / max(h, w)
        small = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))))
        det = cv2.FaceDetectorYN.create(str(self.dir / "face_detection_yunet_2023mar.onnx"), "", (small.shape[1], small.shape[0]), 0.6)
        _, f = det.detect(small)
        if f is None: return None
        f = max(f, key=lambda r: r[2] * r[3]).copy(); f[:14] /= s
        v = self.rec.feature(self.rec.alignCrop(img, f))[0]; return v / np.linalg.norm(v)

    def like(self, a, b):
        return None if a is None or b is None else float(a @ b)


def upscale_graph(img, model):
    return {"1": {"class_type": "LoadImage", "inputs": {"image": img}},
            "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model}},
            "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
            "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "spritekit_up"}}}


def snap(v):  # Qwen-Image wants sizes in steps of 16
    return max(256, int(round(v / 16)) * 16)


def cmd_expressions(a):
    if a.list:
        for e, what in EXPR: print(f"{e:15} {what}")
        return
    if not a.base or not a.out: sys.exit("give a base picture and --out DIR")
    C = Comfy(a.comfy); C.check()
    out = Path(a.out); (out / "raw").mkdir(parents=True, exist_ok=True)
    base = out / "base.png"
    if not base.exists(): Image.open(a.base).convert("RGB").save(base)
    w, h = Image.open(base).size
    W, H = snap(w), snap(h)
    only = set(a.only.split(",")) if a.only else None
    ref = None
    use = {k: int(v) for k, v in (x.split("=") for x in a.use.split(","))} if a.use else {}
    if use and a.takes < 2: sys.exit("--use picks one of several takes: give --takes too (the same number as before)")
    if use and not only: only = set(use)   # --use alone touches only the expressions it names
    fc = FaceCheck() if a.takes > 1 else None
    bv = fc.vec(base) if fc else None
    if fc and bv is None: print("note: no face found in the base picture, so takes can't be compared; the first take is used", flush=True)
    scores_f = out / "scores.json"; scores = json.loads(scores_f.read_text()) if scores_f.exists() else {}
    for eid, what in EXPR:
        if only and eid not in only: continue
        final, raw = out / f"{eid}.png", out / "raw" / f"{eid}.png"
        pin = use.get(eid)                   # --use smile=2: that take, chosen by eye (no new pictures are made)
        if final.exists() and not a.force and pin is None: continue
        t = time.time()
        try:
            if not raw.exists() or a.force or pin is not None:
                ref = ref or C.upload(base)
                seed = a.seed if a.seed is not None else random.Random(eid + str(w * h)).randint(0, 10**9)
                takes = []
                for k in range(a.takes):   # several tries; the face check drops the ones that stopped looking like the character
                    tk = raw if a.takes == 1 else out / "raw" / f"{eid}_take{k}.png"
                    if not tk.exists() or (a.force and pin is None): C.run(edit_graph(ref, EDIT.format(what=what), W, H, seed + k, a.model, a.turbo, a.steps), tk)
                    takes.append((fc.like(bv, fc.vec(tk)) if fc and bv is not None else None, k, tk))
                if a.takes > 1:
                    # The likeness score only says "still the same character". It can't rank expressions: in tests the
                    # closest face was a wink instead of a smile, and the furthest one a glance instead of "sorry".
                    # So: the first take that passes; pick another one by eye with --use.
                    ok = [x for x in takes if x[0] is not None and x[0] >= a.min_likeness]
                    if pin is not None:
                        if not 0 <= pin < len(takes): sys.exit(f"--use {eid}={pin}: there are takes 0 to {len(takes) - 1}")
                        best = takes[pin]
                    else: best = ok[0] if ok else max(takes, key=lambda x: -1 if x[0] is None else x[0])
                    Image.open(best[2]).save(raw)
                    scores[eid] = {"picked": best[1], "by": "hand" if pin is not None else "first take that looks like the character" if ok else "closest face (no take passed)", "likeness": {str(k): None if v is None else round(v, 3) for v, k, _ in takes}}
                    scores_f.write_text(json.dumps(scores, indent=1))
                if a.upscale: C.run(upscale_graph(C.upload(raw), a.upscaler), raw)   # 4x detail before the cut-out
            if a.no_cutout: Image.open(raw).save(final)
            else: C.run(cutout_graph(C.upload(raw)), final)
            sc = scores.get(eid, {}); note = f"  take {sc['picked']} of {a.takes}, likeness {sc['likeness'][str(sc['picked'])]}" if sc and a.takes > 1 else ""
            print(f"{eid:15} {time.time() - t:5.0f}s  {final}{note}", flush=True)
        except Exception as e:   # one bad picture shouldn't stop the set; run again to retry
            print(f"{eid:15} FAILED  {e}", flush=True)
            if "refused the job" in str(e): sys.exit("Stopped: every expression would fail the same way. Fix the cause above and run again.")
    make_sheet(out)


def cmd_base(a):
    if not a.description or not a.out: sys.exit('give a description and --out FILE.png, e.g.  base "a young woman with short red hair" --out alice.png')
    out = Path(a.out)
    if out.suffix.lower() != ".png": sys.exit("--out must be a .png file")
    if out.exists() and not a.force: sys.exit(f"{out} exists: pass --force to replace it")
    C = Comfy(a.comfy); C.check(); out.parent.mkdir(parents=True, exist_ok=True)
    seed = a.seed if a.seed is not None else random.randint(0, 10**9)
    t = time.time(); C.run(base_graph(BASE.format(what=a.description.strip().rstrip(".")), snap(a.width), snap(a.height), seed), out)
    print(f"base  {time.time() - t:5.0f}s  {out}  (seed {seed}; same seed + same words = same picture)", flush=True)


def make_sheet(d, title=None):
    d = Path(d)
    ims = [(e, d / f"{e}.png") for e, _ in EXPR if (d / f"{e}.png").exists()]
    if not ims: return print("no expression pictures in", d)
    tw, th, cols = 256, 384, 5
    rows = (len(ims) + cols - 1) // cols
    S = Image.new("RGB", (cols * tw, rows * (th + 28) + 50), (24, 22, 30)); dr = ImageDraw.Draw(S)
    try: f, F = ImageFont.truetype("DejaVuSans.ttf", 18), ImageFont.truetype("DejaVuSans-Bold.ttf", 28)
    except OSError: f = F = ImageFont.load_default()
    dr.text((12, 10), f"{title or d.resolve().name} · expressions", fill=(230, 225, 240), font=F)
    for i, (e, p) in enumerate(ims):
        x, y = (i % cols) * tw, 50 + (i // cols) * (th + 28)
        bg = Image.new("RGBA", (tw, th), (58, 64, 92, 255) if i % 2 else (92, 70, 80, 255))  # coloured backdrop shows the cut-out
        im = Image.open(p).convert("RGBA"); im.thumbnail((tw, th))
        bg.alpha_composite(im, ((tw - im.width) // 2, th - im.height)); S.paste(bg.convert("RGB"), (x, y))
        dr.text((x + 8, y + th + 4), e, fill=(220, 215, 230), font=f)
    S.save(d / "sheet.png"); print("sheet:", d / "sheet.png")


PICK_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>sprite-kit picker</title><style>
body{margin:0;font:15px system-ui;background:#16141c;color:#e8e4f0}header{display:flex;gap:8px;flex-wrap:wrap;padding:10px;background:#211e2a;position:sticky;top:0}
header button{background:#2d2938;color:inherit;border:1px solid #444;border-radius:8px;padding:6px 12px;cursor:pointer}header button.on{border-color:#c9a2ff}
header button.done::after{content:" ✓";color:#8f8}main{display:flex;gap:14px;padding:14px;overflow-x:auto}
figure{margin:0;flex:0 0 auto;cursor:pointer;border:3px solid transparent;border-radius:10px;padding:4px}figure.pick{border-color:#c9a2ff}
img{height:78vh;border-radius:6px;display:block}figcaption{text-align:center;padding:4px}</style></head><body><header id=h></header><main id=m></main><script>
let C=[],P={},cur=0;
async function load(){C=await (await fetch('api/cast')).json();P=await (await fetch('api/picks')).json();draw()}
function draw(){h.innerHTML='';C.forEach((c,i)=>{let b=document.createElement('button');b.textContent=c.name;b.className=(i==cur?'on ':'')+(P[c.name]?'done':'');b.onclick=()=>{cur=i;draw()};h.append(b)});
m.innerHTML='';let c=C[cur];if(!c)return;c.images.forEach(src=>{let f=document.createElement('figure');if((P[c.name]||{}).image==src)f.className='pick';
f.innerHTML=`<img src="${src}" loading=lazy><figcaption>${src.split('/').pop()}</figcaption>`;f.onclick=async()=>{let d={};d[c.name]={image:src};
P=await (await fetch('api/picks',{method:'POST',body:JSON.stringify(d)})).json();if(cur<C.length-1)cur++;draw()};m.append(f)})}
load()</script></body></html>"""


def cmd_pick(a):
    root = Path(a.folder).resolve()
    exts = {".png", ".jpg", ".jpeg", ".webp"}

    def cast():
        return [{"name": d.name, "images": [f"{d.name}/{p.name}" for p in sorted(d.iterdir()) if p.suffix.lower() in exts and p.stem != "sheet"]}
                for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")]

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(s, *x, **k): super().__init__(*x, directory=str(root), **k)
        def log_message(s, *x): pass
        def _json(s, obj):
            b = json.dumps(obj).encode(); s.send_response(200); s.send_header("Content-Type", "application/json")
            s.send_header("Cache-Control", "no-store"); s.end_headers(); s.wfile.write(b)
        def do_GET(s):
            p = root / "picks.json"
            if s.path == "/api/cast": return s._json(cast())
            if s.path == "/api/picks": return s._json(json.loads(p.read_text()) if p.exists() else {})
            if s.path in ("/", "/index.html"):
                b = PICK_HTML.encode(); s.send_response(200); s.send_header("Content-Type", "text/html"); s.end_headers(); return s.wfile.write(b)
            return super().do_GET()
        def do_POST(s):
            if s.path != "/api/picks": return s.send_error(404)
            p = root / "picks.json"; cur = json.loads(p.read_text()) if p.exists() else {}
            for n, v in json.loads(s.rfile.read(int(s.headers["Content-Length"]))).items(): cur.setdefault(n, {}).update(v)  # merge, never replace
            p.write_text(json.dumps(cur, indent=1)); s._json(cur)

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    print(f"picker: http://127.0.0.1:{a.port}   (one sub-folder per character; picks are saved to {root / 'picks.json'})")
    socketserver.ThreadingTCPServer(("127.0.0.1", a.port), H).serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("expressions", help="make the expression set for one character")
    e.add_argument("base", nargs="?"); e.add_argument("--out"); e.add_argument("--only", help="comma-separated ids")
    e.add_argument("--comfy", default="http://127.0.0.1:8188"); e.add_argument("--seed", type=int)
    e.add_argument("--model", choices=sorted(MODEL_SETS), default="edit2511",
                   help="edit2511 = Qwen-Image-Edit-2511, Apache-2.0 (default); qwen21 = Qwen-Image 2.1, non-commercial licence")
    e.add_argument("--steps", type=int, help="sampling steps (default 40 for edit2511, 25 for qwen21; turbo: 4 / 8)")
    e.add_argument("--turbo", action="store_true", help="speed LoRA: 4 steps on edit2511, 8 on qwen21 (several times faster)")
    e.add_argument("--no-cutout", action="store_true", help="keep the background"); e.add_argument("--force", action="store_true", help="redo existing pictures")
    e.add_argument("--list", action="store_true")
    e.add_argument("--takes", type=int, default=1, help="tries per expression; keeps the one whose face is closest to the base (needs opencv-python-headless)")
    e.add_argument("--min-likeness", type=float, default=0.65, help="with --takes: a try counts as the same character from this face likeness up (0-1); the first such try is kept")
    e.add_argument("--use", help="with --takes: keep these takes instead, chosen by eye in raw/, e.g. smile=2,sorry=1 (makes no new pictures)")
    e.add_argument("--upscale", action="store_true", help="4x more detail with Real-ESRGAN before the cut-out (model in ComfyUI models/upscale_models)")
    e.add_argument("--upscaler", default=UPSCALER, help=f"upscale model file name (default {UPSCALER})")
    b = sub.add_parser("base", help="make a base picture from a description (Z-Image-Turbo)")
    b.add_argument("description", nargs="?"); b.add_argument("--out"); b.add_argument("--seed", type=int)
    b.add_argument("--width", type=int, default=832); b.add_argument("--height", type=int, default=1216)
    b.add_argument("--comfy", default="http://127.0.0.1:8188"); b.add_argument("--force", action="store_true", help="replace an existing file")
    s = sub.add_parser("sheet", help="rebuild sheet.png for a folder"); s.add_argument("folder")
    k = sub.add_parser("pick", help="browser picker: one sub-folder per character"); k.add_argument("folder"); k.add_argument("--port", type=int, default=8199)
    a = p.parse_args()
    {"expressions": cmd_expressions, "base": cmd_base, "sheet": lambda a: make_sheet(a.folder), "pick": cmd_pick}[a.cmd](a)


if __name__ == "__main__":
    main()
