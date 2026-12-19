#!/usr/bin/env python3
from pathlib import Path
import glob
import sys

out = Path(__file__).with_name("xmon_ids.h")
entries = []
for name in glob.glob("/tmp/xmon-memcached-*.id"):
    path = Path(name)
    try:
        parts = path.read_text().split()
    except OSError:
        continue
    if len(parts) < 2:
        continue
    try:
        port = int(parts[0], 0)
        xid = int(parts[1], 0)
    except ValueError:
        continue
    entries.append((port, xid))

if not entries:
    print("generate_xmon_ids.py: no /tmp/xmon-memcached-*.id files found", file=sys.stderr)
    sys.exit(1)

entries.sort(key=lambda x: x[0])
ids = [xid for _, xid in entries]
if len(ids) > 100:
    print("generate_xmon_ids.py: too many IDs; max is 100", file=sys.stderr)
    sys.exit(1)

vals = ids + [0] * (100 - len(ids))
with out.open("w") as f:
    f.write("#ifndef XMON_IDS_H\n#define XMON_IDS_H\n\n")
    f.write("static const __u32 xmon_id_array[100] = {\n")
    for i in range(0, 100, 10):
        f.write("  " + ", ".join(str(v) for v in vals[i:i + 10]) + ",\n")
    f.write("};\n\n")
    f.write(f"#define XMON_ID_COUNT {len(ids)}\n\n")
    f.write("#endif\n")

print("generate_xmon_ids.py: wrote", out, "from", len(ids), "ID(s)")
