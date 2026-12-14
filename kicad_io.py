"""KiCad 10 SWIG bridge. No rendering libraries or running PCB editor needed."""

import tempfile
from pathlib import Path

import pcbnew as pcb

from fields import patch
from layout import Outline, Placement, bounds, expand

SIDES = {
    "F": (pcb.F_SilkS, pcb.F_Mask, pcb.F_CrtYd, pcb.F_Fab, pcb.F_Cu),
    "B": (pcb.B_SilkS, pcb.B_Mask, pcb.B_CrtYd, pcb.B_Fab, pcb.B_Cu),
}


def xy(v):
    return pcb.ToMM(v.x), pcb.ToMM(v.y)


def rect(obj):
    box = (
        obj.GetEffectiveTextShape().BBox()
        if hasattr(obj, "GetEffectiveTextShape")
        else obj.GetBoundingBox()
    )
    return tuple(map(pcb.ToMM, (box.GetLeft(), box.GetTop(), box.GetRight(), box.GetBottom())))


def outline_of(board):
    poly = pcb.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(poly, False):
        raise ValueError("Cannot read a closed board outline")
    rings = []
    for i in range(poly.OutlineCount()):
        for chain in [poly.Outline(i)] + [poly.Hole(i, j) for j in range(poly.HoleCount(i))]:
            rings.append([xy(chain.CPoint(k)) for k in range(chain.PointCount())])
    return Outline(rings)


def label(fp, field):
    x, y = xy(field.GetPosition())
    original = Placement(x, y, field.GetDrawRotation().AsDegrees(), rect(field))
    angle = field.GetTextAngleDegrees()
    local = {}
    try:
        for a in (0, 90):
            field.SetTextAngleDegrees(a)
            left, t, r, b = rect(field)
            local[a] = (left - x, t - y, r - x, b - y)
    finally:
        field.SetTextAngleDegrees(angle)
    return {
        "local": local,
        "original": original,
        "field": field,
        "fp": fp,
        "locked": field.IsLocked() or fp.IsLocked(),
        "size": pcb.ToMM(field.GetTextHeight()),
        "stroke": pcb.ToMM(field.GetTextThickness()),
    }


def collect(board, side):
    silk, mask, courtyard, fab, copper = SIDES[side]
    entries, obstacles, fallback = {}, [], []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        field = fp.Reference()
        if field.GetLayer() == silk and field.IsVisible():
            if not ref or ref in entries or ref.endswith("?"):
                raise ValueError(f"Need unique annotated footprints: {ref!r}")
            entries[ref] = label(fp, field)
        graphics = list(fp.GraphicalItems())
        shapes = [rect(g) for g in graphics if g.GetLayer() == courtyard]
        pads = []
        for pad in fp.Pads():
            if pad.IsOnLayer(mask):
                pad_box = expand(rect(pad), max(0, pcb.ToMM(pad.GetSolderMaskExpansion(mask))))
                obstacles.append(("pad", pad_box))
                pads.append(pad_box)
        # Footprints without courtyards fall back to the larger of Fab and pad extents.
        if not shapes and fp.GetLayer() == copper:
            shapes = pads + [
                rect(g) for g in graphics if g.GetLayer() == fab and not hasattr(g, "GetText")
            ]
            fallback.append(ref)
            if not shapes:
                raise ValueError(f"No usable courtyard, Fab or pad geometry for {ref}")
        if shapes:
            obstacles.append(("body", bounds(shapes)))
        if ref in entries and entries[ref]["fp"] == fp:
            if not shapes and not pads:
                raise ValueError(f"No placement anchor for {ref} on {side}")
            entries[ref]["owner"] = bounds(shapes or pads)
        for obj in graphics + list(fp.GetFields()):
            if obj.m_Uuid.AsString() == field.m_Uuid.AsString():
                continue
            if hasattr(obj, "IsVisible") and not obj.IsVisible():
                continue
            if obj.GetLayer() in (silk, mask):
                obstacles.append(("artwork", rect(obj)))
    for obj in board.GetDrawings():
        if obj.GetLayer() in (silk, mask):
            obstacles.append(("artwork", rect(obj)))
    for via in board.GetTracks():
        if via.GetClass() == "PCB_VIA" and via.IsOnLayer(copper) and not via.IsTented(copper):
            obstacles.append(("via", rect(via)))
    return entries, obstacles, fallback


def write_candidate(board, source, target, entries, plans):
    edits = {}
    for ref, (action, dest) in plans.items():
        if action in ("unchanged", "fixed", "unresolved"):
            continue
        entry = entries[ref]
        field, fp = entry["field"], entry["fp"]
        edits[field.m_Uuid.AsString()] = dest is None
        if dest is None:
            field.SetLayer(pcb.F_Fab if field.GetLayer() == pcb.F_SilkS else pcb.B_Fab)
            field.SetTextAngleDegrees(abs(fp.GetOrientationDegrees()) % 180)
            field.SetPosition(fp.GetPosition())
        else:
            field.SetTextAngleDegrees(dest.angle)
            field.SetPosition(pcb.VECTOR2I(round(dest.x * 1e6), round(dest.y * 1e6)))
    data = source.read_bytes()
    if edits:
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "native.kicad_pcb"
            if not pcb.SaveBoard(str(scratch), board, True):
                raise ValueError("KiCad failed to serialize the candidate")
            data = patch(data, scratch.read_bytes(), edits)
    target.write_bytes(data)
