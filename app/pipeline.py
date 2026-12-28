"""Local batch runner. Cloud calls require explicit per-run switches."""
import argparse, http.client, json, os, re, secrets, subprocess, sys, time, uuid
from contextlib import contextmanager
from pathlib import Path
from PIL import Image, ImageOps
import router_metrics as metrics
import ds_config
import matte, upscale, vlm, router_config

ROOT=upscale.ROOT
ENGINE=ROOT/"ComfyUI"
TEMPLATES={"text":"base_flux_api","redux":"redux3","redraw":"hybrid","edit":"kontext"}
STYLES=("北欧简约","潮牌","度假风","国潮","美式复古","商务休闲","婴儿卡通")

def request(path,body=None):
    port=int((ROOT/"configs/port.txt").read_text().strip())
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=25)
    try:
        conn.request("GET" if body is None else "POST",path,
                     None if body is None else json.dumps(body),{"Content-Type":"application/json"})
        res=conn.getresponse()
        data=res.read()
        if res.status!=200:
            raise RuntimeError(f"ComfyUI HTTP {res.status} {data[:300]}")
        return json.loads(data)
    finally:
        conn.close()

@contextmanager
def service(folder):
    def ready():
        try:
            info=request("/system_stats")["system"]
        except ConnectionRefusedError:
            return False
        if Path(info["argv"][0]).resolve()!=(ENGINE/"main.py").resolve():
            raise RuntimeError("端口属于其他服务，已停止。")
        return True
    if ready():
        yield
        return
    with (folder/"service.log").open("wb") as log:
        proc=subprocess.Popen([sys.executable,"-I","-B","-X","utf8","-u",str(ROOT/"scripts/serve.py"),"--studio"],
                              stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT,cwd=ROOT)
        try:
            deadline=time.monotonic()+150
            while not ready():
                if proc.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError("服务启动失败，查看本次 service.log")
                time.sleep(.5)
            yield proc
        finally:
            if proc.poll() is None:
                try:proc.communicate(b"q\n",timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

def graph(args,prompt,image,seed):
    wf=json.loads((ROOT/"workflows"/(TEMPLATES[args.mode]+".json")).read_text("utf-8-sig"))
    if args.style:
        wf["11"]=dict(class_type="NunchakuFluxLoraLoader",
                      inputs=dict(model=["1",0],lora_name=args.style+".safetensors",lora_strength=args.strength))
        wf["7"]["inputs"]["model"]=["11",0]
        if args.strength and not args.no_trigger and not re.search(r"\bzqh\b",prompt,re.I):
            prompt="zqh, "+prompt
    if image:
        wf["12"]["inputs"]["image"]=image
    if args.mode=="redraw":
        wf["7"]["inputs"]["denoise"]=args.denoise
    wf["7"]["inputs"]["steps"]=getattr(args,"steps",20)
    if args.mode=="text":
        wf["6"]["inputs"].update(width=getattr(args,"size",1024),height=getattr(args,"size",1024))
    wf["7"]["inputs"]["seed"]=seed
    wf["3"]["inputs"]["text"]=prompt
    wf["10"]["inputs"]["filename_prefix"]="print"
    return wf

def generate(wf,dest,retries):
    # A failed GET is safe to repeat. Never re-submit an ambiguous POST.
    payload={"prompt":wf}
    if os.getenv("STUDIO_CLIENT"):payload["client_id"]=os.environ["STUDIO_CLIENT"]
    job=request("/prompt",payload)["prompt_id"]
    print("任务",job,flush=True)
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        time.sleep(.8)
        for attempt in range(retries+1):
            try:
                item=request("/history/"+job).get(job)
                break
            except (OSError,http.client.HTTPException):
                if attempt==retries:raise
                time.sleep(2**attempt)
        if not item:continue
        if item["status"]["status_str"]!="success":
            raise RuntimeError("生成失败，请查看服务日志及任务 "+job)
        info=item["outputs"]["10"]["images"][0]
        source=(ENGINE/"output"/info["subfolder"]/info["filename"]).resolve()
        if not source.is_relative_to(ENGINE/"output"):raise ValueError("输出路径异常")
        with Image.open(source) as im:
            im.convert("RGB").save(dest)
        return
    raise TimeoutError("任务超时 "+job)

def parser():
    p=argparse.ArgumentParser(description="印花批处理。默认本地运行。")
    p.add_argument("images",nargs="*",type=Path)
    p.add_argument("--provider",choices=["deepseek","openrouter"])
    p.add_argument("--prompt")
    p.add_argument("--mode",choices=TEMPLATES)
    p.add_argument("--style",choices=STYLES)
    p.add_argument("--strength",type=float,default=.7)
    p.add_argument("--no-trigger",action="store_true")
    p.add_argument("--denoise",type=float,default=.55)
    p.add_argument("--steps",type=int,choices=(8,12,16,20),default=20)
    p.add_argument("--size",type=int,choices=(512,768,1024),default=1024)
    p.add_argument("--seed",type=int)
    p.add_argument("--count",type=int,choices=range(1,9),default=1)
    p.add_argument("--retries",type=int,choices=range(4),default=2)
    for opt in ("expand","describe","select","transparent"):
        p.add_argument("--"+opt,action="store_true")
    p.add_argument("--scale",type=int,choices=range(1,5),default=1)
    p.add_argument("--dpi",type=int,default=300)
    return p

def main():
    p=parser()
    args=p.parse_args()
    args.mode=args.mode or ("redux" if args.images else "text")
    if (args.mode=="text")==bool(args.images):p.error("文生图不接收图片，其他模式需提供图片或文件夹")
    if args.mode=="edit" and args.style:p.error("Kontext 编辑模式不使用风格 LoRA")
    if not 0<args.denoise<=1 or not 0<=args.strength<=2 or args.dpi<=0:p.error("参数范围异常")
    if args.expand and args.describe:p.error("扩写和反推请二选一")
    if args.describe and args.mode not in ("redux","redraw"):p.error("反推用于参考生成或重绘")
    sources=[]
    for file in args.images:
        if file.is_dir():
            sources.extend(sorted(f for f in file.iterdir() if f.suffix.lower() in (".png",".jpg",".jpeg",".webp")))
        elif file.is_file():sources.append(file)
        else:p.error("文件不存在 "+str(file))
    if args.images and not sources:p.error("目录中没有图片")
    sources=sources or [None]
    brief=args.prompt if args.prompt is not None else input("输入设计描述或编辑指令，离线建议英文 > ")
    if not brief.strip() and not args.describe:p.error("缺少描述")
    if args.expand or args.describe or args.select:
        provider=args.provider or ds_config.selected()
        profile=ds_config.profile(provider)
        model=profile[1]
        print(provider,"模型",model,"将发送描述，最多调用",len(sources)*(int(args.expand or args.describe)+int(args.select)),"次，每次遇 429 最多额外重试 2 次，可能收费。")
        if args.describe:print("上传参考图缩略图",len(sources),"张")
        if args.select:print("上传生成图缩略图，最多",len(sources)*args.count,"张")
        if input("同意本次发送请输入 YES > ")!="YES":return 1
    run=ROOT/"outputs"/"runs"/(time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
    run.mkdir(parents=True)
    print("任务目录",run,flush=True)
    selected=[]
    failures=[]
    def report(tag,error):
        failures.append(f"{tag} {type(error).__name__} {error}")
        print(failures[-1],flush=True)
        (run/"errors.txt").write_text("\n".join(failures),encoding="utf8")
    with service(run):
        for i,source in enumerate(sources):
            group=run/f"{i+1:03}"
            group.mkdir()
            tmp=None
            try:
                if source:
                    tmp=ENGINE/"input"/("print-"+uuid.uuid4().hex+".png")
                    with Image.open(source) as im:
                        im=ImageOps.exif_transpose(im).convert("RGBA")
                        rgb=Image.new("RGB",im.size,"white")
                        rgb.paste(im,mask=im.getchannel("A"))
                        rgb.save(tmp)
                    (group/"source.txt").write_text(source.name,encoding="utf8")
                text=vlm.prompt(brief,source if args.describe else None,profile) if args.expand or args.describe else brief
                seed=args.seed if args.seed is not None else secrets.randbits(48)
                choices=[]
                for j in range(args.count):
                    wf=graph(args,text,tmp.name if tmp else None,seed+j)
                    dest=group/f"candidate-{j+1}.png"
                    dest.with_suffix(".json").write_text(json.dumps(wf,ensure_ascii=False,indent=2),encoding="utf8")
                    try:
                        generate(wf,dest,args.retries)
                        choices.append(dest)
                    except Exception as exc:report(dest.name,exc)
                if args.select and choices:
                    result=vlm.select(brief,choices,profile)
                    best=choices[result["index"]-1]
                    result["file"]=best.name
                    (group/"review.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
                    choices=[best]
                selected.extend(choices)
            except Exception as exc:report(group.name,exc)
            finally:
                if tmp:tmp.unlink(missing_ok=True)
    model=None
    for src in selected:
        try:
            if args.scale>1 and model is None:model=upscale.load_model()
            opts=argparse.Namespace(width=None,height=None,scale=args.scale,dpi=args.dpi,tile=256)
            dest=upscale.process(src,src.parent,opts,model)
            if args.transparent:
                with Image.open(dest) as im:
                    matte.remove(im).save(dest.with_stem(dest.stem+"-transparent"),dpi=(args.dpi,args.dpi))
            print("导出",dest)
        except Exception as exc:report(src.name,exc)
    return int(bool(failures))

if __name__=="__main__":
    try:sys.exit(main())
    except KeyboardInterrupt:sys.exit("已取消")
    except Exception as e:sys.exit(str(e))
    finally:
        if metrics.SESSION:
            print("本次云端统计")
            metrics.summary(metrics.SESSION)
