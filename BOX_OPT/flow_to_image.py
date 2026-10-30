from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


SCRIPT_DIR = Path(__file__).resolve().parent
FLOW_DIR = SCRIPT_DIR / "FLOW"
DEFAULT_FLOW_NAME = "box_reverse_flow_zh"

THEMES = {
    "data": {"fill": "#e7f0ff", "border": "#6a96d8"},
    "decision": {"fill": "#fff7d6", "border": "#c9941a"},
    "process": {"fill": "#f1efff", "border": "#8170d6"},
    "long": {"fill": "#e7f7ef", "border": "#34a853"},
    "short": {"fill": "#fff0ec", "border": "#df6b4f"},
    "exit": {"fill": "#edf7f5", "border": "#23968b"},
    "stop": {"fill": "#ffeceb", "border": "#d65b57"},
    "neutral": {"fill": "#f4f5f8", "border": "#9aa4b2"},
}

LANES = {"left", "center", "right"}
DEFAULT_WIDTH = 1800
PAGE_BG = "#f7f8fb"
INK = "#172033"
MUTED = "#5f6b7a"
LINE = "#576174"
RULE = "#d5dbe7"
SHADOW = "#d9deea"


@dataclass
class Fonts:
    title: ImageFont.ImageFont
    subtitle: ImageFont.ImageFont
    node_title: ImageFont.ImageFont
    node: ImageFont.ImageFont
    small: ImageFont.ImageFont


@dataclass
class NodeLayout:
    node: dict[str, Any]
    x: int
    y: int
    w: int
    h: int
    row: int
    lane: str
    body_lines: list[str]

    @property
    def left(self) -> int:
        return self.x

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def top(self) -> int:
        return self.y

    @property
    def bottom(self) -> int:
        return self.y + self.h

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render a JSON flow definition to a PNG image.")
    parser.add_argument(
        "--input",
        default=DEFAULT_FLOW_NAME,
        help=(
            "JSON flow path, or a flow name under BOX_OPT/FLOW. "
            f"Defaults to {DEFAULT_FLOW_NAME}."
        ),
    )
    parser.add_argument(
        "--output",
        default="",
        help="PNG output path. Defaults to BOX_OPT/<input name>.png.",
    )
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="Canvas width in pixels.")
    return parser.parse_args()


def resolve_input_path(raw_input: str) -> Path:
    raw_input = str(raw_input or DEFAULT_FLOW_NAME).strip()
    if not raw_input:
        raw_input = DEFAULT_FLOW_NAME

    path = Path(raw_input)
    if path.is_absolute():
        return path

    has_directory = path.parent != Path(".")
    if has_directory:
        return Path.cwd() / path

    file_name = path.name if path.suffix else f"{path.name}.json"
    flow_path = FLOW_DIR / file_name
    if flow_path.exists():
        return flow_path

    return Path.cwd() / file_name


def resolve_output_path(raw_output: str, input_path: Path) -> Path:
    raw_output = str(raw_output or "").strip()
    if not raw_output:
        return SCRIPT_DIR / f"{input_path.stem}.png"

    output_path = Path(raw_output)
    if output_path.is_absolute():
        return output_path
    return Path.cwd() / output_path


