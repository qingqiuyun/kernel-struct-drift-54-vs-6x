#!/usr/bin/env python3
import argparse
import os
import struct
import subprocess
import sys
import zlib

MAGIC_V0 = b"ANDROID!"
MAGIC_V3 = b"VNDRBOOT"
KVA_MIN = 0xffff000000000000
MAX_SYMS = 4000000

# PATCH: 支持多个 arm64 内核虚拟地址布局, 不再硬编码单一 VA52 基址。
# 顺序: VA39(QSSI/5.4, holi/SM4350) -> VA48 -> VA52(Pixel 6.x GKI)
RELBASE_CANDIDATES = [
    0xffffff8000000000,  # VA39  (本地 holi/SM4350 5.4)
    0xffffffc000000000,  # VA48/VA52 common
    0xffffffc008000000,  # Pixel GKI _text 对齐
]

KERNEL_MAGICS = {
    b"\x1f\x8b": "gzip",
    b"\x02\x21\x4c\x18": "lz4",
    b"\xfd7zXZ\x00": "xz",
    b"BZh": "bzip2",
    b"\x5d\x00\x00": "lzma",
    b"\x04\x22\x4d\x18": "lz4_legacy",
    b"\x28\xb5\x2f\xfd": "zstd",
}

SYMBOL_MAP = {
    "commit_creds": "IC_STOCK_COMMIT_CREDS",
    "prepare_kernel_cred": "IC_STOCK_PREPARE_KERNEL_CRED",
    "init_cred": "IC_STOCK_INIT_CRED",
    "init_task": "IC_STOCK_INIT_TASK",
    "init_user_ns": "IC_STOCK_INIT_USER_NS",
    "init_nsproxy": "IC_STOCK_INIT_NSPROXY",
    "init_mm": "IC_STOCK_INIT_MM",
    "init_fs": "IC_STOCK_INIT_FS",
    "init_files": "IC_STOCK_INIT_FILES",
    "init_net": "IC_STOCK_INIT_NET",
    "init_pid_ns": "IC_STOCK_INIT_PID_NS",
    "kallsyms_lookup_name": "IC_STOCK_KALLSYMS_LOOKUP_NAME",
    "set_memory_rw": "IC_STOCK_SET_MEMORY_RW",
    "set_memory_ro": "IC_STOCK_SET_MEMORY_RO",
    "swapper_pg_dir": "IC_STOCK_SWAPPER_PG_DIR",
    "selinux_state": "IC_STOCK_SELINUX_STATE",
    "selinux_enforcing": "IC_STOCK_SELINUX_ENFORCING",
    "sysctl_bootid": "IC_STOCK_SYSCTL_BOOTID",
    "nfulnl_logger": "IC_STOCK_NFULNL_LOGGER",
    "random_table": "IC_STOCK_RANDOM_TABLE",
    "kmalloc_caches": "IC_STOCK_KMALLOC_CACHES",
}

SYMBOL_FALLBACK = {
    "IC_STOCK_SELINUX_ENFORCING": ["selinux_enforcing", "selinux_state", "selinux_enforcing_boot"],
    "IC_STOCK_POSIX_TIMER_FN": ["posix_cpu_timer_set", "posix_timer_fn", "posix_cpu_timer_del"],
}


def u16(b, o): return struct.unpack_from("<H", b, o)[0]
def u32(b, o): return struct.unpack_from("<I", b, o)[0]
def s32(b, o): return struct.unpack_from("<i", b, o)[0]
def u64(b, o): return struct.unpack_from("<Q", b, o)[0]


def which(name):
    for p in os.environ.get("PATH", "").split(os.pathsep):
        f = os.path.join(p, name)
        if os.path.isfile(f) and os.access(f, os.X_OK):
            return f
    return None


def sniff_kernel(raw):
    head = raw[:16]
    for magic, name in KERNEL_MAGICS.items():
        if head.startswith(magic):
            return name
    if raw[:4] == b"\x02\x00\x00\x00":
        return "lz4_legacy"
    return None


def probe_page(data):
    for ps in (4096, 2048, 16384, 8192, 65536):
        if len(data) < ps + 16:
            continue
        head = data[ps:ps + 16]
        if sniff_kernel(head) or head[:4] == b"\x7fELF":
            return ps
    for ps in (4096, 2048, 16384, 8192):
        if len(data) < ps + 64:
            continue
        head = data[ps:ps + 64]
        if head[:4] == b"\x00\x00\xa0\xe1" or head[0x38:0x3c] == b"ARMd":
            return ps
    return None


