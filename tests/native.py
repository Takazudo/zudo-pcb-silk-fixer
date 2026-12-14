"""Native smoke test in the pinned container. Creates a tiny synthetic two-sided board."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from fields import patch


def footprint(ref, side, x, y, angle):
    mirror = "(justify mirror)" if side == "B" else ""
    return f'''(footprint "Test:R"
      (layer "{side}.Cu") (at {x} {y} {angle})
      (property "Reference" "{ref}" (at 0 0 {angle}) (layer "{side}.SilkS")
        (uuid "33333333-2222-1111-9999-00000000000{ref[-1]}")
        (effects (font (size 1 1) (thickness 0.15)) {mirror}))
      (property "Value" "Example" (at 0 0 0) (layer "{side}.Fab") (hide yes)
        (effects (font (size 1 1) (thickness 0.15))))
      (attr smd)
      (fp_rect (start -2 -1) (end 2 1) (stroke (width 0.05) (type solid)) (fill no) (layer "{side}.CrtYd"))
      (pad "1" smd rect (at 0 0 {angle}) (size 2.5 1.4) (layers "{side}.Cu" "{side}.Mask")))'''


DEMO = f"""(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0")
 (general (thickness 1.6)) (paper "A4")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal)
 (13 "F.SilkS" user "F.Silkscreen") (15 "B.SilkS" user "B.Silkscreen")
 (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user)
 (31 "F.CrtYd" user "F.Courtyard") (33 "B.CrtYd" user "B.Courtyard")
 (35 "F.Fab" user) (37 "B.Fab" user))
 (gr_rect (start 100 50) (end 120 66) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts"))
 {footprint("R1", "F", 104, 56, 90)}
 {footprint("R2", "B", 116, 56, -90)}
 (gr_text "A" (at 110 62) (layer "F.SilkS") (effects (font (size 1 1) (thickness .15))))
)"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "demo.kicad_pcb"
        src.write_text(DEMO)
        out = root / "review"

        def call(source, dest, *extra, code=0):
            proc = subprocess.run(
                [sys.executable, "fix.py", str(source), str(dest), *extra],
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != code:
                raise ValueError(proc.stdout + proc.stderr)

        call(src, out)
        candidate = out / src.name
        report = json.loads((out / "report.json").read_text())
        assert report["actions"] == {"moved": 2} and report["after"]["silk"] == 0, report
        assert report["before"]["silk"] >= 2 and not report["geometry_issues"]
        assert src.read_text() == DEMO and (out / "index.html").exists()
        expected = patch(
            src.read_bytes(),
            candidate.read_bytes(),
            {f"33333333-2222-1111-9999-00000000000{k}": False for k in (1, 2)},
        )
        assert expected == candidate.read_bytes()
        call(candidate, root / "twice")
        assert (root / "twice" / src.name).read_bytes() == candidate.read_bytes()
        call(src, out, code=1)
        policy = root / "policy.json"
        policy.write_text('{"fab":["R2"]}')
        call(src, root / "policy", "--policy", str(policy))
        assert (
            b'(layer "B.Fab")'
            in (root / "policy" / src.name).read_bytes().split(b'"R2"', 1)[1].split(b"(effects", 1)[0]
        )
        policy.write_text('{"positions":{"R1":[104,56,0]}}')
        call(src, root / "rejected", "--policy", str(policy), code=1)
        assert not (root / "rejected" / src.name).exists()
        print(
            "PASS: front/back DRC, rotated references, source and pad preservation, idempotence, Fab and invalid policy"
        )


if __name__ == "__main__":
    main()
