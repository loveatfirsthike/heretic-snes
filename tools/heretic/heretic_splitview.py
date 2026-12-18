"""Render a split proposal: parts coloured, sealed seams red, exit vestibules magenta,
part starts (with handed-over keys), keys, locked doors and original exits marked."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from heretic_progress import KEY_THINGS, LOCKS, EXIT            # noqa: E402
from heretic_mapview import render                              # noqa: E402
from PIL import ImageDraw, ImageFont                            # noqa: E402

PART_COL = [(46, 110, 170), (60, 140, 70), (150, 110, 40), (120, 70, 140)]
KEY_COL = {'yellow': (255, 230, 0), 'green': (0, 255, 80), 'blue': (90, 170, 255)}


def render_split(l, m, labels, infos, path, title):
    labels = dict(labels)
    for i, inf in enumerate(infos):          # overlap sectors (in this part and an earlier one): hatched later
        for s in inf['sectors']:
            if labels[s] != i and i > 0:
                labels[s] = labels[s]
    overlap = {s for i, inf in enumerate(infos) for s in inf['sectors'] if labels[s] != i}
    reach = set().union(*[inf.get('reach_orig', set()) for inf in infos]) if infos else set()
    fill = {s: (PART_COL[labels[s]] if s in reach else tuple(c // 3 for c in PART_COL[labels[s]])) for s in labels}
    for s in overlap:
        fill[s] = (40, 150, 150)
    for i, inf in enumerate(infos):
        if inf['exit_pair']:
            fill[inf['exit_pair'][1]] = (230, 40, 230)
    marks = []
    for x, y, a, t, f in m.things:
        if t == 1:
            marks.append((x, y, (255, 255, 255), 'START 1'))
        if t in KEY_THINGS:
            marks.append((x, y, KEY_COL[KEY_THINGS[t]], KEY_THINGS[t] + ' key'))
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
        if sp in LOCKS:
            marks.append(((x1 + x2) / 2, (y1 + y2) / 2, KEY_COL[LOCKS[sp]], ''))
        if sp in EXIT:
            marks.append(((x1 + x2) / 2, (y1 + y2) / 2, (255, 60, 255), EXIT[sp] + ' (original)'))
    for i, inf in enumerate(infos):
        if inf['start']:
            k = ('+' + '/'.join(inf['keys_in'])) if inf['keys_in'] else ''
            marks.append((inf['start'][0], inf['start'][1], (255, 255, 255), f'START {i + 1} {k}'))
        if inf['exit_pair']:
            v = inf['exit_pair'][1]
            pts = [p for seg in m.seglist[v] for p in seg]
            marks.append((sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts),
                          (255, 80, 255), f'EXIT {i + 1}'))
    im = render(l, fill, path, marks, title=title)
    # red seams on top
    verts = m.verts
    xs, ys = [v[0] for v in verts], [v[1] for v in verts]
    x0, x1, y0, y1 = min(xs) - 64, max(xs) + 64, min(ys) - 64, max(ys) + 64
    scale = min(1400 / (x1 - x0), 1400 / (y1 - y0))
    dr = ImageDraw.Draw(im)
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        if any((a in inf['sectors']) != (b in inf['sectors']) for inf in infos):
            P = lambda p: ((p[0] - x0) * scale, (y1 - p[1]) * scale)
            dr.line([P(verts[v1]), P(verts[v2])], fill=(255, 0, 0), width=4)
    try:
        font = ImageFont.truetype('arial.ttf', 15)
    except OSError:
        font = ImageFont.load_default()
    y = 30
    for i, inf in enumerate(infos):
        st = inf['stats']
        txt = (f'Part {i + 1}: {st["sectors"]} sectors, {st["lines"]} lines, {st["verts"]} verts | '
               f'keys found {inf["keys_out"] or "-"} | exits {inf["exits"]}')
        dr.text((10, y), txt, fill=PART_COL[i], font=font, stroke_width=2, stroke_fill=(0, 0, 0))
        y += 20
    dr.text((10, y), 'red = sealed wall, magenta = exit vestibule (walk in = next part), teal = in both parts, dark = unreachable', fill=(255, 255, 255),
            font=font, stroke_width=2, stroke_fill=(0, 0, 0))
    im.save(path)