def parse_v0(data):
    hdr = struct.unpack_from("<8s10I16s512s32s", data, 0)
    kernel_size = hdr[1]; kernel_addr = hdr[2]; ramdisk_size = hdr[3]
    page_size = hdr[8]; header_version = hdr[9]; os_version = hdr[10]
    dt_size = os_version if header_version >= 2 else 0
    probed = probe_page(data)
    if probed:
        page_size = probed
    if page_size < 512 or page_size > 65536 or (page_size & (page_size - 1)):
        page_size = 2048
    off = page_size
    res = {"format": "boot_v0", "page_size": page_size,
           "header_version": header_version, "kernel_addr": kernel_addr,
           "kernel": None, "ramdisk": None, "dtb": None}
    if kernel_size and kernel_size <= len(data):
        res["kernel"] = data[off:off + kernel_size]
        off += (kernel_size + page_size - 1) // page_size * page_size
    if ramdisk_size and ramdisk_size <= len(data) - off:
        res["ramdisk"] = data[off:off + ramdisk_size]
        off += (ramdisk_size + page_size - 1) // page_size * page_size
    elif off < len(data):
        res["ramdisk"] = data[off:]
    if dt_size and off + dt_size <= len(data):
        res["dtb"] = data[off:off + dt_size]
    return res


def parse_v3(data, is_v4=False):
    hdr_size = 1580 if is_v4 else 1584
    if len(data) < hdr_size:
        return None
    kernel_size = u32(data, 8); ramdisk_size = u32(data, 12); page_size = u32(data, 36)
    if page_size < 512 or (page_size & (page_size - 1)):
        page_size = 4096
    res = {"format": "boot_v4" if is_v4 else "boot_v3", "page_size": page_size, "kernel": None, "ramdisk": None}
    off = page_size
    if kernel_size:
        res["kernel"] = data[off:off + kernel_size]
        off += (kernel_size + page_size - 1) // page_size * page_size
    if ramdisk_size:
        res["ramdisk"] = data[off:off + ramdisk_size]
    return res


