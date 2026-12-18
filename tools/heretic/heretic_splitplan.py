"""Search split plans for one map: min-cut seeds -> plan_parts (transitions, overlap, progression
check) -> score = sealed seam length + overlap. Saves the best plans (pickle) and renders the best.
Usage: py tools/heretic/heretic_splitplan.py HERETIC/HERETIC1.WAD E1M7 2 out_dir"""
import collections
import os
import pickle
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from heretic_progress import Map, check, load_maps          # noqa: E402
import heretic_split as hs                                    # noqa: E402
from heretic_splitview import render_split                    # noqa: E402

OVERLAP_COST = 40          # per overlapping sector (seam units)


def boundary(weights, S):
    return sum(c for k, c in weights.items() if len(k & S) == 1)


def fits(m, S):
    return len(S) <= hs.TARGET_SECTORS and hs.part_lines(m, S) <= hs.TARGET_LINES


def two_way(m, order, w, seq, pinned_last, size_ok, steps=40):
    seen, out = set(), []
    st = max(1, len(seq) // steps)
    for k in range(5, len(seq) - 5, st):
        for j in range(5, len(seq) - k, st):
            if set(seq[:k]) & set(pinned_last):
                continue
            try:
                val, lab = hs.mincut_labels(m, order, w, seq, k, j, pinned_last)
            except Exception:
                continue
            A = frozenset(s for s in lab if lab[s] == 0)
            if A in seen:
                continue
            seen.add(A)
            if size_ok(A):
                out.append((val, lab))
    return sorted(out, key=lambda x: x[0])


def seeds(m, full, w, nparts, width=6):
    """n-way seeds: peel off part 1 by min-cut (rest must fit n-1 parts), then split the rest."""
    order = full['order']
    n = len(m.secs)
    seq = sorted(order, key=lambda s: (order[s], s)) + [s for s in range(n) if s not in order]
    exits = {m.side_sec(s1) for v1, v2, fl, sp, tg, s1, s2 in m.lines if sp in (11, 52)}

    def rec(sub_seq, sub_w, k):
        if k == 1:
            return [[set(sub_seq)]] if fits(m, set(sub_seq)) else []
        S = set(sub_seq)
        res = []
        for _, lab in two_way(m, order, sub_w, sub_seq, exits & S,
                              lambda A: fits(m, A & S) and len(S - A) <= (k - 1) * hs.TARGET_SECTORS,
                              steps=40 if k == nparts else 20)[:width]:
            A = {s for s in S if lab[s] == 0}
            rest = [s for s in sub_seq if s not in A]
            rw = collections.Counter({kk: c for kk, c in sub_w.items() if all(x in rest for x in kk)})
            for tail in rec(rest, rw, k - 1)[:max(1, width // 2)]:
                res.append([A] + tail)
        return res

    out = []
    width = 30 if nparts == 2 else width
    for parts in rec(seq, w, nparts):
        lab = {}
        for i, S in enumerate(parts):
            for s in S:
                lab[s] = i
        if len(lab) == n:
            out.append(lab)
    return out

def door_seeds(m, full, nparts):
    """Seeds cut at locked doors: part = what is reachable before passing a door (or all doors of
    one lock colour); the rest goes to later parts."""
    from heretic_progress import LOCKS
    n = len(m.secs)
    groups = collections.defaultdict(set)              # lock colour -> door sectors
    single = set()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if sp in LOCKS and s2 != 0xFFFF:
            groups[LOCKS[sp]].add(m.side_sec(s2))
            single.add(m.side_sec(s2))
    blocks = [frozenset(g) for g in groups.values()] + [frozenset({d}) for d in sorted(single)]
    out = []
    for B in blocks:
        r = check(m, blocked=B)
        A = set(r['reach']) | set(B)
        if not fits(m, A) or len(A) >= len(full['reach']) - 10:
            continue
        rest = set(range(n)) - A
        if nparts == 2:
            if fits(m, rest | set(B)):
                out.append({s: 0 if s in A else 1 for s in range(n)})
            continue
        for B2 in blocks:                           # 3 parts: cut the rest again at a later door
            if B2 <= A:
                continue
            r2 = check(m, keys=r['keys'], blocked=B2, start=next(iter(B)))
            A2 = (set(r2['reach']) | set(B2)) - A
            rest2 = rest - A2
            if A2 and rest2 and fits(m, A2) and fits(m, rest2):
                out.append({s: 0 if s in A else (1 if s in A2 else 2) for s in range(n)})
    return out

def main():
    wad, name, nparts, outdir = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    reduce = '--reduce' in sys.argv
    maps = load_maps(wad)
    l = maps[name]
    if reduce:
        from heretic_reduce import reduce_map, simplify_lines
        l, rep = reduce_map(l)
        l, merged_lines = simplify_lines(l)
        print(name, 'reduced', rep['sectors_before'], '->', rep['sectors_after'], 'sectors', flush=True)
    flatten = '--flatten' in sys.argv
    if flatten:
        from heretic_reduce import simplify_outline
        l, saved, moved = simplify_outline(l, 16)
        print(name, 'flattened walls: -%d lines, %d things moved' % (saved, moved), flush=True)
    m = Map(l)
    full = check(m)
    w, doors = hs.seam_weights(m)
    cands = door_seeds(m, full, nparts) + seeds(m, full, w, nparts)
    print(name, len(cands), 'seeds', flush=True)
    plans = []
    for i, lab in enumerate(cands[:40]):
        t0 = time.time()
        ok, infos = hs.plan_parts(l, m, lab, nparts, full['order'], doors, free=full['free'])
        if not ok:
            print(f'  seed {i}: fail ({time.time() - t0:.0f}s)', flush=True)
            continue
        infos = hs.top_up(l, m, full, infos)
        covered = set().union(*[inf['reach_orig'] for inf in infos])
        missing = full['reach'] - covered
        keys_all = set().union(*[set(inf['keys_out']) for inf in infos])
        if keys_all != full['keys'] or len(missing) > 0.10 * len(full['reach']):
            print(f'  seed {i}: drops content (keys {sorted(keys_all)} of {sorted(full["keys"])}, '
                  f'{len(missing)} rooms unreachable)', flush=True)
            continue
        sets = [set(inf['sectors']) for inf in infos]
        overlap = sum(len(S) for S in sets) - len(set().union(*sets))
        score = sum(boundary(w, S) for S in sets) / 2 + OVERLAP_COST * overlap + 150 * len(missing)
        print(f'  seed {i}: OK score {score:.0f} overlap {overlap} missing {len(missing)} '
              f'{[(inf["stats"]["sectors"], inf["stats"]["lines"], inf["keys_in"], inf["keys_out"]) for inf in infos]}',
              flush=True)
        for inf in infos:
            inf.pop('lumps')
        for inf in infos:
            inf['missing'] = sorted(missing)
        plans.append((score, lab, infos))
    plans.sort(key=lambda p: p[0])
    os.makedirs(outdir, exist_ok=True)
    pickle.dump({'reduced': reduce, 'flatten': flatten, 'plans': plans[:5]}, open(os.path.join(outdir, f'plans_{name}.pkl'), 'wb'))
    if plans:
        score, lab, infos = plans[0]
        render_split(l, m, lab, infos, os.path.join(outdir, f'split_{name}.png'),
                     f'{name} proposed split ({nparts} parts, score {score:.0f})')
    print(name, 'valid plans:', len(plans), 'best', plans[0][0] if plans else None)


if __name__ == '__main__':
    main()
