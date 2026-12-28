import asyncio,json,studio
from aiohttp.test_utils import TestClient,TestServer
from aiohttp import FormData
async def main():
 async with TestClient(TestServer(studio.application()),headers={'X-Studio':studio.token}) as c:
    for mode in ['text','redux']:
        d=dict(mode=mode,style='北欧简约',strength='0.7',denoise='0.55',seed='7331',count='1',prompt='A smiling orange cat on a skateboard, centered, white background, no text',expand=False,describe=False,select=False)
        f=FormData()
        f.add_field('options',json.dumps(d))
        if mode!='text': f.add_field('image',image,filename='test.png')
        r=await c.post('/generate',data=f)
        assert r.status==200,await r.text()
        while studio.jobs.tasks: await asyncio.sleep(2)
        j=(await (await c.get('/jobs')).json())[0]
        print(mode,j,flush=True)
        assert j['state']=='已完成'
        image=await (await c.get('/media/'+j['items'][0]['id'])).read()
        assert image.startswith(b'\x89PNG')
asyncio.run(main())
