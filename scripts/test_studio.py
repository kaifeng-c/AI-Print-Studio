import asyncio, tempfile, sys
from pathlib import Path
from aiohttp.test_utils import TestClient, TestServer
import studio as s
from unittest.mock import patch

async def test():
    with tempfile.TemporaryDirectory() as tmp,patch.object(s.router,'STORE',Path(tmp)/'openrouter.bin'):
        async with TestClient(TestServer(s.application())) as c:
            page=await (await c.get('/')).text()
            assert s.token in page
            assert (await c.get('/info')).status==403
            h={'X-Studio':s.token}
            assert (await c.get('/info',headers=dict(h,Origin='https://example.com'))).status==403
            async def call(path,data=None):
                r=await c.request('POST' if data is not None else 'GET','/'+path,headers=h,json=data)
                j=await r.json()
                assert r.status==200,j
                return j
            assert len((await call('info'))['styles'])==7
            with patch.object(s.ds,'verify',return_value=None):
                res=await call('save',dict(provider='deepseek',key='test-only-secret'))
                assert res['provider']=='deepseek' and 'test-only-secret' not in str(res)
            print('PASS page, access, styles, isolated credentials')
asyncio.run(test())
