"""OpenRouter configuration and optional multimodal requests."""
import ctypes as c
import http.client, time
import router_metrics as metrics
import os, json, sys, getpass, re
from pathlib import Path
import urllib.request as web
from urllib.error import HTTPError, URLError


BASE="https://openrouter.ai/api/v1/"
STORE=Path(os.environ["LOCALAPPDATA"])/"AI-Print-Studio"/"openrouter.bin"
DEFAULT="google/gemini-2.5-flash-lite"

class Blob(c.Structure):
    _fields_=[("size",c.c_uint32),("ptr",c.c_void_p)]

def protect(data, decrypt=False):
    buf=c.create_string_buffer(data)
    source=Blob(len(data),c.addressof(buf))
    dest=Blob()
    action=c.windll.crypt32.CryptUnprotectData if decrypt else c.windll.crypt32.CryptProtectData
    if not action(c.byref(source),None,None,None,None,1,c.byref(dest)):
        raise RuntimeError("Windows 凭据加解密失败，请使用当前账户重新配置。")
    try:
        return c.string_at(dest.ptr,dest.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(dest.ptr))

def save(key,model):
    STORE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STORE.with_suffix(".new")
    tmp.write_bytes(protect(json.dumps([key,model]).encode()))
    tmp.replace(STORE)

def load():
    if not STORE.exists():
        raise RuntimeError("请先运行 OpenRouter设置.bat 或关闭云端选项。")
    return json.loads(protect(STORE.read_bytes(),True))

class NoRedirect(web.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def api(endpoint,key=None,payload=None,*,provider="OpenRouter"):
    base={"OpenRouter":BASE,"DeepSeek":"https://api.deepseek.com/"}[provider]
    headers={"Accept":"application/json","Content-Type":"application/json"}
    if key:
        headers["Authorization"]="Bearer "+key
    req=web.Request(base+endpoint,data=json.dumps(payload).encode() if payload else None,headers=headers)
    opener=web.build_opener(NoRedirect())
    model=(payload or {}).get("model","")
    times=[]
    waited=0
    status="取消"
    try:
        for attempt in range(metrics.MAX_RETRIES+1):
            started=time.monotonic()
            status="中断"
            try:
                with opener.open(req,timeout=90 if payload else 25) as response:
                    data=json.load(response)
                if not isinstance(data,dict) or "error" in data:
                    status="响应异常"
                    raise RuntimeError(f"{provider} 返回异常，未自动重试。")
                status="OK"
                return data
            except HTTPError as exc:
                status=f"HTTP {exc.code}"
                exc.close()
                if exc.code!=429 or attempt==metrics.MAX_RETRIES:
                    tip={401:"密钥无效或已撤销",402:"余额或限额不足",403:"访问受限",429:"重试后仍被限流，请稍后再试"}.get(exc.code,"服务请求失败")
                    raise RuntimeError(f"{provider} {status} {tip}") from None
                seconds=metrics.delay(exc.headers or {},attempt)
                if seconds>metrics.MAX_WAIT:
                    raise RuntimeError(f"{provider} 429，服务建议等待 {seconds} 秒，本次不重发。") from None
            except (URLError,OSError,ValueError,http.client.HTTPException):
                status="连接或解析失败"
                raise RuntimeError(f"{provider} 网络、TLS 或响应异常，未重复提交。") from None
            finally:
                times.append(time.monotonic()-started)
            print(f"{provider} 429，等待 {seconds}s 后第 {attempt+1} 次重试，Ctrl+C 取消。",flush=True)
            before=time.monotonic()
            try:
                time.sleep(seconds)
            finally:
                waited+=time.monotonic()-before
    finally:
        metrics.record(model,endpoint,status,times,waited,provider=provider)

def models():
    return {m["id"] for m in api("models")["data"] if "image" in m["architecture"].get("input_modalities",[]) and "text" in m["architecture"].get("output_modalities",[])}

def check(key,model):
    if not re.fullmatch(r"sk-or-[!-~]{15,}",key):
        raise ValueError("密钥格式不正确。")
    if not isinstance(api("key",key).get("data"),dict):
        raise RuntimeError("密钥检查响应异常")
    if model not in models():
        raise ValueError("当前模型列表未找到支持图片输入和文本输出的指定模型。")
    print("密钥验证通过，模型在视觉模型列表中。未调用推理。")

def settings():
    if "--stats" in sys.argv:
        metrics.history()
        return
    if "--public" in sys.argv:
        available=models()
        print("vision models",len(available),"default listed",DEFAULT in available)
        print(sorted(x for x in available if "flash" in x)[:12])
        return
    print("OpenRouter   ·   仅当前 Windows 用户可用，密钥不放在项目内")
    print("1 录入并验证    2 复查密钥    3 删除本机配置    4 仅检查网络")
    print("5 切换视觉模型    6 查看累计统计")
    choice=input("输入数字，直接回车退出 > ").strip()
    if choice=="1":
        if not sys.stdin.isatty():
            raise RuntimeError("请在交互式控制台中录入。")
        key=getpass.getpass("粘贴 API Key 后回车（输入不显示）> ").strip()
        model=input(f"视觉模型 ID，回车使用 {DEFAULT} > ").strip() or DEFAULT
        check(key,model)
        save(key,model)
        print("已保存。配置不会自动启用云端推理。")
    elif choice=="2":
        check(*load())
    elif choice=="3" and input("仅删除本机配置，输入 YES 确认 > ")=="YES":
        STORE.unlink(missing_ok=True)
        print("本机配置已清除，远端密钥未撤销。")
    elif choice=="5":
        key,current=load()
        print("当前模型",current)
        choices=sorted(models())
        term=input("输入模型 ID 或关键词搜索，回车取消 > ").strip()
        if not term:return
        matches=[m for m in choices if term.lower() in m.lower()]
        if term in choices:
            new=term
        else:
            if not matches:
                print("没有匹配的视觉模型，保留原设置。")
                return
            for i,name in enumerate(matches[:30],1):
                print(i,name)
            if len(matches)>30:print("仅显示前 30 项，可用更精确的关键词。")
            number=input("输入序号，回车取消 > ").strip()
            if not number.isdecimal() or not 1<=int(number)<=min(len(matches),30):return
            new=matches[int(number)-1]
        if new!=current and input(f"切换到 {new}？输入 YES 确认 > ")=="YES":
            save(key,new)
            print("已保存，下一批任务生效。")
    elif choice=="6":
        metrics.history()
    elif choice=="4":
        print("网络正常，视觉模型数",len(models()))

if __name__=="__main__":
    try: settings()
    except (Exception,KeyboardInterrupt) as e:
        print(str(e) if isinstance(e,(RuntimeError,ValueError)) else "配置未完成，请重试。")
        sys.exit(1)
