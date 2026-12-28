from pathlib import Path
from importlib.metadata import distributions
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name as norm
import sys
root=Path(sys.executable).resolve().parents[2]
installed={norm(d.name):d for d in distributions()}
requirements=(root/"ComfyUI/requirements.txt").read_text().splitlines()
for d in installed.values():
    requirements.extend(d.requires or [])
errors=[]
for line in requirements:
    if not line.strip() or line.startswith("#"): continue
    r=Requirement(line)
    if r.marker and not r.marker.evaluate():continue
    d=installed.get(norm(r.name))
    if not d or not r.specifier.contains(d.version,prereleases=True):
        errors.append((str(r),d and d.version))
print("packages",len(installed),"errors",errors)
if errors: sys.exit(1)
if "--record" in sys.argv or "--record-phase3" in sys.argv:
    text="\n".join(sorted(d.name+"=="+d.version for d in installed.values()))+"\n"
    (root/"configs"/("phase3.lock.txt" if "--record-phase3" in sys.argv else "phase2.lock.txt")).write_text(text,encoding="utf-8")

