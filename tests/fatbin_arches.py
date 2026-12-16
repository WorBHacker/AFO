"""Which NVIDIA card generations a CUDA library of an engine has code for (stage 95.7): its fatbins' entries - ready
code (ELF, an `sm`) runs on that generation, PTX is compiled by the driver for that generation and newer. Run by hand
when an engine's version changes; the table in common/hardware.py (CUDA_FLOORS) and TechDoc «Этап 95» follow it:

    python tests/fatbin_arches.py <engine folder>/ggml-cuda.dll [<torch>/lib/torch_cuda.dll ...]
"""

import struct
import sys
from collections import Counter

MAGIC = b"\x50\xed\x55\xba"


def arches(path: str) -> tuple[Counter, Counter]:
    with open(path, "rb") as f:
        data = f.read()
    elf, ptx = Counter(), Counter()
    at = data.find(MAGIC)
    while at >= 0:
        try:
            _magic, _version, head, size = struct.unpack_from("<IHHQ", data, at)
        except struct.error:
            break
        end = at + head + size
        pos = at + head
        while pos + 64 <= end:
            kind, _u, entry_head, payload = struct.unpack_from("<HHIQ", data, pos)
            if kind not in (1, 2) or entry_head < 32 or payload > size:
                break
            arch = struct.unpack_from("<I", data, pos + 28)[0]
            (ptx if kind == 1 else elf)[arch] += 1
            pos += entry_head + payload
        at = data.find(MAGIC, max(end, at + 4))
    return elf, ptx


for name in sys.argv[1:]:
    elf, ptx = arches(name)
    print(name)
    print("  ready code (sm):", sorted(elf))
    print("  PTX (compiled by the driver for this and newer):", sorted(ptx))
