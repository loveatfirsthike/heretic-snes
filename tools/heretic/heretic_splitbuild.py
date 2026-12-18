"""Rebuild the parts of a saved split plan and write them out.
Usage: py tools/heretic/heretic_splitbuild.py HERETIC/HERETIC1.WAD E1M6 build/heretic/splits/E1M6 [plan#]
Writes <dir>/<map>_part<N>.wad (each part as map <map>, for Crispy Heretic) and <dir>/<map>_part<N>/
(raw lumps for the SNES pipeline), and re-checks every part."""
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(__file__))
from heretic_progress import Map, check, load_maps        # noqa: E402
import heretic_split as hs                                  # noqa: E402


def load_plan(wad, name, outdir, idx=0):
    d = pickle.load(open(os.path.join(outdir, f'plans_{name}.pkl'), 'rb'))
    l = load_maps(wad)[name]
    if d['reduced']:
        from heretic_reduce import reduce_map, simplify_lines
        l, _ = reduce_map(l)
        l, _ = simplify_lines(l)
    if d.get('flatten'):
        from heretic_reduce import simplify_outline
        l, _, _ = simplify_outline(l, 16)
    score, lab, infos = d['plans'][idx]
    return l, Map(l), infos


def rebuild(l, m, infos):
    out = []
    for i, inf in enumerate(infos):
        earlier = set().union(*[x['sectors'] for x in infos[:i]]) if i else set()
        good, new = hs.build_part(l, m, inf['sectors'], inf['exit_pair'], inf['start'], inf['keys_in'], earlier)
        if i:
            ds = hs.door_start(l, m, infos[i - 1], new, earlier)
            if ds:
                good, new = ds
                print(f'part {i + 1}: starts before the door at {new["start"]}')
        out.append((good, new))
    return out


def main():
    wad, name, outdir = sys.argv[1:4]
    idx = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    l, m, infos = load_plan(wad, name, outdir, idx)
    for i, (good, inf) in enumerate(rebuild(l, m, infos)):
        n = i + 1
        hs.write_pwad(os.path.join(outdir, f'{name}_part{n}.wad'), name, inf['lumps'])
        ld = os.path.join(outdir, f'{name}_part{n}')
        os.makedirs(ld, exist_ok=True)
        for k, v in inf['lumps'].items():
            if not k.startswith('_'):
                open(os.path.join(ld, k), 'wb').write(v)
        print(f'part {n}: {"OK " if good else "FAIL"} {inf["stats"]} keys in {inf["keys_in"]} found {inf["keys_out"]} '
              f'exits {inf["exits"]}')


if __name__ == '__main__':
    main()
