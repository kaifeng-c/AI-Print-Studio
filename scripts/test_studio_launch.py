"""Real Windows launch/relaunch test using an isolated state folder, no browser."""
import subprocess, sys, tempfile, time
from pathlib import Path
def start(tmp):
    return subprocess.Popen([sys.executable,'-I','-B','-X','utf8','-u','-c',
        'import studio as s,sys; s.ROOT=s.Path(sys.argv[1]); s.launch()',tmp,'--test'],
        stdout=subprocess.PIPE,encoding='utf8')
with tempfile.TemporaryDirectory() as tmp:
    first=start(tmp)
    try:
        line=first.stdout.readline().strip()
        assert line.startswith('AI Print Studio'),line
        second=start(tmp)
        msg=second.communicate(timeout=20)[0].strip()
        assert second.returncode==0 and msg=='复用工作室 '+line.split()[-1],msg
        print('PASS second launch connects to first')
    finally:
        first.terminate()
        first.wait(timeout=5)
    third=start(tmp)
    try:
        line=third.stdout.readline()
        assert line.startswith('AI Print Studio'),line
        print('PASS fresh launch after exit')
    finally:
        third.terminate()
        third.wait(timeout=5)

