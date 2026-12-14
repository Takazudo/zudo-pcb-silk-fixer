# zudo-pcb-silk-fixer

Move KiCad 10 reference designators away from parts, exposed pads and other text. Review the result on both sides before adopting a board. The tool leaves the original PCB in place.

## Quick start

Install Docker with Linux containers. The first run downloads the pinned KiCad 10.0.6 image. No running KiCad editor or host Python packages are required.

```sh
git clone https://github.com/Takazudo/zudo-pcb-silk-fixer.git
cd zudo-pcb-silk-fixer
./silk-fix /path/to/board.kicad_pcb ./review
```

Open **review/index.html** for the mirrored back view, front view, before/after DRC summaries and per-reference decisions. The proposed PCB has its original filename inside the new directory. The command refuses an existing output directory. Use a fresh name each time.

For a dense board, let unplaceable labels move to the fabrication layer on the same side. They remain in KiCad and the BOM.

```sh
./silk-fix /path/to/board.kicad_pcb ./review-dense --overflow fab
```

The default keeps unresolved labels on silk and returns exit code 2. Review every Fab transfer. A crowded board can put many references on Fab. A clean spacing check does not prove that each label is visually associated with the right part.

## Placement

- Starts with visible Reference fields on F.SilkS and B.SilkS. Preserves locked and hidden fields. Keeps clear labels where possible.
- Uses the native stroke bounds at 0° and 90°. The original size, stroke, visibility, mirroring and font are preserved. Choose text sizes appropriate for your fabricator in KiCad.
- Checks closed board outlines and cutouts, courtyard boxes, pad mask expansion, exposed vias, fixed artwork and other references. A footprint without a courtyard falls back to Fab graphics and pads. These fallbacks are listed in `report.json`.
- Searches around each footprint in a deterministic order. `--reflow` allows moving labels that already fit. `--gap 0.20`, `--edge 0.35`, `--reach 1.8` and `--step 0.25` are in mm. `--body-gap` separately controls the clearance to the courtyard box and defaults to the gap. Values are search settings, not supplier specifications.
- Copies only the approved reference position/angle and, for Fab transfers, layer clauses from native KiCad output into the original bytes. Reloads the candidate and checks the actual printed bounds. It never moves footprints, refills zones, modifies routing or deletes a graphic.

### Optional board policy

Pass `--policy /path/to/board.json`. Use only references that currently have a visible silk Reference field. All keys are optional. This example assumes a board with the named parts.

```json
{
  "keep": ["J1"],
  "priority": ["U1", "D1"],
  "fab": ["MH1", "MH2"],
  "positions": {"C1": [104.2, 53.0, 90]}
}
```

`positions` is an exact placement in board coordinates, with X increasing to the right, Y increasing downward, and a KiCad text angle of 0 or 90 degrees. Both distances are in mm. An invalid pin, a protected field or a collision fails the run. Use `keep` for labels that should never move. `priority` makes the automatic search consider selected references first.

## Reading the result

| Exit | Meaning |
| --- | --- |
| 0 | No remaining reference geometry conflicts, native silk/text findings, DRC errors or opens detected. Other warnings can remain. |
| 2 | A candidate and reports were written. Inspect the unresolved items, including any fixed artwork. |
| 1 | Processing failed. Discard partial output and check the message. |

`report.json` records hashes, settings, placements, conflict categories and the actions taken. `before/` and `after/` contain native KiCad DRC JSON and SVG plots. Full layer artwork stays visible even if your supplier later clips it at solder-mask openings.

**Review scope.** The Docker runner stages the PCB and its matching project settings. Board-only DRC can show missing library warnings because library tables, 3D models and schematics are not staged. It does not check schematic parity. Relative model paths can resolve differently inside the review directory. To adopt a result, inspect the diff in a branch, place the PCB back at its original project path there, run full project DRC with parity, and regenerate and inspect fabrication outputs.

Courtyards and pad boxes are conservative 2D estimates. Inspect connectors, mounting hardware, text-to-part association, DNP variants and any custom mask or zone artwork separately. Graphic labels, footprint value text and polarity marks are protected. The tool flags remaining native silk warnings for review even when every reference fits.

## Development

```sh
./test.sh
python3 -m unittest discover -s tests -v
```

The first command runs the unit tests and a synthetic two-sided KiCad board through the pinned Docker image. It checks native DRC, source preservation, rotation, Fab transfer, invalid positions, idempotence and overwrite protection. The second runs the geometry and serialization tests with plain Python 3.

For a native KiCad 10 environment with matching `pcbnew` and `kicad-cli`, run `python3 fix.py INPUT.kicad_pcb NEW_DIRECTORY`. Use the Docker runner for a consistent toolchain.
