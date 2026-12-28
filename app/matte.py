"""Conservative border-connected matte for flat print backgrounds."""
import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage

def remove(image, tolerance=18):
    if not 1<=tolerance<=128:
        raise ValueError("背景容差应为 1 到 128")
    im=ImageOps.exif_transpose(image).convert("RGBA")
    if im.getchannel("A").getextrema()[0]<255:
        return im
    a=np.array(im)
    border=np.concatenate((a[0],a[-1],a[:,0],a[:,-1]))[:,:3].astype(np.int16)
    color=np.median(border,axis=0).astype(np.int16)
    if np.mean(np.max(abs(border-color),axis=1)<=tolerance)<.85:
        raise ValueError("边缘不是均匀纯色，已保留原图，请人工检查。")
    distance=np.zeros(a.shape[:2],dtype=np.uint8)
    for c in range(3):
        distance=np.maximum(distance,abs(a[:,:,c].astype(np.int16)-color[c]).astype(np.uint8))
    seed=np.zeros_like(distance,dtype=bool)
    seed[[0,-1],:]=True
    seed[:,[0,-1]]=True
    possible=distance<=tolerance+16
    region=ndimage.binary_propagation(seed & possible,mask=possible)
    alpha=np.clip((distance[region].astype(np.int16)-tolerance)*16,0,255)
    a[:,:,3][region]=alpha.astype(np.uint8)
    if not np.any(a[:,:,3]):
        raise ValueError("没有检测到前景，已保留原图。")
    return Image.fromarray(a)

if __name__=="__main__":
    import sys
    from pathlib import Path
    from uuid import uuid4
    out=Path(__file__).resolve().parents[1]/"outputs"/"transparent"
    out.mkdir(exist_ok=True,parents=True)
    if not sys.argv[1:]:
        sys.exit("将纯色背景图片拖到此脚本上，保留原图，另存透明 PNG。")
    failures=0
    for file in sys.argv[1:]:
        try:
            dest=out/f"{Path(file).stem}-{uuid4().hex[:8]}.png"
            with Image.open(file) as image:
                remove(image).save(dest,dpi=image.info.get("dpi",(300,300)))
            print(dest)
        except Exception as exc:
            print(file,exc)
            failures+=1
    sys.exit(int(bool(failures)))
