# Vendored verbatim from Australian-Imaging-Service/ACEMID-Interim-Analysis
# (load_tom_mesh() from src/tom_texture.py @ 5072c5b), BSD 2-Clause License, Copyright (c) 2026 Australian Imaging
# Service. Kept unmodified so results match those the study produced; do not edit
# here without re-validating against the original. Excluded from ruff and mypy in
# src/pyproject.toml for the same reason.
"""Load the mesh from a Vectra ``.tom`` container.

Locates the mesh chunks by scanning for the ``Vertices`` tag and the first zlib stream
after it, rather than walking the container. This is the code path every study result
was produced with (see the ACEMID-Interim-Analysis README appendix).
"""

import struct
import zlib

import numpy as np

def load_tom_mesh(tom_path):
    data = open(tom_path, 'rb').read()
    # locate Vertices chunk
    vpos = data.find(b'Vertices')
    vlen = struct.unpack_from('<Q', data, vpos - 8)[0]
    vstart = vpos + 16
    nV = vlen // 12
    V = np.frombuffer(data, '<f4', nV * 3, vstart).reshape(-1, 3).astype(np.float64)
    # Tris chunk: zlib stream after vertices
    z = data.find(b'\x78\x9c', vstart + vlen)
    out = zlib.decompressobj().decompress(data[z:])
    idx = np.frombuffer(out, '<i4')
    F = idx[0::2].reshape(-1, 3).astype(np.int64)   # low word = index
    F = F[(F >= 0).all(1) & (F < nV).all(1)]
    return V, F
