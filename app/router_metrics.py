"""Per-call OpenRouter metrics. No payload, key, free quota or response content."""
import json, math, time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from collections import defaultdict

LOG=Path(__file__).resolve().parents[1]/"logs"/"openrouter.jsonl"
SESSION=[]
MAX_RETRIES=2
MAX_WAIT=120

def delay(headers, attempt):
    # Retry-After is either seconds or an HTTP date. Reset timestamps may be ms.
    value=headers.get("Retry-After","").strip()
    fallback=5*(2**attempt)
    if value.isdecimal() and len(value)<12:
        return max(1,int(value))
    try:
        if value:
            return max(1,math.ceil(parsedate_to_datetime(value).timestamp()-time.time()))
    except (TypeError,ValueError,OverflowError,OSError):
        pass
    try:
        reset=float(headers.get("X-RateLimit-Reset",""))
        if reset>1e12:
            reset/=1000
        if reset>time.time():
            return math.ceil(reset-time.time())
    except (TypeError,ValueError,OverflowError):
        pass
    return fallback

def record(model,endpoint,status,times,wait,provider="OpenRouter"):
    row=dict(provider=provider,at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
             model=model,endpoint=endpoint,status=status,attempts=len(times),
             seconds=round(sum(times),3),wait=round(wait,3))
    SESSION.append(row)
    try:
        LOG.parent.mkdir(parents=True,exist_ok=True)
        with LOG.open("a",encoding="utf8") as out:
            out.write(json.dumps(row)+"\n")
    except OSError:
        print("统计文件写入失败，当前窗口仍可查看统计。")
    print(f"[{provider}] {model or endpoint} · {status} · 请求 {len(times)} 次 · 请求耗时 {sum(times):.2f}s · 等待 {wait:.2f}s",flush=True)

def summary(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r.get("provider","OpenRouter")+" / "+(r["model"] or r["endpoint"])].append(r)
    for label,items in groups.items():
        n=len(items)
        attempts=sum(i["attempts"] for i in items)
        success=sum(i["status"]=="OK" for i in items)
        elapsed=sum(i["seconds"] for i in items)
        wait=sum(i["wait"] for i in items)
        print(f"{label}  调用 {n} · 成功 {success} · 未成功 {n-success} · HTTP {attempts} 次（重试 {attempts-n}）"
              f" · 平均请求 {elapsed/attempts:.2f}s · 等待 {wait:.2f}s · 总计 {elapsed+wait:.2f}s")

def history():
    if not LOG.exists():
        print("暂无请求记录")
        return
    rows=[]
    with LOG.open(encoding="utf8",errors="replace") as stream:
        for line in stream:
            try:
                r=json.loads(line)
                if isinstance(r,dict) and all(k in r for k in ("model","endpoint","attempts","status","seconds","wait")):
                    rows.append(r)
            except ValueError:
                continue
    summary(rows)
