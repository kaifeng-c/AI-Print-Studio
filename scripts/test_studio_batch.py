"""Exercise the same multiple-file submission as the browser without GPU or cloud."""
import asyncio, io, json, tempfile
from pathlib import Path
from unittest.mock import patch
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
import studio as s
import shutil

async def fake(job,d,refs,folder,lock):
    assert len(refs)==2
    assert '--mode=redux' in s.jobs.arguments(d,refs)
    for i,ref in enumerate(refs):
        with Image.open(ref) as im:
            assert im.width==100+i
    shutil.rmtree(folder/'refs')

async def main():
    with tempfile.TemporaryDirectory() as tmp,patch.object(s.jobs,'root',Path(tmp)),patch.object(s.jobs,'generate',fake):
        async with TestClient(TestServer(s.application()),headers={'X-Studio':s.token}) as c:
            d=dict(mode='redux',style='',strength='.7',denoise='.55',seed='',count='2',prompt='panda',
                   expand=False,describe=False,select=False)
            f=FormData()
            f.add_field('options',json.dumps(d))
            for i in range(2):
                stream=io.BytesIO()
                Image.new('RGB',(100+i,80)).save(stream,'PNG')
                f.add_field('image',stream.getvalue(),filename='图片.png')
            r=await c.post('/generate',data=f)
            assert r.status==200,await r.text()
            await asyncio.gather(*s.jobs.tasks)
            assert s.jobs.jobs[0]['state']=='已完成',s.jobs.jobs
            assert not list(Path(tmp).rglob('refs'))
            d.update(mode='text',expand=True)
            with patch.object(s.ds,'selected',return_value='deepseek'),patch.object(s.ds,'profile') as profile:
                r=await c.post('/generate',data={'options':json.dumps(d)})
                assert r.status==400
                profile.assert_not_called()
            print('PASS batch upload, reference cleanup, missing cloud consent blocked')
asyncio.run(main())
