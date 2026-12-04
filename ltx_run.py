"""Pipeline A: LTX-2.5 distilled single-stage, video + synced audio, 8 GB VRAM tier.
Mirrors custom_nodes/ComfyUI-LTXVideo/example_workflows/2.5/LTX-2.5_T2V_I2V_Single_Stage_Distilled.json
minus the optional Gemma E2B prompt enhancer. Needs ComfyUI running (start_comfyui.bat).

Usage: python ltx_run.py "prompt" [--image input.png] [--ref sheet.png] [--seconds 5] [--width 960] [--height 544] [--prefix ltx_test]
Put dialogue, ambience and music all in the one prompt: LTX generates picture and sound together.
"""
import argparse, json, math, os, time, urllib.request, uuid

API = "http://127.0.0.1:8188"
NEG = "blurry, low quality, distorted, watermark, text, subtitles, static, frozen frame"
SIGMAS = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"  # official distilled 8-step schedule


def frames_for(seconds, fps):
    return 1 + math.floor(fps * seconds / 8) * 8  # model needs 1 + 8n frames


def build(a):
    fps, n = 24, frames_for(a.seconds, 24)
    g = {
        "unet":  {"class_type": "UNETLoader", "inputs": {"unet_name": os.environ.get("LTX_UNET", "ltx-2.5-22b-distilled-transformer-nvfp4.safetensors"), "weight_dtype": "default"}},  # setup.ps1 picks nvfp4 (RTX 50) or int8 (older cards)
        "clip":  {"class_type": "CLIPLoader", "inputs": {"clip_name": "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "type": "ltxv"}},
        "vae":   {"class_type": "VAELoader", "inputs": {"vae_name": "ltx-2.5-video-vae-conv-bf16.safetensors"}},
        "avae":  {"class_type": "VAELoader", "inputs": {"vae_name": "ltx-2.5-audio-vae-bf16.safetensors"}},
        "pos":   {"class_type": "CLIPTextEncode", "inputs": {"text": a.prompt, "clip": ["clip", 0]}},
        "neg":   {"class_type": "CLIPTextEncode", "inputs": {"text": NEG, "clip": ["clip", 0]}},
        "cond":  {"class_type": "LTXVConditioning", "inputs": {"positive": ["pos", 0], "negative": ["neg", 0], "frame_rate": float(fps)}},
        "vlat":  {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": a.width, "height": a.height, "length": n, "batch_size": 1}},
        "alat":  {"class_type": "LTXVEmptyLatentAudio", "inputs": {"frames_number": n, "frame_rate": fps, "batch_size": 1, "audio_vae": ["avae", 0]}},
        "av":    {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["vlat", 0], "audio_latent": ["alat", 0]}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": a.seed}},
        "guide": {"class_type": "CFGGuider", "inputs": {"model": ["unet", 0], "positive": ["cond", 0], "negative": ["cond", 1], "cfg": 1.0}},
        "samp":  {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler_ancestral"}},
        "sig":   {"class_type": "ManualSigmas", "inputs": {"sigmas": SIGMAS}},
        "run":   {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guide", 0], "sampler": ["samp", 0], "sigmas": ["sig", 0], "latent_image": ["av", 0]}},
        "split": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["run", 0]}},
        # small tiles = low VRAM, slower
        "dec":   {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["split", 0], "vae": ["vae", 0], "tile_size": 256, "overlap": 64, "temporal_size": 32, "temporal_overlap": 8}},
        "adec":  {"class_type": "LTXVAudioVAEDecode", "inputs": {"samples": ["split", 1], "audio_vae": ["avae", 0]}},
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["dec", 0], "audio": ["adec", 0], "fps": float(fps)}},
        "save":  {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": a.prefix, "format": "mp4", "format.codec": "h264"}},
    }
    if getattr(a, "gguf", None):  # GGUF transformer via ComfyUI-GGUF instead of NVFP4 (Ingredients LoRA was too weak on NVFP4)
        g["unet"] = {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": a.gguf}}
    if a.image:  # image-to-video: first frame from image (upload to ComfyUI/input first)
        g["img"] = {"class_type": "LoadImage", "inputs": {"image": a.image}}
        g["pre"] = {"class_type": "LTXVPreprocess", "inputs": {"image": ["img", 0], "img_compression": 18}}
        g["i2v"] = {"class_type": "LTXVImgToVideoInplace", "inputs": {"vae": ["vae", 0], "image": ["pre", 0], "latent": ["vlat", 0], "strength": 0.7, "bypass": False}}
        g["av"]["inputs"]["video_latent"] = ["i2v", 0]
    if getattr(a, "ref", None):  # use with --gguf: on NVFP4 it copies the sheet; on GGUF the sheet fades out by ~1.75 s, trim that. IC-LoRA Ingredients: reference sheet held on every frame keeps faces/clothes (official LTX-2.5_ICLoRA_Ingredients workflow)
        g["lora"] = {"class_type": "LTXICLoRALoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": "ltx-2.5-22b-ic-lora-ingredients-0.9.safetensors", "strength_model": 1.0}}
        g["rimg"] = {"class_type": "LoadImage", "inputs": {"image": a.ref}}
        g["rep"] = {"class_type": "RepeatImageBatch", "inputs": {"image": ["rimg", 0], "amount": max(n, 121)}}  # model card: reference under 121 frames breaks it
        g["ic"] = {"class_type": "LTXAddVideoICLoRAGuide", "inputs": {
            "positive": ["cond", 0], "negative": ["cond", 1], "vae": ["vae", 0], "latent": g["av"]["inputs"]["video_latent"], "image": ["rep", 0],
            "frame_idx": 0, "strength": 1.0, "latent_downscale_factor": ["lora", 1], "crop": "center",
            "use_tiled_encode": True, "tile_size": 256, "tile_overlap": 64, "use_streaming": False, "tile_frames": 97}}
        g["guide"]["inputs"].update(model=["lora", 0], positive=["ic", 0], negative=["ic", 1])
        g["av"]["inputs"]["video_latent"] = ["ic", 2]
        g["crop"] = {"class_type": "LTXVCropGuides", "inputs": {"positive": ["ic", 0], "negative": ["ic", 1], "latent": ["split", 0]}}
        g["dec"]["inputs"]["samples"] = ["crop", 2]  # drop the guide frames before decoding
    # Not using the official TextGenerateLTX2Prompt enhancer: with the int8 Gemma encoder it took ~25 min and returned gibberish.
    # The Studio UI expands prompts with a small Ollama model instead.
    return g


def post(path, body):
    req = urllib.request.Request(API + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"ComfyUI rejected the graph: {e.read().decode()}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("prompt"); p.add_argument("--image"); p.add_argument("--ref", help="Ingredients reference sheet in ComfyUI/input"); p.add_argument("--gguf", help="GGUF transformer in models/unet, replaces NVFP4"); p.add_argument("--seconds", type=float, default=5)
    p.add_argument("--width", type=int, default=960); p.add_argument("--height", type=int, default=544)  # official default; ~4 min on 8 GB
    p.add_argument("--seed", type=int, default=42); p.add_argument("--prefix", default="ltx_test")
    a = p.parse_args()
    assert a.width % 32 == 0 and a.height % 32 == 0, "width/height must be multiples of 32"
    wait(post("/prompt", {"prompt": build(a), "client_id": str(uuid.uuid4())})["prompt_id"])


def wait(pid):
    """Poll ComfyUI until the job finishes; print output files."""
    t0 = time.time(); print("queued", pid, flush=True)
    while True:
        time.sleep(10)
        h = json.load(urllib.request.urlopen(f"{API}/history/{pid}")).get(pid)
        if not h:
            print(f"  running... {int(time.time() - t0)}s", flush=True); continue
        st = h["status"]
        if st.get("status_str") != "success":
            raise SystemExit("FAILED: " + json.dumps(st.get("messages", [])[-1:], indent=1))
        for out in h["outputs"].values():
            for f in out.get("images", []) + out.get("videos", []):
                print("OUTPUT:", f.get("subfolder", ""), f["filename"])
        print(f"done in {int(time.time() - t0)}s"); return


if __name__ == "__main__":
    assert frames_for(5, 24) == 121 and frames_for(10, 24) == 241
    main()
