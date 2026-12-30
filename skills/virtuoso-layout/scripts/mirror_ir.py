"""Export a read-only, rectangle-based IR from a completed mirror.py archive.

No CAD commands. The run manifest is an input, not a signature. Supply its
independently frozen digest to reject replacement of the entire evidence set.
"""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from mirror_core import audit, box, check_cdl, compare_saved, recognize, verify_params
from mirror_oa import ident, require, sha


def _unique(items):
    obj = dict(items)
    require(len(obj) == len(items), "duplicate JSON field")
    return obj


def _rows(raw):
    rows = raw.decode("utf-8").splitlines()
    require(rows and rows[-1] == "DONE" and "DONE" not in rows[:-1], "unfinished OA table")
    return [line.split("\t") for line in rows[:-1]]


def export(run, result_sha256=None):
    """Recheck frozen files, retain original signed coordinates and snap step."""
    run = Path(run).resolve()
    raw = (run/"result.json").read_bytes()
    digest = sha256(raw).hexdigest()
    require(result_sha256 is None or digest == result_sha256, "result manifest changed")
    state = json.loads(raw, object_pairs_hook=_unique)
    require(state["completed"] is True and state["action"] in ("build", "demo"),
            "need a completed mirror layout")
    lib, top, view = map(ident, state["candidate"])
    require(view == "layout" and state["source"][1:] == [top, "schematic"], "wrong cell/view")
    hashes = {"result.json": digest}

    def checked(relative, binding=False):
        path = run/relative
        require(run in path.resolve().parents, "artifact outside run")
        if binding:
            key = state["run"].rstrip("/") + "/" + relative
            expected = state["bindings"][key]
        else:
            expected = state["evidence"][relative]
        data = path.read_bytes()
        require(data and sha256(data).hexdigest() == expected, "changed artifact: " + relative)
        hashes[relative] = expected
        return data

    oa = f"{lib}/{top}/layout/layout.oa"
    require(not list((run/oa).parent.glob("*cdslck*")), "candidate locked")
    checked(oa, True)
    checked(top + ".gds", True)
    cdl = f"source/{top}.src.net"
    source = _rows(checked("source_oa.tsv"))
    circuit = recognize(source, state["circuit"]["model"])
    require(circuit == state["circuit"], "schematic readback mismatch")
    check_cdl(checked(cdl, True).decode("utf-8"), top, circuit)
    p = json.loads(checked("layout.json"), object_pairs_hook=_unique)
    probe = _rows(checked("probe.tsv"))
    access = _rows(checked("access.tsv"))
    saved = _rows(checked("saved.tsv"))
    dbu = state["technology"]["dbu"]
    require(type(dbu) is int and dbu > 0 and
            [Decimal(r[3]) for r in probe if r[:2] == ["MASTER", "layout"]] == [dbu],
            "invalid or inconsistent master DBU")
    step = Decimal(str(p["grid"])) * dbu
    require(p["grid"] == state["technology"]["grid"] and step > 0 and step == int(step),
            "grid not representable in DBU")
    grid = int(step)
    require(state["layer"] == p["metal"] == "M1", "unexpected routing layer")
    require(set(p["instances"]) == set(circuit["ends"]), "instance inventory changed")
    require({key: net for key, (net, _) in p["lands"].items()} == {
        n + "." + pin: net for n, ends in circuit["ends"].items() for pin, net in ends.items()
    }, "landing nets differ from schematic")
    audit(p)
    compare_saved(saved, circuit, p)
    verify_params({r[1]: r[2] for r in access if r[0] == "PV"}, circuit)

    def scale(values):
        require(all(type(x) is int for x in values), "expected integer snap counts")
        return [x*grid for x in values]

    def transformed(bounds, x, orientation):
        a, b, c, d = bounds
        require(orientation in ("R0", "MY"), "unsupported transform")
        if orientation == "MY":
            a, c = -c, -a
        return [x+a, b, x+c, d]

    sample, = [box(r[1], p["grid"]) for r in access if r[0] == "BOX"]
    contacts = [(r[1], box(r[2], p["grid"])) for r in access if r[0] == "LAND"]
    require(sorted(k for k, _ in contacts) == sorted("DGSB"), "missing probe terminals")
    units, terminals = {}, {}
    for n, (x, orient) in p["instances"].items():
        params = {r[2]: r[3] for r in saved if r[:2] == ["PARAM", n]}
        units[n] = dict(device=n, group="mirror", orient=orient, xy=scale([x, 0]),
                        model=circuit["model"], pins=circuit["ends"][n], params=params,
                        probe_box=scale(transformed(sample, x, orient)))
        for pin, bounds in contacts:
            endpoint = n + "." + pin
            net, window = p["lands"][endpoint]
            require(window == transformed(bounds, x, orient), "landing transform changed: " + endpoint)
            terminals[endpoint] = dict(unit=n, endpoint=endpoint, net=net, layer=p["metal"],
                                       window=scale(window))

    # REREAD provides bare geometry for RECT. Its net and role come from
    # the audited plan, never from a guessed centreline or extracted label.
    ports = {n: dict(net=n, layer=p["metal"], window=scale(b), direction=circuit["ports"][n])
             for n, b in p["pins"].items()}
    rectangles = [dict(net=net, layer=layer, box=scale(b), role=role)
                  for net, layer, b, role in p["shapes"]]
    saved_bbox, = [box(r[1], 1/dbu) for r in saved if r[0] == "BBOX"]
    require(sha(run/oa) == hashes[oa] and not list((run/oa).parent.glob("*cdslck*")),
            "candidate changed or locked")
    return dict(ir_version=1, scope="NATIVE_MIRROR_RECTANGLES", top=top,
                candidate="/".join(state["candidate"]),
                source=dict(top=top, sha256=hashes[cdl], view=state["source"],
                            readback_sha256=hashes["source_oa.tsv"]),
                plan_sha256=hashes["layout.json"], dbu_per_um=dbu, grid=grid, origin=[0, 0],
                frame=scale(p["bbox"]), saved_bbox=saved_bbox, instances=units, terminals=terminals,
                ports=ports, rectangles=rectangles, rectangle_net_source="PLAN_ONLY",
                evidence_sha256=hashes, readback="ARCHIVED_OA_TABLES",
                gds_check="DIGEST_ONLY", signoff=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--result-sha256")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require(args.run.resolve() not in args.out.resolve().parents, "write outside the original run")
        ir = export(args.run, args.result_sha256)
        text = json.dumps(ir, ensure_ascii=False, allow_nan=False, indent=2)
        with args.out.open("x", encoding="utf-8") as output:
            output.write(text + "\n")
    except (ValueError, KeyError, IndexError, ArithmeticError, TypeError, AttributeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