def lz4_decompress(raw):
    try:
        import lz4.block
        if raw[:4] == struct.pack("<I", 0x184C2102):
            out = bytearray(); body = raw[4:]
            while body:
                size = u32(body, 0)
                if size == 0: break
                out += lz4.block.decompress(body[4:4 + size], uncompressed_size=8 << 20)
                body = body[4 + size:]
            return bytes(out)
        return lz4.block.decompress(raw, uncompressed_size=1 << 30)
    except Exception:
        tool = which("lz4")
        if not tool: raise RuntimeError("lz4 not available")
        p = subprocess.run([tool, "-dc"], input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if p.returncode != 0: raise RuntimeError("lz4 decompress failed")
        return p.stdout


def decompress(raw, kind):
    if kind == "gzip":
        return zlib.decompress(raw, 16 + 15)
    if kind in ("lz4", "lz4_legacy"):
        return lz4_decompress(raw)
    tools = (("xz", ["-dc", "--single-stream"]), ("bzip2", ["-dc"]),
             ("lzma", ["-dc"]), ("zstd", ["-dc", "--no-progress"]), ("unlz4", []))
    for tool, args in tools:
        exe = which(tool)
        if not exe: continue
        p = subprocess.run([exe] + args, input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if p.returncode == 0 and p.stdout:
            return p.stdout
    raise RuntimeError("cannot decompress %s" % kind)


def find_token_index(blob):
    cands = []; n = len(blob)
    for o in range(0, n - 512, 2):
        if u16(blob, o) != 0: continue
        prev = 0; last = 0; ok = True
        for i in range(256):
            v = u16(blob, o + i * 2)
            if i and v <= prev: ok = False; break
            prev = v; last = v
        if not ok: continue
        if last < 200 or last > 20000: continue
        cands.append((o, last))
    return cands


def read_token_table(blob, ti_off, table_len):
    best = None
    for extra in range(0, 128):
        start = ti_off - table_len - extra
        if start < 0: continue
        toks = []; ok = True
        for i in range(256):
            off = u16(blob, ti_off + i * 2)
            pos = start + off
            if pos < start or pos >= ti_off: ok = False; break
            end = blob.find(b"\x00", pos, min(pos + 64, ti_off + 64))
            if end < 0: ok = False; break
            seg = blob[pos:end]
            if len(seg) > 48: ok = False; break
            for c in seg:
                if c < 0x20 or c >= 0x7f: ok = False; break
            if not ok: break
            toks.append(seg)
        if not ok: continue
        nonempty = sum(1 for t in toks if t)
        if nonempty < 250: continue
        if best is None or nonempty > best[0]:
            best = (nonempty, toks, start)
    if best is None: return None
    return best[1], best[2]


def expand(blob, ns, nl, off, toks):
    pos = ns + off; end = ns + nl
    if pos >= end: return None, off
    ln = blob[pos]; pos += 1
    if ln & 0x80:
        if pos >= end: return None, off
        ln = (ln & 0x7F) | (blob[pos] << 7); pos += 1
    if ln < 1: return None, off
    out = bytearray()
    for _ in range(ln):
        if pos >= end: return None, off
        out += toks[blob[pos]]; pos += 1
    if len(out) < 2: return None, off
    try: s = out.decode("ascii")
    except UnicodeDecodeError: s = out.decode("latin-1")
    return s, off + (pos - (ns + off))


def strip_type_prefix(name):
    if name and name[0] in "tTdDbBrRaAwWvV" and len(name) > 1:
        return name[1:]
    return name


def find_markers(blob, ti_off):
    start = (ti_off - 4) & ~3; lo = max(0, start - (24 << 20))
    for ms in range(start, lo - 1, -4):
        if u32(blob, ms) != 0: continue
        prev = 0; count = 0; pos = ms
        while pos + 4 <= ti_off:
            v = u32(blob, pos)
            if count and v <= prev: break
            prev = v; count += 1; pos += 4
        if count < 8: continue
        names_end = pos; names_len = prev
        if names_len <= 0 or names_len > names_end: continue
        if names_end - names_len < 0: continue
        return ms, count, names_end - names_len, names_end
    return None, 0, 0, 0


def parse_all(blob, ns, nl, toks):
    off = 0; idx = 0; syms = []
    while off < nl and idx < MAX_SYMS:
        name, noff = expand(blob, ns, nl, off, toks)
        if name is None: break
        syms.append(strip_type_prefix(name)); off = noff; idx += 1
    return syms if syms else None


def locate_layout(blob, ms, names_len, candidates):
    # PATCH: 遍历所有候选 VA 基址, 用高 32 位掩码匹配 kallsyms_relative_base
    for p in range(max(8, ms - names_len - 8192), min(ms, ms - names_len + 8192)):
        v = u64(blob, p)
        matched = None
        for c in candidates:
            if (v & 0xfffffffff0000000) == (c & 0xfffffffff0000000):
                matched = c; break
        if matched is None: continue
        num = u64(blob, p + 8)
        if not (1000 <= num <= 4000000): continue
        if num > (ms - (p + 16)) + 65536: continue
        return p + 16, num, v
    return None, 0, 0


def resolve_addresses(blob, ns, num, relbase):
    arr = ns - 16 - num * 4
    if arr < 0: return None
    ok = 0; bad = 0; step = max(1, num // 256)
    for i in range(0, num, step):
        a = (relbase + s32(blob, arr + i * 4)) & 0xffffffffffffffff
        if a >= KVA_MIN: ok += 1
        else: bad += 1
    if ok > bad * 4 and ok > 6: return arr
    return None


def rebuild_kallsyms(blob, candidates):
    ti_cands = find_token_index(blob)
    print("[*] token_index candidates: %d" % len(ti_cands))
    for ti_off, tlen in ti_cands:
        got = read_token_table(blob, ti_off, tlen)
        if not got: continue
        toks, tt_start = got
        ms, mc, ns0, names_end = find_markers(blob, tt_start)
        if ms is None: continue
        names_len = names_end - ns0
        ns, num, relbase = locate_layout(blob, ms, names_len, candidates)
        if not ns: continue
        syms = parse_all(blob, ns, ms - ns, toks)
        if not syms: continue
        print("[+] token_table @0x%x len=%d" % (tt_start, tlen))
        print("[+] token_index @0x%x" % ti_off)
        print("[+] markers @0x%x count=%d" % (ms, mc))
        print("[+] relative_base = 0x%x" % relbase)
        print("[+] num_syms = %d" % num)
        print("[+] symbols: %d" % len(syms))
        arr = resolve_addresses(blob, ns, len(syms), relbase)
        if arr is None:
            print("[-] address array not resolved")
            return [("?", s) for s in syms], relbase
        print("[+] addresses @0x%x" % arr)
        out = []
        for i, s in enumerate(syms):
            a = (relbase + s32(blob, arr + i * 4)) & 0xffffffffffffffff
            out.append((a, s))
        return out, relbase
    return None, 0


def write_kallsyms(path, entries):
    with open(path, "w") as f:
        for a, s in entries:
            if isinstance(a, int): f.write("0x%016x %s\n" % (a, s))
            else: f.write("%s %s\n" % (a, s))


def write_header(path, entries, relbase):
    table = {}
    for a, s in entries:
        if isinstance(a, int) and s not in table: table[s] = a
    lines = ["#ifndef IC_SYMBOLS_GENERATED_H", "#define IC_SYMBOLS_GENERATED_H", ""]
    found = 0; missing = []
    for name, macro in sorted(SYMBOL_MAP.items()):
        if name in table:
            lines.append("#define %-40s 0x%xUL" % (macro, table[name])); found += 1
        else:
            lines.append("#define %-40s 0x0UL" % macro); missing.append(name)
    for macro, cands in SYMBOL_FALLBACK.items():
        got = next((table[c] for c in cands if c in table), None)
        if got:
            lines.append("#define %-40s 0x%xUL" % (macro, got)); found += 1
        else:
            lines.append("#define %-40s 0x0UL" % macro); missing.append(macro)
    base = None
    for k in ("_text", "_stext", "stext", "_head"):
        if k in table: base = table[k]; break
    lines += ["", "#define IC_KERNEL_RELBASE %-26s 0x%xUL" % ("", relbase)]
    if base: lines.append("#define IC_KERNEL_BASE   %-26s 0x%xUL" % ("", base))
    lines += ["", "#endif"]
    with open(path, "w") as f: f.write("\n".join(lines) + "\n")
    return found, missing, base


def main():
    ap = argparse.ArgumentParser(description="boot.img -> kallsyms + C header (VA39/48/52 aware)")
    ap.add_argument("image", help="boot.img or raw kernel")
    ap.add_argument("--out", default="kallsyms_out", help="output dir")
    ap.add_argument("--skip-unpack", action="store_true")
    ap.add_argument("--no-header", action="store_true")
    ap.add_argument("--va-base", type=lambda x: int(x, 0), default=None,
                    help="override kallsyms_relative_base, e.g. 0xffffff8000000000")
    args = ap.parse_args()

    candidates = [args.va_base] if args.va_base else RELBASE_CANDIDATES
    os.makedirs(args.out, exist_ok=True)
    data = open(args.image, "rb").read()
    print("[*] input: %d bytes" % len(data))
    print("[*] relbase candidates: %s" % ", ".join("0x%x" % c for c in candidates))

    if args.skip_unpack:
        blob = data
    else:
        info = None
        if data.startswith(MAGIC_V0): info = parse_v0(data)
        elif len(data) > 16 and data[8:16] == MAGIC_V3: info = parse_v3(data, is_v4=True)
        elif data.startswith(MAGIC_V3): info = parse_v3(data)
        if info and info.get("kernel"):
            print("[+] %s page_size=%d kernel=%d" % (info["format"], info["page_size"], len(info["kernel"])))
            for key in ("ramdisk", "dtb"):
                if info.get(key):
                    p = os.path.join(args.out, key + ".raw"); open(p, "wb").write(info[key])
            raw = info["kernel"]
        else:
            print("[*] treating input as raw kernel"); raw = data
        open(os.path.join(args.out, "kernel.raw"), "wb").write(raw)
        kind = sniff_kernel(raw)
        if kind:
            print("[+] compression: %s" % kind)
            try:
                blob = decompress(raw, kind); print("[+] decompressed: %d bytes" % len(blob))
            except RuntimeError as e:
                print("[-] %s" % e); blob = raw
        else:
            print("[*] kernel appears uncompressed"); blob = raw
        open(os.path.join(args.out, "kernel.bin"), "wb").write(blob)

    entries, relbase = rebuild_kallsyms(blob, candidates)
    if not entries:
        print("[-] kallsyms rebuild failed"); return 1

    write_kallsyms(os.path.join(args.out, "kallsyms.txt"), entries)
    print("[+] kallsyms -> kallsyms.txt (%d entries)" % len(entries))

    if not args.no_header:
        found, missing, base = write_header(
            os.path.join(args.out, "ic_symbols_generated.h"), entries, relbase)
        print("[+] header -> ic_symbols_generated.h (%d symbols)" % found)
        if missing: print("[-] missing: %s" % ", ".join(missing))
        if base: print("[+] kernel base: 0x%x" % base)

    lut = {}
    for a, s in entries:
        if isinstance(a, int) and s not in lut: lut[s] = a
    print("[*] key symbols:")
    for k in ("commit_creds", "prepare_kernel_cred", "init_cred", "init_task",
              "selinux_state", "kallsyms_lookup_name", "sysctl_bootid"):
        print("    0x%x %s" % (lut[k], k) if k in lut else "    %-30s NOT FOUND" % k)
    return 0


if __name__ == "__main__":
    sys.exit(main())
