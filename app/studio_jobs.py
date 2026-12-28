import asyncio,json,sys,uuid,shutil
from aiohttp import web
from PIL import Image, ImageOps
import pipeline as p, ds_config as ds
root=p.ROOT
jobs=[]
assets={}
tasks=set()
gpu=asyncio.Lock()

def arguments(d,refs):
    mode=d['mode']
    if mode not in p.TEMPLATES or (mode=='text')==bool(refs): raise ValueError('请检查参考图片')
    style=d['style']
    if style and (mode=='edit' or style not in p.STYLES): raise ValueError('不支持此风格')
    d.setdefault('steps','20')
    d.setdefault('size','1024')
    if str(d['steps']) not in ('8','12','16','20') or str(d['size']) not in ('512','768','1024'):
        raise ValueError('步数或尺寸无效')
    count=int(d['count'])
    if not (1<=count<=8 and 0<float(d['denoise'])<=1 and 0<=float(d['strength'])<=2): raise ValueError('参数超出范围')
    if not d['prompt'].strip() and not d['describe']: raise ValueError('请填写描述')
    args=['--prompt='+d['prompt']]
    if not all(isinstance(d[k],bool) for k in ('describe','select','expand')): raise ValueError('请检查云端选项')
    for name in ('mode','count','strength','denoise','style','seed','steps','size'):
        if d[name]: args.append('--'+name+'='+str(d[name]))
    if d['seed'] and not 0<=int(d['seed'])<=2**64-count: raise ValueError('种子超出范围')
    flags=[k for k in ('expand','describe','select') if d[k]]
    if flags:
        if d['describe'] and (mode not in ('redux','redraw') or d['expand']): raise ValueError('反推参数冲突')
        provider=ds.selected()
        if d.get('consent') is not True or d.get('cloud')!=[provider,ds.profile(provider)[1]]:
            raise ValueError('请确认云端模型')
        args+=['--provider',provider]+['--'+k for k in flags]
    return args+list(map(str,refs))

def add(job,path,label):
    key=uuid.uuid4().hex
    assets[key]=path
    job['items'].append(dict(id=key,label=label))

async def media(req):
    path=assets.get(req.match_info['id'])
    if not path: raise web.HTTPNotFound()
    if 'preview' in req.query:
        def preview():
            import io
            with Image.open(path) as im:
                im.thumbnail((512,512))
                buffer=io.BytesIO()
                im.save(buffer,format='PNG')
                return buffer.getvalue()
        return web.Response(body=await asyncio.to_thread(preview),content_type='image/png')
    return web.FileResponse(path)

async def listing(req):
    return web.json_response(jobs)

def queue(work,*args):
    job=dict(id=uuid.uuid4().hex,state='排队中',items=[],reviews=[])
    job['folder']='生成' if work is generate else '导出'
    jobs.insert(0,job)
    async def worker():
        try:
            async with gpu:
                if job['state']=='已取消':
                    if work is generate: shutil.rmtree(args[2]/'refs',ignore_errors=True)
                    return
                job['state']='生成中' if work is generate else '导出中'
                await work(job,*args)
                job['state']='部分完成' if job.get('partial') else '已完成'
        except Exception as exc: job['state']='失败 · '+str(exc)[:240]
    task=asyncio.create_task(worker())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return web.json_response(job)

session=None
async def release():
    global session
    if session:
        ctx,_=session
        session=None
        await asyncio.to_thread(ctx.__exit__,None,None,None)

async def warm():
    global session
    if session and session[1].poll() is None: return
    await release()
    ctx=p.service(root/'logs')
    child=await asyncio.to_thread(ctx.__enter__)
    if child is not None: session=(ctx,child)
    else: ctx.__exit__(None,None,None)

