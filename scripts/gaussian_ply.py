"""Standard 3D Gaussian Splatting binary PLY reader and validator (SH0-SH3, NumPy only)."""
import hashlib

import numpy as np


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def open_ply(path):
    fields, count = [], None
    with path.open("rb") as f:
        def line():
            raw = f.readline(65536)
            require(raw.endswith(b"\n") and f.tell() <= 1048576, "PLY header truncated or too large")
            return raw.decode("ascii").split()

        require(line() == ["ply"], "Missing PLY magic header")
        require(line() == ["format", "binary_little_endian", "1.0"], "Only binary_little_endian 1.0 PLY is supported")
        while True:
            row = line()
            if row == ["end_header"]:
                break
            if not row or row[0] in ("comment", "obj_info"):
                continue
            if len(row) == 3 and row[:2] == ["element", "vertex"] and count is None:
                count = int(row[2])
                continue
            require(
                count is not None and len(row) == 3 and row[0] == "property"
                and row[1] in ("float", "float32"),
                "Only a single vertex element with float32 properties is supported",
            )
            fields.append(row[2])
        offset = f.tell()

    require(count and count > 0, "PLY vertex count must be positive")
    require(len(set(fields)) == len(fields), "PLY contains duplicate property names")
    quat = [f"rot_{i}" for i in range(4)]
    needed = ["x", "y", "z", "opacity"] + quat + [
        f"{key}_{i}" for key in ("f_dc", "scale") for i in range(3)
    ]
    missing = sorted(set(needed) - set(fields))
    require(not missing, f"Missing required 3DGS fields: {missing}")

    # Enforce contiguous channel indexing so missing or misordered SH channels cannot slip through.
    for prefix, n in (("f_dc_", 3), ("scale_", 3), ("rot_", 4), ("f_rest_", None)):
        actual = {k for k in fields if k.startswith(prefix)}
        if n is None:
            n = len(actual)
            require(n in (0, 9, 24, 45), f"Unsupported SH coefficient count {n}; expected 0, 9, 24, or 45 (SH0-SH3)")
            degree = (0, 9, 24, 45).index(n)
        require(actual == {prefix + str(i) for i in range(n)}, f"Non-contiguous or mismatched {prefix}* fields")

    expected = offset + count * len(fields) * 4
    require(path.stat().st_size == expected, f"Expected {expected} PLY bytes, got {path.stat().st_size}")
    data = np.memmap(path, mode="r", offset=offset, dtype="<f4", shape=(count, len(fields)))
    return data, fields, degree


def check_ply(path, tolerance):
    data, fields, degree = open_ply(path)
    count = len(data)
    quat = [f"rot_{i}" for i in range(4)]
    xyz, rot = ([fields.index(k) for k in names] for names in (["x", "y", "z"], quat))
    lo, hi, worst = np.full(3, np.inf), np.full(3, -np.inf), 0.0
    for i in range(0, count, 65536):
        block = data[i:i + 65536]
        require(np.isfinite(block).all(), f"Non-finite values found starting at splat {i + 1}")
        coords = block[:, xyz]
        lo, hi = np.minimum(lo, coords.min(0)), np.maximum(hi, coords.max(0))
        norms = np.linalg.norm(block[:, rot].astype(np.float64), axis=1)
        worst = max(worst, float(abs(norms - 1.0).max()))
    require(worst <= tolerance, f"Max quaternion norm error {worst:g} exceeds tolerance {tolerance:g}")
    return dict(
        count=count,
        degree=degree,
        fields=fields,
        ranges=[lo.tolist(), hi.tolist()],
        quaternion_error_max=worst,
        quaternion_tolerance=tolerance,
    )
