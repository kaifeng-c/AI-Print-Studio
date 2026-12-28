"""Build local portable ZIP64 and a separate source-only archive from allowlists."""
from pathlib import Path
import json,hashlib,re,zipfile,sys,time,shutil
root=Path(__file__).resolve().parents[1]
out=root/'dist'/time.strftime('%Y%m%d-%H%M%S')
out.mkdir(parents=True)
print(out,flush=True)
models={}
for listing in (root/'configs').glob('phase*-models.sha256'):
    for line in listing.read_text('utf-8-sig').splitlines():
        if line.strip():
            digest,name=line.split(None,1)
            models['ComfyUI/models/'+name.replace(chr(92),'/')]=digest.lower()
k=json.loads((root/'configs/kontext.json').read_text('utf-8-sig'))
models['ComfyUI/models/diffusion_models/'+k['filename']]=k['sha256']
assert len(models)==15
common=['README.md','工作室使用.md','超分使用.md','批处理使用.md','docs/studio.png',
        'configs/port.txt','configs/kontext.json','configs/fp4.json','configs/phase3.lock.txt',
        'scripts/serve.py','scripts/audit_env.py','scripts/check_env.py','scripts/build_release.py']
for glob in ['app/*.py','app/studio.html','*.bat','configs/*.sha256','scripts/test_studio*.py','ComfyUI/custom_nodes/print_redux/*']:
    common.extend(p.relative_to(root).as_posix() for p in root.glob(glob) if p.is_file())
common.extend('workflows/'+s+'.json' for s in ['base_flux_api','redux3','kontext','hybrid'])
for name in common:
    if name.endswith('.png'): continue
    data=(root/name).read_bytes()
    if re.search(rb'(?i)sk-[a-z0-9_-]{20,}|[a-z]:[\\/]users[\\/]|D:[\\/]AI-Print-Studio',data):
        raise ValueError('Review '+name)
def bundle(full):
    path=out/('AI-Print-Studio-local-win64.zip' if full else 'AI-Print-Studio-source.zip')
    with zipfile.ZipFile(path,'x',allowZip64=True) as z:
        if full:
            for name in ('滑板猫-01.png','滑板猫-02.png'):
                z.write(root/'outputs/示例'/name,'AI-Print-Studio/outputs/示例/'+name)
            for name,digest in models.items():
                print(name,flush=True)
                h=hashlib.sha256()
                with (root/name).open('rb') as f,z.open('AI-Print-Studio/'+name,'w',force_zip64=True) as dest:
                    while block:=f.read(8*1024**2):
                        h.update(block)
                        dest.write(block)
                if h.hexdigest()!=digest: raise ValueError(name+' digest mismatch')
            skip={'__pycache__','.git','.github','.pytest_cache','.cache','node_modules'}
            for base in ['runtime/python','ComfyUI']:
                for p in (root/base).rglob('*'):
                    name=p.relative_to(root).as_posix()
                    if name in common or set(p.parts)&skip or not p.is_file():continue
                    if name.startswith('ComfyUI/custom_nodes/print_redux/'):continue
                    if name.startswith(tuple('ComfyUI/'+s+'/' for s in ('models','output','input','user','temp','tests','tests-unit','.ci','notebooks'))):continue
                    if p.suffix.lower() in {'.log','.pyc','.db','.sqlite','.safetensors','.pth','.sft','.env'} or p.name in ('direct_url.json','.env'):continue
                    if p.is_symlink() or not p.resolve().is_relative_to(root):raise ValueError(name)
                    z.write(p,'AI-Print-Studio/'+name)
        for d in ('logs','inputs','outputs','ComfyUI/input','ComfyUI/output'):
            z.mkdir('AI-Print-Studio/'+d+'/')
        for name in sorted(set(common)):
            z.write(root/name,'AI-Print-Studio/'+name,compress_type=zipfile.ZIP_DEFLATED)
    print(path.name,path.stat().st_size,flush=True)
    with zipfile.ZipFile(path) as z:
        if len(set(z.namelist()))!=len(z.namelist()) or z.testzip():raise ValueError('ZIP validation failed')
    with path.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
    with (out/'SHA256SUMS.txt').open('a',encoding='utf8') as f:f.write(digest+'  '+path.name+'\n')
    print('PASS',path.name,flush=True)
bundle(False)
if '--source-only' not in sys.argv:bundle(True)

