"""Isolated queue, media, import, sizing and error checks. No GPU or API."""
import asyncio, io, tempfile
from pathlib import Path
from unittest.mock import patch
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageDraw
import studio as s

async def main():
    with tempfile.TemporaryDirectory() as tmp, patch.object(s.jobs,'root',Path(tmp)):
        # Use a real CLI, but keep inputs and outputs in the temporary tree.
        app=Path(tmp)/'app'
        app.mkdir()
        (app/'upscale.py').write_bytes((s.APP/'upscale.py').read_bytes())
        async with TestClient(TestServer(s.application()),headers={'X-Studio':s.token}) as c:
            img=Image.new('RGB',(128,64),'white')
            ImageDraw.Draw(img).ellipse((32,10,86,56),fill='red')
            b=io.BytesIO()
            img.save(b,'PNG')
            f=FormData()
            f.add_field('image',b.getvalue(),filename='测试.png')
            source=(await (await c.post('/import',data=f)).json())['items'][0]['id']
            async def submit(**kw):
                return await c.post('/export',json=dict(id=source,**kw))
            assert (await submit(scale=5)).status==400
            assert (await submit(width=70000)).status==400
            assert (await c.get('/media/unknown')).status==404
            async with s.jobs.gpu:
                j=await (await submit()).json()
                assert (await c.post('/cancel/'+j['id'])).status==200
                assert (await submit(width=64,transparent=True,dpi=200)).status==200
            await asyncio.gather(*s.jobs.tasks)
            result,cancelled,_=await (await c.get('/jobs')).json()
            assert cancelled['state']=='已取消' and result['state']=='已完成',result
            assert len(result['items'])==2
            media=await c.get('/media/'+result['items'][1]['id'])
            with Image.open(io.BytesIO(await media.read())) as im:
                assert im.size==(64,32) and im.getchannel('A').getextrema()==(0,255)
                assert round(im.info['dpi'][0])==200
            print('PASS import, queue, cancel, export, invalid size, matte, media')
asyncio.run(main())
