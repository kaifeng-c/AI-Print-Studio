"""Loopback-only studio. No remote assets or credentials in page state."""
import asyncio, json, secrets, time, webbrowser, sys, os
from pathlib import Path
from aiohttp import web
import pipeline as pipe, ds_config as ds, router_config as router
ROOT=pipe.ROOT
APP=ROOT/'app'
token=secrets.token_hex(24)
last=time.monotonic()
busy=0
lock=asyncio.Lock()

def settings():
    models={}
    for provider in ('deepseek','openrouter'):
        try: models[provider]=ds.profile(provider)[1]
        except (RuntimeError,ValueError,OSError): models[provider]=''
    return dict(models=models,provider=ds.selected(),styles=pipe.STYLES,default=router.DEFAULT)

def configure(d):
    name=d['provider']
    if name not in ('deepseek','openrouter'): raise ValueError('服务商无效')
    key=d['key'].strip() or ds.profile(name)[0]
    if name=='deepseek': ds.configure(key)
    else:
        model=d['model'].strip()
        router.check(key,model)
        router.save(key,model)
        ds.activate(name)
    return settings()

@web.middleware
async def protect(req,handler):
    global last,busy
    origin='http://127.0.0.1:'+str(req.transport.get_extra_info('sockname')[1])
    if 'http://'+req.host!=origin or req.headers.get('Origin',origin)!=origin:
        raise web.HTTPForbidden()
    if req.path!='/' and req.headers.get('X-Studio')!=token:
        raise web.HTTPForbidden()
    last=time.monotonic()
    busy+=1
    try:
        res=await handler(req)
        res.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
          'Content-Security-Policy':"default-src 'self'; img-src 'self' blob:; script-src 'nonce-"+token+"'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
        return res
    except web.HTTPException: raise
    except Exception as exc:
        msg='设置验证失败，请检查密钥、模型和网络' if req.path=='/save' else str(exc)[:250]
        return web.json_response({'error':msg},status=400)
    finally:
        last=time.monotonic()
        busy-=1

async def page(req):
    html=(APP/'studio.html').read_text('utf8').replace('TOKEN_HERE',token)
    return web.Response(text=html,content_type='text/html')

async def save(req):
    async with lock:
        return web.json_response(await asyncio.to_thread(configure,await req.json()))

async def info(req):
    return web.json_response(settings())

async def ping(req):
    return web.json_response({})

import studio_jobs as jobs
async def submit(req): return await jobs.submit(req,lock)
def application():
    app=web.Application(middlewares=[protect],client_max_size=100*1024**2)
    app.add_routes([web.get('/outputs',jobs.outputs),web.post('/export',jobs.submit_export),web.post('/cancel/{id}',jobs.cancel),
                    web.post('/import',jobs.import_picture),web.get('/jobs',jobs.listing),web.get('/media/{id}',jobs.media),web.post('/generate',submit),web.get('/',page),web.get('/info',info),web.post('/save',save),web.get('/ping',ping)])
    return app

async def main(portfile=None):
    runner=web.AppRunner(application(),access_log=None)
    await runner.setup()
    await web.TCPSite(runner,'127.0.0.1',0).start()
    url='http://127.0.0.1:'+str(runner.addresses[0][1])+'/'
    if portfile is not None: portfile.write_text(str(runner.addresses[0][1]),'ascii')
    print('AI Print Studio',url,flush=True)
    try:
        if '--test' not in sys.argv: webbrowser.open(url)
        while jobs.tasks or busy or time.monotonic()-last<180: await asyncio.sleep(3)
    finally:
        await runner.cleanup()
        await jobs.release()

def launch():
    """One studio queue per portable copy. Windows releases the lock on exit."""
    import msvcrt, http.client
    logs=ROOT/'logs'
    logs.mkdir(exist_ok=True)
    portfile=logs/'studio.port'
    with (logs/'studio.lock').open('a+b') as guard:
        for _ in range(40):
            guard.seek(0)
            try:
                msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                try:
                    port=int(portfile.read_text('ascii'))
                    if not 1<=port<=65535: raise ValueError()
                    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=1)
                    try:
                        conn.request('GET','/')
                        if b'AI Print Studio' not in conn.getresponse().read(512): raise ValueError()
                    finally: conn.close()
                except (ValueError,OSError,http.client.HTTPException):
                    time.sleep(.15)
                    continue
                url=f'http://127.0.0.1:{port}/'
                print('复用工作室',url,flush=True)
                if '--test' not in sys.argv: webbrowser.open(url)
                return
            else:
                try: asyncio.run(main(portfile))
                except KeyboardInterrupt: pass
                return
        sys.exit('工作室正在启动或暂时无响应，请稍后重试。')

if __name__=='__main__': launch()
