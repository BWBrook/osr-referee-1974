"""Player-safe ASCII and SVG map renderers over the explored dungeon subgraph."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

if TYPE_CHECKING:
    from .dungeon import DungeonGraph, DungeonNode


def _safe_node_label(node: DungeonNode) -> str:
    label = (node.public_label or node.label or "").strip()
    if label:
        return label
    return f"{node.kind.replace('_', ' ').title()} {node.node_id}"


def _box_subtitle(node: DungeonNode) -> str:
    raw = (node.public_label or node.label or "").strip()
    if raw:
        return raw
    return node.kind.replace("_", " ").title()


def _visible_exits(node: DungeonNode) -> list[dict[str, Any]]:
    return [ex for ex in node.exits if (not ex.get("is_secret")) or ex.get("secret_found")]


def _effective_door_state(ex: dict[str, Any]) -> str:
    raw = str(ex.get("door_state", "open"))
    if ex.get("is_door") and raw in ("stuck", "locked", "barred") and not ex.get("door_state_known") and not ex.get("traversed"):
        return "closed"
    return raw


def _door_code(ex: dict[str, Any]) -> str:
    if not ex.get("is_door"):
        return ""
    st = _effective_door_state(ex)
    return {
        "locked": "L",
        "barred": "B",
        "stuck": "X",
        "closed": "D",
        "open": "",
    }.get(st, "D")


def _node_badge(node: DungeonNode, graph: DungeonGraph) -> str:
    if node.node_id in graph.surface_exit_node_ids or node.surface_exit:
        return "(S)"
    if node.kind == "stairs" or any(ex.get("is_stairs") for ex in node.exits):
        deltas = [int(ex.get("stairs_delta_depth", 0)) for ex in node.exits if ex.get("is_stairs") and int(ex.get("stairs_delta_depth", 0)) != 0]
        if any(d > 0 for d in deltas):
            return "(v)"
        if any(d < 0 for d in deltas):
            return "(^)"
        return "(S)"
    return ""


def _edge_between(
    nodes_by_id: dict[str, DungeonNode],
    a: DungeonNode,
    b: DungeonNode,
    include_unvisited: bool,
) -> dict[str, Any] | None:
    if a.node_id == b.node_id:
        return None
    for ex in _visible_exits(a):
        if ex.get("target_id") == b.node_id and (include_unvisited or ex.get("traversed")):
            return ex
    for ex in _visible_exits(b):
        if ex.get("target_id") == a.node_id and (include_unvisited or ex.get("traversed")):
            return ex
    return None


def _facing_arrow(facing_deg: int) -> tuple[int, int]:
    f = facing_deg % 360
    if f == 0:
        return (0, 1)
    if f == 90:
        return (1, 0)
    if f == 180:
        return (0, -1)
    if f == 270:
        return (-1, 0)
    return (0, 1)


def _node_stub_sides(
    node: DungeonNode,
    nodes_by_id: dict[str, DungeonNode],
    include_unvisited: bool,
) -> dict[tuple[int, int], list[dict[str, Any]]]:
    stubs: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for ex in _visible_exits(node):
        tid = ex.get("target_id")
        explored = bool(ex.get("traversed")) and (tid in nodes_by_id)
        if explored:
            continue
        if tid in nodes_by_id and not include_unvisited:
            # Known target on same level was visited by another route, still untraversed from here
            pass
        elif tid in nodes_by_id and include_unvisited:
            continue
        if ex.get("is_stairs"):
            continue
        delta = _facing_arrow(int(ex.get("facing_deg", 0)))
        stubs.setdefault(delta, []).append(ex)
    return stubs


def render_ascii_map(graph: DungeonGraph, depth: int | None = None, include_unvisited: bool = False) -> str:
    """Render a labeled Unicode/ASCII dungeon map over the visited subgraph only."""
    target_depth = graph.current_node().depth if depth is None else int(depth)
    shown = [n for n in graph.nodes.values() if n.depth == target_depth and (n.visited or include_unvisited)]
    if not shown:
        return "(empty)"

    nodes_by_id = {n.node_id: n for n in shown}
    xs = [n.x for n in shown]
    ys = [n.y for n in shown]
    min_x, max_x = min(xs), max(xs)
    max_y, min_y = max(ys), min(ys)
    by_xy = {(n.x, n.y): n for n in shown}

    box_w = 12  # e.g. "+----------+" / "│[*] N000  │"
    gap_w = 5   # horizontal connector span
    lines: list[str] = [f"Map — Depth {target_depth} ({len(shown)} explored location{'s' if len(shown) != 1 else ''})"]

    non_adj_links: list[str] = []
    seen_non_adj: set[tuple[str, str]] = set()
    for n in shown:
        for ex in _visible_exits(n):
            tid = ex.get("target_id")
            if not tid:
                continue
            if tid not in nodes_by_id:
                other = graph.nodes.get(tid)
                if other is not None and (other.visited or include_unvisited) and other.depth != target_depth and ex.get("traversed"):
                    non_adj_links.append(f"  {n.node_id} -> {other.node_id} (Depth {other.depth}, via {ex['exit_id']})")
                continue
            if not (ex.get("traversed") or include_unvisited):
                continue
            other = nodes_by_id[tid]
            dist = abs(other.x - n.x) + abs(other.y - n.y)
            if dist != 1:
                pair = tuple(sorted((n.node_id, other.node_id)))
                if pair not in seen_non_adj:
                    seen_non_adj.add(pair)
                    code = _door_code(ex)
                    tag = f" [door:{code}]" if code else ""
                    non_adj_links.append(f"  {pair[0]} <-> {pair[1]}{tag}")

    def _west_prefix_for_row(row_y: int) -> str:
        left_n = by_xy.get((min_x, row_y))
        if left_n is not None:
            lst = _node_stub_sides(left_n, nodes_by_id, include_unvisited).get((-1, 0), [])
            if lst:
                code = _door_code(lst[0])
                return f"?{code}─" if code else "?──"
        return ""

    global_left_pad = max((len(_west_prefix_for_row(ry)) for ry in range(min_y, max_y + 1)), default=0)
    pad_l = " " * global_left_pad

    for y in range(max_y, min_y - 1, -1):
        # Optional top '?' stub row for this y if any node has north (0, 1) stub and no north neighbor
        north_stubs: list[str] = [pad_l]
        has_north_stub = False
        for x in range(min_x, max_x + 1):
            n = by_xy.get((x, y))
            n_up = by_xy.get((x, y + 1))
            if n is not None and n_up is None:
                st_list = _node_stub_sides(n, nodes_by_id, include_unvisited).get((0, 1), [])
                if st_list:
                    has_north_stub = True
                    code = _door_code(st_list[0])
                    mark = f"?{code}" if code else "?"
                    north_stubs.append(mark.center(box_w))
                else:
                    north_stubs.append(" " * box_w)
            else:
                north_stubs.append(" " * box_w)
            if x < max_x:
                north_stubs.append(" " * gap_w)
        if has_north_stub:
            lines.append("".join(north_stubs).rstrip())
            # Vertical ticks down from north '?' stubs
            tick_row: list[str] = [pad_l]
            for x in range(min_x, max_x + 1):
                n = by_xy.get((x, y))
                n_up = by_xy.get((x, y + 1))
                if n is not None and n_up is None and _node_stub_sides(n, nodes_by_id, include_unvisited).get((0, 1)):
                    tick_row.append("│".center(box_w))
                else:
                    tick_row.append(" " * box_w)
                if x < max_x:
                    tick_row.append(" " * gap_w)
            lines.append("".join(tick_row).rstrip())

        top_row: list[str] = []
        mid_row: list[str] = []
        sub_row: list[str] = []
        bot_row: list[str] = []

        for x in range(min_x, max_x + 1):
            n = by_xy.get((x, y))
            stubs = _node_stub_sides(n, nodes_by_id, include_unvisited) if n is not None else {}
            has_east_stub = bool(stubs.get((1, 0))) and ((x + 1, y) not in by_xy)

            if n is None:
                top_row.append(" " * box_w)
                mid_row.append(" " * box_w)
                sub_row.append(" " * box_w)
                bot_row.append(" " * box_w)
            else:
                is_cur = n.node_id == graph.current_node_id
                badge = _node_badge(n, graph)
                if is_cur:
                    line1 = f"[*] {n.node_id}"
                else:
                    line1 = f" {n.node_id} {badge}".strip()
                lbl = _box_subtitle(n)
                short_lbl = lbl[: box_w - 3] + ("…" if len(lbl) > box_w - 2 else "") if len(lbl) > box_w - 2 else lbl

                top_row.append("┌" + ("─" * (box_w - 2)) + "┐")
                mid_row.append("│" + line1[: box_w - 2].center(box_w - 2) + "│")
                sub_row.append("│" + short_lbl[: box_w - 2].center(box_w - 2) + "│")
                bot_row.append("└" + ("─" * (box_w - 2)) + "┘")

            if x < max_x:
                n_right = by_xy.get((x + 1, y))
                edge = _edge_between(nodes_by_id, n, n_right, include_unvisited) if (n and n_right) else None
                right_stubs = _node_stub_sides(n_right, nodes_by_id, include_unvisited) if n_right else {}
                right_has_west_stub = bool(right_stubs.get((-1, 0))) and (n is None)

                top_row.append(" " * gap_w)
                sub_row.append(" " * gap_w)
                bot_row.append(" " * gap_w)
                if edge is not None:
                    code = _door_code(edge)
                    conn = f"──{code}──" if code else "─────"
                    mid_row.append(conn[:gap_w].ljust(gap_w, "─"))
                elif has_east_stub:
                    code = _door_code(stubs[(1, 0)][0])
                    mid_row.append(f"─{code}? " if code else "──?  ")
                elif right_has_west_stub:
                    code = _door_code(right_stubs[(-1, 0)][0])
                    mid_row.append(f" ?{code}─" if code else "  ?──")
                else:
                    mid_row.append(" " * gap_w)

        west_edge_prefix = _west_prefix_for_row(y).rjust(global_left_pad)
        east_edge_suffix = ""
        right_n = by_xy.get((max_x, y))
        if right_n is not None:
            rst = _node_stub_sides(right_n, nodes_by_id, include_unvisited).get((1, 0), [])
            if rst:
                code = _door_code(rst[0])
                east_edge_suffix = f"─{code}?" if code else "──?"

        lines.append((pad_l + "".join(top_row)).rstrip())
        lines.append((west_edge_prefix + "".join(mid_row) + east_edge_suffix).rstrip())
        lines.append((pad_l + "".join(sub_row)).rstrip())
        lines.append((pad_l + "".join(bot_row)).rstrip())

        # Vertical edges downward (toward y - 1) OR south '?' stubs
        if y > min_y:
            v_parts: list[str] = [pad_l]
            for x in range(min_x, max_x + 1):
                n = by_xy.get((x, y))
                n_down = by_xy.get((x, y - 1))
                edge = _edge_between(nodes_by_id, n, n_down, include_unvisited) if (n and n_down) else None
                if edge is not None:
                    code = _door_code(edge)
                    sym = code or "│"
                    v_parts.append(sym.center(box_w))
                elif n is not None and n_down is None and _node_stub_sides(n, nodes_by_id, include_unvisited).get((0, -1)):
                    v_parts.append("?".center(box_w))
                else:
                    v_parts.append(" " * box_w)
                if x < max_x:
                    v_parts.append(" " * gap_w)
            lines.append("".join(v_parts).rstrip())
        else:
            south_stubs: list[str] = [pad_l]
            has_south_stub = False
            for x in range(min_x, max_x + 1):
                n = by_xy.get((x, y))
                if n is not None:
                    st_list = _node_stub_sides(n, nodes_by_id, include_unvisited).get((0, -1), [])
                    if st_list:
                        has_south_stub = True
                        south_stubs.append("│".center(box_w))
                    else:
                        south_stubs.append(" " * box_w)
                else:
                    south_stubs.append(" " * box_w)
                if x < max_x:
                    south_stubs.append(" " * gap_w)
            if has_south_stub:
                lines.append("".join(south_stubs).rstrip())
                s_q: list[str] = [pad_l]
                for x in range(min_x, max_x + 1):
                    n = by_xy.get((x, y))
                    st_list = _node_stub_sides(n, nodes_by_id, include_unvisited).get((0, -1), []) if n else []
                    if st_list:
                        code = _door_code(st_list[0])
                        mark = f"?{code}" if code else "?"
                        s_q.append(mark.center(box_w))
                    else:
                        s_q.append(" " * box_w)
                    if x < max_x:
                        s_q.append(" " * gap_w)
                lines.append("".join(s_q).rstrip())

    lines.append("")
    lines.append("Legend: [*] = party, ? = unexplored exit, D = door, L = locked, B = barred, X = stuck, (S) = surface, (v)/(^) = stairs")
    for n in sorted(shown, key=lambda item: (item.y, item.x, item.node_id)):
        mark = "* " if n.node_id == graph.current_node_id else "  "
        badge = f" {_node_badge(n, graph)}" if _node_badge(n, graph) else ""
        lines.append(f"{mark}{n.node_id}{badge}: {_safe_node_label(n)} ({n.width_ft}'x{n.height_ft}')")
    if non_adj_links:
        lines.append("Passages / Stairs:")
        lines.extend(non_adj_links)
    return "\n".join(lines)


def render_svg_map(graph: DungeonGraph, depth: int | None = None, include_unvisited: bool = False) -> str:
    """Render a clean pure-stdlib vector SVG dungeon map over the visited subgraph only."""
    target_depth = graph.current_node().depth if depth is None else int(depth)
    shown = [n for n in graph.nodes.values() if n.depth == target_depth and (n.visited or include_unvisited)]
    if not shown:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120" width="320" height="120">'
            '<rect width="320" height="120" fill="#f7f4ec" stroke="#2c241b"/>'
            '<text x="160" y="65" text-anchor="middle" font-family="monospace" font-size="14" fill="#2c241b">'
            "(No explored nodes at this depth)</text></svg>"
        )

    nodes_by_id = {n.node_id: n for n in shown}
    xs = [n.x for n in shown]
    ys = [n.y for n in shown]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    cell_w = 180
    cell_h = 130
    box_w = 116
    box_h = 68
    pad_x = 90
    pad_top = 80
    legend_rows = len(shown) + 2
    legend_h = max(60, legend_rows * 18 + 20)

    cols = (max_x - min_x + 1)
    rows = (max_y - min_y + 1)
    width = max(520, cols * cell_w + pad_x * 2)
    height = pad_top + rows * cell_h + 60 + legend_h

    def _center(nx: int, ny: int) -> tuple[float, float]:
        cx = pad_x + (nx - min_x) * cell_w + cell_w / 2.0
        cy = pad_top + (max_y - ny) * cell_h + cell_h / 2.0
        return cx, cy

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        "<style>",
        "  .bg { fill: #f7f3e8; }",
        "  .grid { stroke: #e3dccb; stroke-width: 1; }",
        "  .title { font-family: Georgia, serif; font-size: 16px; font-weight: bold; fill: #261e15; }",
        "  .meta { font-family: monospace; font-size: 11px; fill: #5a4e3c; }",
        "  .edge { stroke: #3a3024; stroke-width: 4; stroke-linecap: round; fill: none; }",
        "  .stub { stroke: #8a7b66; stroke-width: 2.5; stroke-dasharray: 5,4; fill: none; }",
        "  .room { fill: #fffdf7; stroke: #2c241b; stroke-width: 2.5; rx: 4; }",
        "  .room-cur { fill: #f4e6c1; stroke: #8c2d19; stroke-width: 3.5; rx: 4; }",
        "  .nid { font-family: monospace; font-size: 12px; font-weight: bold; fill: #1f1912; }",
        "  .lbl { font-family: sans-serif; font-size: 10.5px; fill: #463a2c; }",
        "  .door { fill: #f7f3e8; stroke: #2c241b; stroke-width: 1.8; }",
        "  .door-txt { font-family: monospace; font-size: 9.5px; font-weight: bold; fill: #8c2d19; }",
        "  .qmark { font-family: monospace; font-size: 12px; font-weight: bold; fill: #6e5f4c; }",
        "</style>",
        f'<rect class="bg" width="{width}" height="{height}"/>',
    ]

    # Subtle grid
    for gx in range(40, width, 40):
        parts.append(f'<line class="grid" x1="{gx}" y1="0" x2="{gx}" y2="{height}"/>')
    for gy in range(40, height, 40):
        parts.append(f'<line class="grid" x1="0" y1="{gy}" x2="{width}" y2="{gy}"/>')

    parts.append(
        f'<text class="title" x="28" y="34">Explored Map — Depth {target_depth}</text>'
    )
    parts.append(
        f'<text class="meta" x="28" y="52">Party at {escape(graph.current_node_id)} | '
        f"{len(shown)} explored location{'s' if len(shown) != 1 else ''}</text>"
    )
    # North indicator
    parts.append(f'<text class="nid" x="{width - 52}" y="34" text-anchor="middle">N</text>')
    parts.append(f'<line x1="{width - 52}" y1="40" x2="{width - 52}" y2="62" stroke="#2c241b" stroke-width="2"/>')
    parts.append(f'<polygon points="{width - 52},36 {width - 57},45 {width - 47},45" fill="#2c241b"/>')

    # 1. Traversed connections between displayed nodes
    drawn_edges: set[tuple[str, str]] = set()
    for node in shown:
        x1, y1 = _center(node.x, node.y)
        for ex in _visible_exits(node):
            tid = ex.get("target_id")
            if tid in nodes_by_id and (ex.get("traversed") or include_unvisited):
                pair = tuple(sorted((node.node_id, str(tid))))
                if pair in drawn_edges:
                    continue
                drawn_edges.add(pair)
                other = nodes_by_id[str(tid)]
                x2, y2 = _center(other.x, other.y)
                parts.append(f'<line class="edge" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>')
                code = _door_code(ex)
                if code:
                    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    parts.append(f'<rect class="door" x="{mx - 10:.1f}" y="{my - 10:.1f}" width="20" height="20" rx="2"/>')
                    parts.append(f'<text class="door-txt" x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle">{escape(code)}</text>')

    # 2. Unexplored exit '?' stubs
    for node in shown:
        cx, cy = _center(node.x, node.y)
        stubs = _node_stub_sides(node, nodes_by_id, include_unvisited)
        for (dx, dy), st_list in stubs.items():
            # SVG y axis is inverted compared to dungeon +y north
            sx1 = cx + dx * (box_w / 2.0)
            sy1 = cy - dy * (box_h / 2.0)
            sx2 = cx + dx * (box_w / 2.0 + 26)
            sy2 = cy - dy * (box_h / 2.0 + 26)
            parts.append(f'<line class="stub" x1="{sx1:.1f}" y1="{sy1:.1f}" x2="{sx2:.1f}" y2="{sy2:.1f}"/>')
            code = _door_code(st_list[0])
            txt = f"?{code}" if code else "?"
            parts.append(
                f'<text class="qmark" x="{sx2 + dx * 10:.1f}" y="{sy2 - dy * 10 + 4:.1f}" text-anchor="middle">{escape(txt)}</text>'
            )

    # 3. Room boxes
    for node in shown:
        cx, cy = _center(node.x, node.y)
        rx = cx - box_w / 2.0
        ry = cy - box_h / 2.0
        is_cur = node.node_id == graph.current_node_id
        cls = "room-cur" if is_cur else "room"
        parts.append(f'<rect class="{cls}" x="{rx:.1f}" y="{ry:.1f}" width="{box_w}" height="{box_h}"/>')
        badge = _node_badge(node, graph)
        head = f"* {node.node_id}" if is_cur else node.node_id
        if badge:
            head = f"{head} {badge}"
        lbl = _safe_node_label(node)
        if len(lbl) > 17:
            lbl = lbl[:16] + "..."
        parts.append(f'<text class="nid" x="{cx:.1f}" y="{cy - 8:.1f}" text-anchor="middle">{escape(head)}</text>')
        parts.append(f'<text class="lbl" x="{cx:.1f}" y="{cy + 10:.1f}" text-anchor="middle">{escape(lbl)}</text>')
        parts.append(f'<text class="meta" x="{cx:.1f}" y="{cy + 25:.1f}" text-anchor="middle">{node.width_ft}x{node.height_ft} ft</text>')

    # 4. Footer legend
    ly = pad_top + rows * cell_h + 24
    parts.append(f'<line x1="28" y1="{ly - 12}" x2="{width - 28}" y2="{ly - 12}" stroke="#c9bfa9" stroke-width="1"/>')
    parts.append(
        f'<text class="meta" x="28" y="{ly}">* = party | ? = unexplored exit | D = door | L = locked | B = barred | X = stuck | (S) = surface | (v)/(^) = stairs</text>'
    )
    for idx, node in enumerate(sorted(shown, key=lambda item: (item.y, item.x, item.node_id)), start=1):
        badge = f" {_node_badge(node, graph)}" if _node_badge(node, graph) else ""
        row_txt = f"{node.node_id}{badge}: {_safe_node_label(node)} ({node.width_ft}x{node.height_ft} ft)"
        parts.append(f'<text class="meta" x="28" y="{ly + idx * 17}">{escape(row_txt)}</text>')

    parts.append("</svg>")
    return "\n".join(parts)