async def progress(job,ready,total):
    import aiohttp,time
    port=int((root/'configs/port.txt').read_text())
    n=0
    try:
        async with aiohttp.ClientSession() as client:
            async with client.ws_connect(f'http://127.0.0.1:{port}/ws?clientId={job["id"]}') as ws:
                ready.set()
                async for msg in ws:
                    if msg.type!=aiohttp.WSMsgType.TEXT:continue
                    event=msg.json()
                    data=event.get('data',{})
                    if event['type']=='execution_start':
                        n+=1
                        job['state']=f'第 {n}/{total} 张 · 准备模型'
                    elif event['type']=='progress':
                        v,m=data['value'],data['max']
                        if v<=1 or 'start' not in locals():start=time.monotonic()
                        eta=f' · 采样剩约 {round((time.monotonic()-start)*(m-v)/(v-1))} 秒' if v>1 else ''
                        job['state']=f'第 {n}/{total} 张 · {v}/{m} 步'+eta
    finally:ready.set()

async def generate(job,d,refs,folder,lock):
    try:
        async with lock:
            args=arguments(d,refs)
            job['state']='准备推理服务'
            await warm()
            job['state']='准备生成'
            ready=asyncio.Event()
            monitor=asyncio.create_task(progress(job,ready,max(len(refs),1)*int(d['count'])))
            await asyncio.wait_for(ready.wait(),5)
            with (folder/'run.log').open('wb') as log:
                proc=await asyncio.create_subprocess_exec(sys.executable,'-I','-B','-X','utf8','-u',
                    str(root/'app/pipeline.py'),*args,cwd=root,env=dict(p.os.environ,STUDIO_CLIENT=job['id']),stdin=asyncio.subprocess.PIPE,
                    stdout=log,stderr=asyncio.subprocess.STDOUT)
                await proc.communicate(b'YES\n' if d.get('consent') else b'\n')
        for line in (folder/'run.log').read_text('utf8',errors='replace').splitlines():
            if '任务目录 ' not in line: continue
            base=p.Path(line.split('任务目录 ')[-1]).resolve()
            if base.parent!=(root/'outputs/runs').resolve(): continue
            job['folder']='生成 · '+base.name
            for path in sorted(base.glob('*/candidate-*.png')):
                if '_' not in path.stem: add(job,path,path.parent.name+' 组 · '+path.stem.split('-')[-1])
            for path in base.glob('*/review.json'):
                data=json.loads(path.read_text('utf8'))
                job['reviews'].append(f"{path.parent.name} 组推荐第 {data['index']} 张 · {data.get('reason','')}")
            break
        if proc.returncode or not job['items']: raise ValueError('请查看 logs/studio/'+folder.name+'/run.log')
    finally:
        if 'monitor' in locals():
            monitor.cancel()
            await asyncio.gather(monitor,return_exceptions=True)
        shutil.rmtree(folder/'refs',ignore_errors=True)

async def submit(req,lock):
    form=await req.post()
    d=json.loads(form['options'])
    uploads=form.getall('image',[])
    arguments(d,['ref'] if uploads else [])
    folder=root/'logs/studio'/uuid.uuid4().hex
    refs=folder/'refs'
    refs.mkdir(parents=True)
    paths=[]
    try:
        for i,f in enumerate(uploads):
            path=refs/f'{i}.png'
            with Image.open(f.file,formats=['PNG','JPEG','WEBP']) as im:
                if im.width*im.height>40000000: raise ValueError()
                ImageOps.exif_transpose(im).convert('RGBA').save(path)
            paths.append(path)
    except Exception:
        shutil.rmtree(refs,ignore_errors=True)
        raise ValueError('参考图无效或超过 4000 万像素')
    return queue(generate,d,paths,folder,lock)


def options(source,d):
    from argparse import Namespace
    scale=int(d.get('scale',1))
    width=int(d.get('width') or 0)
    height=int(d.get('height') or 0)
    dpi=int(d.get('dpi',300))
    if scale not in range(1,5) or not 1<=dpi<=2400 or min(width,height)<0:
        raise ValueError('请检查导出尺寸与 DPI')
    with Image.open(source) as im:
        w,h=im.size
    size=p.upscale.export_size((w,h),scale,width or None,height or None)
    if size[0]*size[1]>100_000_000 or max(size)>65535:
        raise ValueError('目标尺寸过大，请减小尺寸')
    return Namespace(scale=scale,width=width or None,height=height or None,dpi=dpi,tile=256),size

