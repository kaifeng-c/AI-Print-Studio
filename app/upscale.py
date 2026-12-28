"""Standalone Real-ESRGAN export. No server or external API required."""
import argparse
from pathlib import Path
import sys
import time
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
WEIGHT = ROOT / "ComfyUI/models/upscale_models/RealESRGAN_x4plus.pth"


def load_model():
    import torch
    from spandrel import ModelLoader
    if not torch.cuda.is_available():
        raise RuntimeError("无法使用 NVIDIA CUDA，请检查显卡驱动。")
    state = torch.load(WEIGHT, weights_only=True, map_location="cpu")
    model = ModelLoader().load_from_state_dict(state)
    if model.scale != 4 or not model.supports_half:
        raise ValueError("需要支持 FP16 的 4× 模型")
    return model.eval().cuda().half()


def tiled(model, image, tile, padding=64):
    import torch
    w, h = image.size
    result = Image.new("RGB", (4*w, 4*h))
    with torch.inference_mode():
        for y in range(0, h, tile):
            for x in range(0, w, tile):
                # Use neighboring pixels for context and discard the padded borders.
                l, t = max(x-padding, 0), max(y-padding, 0)
                r, b = min(x+tile,w), min(y+tile,h)
                crop = image.crop((l,t,min(r+padding,w),min(b+padding,h)))
                inp = torch.from_numpy(np.array(crop)).permute(2,0,1).unsqueeze(0)
                pred = model(inp.to("cuda",model.dtype).div_(255))[0]
                pred = pred[:,4*(y-t):4*(b-t),4*(x-l):4*(r-l)]
                pixels = pred.float().clamp_(0,1).mul_(255).round_().byte()
                patch = Image.fromarray(pixels.permute(1,2,0).cpu().numpy())
                result.paste(patch, (x*4,y*4))
                del pred, pixels
    return result


def enlarge(model, image, tile):
    import torch
    while True:
        try:
            return tiled(model,image,tile)
        except torch.cuda.OutOfMemoryError:
            if tile <= 64:
                raise
        tile = max(64,tile//2)
        print("显存不足，分块改为", tile)
        torch.cuda.empty_cache()


def export_size(size, scale, width, height):
    w,h = size
    if width or height:
        return (width or max(1,round(w*height/h)), height or max(1,round(h*width/w)))
    return w*scale,h*scale


def process(path, out, args, model):
    with Image.open(path) as im:
        image = ImageOps.exif_transpose(im)
        alpha = image.convert("RGBA").getchannel("A") if "A" in image.getbands() or "transparency" in image.info else None
        image = image.convert("RGB")
    size = export_size(image.size,args.scale,args.width,args.height)
    if size[0]*size[1] > 100_000_000:
        raise ValueError("目标像素数超过此工具的 1 亿像素内存保护上限")
    needs_sr = any(a>b for a,b in zip(size,image.size))
    if needs_sr:
        if max(size[0]/image.width,size[1]/image.height)>4:
            print("目标超过原生 4×，额外部分采用插值。")
        image = enlarge(model,image,args.tile)
    if alpha is not None:
        image.putalpha(alpha.resize(image.size,Image.Resampling.LANCZOS))
    if size != image.size:
        image = image.resize(size,Image.Resampling.LANCZOS)
    stem = f"{path.stem}_{size[0]}x{size[1]}"
    for n in range(10000):
        target = out / (stem + (f"_{n}" if n else "") + ".png")
        try:
            stream = target.open("xb")
        except FileExistsError:
            continue
        try:
            with stream:
                image.save(stream,format="PNG",dpi=(args.dpi,args.dpi))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return target
    raise FileExistsError(stem)


def main():
    p = argparse.ArgumentParser(description="本地印花图片超分。默认读取 inputs/upscale，保存到 outputs/upscale。")
    p.add_argument("inputs",nargs="*",type=Path,default=[ROOT/"inputs/upscale"])
    p.add_argument("--output",type=Path,default=ROOT/"outputs/upscale")
    p.add_argument("--scale",type=int,choices=[1,2,3,4],default=4)
    p.add_argument("--width",type=int)
    p.add_argument("--height",type=int)
    p.add_argument("--dpi",type=int,default=300)
    p.add_argument("--tile",type=int,default=256)
    args=p.parse_args()
    if any(v is not None and v<1 for v in [args.width,args.height,args.dpi,args.tile]):
        p.error("尺寸、DPI 和分块必须大于零")
    files=[]
    for path in args.inputs:
        if path.is_dir():
            files.extend(sorted(f for f in path.iterdir() if f.is_file() and f.suffix.lower() in (".jpg",".jpeg",".png",".webp",".bmp",".tif",".tiff")))
        else:
            files.append(path)
    if not files:
        p.error("请先将图片放入 inputs/upscale，或将图片、文件夹拖到启动脚本。")
    args.output.mkdir(exist_ok=True,parents=True)
    model=None
    errors=0
    for path in files:
        start=time.perf_counter()
        try:
            with Image.open(path) as im:
                w,h=im.size
                if im.getexif().get(274) in (5,6,7,8):
                    w,h=h,w
            dest=export_size((w,h),args.scale,args.width,args.height)
            gpu=dest[0]>w or dest[1]>h
            if gpu:
                import torch
                if not torch.cuda.is_available(): raise RuntimeError("CUDA 不可用，请检查 NVIDIA 驱动。")
                torch.cuda.reset_peak_memory_stats()
                if model is None:
                    model=load_model()
            target=process(path,args.output,args,model)
            memory=f"{torch.cuda.max_memory_allocated()/2**20:.0f} MiB" if gpu else "CPU"
            print(f"PASS {target}  {time.perf_counter()-start:.2f}s  {memory}",flush=True)
        except Exception as exc:
            errors+=1
            print(f"FAIL {path} {type(exc).__name__}: {exc}",file=sys.stderr)
    return int(errors>0)


if __name__=="__main__":
    sys.exit(main())


