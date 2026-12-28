"""DeepSeek credentials and explicit provider selection."""
import getpass, io, sys
from pathlib import Path
from PIL import Image, ImageDraw
import router_config as router

MODEL="deepseek-flash"

def file(name):
    return router.STORE.parent/name

def selected():
    path=file("provider.txt")
    name=path.read_text().strip() if path.exists() else "openrouter"
    if name not in ("openrouter","deepseek"):
        raise RuntimeError("请重新选择服务商")
    return name

def profile(name):
    if name=="openrouter":
        return router.load()
    if name!="deepseek":
        raise ValueError("未知服务商")
    path=file("deepseek.bin")
    if not path.exists():
        raise RuntimeError("请先打开 DeepSeek设置.bat 录入密钥")
    return (router.protect(path.read_bytes(),True).decode(),MODEL,"deepseek")

def activate(name):
    profile(name)
    file("provider.txt").write_text(name,encoding="ascii")

def verify(key):
    if not key.startswith("sk-") or key.startswith("sk-or-") or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("请输入 DeepSeek 官方密钥")
    data=router.api("models",key,provider="DeepSeek")
    if MODEL not in [item.get("id") for item in data.get("data",[])]:
        raise RuntimeError("账户未列出 deepseek-flash，保留原设置。")
    print("密钥有效，账户列出了 deepseek-flash。")

def configure(key):
    verify(key)
    path=file("deepseek.bin")
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix(".new")
    tmp.write_bytes(router.protect(key.encode()))
    tmp.replace(path)
    activate("deepseek")
    print("已加密保存并选用 DeepSeek，OpenRouter 配置仍保留。")

def vision():
    import vlm
    p=profile("deepseek")
    if input("将向 DeepSeek 发送一张临时几何图，可能计费。输入 YES 测试，回车跳过 > ").strip()!="YES":
        return
    image=Image.new("RGB",(256,256),"white")
    ImageDraw.Draw(image).ellipse((40,40,216,216),fill="blue")
    buf=io.BytesIO()
    image.save(buf,"PNG")
    buf.seek(0)
    text=vlm.ask("Name the color and shape in two English words.","Identify this object.",[buf],p)
    good={"blue","circle"}<=set(text.lower().strip(" .!").split())
    print("视觉测试通过" if good else "已收到回答，请核对是否为蓝色圆形",text[:80])

def main():
    print("当前批处理服务商",selected(),"· 默认不开启云端")
    print("1 录入并启用 DeepSeek    2 验证密钥    3 测试看图")
    print("4 切换至 DeepSeek    5 切换至 OpenRouter    6 删除本机 DeepSeek 凭据    7 统计")
    action=input("选择操作 > ").strip()
    if action=="1":
        if not sys.stdin.isatty():raise RuntimeError("请在本机交互窗口输入")
        configure(getpass.getpass("DeepSeek API Key（粘贴时不显示）> ").strip())
        vision()
    elif action=="2":
        verify(profile("deepseek")[0])
    elif action=="3":
        vision()
    elif action in ("4","5"):
        activate("deepseek" if action=="4" else "openrouter")
        print("下一批使用",selected())
    elif action=="6" and input("输入 YES 删除本地凭据，远端仍有效 > ")=="YES":
        file("deepseek.bin").unlink(missing_ok=True)
        print("已删除。需要其他服务时请手动切换。")
    elif action=="7":
        router.metrics.history()

if __name__=="__main__":
    try:main()
    except (RuntimeError,ValueError) as exc:sys.exit(str(exc))
    except (Exception,KeyboardInterrupt):sys.exit("操作未完成，请检查本机配置。")