async def export(job,source,d):
    opts,size=options(source,d)
    with Image.open(source) as im:
        if size[0]>im.width or size[1]>im.height:await release()
    folder=root/'outputs/exports'/job['id']
    folder.mkdir(parents=True)
    job['folder']='导出 · %d × %d'%size
    # Run GPU work in a child so the next generation can use all VRAM.
    args=['--scale',str(opts.scale),'--dpi',str(opts.dpi),'--output',str(folder)]
    if opts.width: args+=['--width',str(opts.width)]
    if opts.height: args+=['--height',str(opts.height)]
    with (folder/'export.log').open('wb') as log:
        proc=await asyncio.create_subprocess_exec(sys.executable,'-I','-B','-X','utf8','-u',
            str(root/'app/upscale.py'),str(source),*args,cwd=root,stdout=log,stderr=asyncio.subprocess.STDOUT)
        code=await proc.wait()
    if code: raise ValueError(f"导出失败，查看 outputs/exports/{job['id']}/export.log")
    dest=next(folder.glob('*.png'))
    add(job,dest,f'PNG · {opts.dpi} DPI')
    if d.get('transparent'):
        def cut():
            target=dest.with_stem(dest.stem+'-transparent')
            with Image.open(dest) as im:
                p.matte.remove(im).save(target,dpi=(opts.dpi,opts.dpi))
            return target
        try: target=await asyncio.to_thread(cut)
        except ValueError as exc:
            job['reviews'].append('抠图未完成 · '+str(exc))
            job['partial']=True
        else: add(job,target,f'透明 PNG · {opts.dpi} DPI')

async def submit_export(req):
    d=await req.json()
    path=assets.get(d['id'])
    if not path or not path.is_file(): raise ValueError('请先选择有效图片')
    options(path,d)
    return queue(export,path,d)

async def cancel(req):
    job=next((j for j in jobs if j['id']==req.match_info['id']),None)
    if not job or job['state']!='排队中': raise ValueError('仅可取消尚未开始的任务')
    job['state']='已取消'
    return web.json_response(job)

async def import_picture(req):
    form=await req.post()
    f=form['image']
    path=root/'inputs/studio'/(uuid.uuid4().hex+'.png')
    path.parent.mkdir(parents=True,exist_ok=True)
    def read():
        with Image.open(f.file,formats=['PNG','JPEG','WEBP']) as im:
            if im.width*im.height>40000000: raise ValueError('图片超过 4000 万像素')
            im=ImageOps.exif_transpose(im)
            alpha='A' in im.getbands() or 'transparency' in im.info
            im.convert('RGBA' if alpha else 'RGB').save(path)
    await asyncio.to_thread(read)
    job=dict(id=uuid.uuid4().hex,folder='导入图片',state='已完成',items=[],reviews=[])
    add(job,path,p.Path(f.filename).name)
    jobs.insert(0,job)
    return web.json_response(job)

async def outputs(req):
    base=(root/'outputs').resolve()
    folder=(base/req.query.get('folder','')).resolve()
    if not folder.is_relative_to(base) or not folder.is_dir():
        raise ValueError('无效输出目录')
    result=[]
    known={path:key for key,path in assets.items()}
    for path in sorted(folder.iterdir(),key=lambda x:x.stat().st_mtime,reverse=True):
        if not path.resolve().is_relative_to(base): continue
        if path.is_dir():
            result.append(dict(name=path.name,folder=path.relative_to(base).as_posix()))
        elif path.suffix.lower() in ('.png','.jpeg','.jpg','.webp') and path.is_file():
            key=known.get(path) or uuid.uuid4().hex
            assets[key]=path
            result.append(dict(name=path.name,id=key))
    return web.json_response(result)
