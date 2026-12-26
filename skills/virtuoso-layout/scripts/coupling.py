"""Compare two undirected, aggregated a,b,C_fF exports. No pass/fail verdict."""
import argparse
import csv
import hashlib
import itertools
import json
from collections import defaultdict
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 50
ZERO = Decimal(0)


def edge(x, y):
    return tuple(sorted((x, y)))


def read_matrix(path):
    result = {}
    raw = path.read_bytes()
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        rows = csv.DictReader(f)
        if sorted(rows.fieldnames or []) != ["C_fF", "a", "b"]:
            raise ValueError(f"{path}: expected only a,b,C_fF")
        for row in rows:
            if None in row or not all(row.values()):
                raise ValueError(f"{path}:{rows.line_num}: incomplete row")
            x, y = row["a"], row["b"]
            v = Decimal(row["C_fF"])
            key = edge(x, y)
            if x.strip() != x or y.strip() != y or x == y or key in result:
                raise ValueError(f"{path}:{rows.line_num}: bad or duplicate edge {key}")
            if not v.is_finite() or v < 0:
                raise ValueError(f"{path}:{rows.line_num}: expected non-negative C_fF")
            result[key] = v
    if not result or path.read_bytes() != raw:
        raise ValueError(f"{path}: empty or changed input")
    return result, hashlib.sha256(raw).hexdigest()


def write(folder, name, header, data):
    with (folder / (name + ".csv")).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header.split(","))
        w.writerows(data)


def rank(rows):
    # The last field ranks only the explicitly exported sums.
    return sorted(rows, key=lambda row: (-abs(row[-1]), row[0], row[1]))[:25]


def run(a):
    b, bh = read_matrix(a.old)
    c, ch = read_matrix(a.new)
    pairs, used = [], set()
    neighbors = defaultdict(set)
    single, dd, cross, loads, mutual = [], [], [], [], []
    for key in sorted(b.keys() | c.keys()):
        p, n = key
        neighbors[p].add(n)
        neighbors[n].add(p)
        old, new = b.get(key), c.get(key)
        listed = c.get(key, ZERO) - b.get(key, ZERO)
        single.append((p, n, old, new, listed if None not in (old, new) else None, listed))
    for p, n in a.pair:
        if p == n or {p, n} & used:
            raise ValueError("give distinct disjoint P/N pairs in electrical polarity order")
        for net in (p, n):
            if net not in neighbors or not all(any(edge(net, z) in m for z in neighbors[net]) for m in (b, c)):
                raise ValueError(f"pair member absent from one or both files: {net}")
        used.update((p, n))
        pairs.append((p, n))

    def diff(first, second):
        vals = [m.get(k) for m in (b, c) for k in (first, second)]
        x, y, u, v = [z if z is not None else ZERO for z in vals]
        listed = (u - v) - (x - y)
        return (*vals, x-y if None not in vals[:2] else None,
                u-v if None not in vals[2:] else None,
                listed if None not in vals else None, listed)

    def total(m, net):
        return sum((m.get(edge(net, z), ZERO) for z in neighbors[net]), ZERO)

    for p, n in pairs:
        pn = edge(p, n)
        old, new = b.get(pn), c.get(pn)
        mutual.append((p, n, old, new, new - old if None not in (old, new) else None))
        rows = [(p, n, z, *diff(edge(p, z), edge(n, z)))
                for z in sorted((neighbors[p] | neighbors[n]) - {p, n})]
        dd.extend(rows)
        x, y, u, v = [total(m, net) for m in (b, c) for net in (p, n)]
        pos = sum((max(row[-1], ZERO) for row in rows), ZERO)
        neg = sum((min(row[-1], ZERO) for row in rows), ZERO)
        loads.append((p, n, x, y, u, v, x-y, u-v, (u-v)-(x-y), pos, neg,
                      (u-v)-(x-y)-pos-neg, sum(r[-2] is None for r in rows)))
    for (p, n), (q, m) in itertools.combinations(pairs, 2):
        cross.append((p, n, q, m, "direct", *diff(edge(p, q), edge(n, m))))
        cross.append((p, n, q, m, "cross", *diff(edge(p, m), edge(n, q))))

    a.out.mkdir(parents=True, exist_ok=False)
    value = "old_left,old_right,new_left,new_right,old_diff,new_diff,dd_if_listed,dd_export_sum"
    for name, header, data in (
        ("edges", "a,b,old,new,d_if_listed,d_export_sum", single),
        ("neighbors", "P,N,z," + value, dd),
        ("between_pairs", "P,N,Q,M,mode," + value, cross)):
        write(a.out, name, header, data)
        if name != "between_pairs":
            write(a.out, "top25_" + name, header, rank(data))
    write(a.out, "mutual", "P,N,old,new,delta_if_listed", mutual)
    write(a.out, "loads_export_sum",
          "P,N,old_P,old_N,new_P,new_N,old_diff,new_diff,dd,pos,neg,residual,incomplete_neighbors", loads)
    report = dict(scope="EXPORTED_SUMS_ONLY", unit="fF", old_sha256=bh, new_sha256=ch,
                  pairs=pairs, edges=len(single), neighbors=len(dd), between_pairs=len(cross),
                  edges_missing_a_side=sum(row[-2] is None for row in single),
                  incomplete_neighbors=sum(row[-2] is None for row in dd),
                  incomplete_between_pairs=sum(row[-2] is None for row in cross),
                  missing_mutual=sum(row[-1] is None for row in mutual),
                  note="Blanks mean unlisted. Export sums only accumulate listed terms; absence is not physical zero. Verify extraction, coverage, topology and units independently.")
    (a.out / "screen.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("old", "new", "out"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--pair", action="append", nargs=2, required=True, metavar=("P", "N"))
    try:
        run(parser.parse_args())
    except (OSError, ValueError, csv.Error, ArithmeticError) as exc:
        parser.error(str(exc))