def load_font(paths: list[str], size: int) -> ImageFont.ImageFont:
    for path in paths:
        try:
            if Path(path).exists():
                return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def load_fonts() -> Fonts:
    regular = [
        r"C:\Windows\Fonts\msjh.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\mingliu.ttc",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    bold = [
        r"C:\Windows\Fonts\msjhbd.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\arialbd.ttf",
    ]
    return Fonts(
        title=load_font(bold, 58),
        subtitle=load_font(regular, 27),
        node_title=load_font(bold, 29),
        node=load_font(regular, 21),
        small=load_font(regular, 19),
    )


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def wrap_line(draw: ImageDraw.ImageDraw, line: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    if not line:
        return [""]

    words = line.split(" ")
    out: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        if current:
            out.append(current)
        current = word

        if draw.textlength(current, font=font) <= max_width:
            continue

        # Split very long tokens such as identifiers or file names.
        chunk = ""
        for char in current:
            candidate_chunk = chunk + char
            if draw.textlength(candidate_chunk, font=font) <= max_width:
                chunk = candidate_chunk
            else:
                if chunk:
                    out.append(chunk)
                chunk = char
        current = chunk

    if current:
        out.append(current)
    return out


def normalize_body(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return str(value).splitlines()


def wrap_body(
    draw: ImageDraw.ImageDraw,
    body: Any,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    lines: list[str] = []
    for paragraph in normalize_body(body):
        lines.extend(wrap_line(draw, paragraph, font, max_width))
    return lines


def canonical_lane(raw: Any) -> str:
    lane = str(raw or "center").strip().lower()
    if lane not in LANES:
        raise ValueError(f"Unsupported lane {raw!r}. Choose one of: left, center, right.")
    return lane


def canonical_type(raw: Any) -> str:
    node_type = str(raw or "process").strip().lower()
    if node_type not in THEMES:
        raise ValueError(f"Unsupported node type {raw!r}. Choose one of: {', '.join(THEMES)}.")
    return node_type


def assign_rows(nodes: list[dict[str, Any]]) -> None:
    lane_cursors = {"left": 0, "center": 0, "right": 0}
    for node in nodes:
        if "row" in node:
            continue
        lane = canonical_lane(node.get("lane"))
        node["row"] = lane_cursors[lane]
        lane_cursors[lane] += 1


def lane_widths_for_row(lanes: set[str], canvas_width: int) -> dict[str, int]:
    if lanes == {"left", "center", "right"}:
        return {"left": 520, "center": 520, "right": 520}
    if lanes == {"left", "right"}:
        return {"left": 730, "right": 730}
    if lanes == {"center"}:
        return {"center": 800}
    if lanes == {"left"}:
        return {"left": 730}
    if lanes == {"right"}:
        return {"right": 730}
    if lanes == {"left", "center"} or lanes == {"center", "right"}:
        return {lane: 650 for lane in lanes}
    return {lane: min(800, canvas_width - 240) for lane in lanes}


def lane_x(lane: str, width: int, canvas_width: int, lanes: set[str]) -> int:
    margin = 95
    if lanes == {"left", "center", "right"}:
        positions = {
            "left": margin,
            "center": (canvas_width - width) // 2,
            "right": canvas_width - margin - width,
        }
        return positions[lane]
    if lanes == {"left", "right"}:
        return margin if lane == "left" else canvas_width - margin - width
    if lane == "center":
        return (canvas_width - width) // 2
    if lane == "left":
        return margin
    return canvas_width - margin - width


def measure_node(
    draw: ImageDraw.ImageDraw,
    node: dict[str, Any],
    width: int,
    fonts: Fonts,
) -> tuple[int, list[str]]:
    body_lines = wrap_body(draw, node.get("body", []), fonts.node, width - 56)
    line_height = 29
    height = 64 + max(1, len(body_lines)) * line_height + 28
    if canonical_type(node.get("type")) == "decision":
        height = max(height, 170)
    else:
        height = max(height, 125)
    if "height" in node:
        height = max(height, int(node["height"]))
    return height, body_lines


def build_layout(flow: dict[str, Any], fonts: Fonts, width: int) -> tuple[dict[str, NodeLayout], int]:
    nodes = flow.get("nodes", [])
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("Flow JSON must contain a non-empty nodes list.")

    seen: set[str] = set()
    for node in nodes:
        node_id = str(node.get("id", "")).strip()
        if not node_id:
            raise ValueError("Every node must have a non-empty id.")
        if node_id in seen:
            raise ValueError(f"Duplicate node id: {node_id}")
        seen.add(node_id)
        node["id"] = node_id
        node["lane"] = canonical_lane(node.get("lane"))
        node["type"] = canonical_type(node.get("type"))

    assign_rows(nodes)

    scratch = Image.new("RGB", (width, 100), PAGE_BG)
    draw = ImageDraw.Draw(scratch)
    row_groups: dict[int, list[dict[str, Any]]] = {}
    for node in nodes:
        row_groups.setdefault(int(node["row"]), []).append(node)

    row_gap = int(flow.get("row_gap", 105))
    y_cursor = 235
    layouts: dict[str, NodeLayout] = {}

    for row in sorted(row_groups):
        row_nodes = row_groups[row]
        lanes = {str(node["lane"]) for node in row_nodes}
        widths = lane_widths_for_row(lanes, width)

        measured: list[NodeLayout] = []
        row_height = 0
        lane_offsets: dict[str, int] = {}
        for node in row_nodes:
            lane = str(node["lane"])
            node_width = int(node.get("width", widths[lane]))
            node_height, body_lines = measure_node(draw, node, node_width, fonts)
            x = int(node.get("x", lane_x(lane, node_width, width, lanes)))
            offset = lane_offsets.get(lane, 0)
            lane_offsets[lane] = offset + node_height + 28
            layout = NodeLayout(
                node=node,
                x=x,
                y=y_cursor + offset,
                w=node_width,
                h=node_height,
                row=row,
                lane=lane,
                body_lines=body_lines,
            )
            measured.append(layout)
            row_height = max(row_height, offset + node_height)

        for layout in measured:
            layouts[str(layout.node["id"])] = layout
        y_cursor += row_height + row_gap

    canvas_height = y_cursor + 120
    return layouts, canvas_height


def rounded_rect(draw: ImageDraw.ImageDraw, box_xy: tuple[int, int, int, int], radius: int, **kwargs: Any) -> None:
    draw.rounded_rectangle(box_xy, radius=radius, **kwargs)


def draw_node(draw: ImageDraw.ImageDraw, layout: NodeLayout, fonts: Fonts) -> None:
    node_type = canonical_type(layout.node.get("type"))
    theme = THEMES[node_type]
    x, y, w, h = layout.x, layout.y, layout.w, layout.h

    if node_type == "decision":
        points = [(layout.cx, y), (x + w, layout.cy), (layout.cx, y + h), (x, layout.cy)]
        shadow = [(px + 8, py + 10) for px, py in points]
        draw.polygon(shadow, fill=SHADOW)
        draw.polygon(points, fill=theme["fill"], outline=theme["border"])
        draw.line(points + [points[0]], fill=theme["border"], width=4)

        title = str(layout.node.get("title", layout.node["id"]))
        tw, _ = text_size(draw, title, fonts.node_title)
        draw.text((layout.cx - tw // 2, layout.cy - 44), title, font=fonts.node_title, fill=INK)
        body_text = " ".join(normalize_body(layout.node.get("body", [])))
        body_lines = wrap_line(draw, body_text, fonts.small, max(80, w - 260))[:2]
        yy = layout.cy + 2
        for line in body_lines:
            lw, _ = text_size(draw, line, fonts.small)
            draw.text((layout.cx - lw // 2, yy), line, font=fonts.small, fill=INK)
            yy += 27
        return

    rounded_rect(draw, (x + 8, y + 10, x + w + 8, y + h + 10), 24, fill=SHADOW)
    rounded_rect(draw, (x, y, x + w, y + h), 24, fill=theme["fill"], outline=theme["border"], width=4)
    draw.text((x + 28, y + 18), str(layout.node.get("title", layout.node["id"])), font=fonts.node_title, fill=INK)

    yy = y + 64
    for line in layout.body_lines:
        draw.text((x + 28, yy), line, font=fonts.node, fill=INK)
        yy += 29


def edge_points(src: NodeLayout, dst: NodeLayout) -> tuple[int, int, int, int]:
    if abs(src.row - dst.row) <= 0:
        if src.cx <= dst.cx:
            return src.right, src.cy, dst.left, dst.cy
        return src.left, src.cy, dst.right, dst.cy
    if dst.row > src.row:
        return src.cx, src.bottom, dst.cx, dst.top
    return src.cx, src.top, dst.cx, dst.bottom


def draw_label(draw: ImageDraw.ImageDraw, label: str, x: float, y: float, fonts: Fonts) -> None:
    tw, th = text_size(draw, label, fonts.small)
    draw.rounded_rectangle(
        (x - tw / 2 - 10, y - th / 2 - 8, x + tw / 2 + 10, y + th / 2 + 8),
        radius=10,
        fill="#ffffff",
        outline="#ccd3df",
    )
    draw.text((x - tw / 2, y - th / 2 - 1), label, font=fonts.small, fill=MUTED)


def draw_arrow(draw: ImageDraw.ImageDraw, src: NodeLayout, dst: NodeLayout, label: str, fonts: Fonts) -> None:
    x1, y1, x2, y2 = edge_points(src, dst)
    draw.line((x1, y1, x2, y2), fill=LINE, width=4)
    angle = math.atan2(y2 - y1, x2 - x1)
    size = 17
    p1 = (
        x2 - size * math.cos(angle) + size * 0.55 * math.sin(angle),
        y2 - size * math.sin(angle) - size * 0.55 * math.cos(angle),
    )
    p2 = (
        x2 - size * math.cos(angle) - size * 0.55 * math.sin(angle),
        y2 - size * math.sin(angle) + size * 0.55 * math.cos(angle),
    )
    draw.polygon([(x2, y2), p1, p2], fill=LINE)
    if label:
        draw_label(draw, label, x1 + (x2 - x1) * 0.5, y1 + (y2 - y1) * 0.5, fonts)


def render_flow(flow: dict[str, Any], output_path: Path, width: int) -> None:
    fonts = load_fonts()
    layouts, height = build_layout(flow, fonts, width)
    image = Image.new("RGB", (width, height), PAGE_BG)
    draw = ImageDraw.Draw(image)

    title = str(flow.get("title", "Flowchart"))
    subtitle = str(flow.get("subtitle", ""))
    draw.text((95, 62), title, font=fonts.title, fill=INK)
    if subtitle:
        draw.text((95, 132), subtitle, font=fonts.subtitle, fill=MUTED)
    draw.line((95, 180, width - 95, 180), fill=RULE, width=3)

    for edge in flow.get("edges", []):
        src_id = str(edge.get("from", "")).strip()
        dst_id = str(edge.get("to", "")).strip()
        if src_id not in layouts or dst_id not in layouts:
            raise ValueError(f"Edge references unknown node: {src_id!r} -> {dst_id!r}")
        draw_arrow(draw, layouts[src_id], layouts[dst_id], str(edge.get("label", "")).strip(), fonts)

    for layout in sorted(layouts.values(), key=lambda item: (item.row, item.y, item.x)):
        draw_node(draw, layout, fonts)

    footer = str(flow.get("footer", "")).strip()
    if footer:
        draw.text((95, height - 48), footer, font=fonts.small, fill=MUTED)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)


def main() -> None:
    args = parse_args()
    input_path = resolve_input_path(args.input)
    if not input_path.exists():
        raise FileNotFoundError(f"Missing input file: {input_path}")

    output_path = resolve_output_path(args.output, input_path)

    with open(input_path, "r", encoding="utf-8-sig") as f:
        flow = json.load(f)
    render_flow(flow, output_path, int(args.width))
    print(output_path.as_posix())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"flow_to_image failed: {exc}", file=sys.stderr)
        raise
