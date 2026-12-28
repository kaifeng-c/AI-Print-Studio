import sys
from pathlib import Path
from importlib.metadata import distributions
root = Path(__file__).resolve().parents[1]
print("Python", sys.version.split()[0], sys.executable, flush=True)
if not sys.flags.isolated or not all(Path(p).resolve().is_relative_to(root) for p in sys.path):
    raise RuntimeError(f"Python isolation failed: {sys.path}")
import torch, torchvision, torchaudio, numpy, PIL, ssl, sqlite3
from PIL import Image
if not torch.cuda.is_available():
    raise RuntimeError("CUDA unavailable. Check NVIDIA GPU and driver.")
print("GPU", torch.cuda.get_device_name(), "Torch", torch.__version__, "CUDA", torch.version.cuda)
x = torch.ones((128,128), device="cuda", dtype=torch.float16)
torch.testing.assert_close(x @ x, x * 128)
a = torch.ones((1,3,16,16),device="cuda")
w = torch.ones((4,3,3,3),device="cuda")
torch.testing.assert_close(torch.nn.functional.conv2d(a,w), torch.full((1,4,14,14),27.,device="cuda"))
torch.cuda.synchronize()
if "--record" in sys.argv:
    versions = sorted(d.name+"=="+d.version for d in distributions())
    (root/"configs"/"runtime.lock.txt").write_text("\n".join(versions)+"\n",encoding="utf-8")
print("PASS - isolated Python, CUDA FP16 matmul and convolution")
