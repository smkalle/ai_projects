#!/usr/bin/env python3
"""Static ABI check for the CUDA path.

CuPy resolves RawKernel arguments at launch time, so a signature/arg-tuple
mismatch is invisible until you run on a real GPU -- and then it surfaces as an
opaque nvrtc or CUDA_ERROR_INVALID_VALUE. This script parses CUDA_SRC, extracts
each kernel's parameter list, and compares it against the argument tuple used at
every call site in star_shooter.py, including the dtype of each array member.

    python3 check_kernel_abi.py

Exit code 0 = every kernel launch is well-formed.
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import star_shooter as ss  # noqa: E402

KERNEL_RE = re.compile(
    r'extern\s+"C"\s+__global__\s+void\s+(\w+)\s*\(([^)]*)\)', re.S)

# how a CUDA parameter type maps onto what the Python side must supply
PTR_DTYPES = {
    "float*": {"float32"},
    "const float*": {"float32"},
    "int*": {"int32"},
    "const int*": {"int32"},
}
SCALARS = {
    "float": "float32",
    "int": "int32",
    "unsigned int": "uint32",
}

# arrays owned by the backends, and the dtype each one carries
ARRAY_DTYPE = {
    "bx": "float32", "by": "float32", "bpy": "float32", "bact": "int32",
    "ex": "float32", "ey": "float32", "eact": "int32",
    "sx": "float32", "sy": "float32", "ssp": "float32",
    "stats": "int32", "budget": "int32", "grid": "int32",
}


def parse_kernels(src):
    out = {}
    for name, params in KERNEL_RE.findall(src):
        sig = []
        for raw in params.split(","):
            raw = " ".join(raw.split())
            if not raw:
                continue
            raw = raw.replace(" *", "*").replace("* ", "*")
            m = re.match(r"^(.*?)(\w+)$", raw)
            ctype = m.group(1).strip() if m else raw
            sig.append(ctype)
        out[name] = sig
    return out


def call_sites(path):
    """Yield (lineno, kernel_name, [arg source strings])."""
    tree = ast.parse(open(path).read())
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        # matches self.k["k_name"](grid, block, (args...))
        if not (isinstance(f, ast.Subscript) and
                isinstance(f.value, ast.Attribute) and f.value.attr == "k"):
            continue
        key = f.slice
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            continue
        if not node.args:
            continue
        tup = node.args[-1]
        if not isinstance(tup, ast.Tuple):
            continue
        found.append((node.lineno, key.value,
                      [ast.unparse(a) for a in tup.elts]))
    return found


def classify(expr):
    """Return ('array', dtype) | ('scalar', dtype) | ('?', expr)."""
    m = re.match(r"^(?:np\.)?(float32|int32|uint32)\((.*)\)$", expr)
    if m:
        return "scalar", m.group(1)
    m = re.match(r"^(?:f32|i32|u32)\((.*)\)$", expr)
    if m:
        return "scalar", {"f32": "float32", "i32": "int32",
                          "u32": "uint32"}[expr.split("(")[0]]
    base = expr.split(".")[-1]
    if base in ARRAY_DTYPE:
        return "array", ARRAY_DTYPE[base]
    return "?", expr


def main():
    kernels = parse_kernels(ss.CUDA_SRC)
    sites = call_sites("star_shooter.py")
    problems = []

    declared = set(kernels)
    launched = {name for _, name, _ in sites}
    for missing in sorted(launched - declared):
        problems.append(f"launches undeclared kernel {missing!r}")
    for unused in sorted(declared - launched):
        problems.append(f"kernel {unused!r} is compiled but never launched")

    for lineno, name, args in sites:
        sig = kernels.get(name)
        if sig is None:
            continue
        if len(sig) != len(args):
            problems.append(
                f"line {lineno}: {name} takes {len(sig)} params "
                f"({', '.join(sig)}) but is called with {len(args)}")
            continue
        for i, (ctype, expr) in enumerate(zip(sig, args)):
            kind, dt = classify(expr)
            if ctype in PTR_DTYPES:
                if kind != "array":
                    problems.append(
                        f"line {lineno}: {name} arg {i} wants {ctype}, "
                        f"got non-array {expr!r}")
                elif dt not in PTR_DTYPES[ctype]:
                    problems.append(
                        f"line {lineno}: {name} arg {i} is {ctype} but "
                        f"{expr} is {dt}")
            elif ctype in SCALARS:
                if kind != "scalar":
                    problems.append(
                        f"line {lineno}: {name} arg {i} wants {ctype}; "
                        f"{expr!r} is not an explicit numpy scalar "
                        f"(Python ints/floats marshal wrong)")
                elif dt != SCALARS[ctype]:
                    problems.append(
                        f"line {lineno}: {name} arg {i} is {ctype} "
                        f"(needs np.{SCALARS[ctype]}) but {expr} is np.{dt}")
            else:
                problems.append(
                    f"line {lineno}: {name} arg {i} has unhandled C type "
                    f"{ctype!r}")

    print(f"kernels declared : {len(declared)}")
    print(f"launch sites     : {len(sites)}")
    if problems:
        print(f"\n{len(problems)} PROBLEM(S):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nOK: every launch matches its kernel signature (arity + dtypes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
