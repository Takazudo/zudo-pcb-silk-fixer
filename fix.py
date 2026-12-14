#!/usr/bin/env python3
"""Place visible KiCad 10 references and write a separate review candidate."""

import argparse
import hashlib
import json
import math
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pcbnew

import review
from kicad_io import SIDES, collect, outline_of, write_candidate
from layout import plan, reasons


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path, help="annotated .kicad_pcb with a closed outline")
    p.add_argument("out", type=Path, help="new or empty review directory")
    p.add_argument("--gap", type=float, default=0.2, help="minimum separation in mm (default 0.20)")
    p.add_argument("--body-gap", type=float, help="clearance to reserved body boxes (defaults to --gap)")
    p.add_argument("--edge", type=float, default=0.35, help="minimum edge margin in mm (default 0.35)")
    p.add_argument("--reach", type=float, default=1.8, help="maximum search beyond owner, mm")
    p.add_argument("--step", type=float, default=0.25, help="search resolution, mm")
    p.add_argument("--policy", type=Path, help="JSON file with keep, priority, fab and/or positions")
    p.add_argument("--reflow", action="store_true", help="reconsider even clear labels")
    p.add_argument(
        "--overflow",
        choices=("keep", "fab"),
        default="keep",
        help="leave unresolved labels or transfer to same-side Fab",
    )
    args = p.parse_args()
    if args.body_gap is None:
        args.body_gap = args.gap
    if not all(
        math.isfinite(v) and v > 0 for v in (args.gap, args.body_gap, args.edge, args.reach, args.step)
    ):
        p.error("Distances must be positive finite numbers")
    if args.reach < args.gap or args.reach > 20 or args.step < 0.05:
        p.error("Use gap <= reach <= 20 and step >= 0.05 mm")
    return args


def check_policy(policy, names):
    if not isinstance(policy, dict) or policy.keys() - {"keep", "fab", "positions", "priority"}:
        raise ValueError("Unexpected policy key")
    for key in ("keep", "fab", "priority"):
        values = policy.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"{key} must be a list of references")
    positions = policy.get("positions", {})
    if not isinstance(positions, dict):
        raise TypeError("positions must be a reference-to-[x,y,angle] mapping")
    for r, pos in positions.items():
        if (
            not isinstance(pos, list)
            or len(pos) != 3
            or pos[2] not in (0, 90)
            or not all(type(x) in (int, float) and math.isfinite(x) for x in pos)
        ):
            raise ValueError("Invalid position for " + r)
    if set(positions) & set(policy.get("fab", [])):
        raise ValueError("A reference cannot be both pinned and moved to Fab")
    unknown = set().union(*policy.values()) - names
    if unknown:
        raise ValueError("Unknown or non-silkscreen references: " + ", ".join(sorted(unknown)))


def problems(name, entries, shape, obstacles, opts):
    others = [v["original"].box for n, v in entries.items() if n != name]
    return reasons(
        entries[name]["original"].box, shape, obstacles, others, opts.gap, opts.edge, opts.body_gap
    )


def run(opts):
    source = opts.board.resolve(strict=True)
    out = opts.out.resolve()
    if source.suffix != ".kicad_pcb" or not source.is_file():
        raise ValueError("Expected a .kicad_pcb file")
    if out.exists() and any(out.iterdir()):
        raise ValueError("Review directory must be empty")
    out.mkdir(parents=True, exist_ok=True)
    if not pcbnew.GetBuildVersion().startswith("10."):
        raise ValueError("Use KiCad 10 with matching pcbnew bindings")
    policy = json.loads(opts.policy.read_text()) if opts.policy else {}
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    target = out / source.name
    project = source.with_suffix(".kicad_pro")
    if project.is_file():
        shutil.copyfile(project, target.with_suffix(".kicad_pro"))
    # KiCad can create project-local state while loading. Isolate both inputs.
    with tempfile.TemporaryDirectory() as scratch:
        baseline = Path(scratch) / source.name
        shutil.copyfile(source, baseline)
        if project.is_file():
            shutil.copyfile(project, baseline.with_suffix(".kicad_pro"))
        board = pcbnew.LoadBoard(str(baseline))
    shape = outline_of(board)
    sides = {side: collect(board, side) for side in SIDES}
    entries = {r: item for labels, _, _ in sides.values() for r, item in labels.items()}
    if len(entries) != sum(len(v[0]) for v in sides.values()):
        raise ValueError("Duplicate front/back references")
    check_policy(policy, entries.keys())
    plans = {}
    for side, (labels, obstacles, _) in sides.items():
        plans.update(plan(labels, shape, obstacles, opts, policy))
    write_candidate(board, source, target, entries, plans)
    candidate = pcbnew.LoadBoard(str(target))
    final = {fp.GetReference(): fp.Reference() for fp in candidate.GetFootprints()}
    rows = []
    for side, (labels, obstacles, fallback) in sides.items():
        updated, barriers, _ = collect(candidate, side)
        if set(updated) != {name for name in labels if plans[name][1]}:
            raise ValueError(f"Unexpected silkscreen membership on {side}")
        for name in sorted(labels):
            action, dest = plans[name]
            before = problems(name, labels, shape, obstacles, opts)
            after = []
            if dest:
                saved = updated[name]["original"]
                if any(abs(a - b) > 0.00001 for a, b in zip(dest.box, saved.box)):
                    raise ValueError("Native reload changed geometry for " + name)
                after = problems(name, updated, shape, barriers, opts)
            elif final[name].GetLayer() != SIDES[side][3]:
                raise ValueError("Reference was not saved on same-side Fab: " + name)
            rows.append(
                {
                    "ref": name,
                    "side": side,
                    "action": action,
                    "before": before,
                    "after": after,
                    "height_mm": labels[name]["size"],
                    "stroke_mm": labels[name]["stroke"],
                    "old": vars(labels[name]["original"]),
                    "new": vars(saved) if dest else None,
                }
            )
    # Use identical project rules and basenames on both passes. Library tables
    # and sheets stay in the real project, outside this isolated board check.
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / source.name
        shutil.copyfile(source, baseline)
        if project.is_file():
            shutil.copyfile(project, baseline.with_suffix(".kicad_pro"))
        before = review.inspect(baseline, out / "before")
    after = review.inspect(target, out / "after")
    target.with_suffix(".kicad_prl").unlink(missing_ok=True)
    if hashlib.sha256(source.read_bytes()).hexdigest() != original_hash:
        raise ValueError("Input changed during review")
    pending = [r["ref"] for r in rows if r["after"]]
    findings = bool(pending or after["silk"] or after["errors"] or after["unconnected"])
    report = {
        "kicad": pcbnew.GetBuildVersion(),
        "source_sha256": original_hash,
        "candidate_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "before": before,
        "after": after,
        "actions": dict(Counter(r["action"] for r in rows)),
        "fallback_geometry": {s: x[2] for s, x in sides.items()},
        "geometry_issues": pending,
        "labels": rows,
        "policy": policy,
        "settings": {k: v for k, v in vars(opts).items() if k not in ("board", "out", "policy")},
        "scope": "Silkscreen reference geometry and board-only DRC. Inspect all warnings and actual part clearances.",
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    review.page(source, out, report)
    print(
        json.dumps({k: report[k] for k in ("actions", "before", "after", "geometry_issues")}, indent=2)
    )
    return 2 if findings else 0


if __name__ == "__main__":
    try:
        sys.exit(run(cli()))
    except (ValueError, TypeError, RuntimeError, OSError, KeyError) as e:
        sys.exit("silk-fix: " + str(e))
