"""Build an offline comparison from KiCad's own front/back silkscreen plots."""

import base64
import html
import json
import subprocess
import xml.etree.ElementTree as ET

LAYERS = "F.Silkscreen,F.Mask,B.Silkscreen,B.Mask,Edge.Cuts"


def run(*args):
    process = subprocess.run(["kicad-cli", *map(str, args)], text=True, check=False, capture_output=True)
    if process.returncode:
        raise RuntimeError(process.stdout + process.stderr)


def inspect(board, directory):
    directory.mkdir()
    report = directory / "drc.json"
    run("pcb", "drc", "--format", "json", "--severity-all", "--output", report, board)
    run(
        "pcb",
        "export",
        "svg",
        "--mode-multi",
        "--fit-page-to-board",
        "--exclude-drawing-sheet",
        "--black-and-white",
        "--drill-shape-opt",
        "0",
        "--layers",
        LAYERS,
        "--output",
        str(directory) + "/",
        board,
    )
    drc = json.loads(report.read_text())
    violations = drc["violations"]
    silk = [
        v
        for v in violations
        if v["type"].startswith("silk") or v["type"] in ("text_height", "text_thickness")
    ]
    return {
        "silk": len(silk),
        "errors": sum(v["severity"] == "error" for v in violations),
        "unconnected": len(drc["unconnected_items"]),
        "total": len(violations),
    }


def image(stem, folder, side):
    """Compose native monochrome plots. Keep the back readable from the back."""
    layers = []
    shape = None
    for suffix, color in (("Mask", "#f4c06e"), ("Silkscreen", "#f4fcfc")):
        path = folder / f"{stem}-{side}_{suffix}.svg"
        root = ET.parse(path).getroot()
        view = root.attrib["viewBox"]
        if shape and shape != view:
            raise ValueError("Inconsistent plot dimensions")
        shape = view
        content = "".join(
            ET.tostring(child, encoding="unicode") for child in root if child.tag.endswith("}g")
        )
        layers.append(content.replace("#000000", color))
    content = "".join(layers)
    # Namespaced SVG is rendered as an image, never executed as page markup.
    data = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{shape}">{content}</svg>'
    encoded = base64.b64encode(data.encode()).decode()
    return f'<img class="{side}" alt="{side} silk and mask" src="data:image/svg+xml;base64,{encoded}">'


def page(source, out, result):
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    content = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Silkscreen comparison</title>
<style>
body{font:16px/1.5 system-ui;color:#15333b;background:#f5f8f6;margin:2% auto;max-width:1100px;padding:1em}
h1{font-size:1.65em;overflow-wrap:anywhere} h2{margin-bottom:0} h3{margin:.45em 0}img{display:block;width:100%;background:#134b44}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3%}
.B{transform:scaleX(-1)}th,td{text-align:left;padding:.3em .7em;border-bottom:1px solid #bcc}
table{border-collapse:collapse}a{color:#075e56}div{overflow:auto}
</style><body>"""
    content += "<h1>" + html.escape(source.name) + " · Silkscreen review</h1>"
    content += "<p>White shows silk. Gold shows mask openings. The back is mirrored for viewing. The background is the plot extent.</p>"
    for side, title in (("F", "Front"), ("B", "Back")):
        content += f"<h2>{title}</h2><section>"
        for version in ("before", "after"):
            content += (
                f"<article><h3>{version.title()}</h3>"
                + image(source.stem, out / version, side)
                + "</article>"
            )
        content += "</section>"
    content += "<h2>Checks on both sides</h2>"
    for key in ["before", "after"]:
        v = result[key]
        content += (
            f'<p><a href="{key}/drc.json">{key.title()} DRC</a> · {v["silk"]} silk/text findings · '
            f"{v['errors']} errors · {v['unconnected']} unconnected items</p>"
        )
    content += "<p>Only the board was checked. Verify schematic parity, fitted bodies, functional markings and print limits separately.</p>"
    content += (
        "<div><table><tr><th>Part</th><th>Side</th><th>Action</th><th>Before</th><th>After</th></tr>"
    )
    for row in result["labels"]:
        content += (
            "<tr>"
            + "".join(
                "<td>" + html.escape(v) + "</td>"
                for v in (
                    row["ref"],
                    row["side"],
                    row["action"],
                    ", ".join(row["before"]),
                    ", ".join(row["after"]),
                )
            )
            + "</tr>"
        )
    (out / "index.html").write_text(content + "</table></div></body></html>", encoding="utf-8")
