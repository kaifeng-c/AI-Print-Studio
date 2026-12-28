import os, socket, sys, threading, asyncio
from pathlib import Path

root = Path(__file__).resolve().parents[1]
base = root / "ComfyUI"
host = "127.0.0.1"
port = int((root/"configs/port.txt").read_text().strip())
if not 1024 <= port <= 65535:
    sys.exit("Invalid port in configs/port.txt")
try:
    with socket.socket() as s:
        s.bind((host,port))
except OSError as exc:
    print(f"端口 {port} 不可用，请检查正在运行的服务或修改 configs/port.txt。{exc}")
    sys.exit(2)
os.chdir(base)
sys.path.insert(0,str(base))
os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",DO_NOT_TRACK="1")
sys.argv=[str(base/"main.py"),"--listen",host,"--port",str(port),"--disable-auto-launch",
          "--disable-api-nodes","--disable-all-custom-nodes","--whitelist-custom-nodes","ComfyUI-nunchaku","print_redux"]
import comfy.options
comfy.options.enable_args_parsing()
import cuda_malloc
import main
# v0.3.44 imports this only when main.py is run directly.
main.cuda_malloc = cuda_malloc

loop, server, start = main.start_comfyui()
task=loop.create_task(start())
def watch_input():
    for line in sys.stdin:
        if line.strip().lower()=="q":
            loop.call_soon_threadsafe(task.cancel)
            return
    if "--studio" in sys.orig_argv: loop.call_soon_threadsafe(task.cancel)

print("输入 q 并回车可停止本次服务。",flush=True)
threading.Thread(target=watch_input,daemon=True).start()
try:
    loop.run_until_complete(task)
except (KeyboardInterrupt,asyncio.CancelledError):
    print("正在关闭本次服务。",flush=True)
finally:
    pending=asyncio.all_tasks(loop)
    for t in pending:
        t.cancel()
    loop.run_until_complete(asyncio.gather(*pending,return_exceptions=True))
    if server.client_session:
        loop.run_until_complete(server.client_session.close())
    loop.run_until_complete(loop.shutdown_asyncgens())
    loop.close()
    main.cleanup_temp()


