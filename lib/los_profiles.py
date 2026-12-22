"""A line of sight result: the obstacle height at every step (bin_m, 5 m) along every ray, and how
it is written for the page and to missions/ ("v": 4).

Heights are whole decimetres above sea level, 2 bytes each (4 when one is over 3,276.7 m), GAP where
there is no terrain data. Three tables: "city" for every ray; "ob" (Open Buildings) and "max" (the
higher of both) only for rays where they differ from it. Up to 0.579 ("v": 3) this was text, with
runs of equal height: writing, sending and reading it took longer than working out the rays.

The file and the answer to the page, all numbers little-endian:
    4 bytes     length of the JSON text that follows (padded with spaces: the arrays start at a multiple of 8)
    JSON        {"v": 4, "rays", "home_pt", "suspect", "info", "steps": {"bin_m", "wide", "rays", "total", "high"}}
    int32 x n   route sample of each ray (n = steps.rays)
    int32 x n   steps of each ray
    int32 x n   length of each ray, decimetres
    uint8 x n   1 = it has its own "ob" heights, 2 = its own "max" heights; 16, 32, 64 = no terrain data at a step
                in "city", "ob", "max" (only with "high"); then zeros to a multiple of 4
    int16 (int32 when steps.wide) x total   heights: "city", then "ob", then "max"
    the same    x high    since 0.601, made by the C library: the highest of every 16 steps and the one before
                          them, ray by ray, for the three tables: the page need not look at every step
The page reads it in unpackLos() (static/app.js), without copying the heights.
"""
import json

import numpy as np

import fast

TABLES = ("city", "ob", "max")
GAP = -32768          # no terrain data; GAP32 in a 4 byte table
GAP32 = -2 ** 31


class Block:
    """Some rays worked out together: steps per ray, end (ray length, dm), own (bits, above),
    h: the three tables, all rays in a row, tallest: suspect building per ray (0: none), kind per ray."""
    __slots__ = ("steps", "end", "own", "h", "tallest", "kind")

    def __init__(self, steps, end, own, h, tallest, kind):
        self.steps, self.end, self.own = steps, end, own
        self.h, self.tallest, self.kind = h, tallest, kind

    def has(self, t):
        """Which rays have their own heights in table t."""
        return np.ones(len(self.steps), bool) if t == 0 else (self.own & t) > 0

    def where(self, t):
        """(steps in table t, the first one) per ray."""
        n = np.where(self.has(t), self.steps, 0).astype(np.int64)
        return n, np.cumsum(n) - n

    def sizes(self):
        """Bytes per ray."""
        return sum(self.has(t) * self.steps.astype(np.int64) * self.h[t].itemsize for t in range(3)) + 16

    def take(self, rows):
        """Only these rays, copied."""
        rows, h = np.asarray(rows, np.intp), []
        for t in range(3):
            n, first = self.where(t)
            parts = [self.h[t][a:a + m] for a, m in zip(first[rows].tolist(), n[rows].tolist()) if m]
            h.append(np.concatenate(parts) if parts else self.h[t][:0])
        return Block(self.steps[rows], self.end[rows], self.own[rows], h, self.tallest[rows], self.kind[rows])


def encode(tables, steps, Ds, tallest, kind):
    """A Block from three arrays of heights in metres (nan or -inf: no terrain data), every ray in
    each, all rays in a row. The numpy way; native/fast.c writes the same itself."""
    steps = np.asarray(steps, np.int32)
    ray = np.repeat(np.arange(len(steps)), steps.astype(np.intp))
    dm = []
    for H in tables:
        ok = np.isfinite(H)
        v = np.full(len(H), GAP32, np.int32)
        v[ok] = np.rint(H[ok] * 10)
        dm.append(v)
    own, keep = np.zeros(len(steps), np.uint8), [slice(None)]
    for t in (1, 2):
        differs = np.zeros(len(steps), bool)
        differs[ray[dm[t] != dm[0]]] = True
        own[differs] |= t
        keep.append(differs[ray])
    return Block(steps, ends(Ds), own, [narrow(v[k]) for v, k in zip(dm, keep)], np.asarray(tallest, float), kind)


def ends(Ds):
    return np.rint(np.asarray(Ds, float) * 10).astype(np.int32)


def narrow(v):
    """2 bytes per height when all of them fit."""
    ok = v != GAP32
    if len(v) and ok.any() and (v[ok].max() > 32767 or v[ok].min() <= GAP):
        return v
    return np.where(ok, v, GAP).astype(np.int16)


def widen(v):
    return v if v.itemsize == 4 else np.where(v == GAP, GAP32, v.astype(np.int32)).astype(np.int32)


class Profiles:
    """The rays of one result: parts [(route samples, Block)]. prof["city"][j] is the ray to sample j."""
    def __init__(self, bin_m, parts=()):
        self.bin_m, self.parts = bin_m, [(np.asarray(ids, np.int32), b) for ids, b in parts]

    def __getitem__(self, name):
        """{route sample: heights in dm} of one table (tests and tools)."""
        t, out = TABLES.index(name), {}
        for ids, b in self.parts:
            (n0, a0), (n, a), has = b.where(0), b.where(t), b.has(t)
            for r, j in enumerate(ids.tolist()):
                u, m, k = (t, n[r], a[r]) if has[r] else (0, n0[r], a0[r])
                out[j] = b.h[u][k:k + m]
        return out

    def __eq__(self, other):
        mine, theirs = ({k: {j: widen(v).tolist() for j, v in p[k].items()} for k in TABLES} for p in (self, other))
        return self.bin_m == other.bin_m and mine == theirs

    def buffers(self):
        """(the "steps" part of the JSON, the bytes of the small arrays after it, the heights)."""
        blocks = [b for _, b in self.parts]
        wide = any(h.itemsize == 4 for b in blocks for h in b.h)
        n = sum(len(ids) for ids, _ in self.parts)
        big = [(widen(b.h[t]) if wide else b.h[t]).astype("<i4" if wide else "<i2", copy=False)
               for t in range(3) for b in blocks]
        told = {"bin_m": self.bin_m, "wide": wide, "rays": n, "total": [sum(len(b.h[t]) for b in blocks) for t in range(3)]}
        own, L = [b.own for b in blocks], fast.lib()
        if L:
            own, told["high"], heights = [b.own.copy() for b in blocks], [], iter(list(big))
            for t in range(3):
                size = 0
                for b, bits in zip(blocks, own):
                    mine = b.has(t)
                    high, gap = fast.highs(L, next(heights), b.steps[mine])
                    bits[mine] |= gap << (4 + t)
                    big.append(high)
                    size += len(high)
                told["high"].append(size)
        small = [ids.astype("<i4") for ids, _ in self.parts] + [b.steps.astype("<i4") for b in blocks] \
            + [b.end.astype("<i4") for b in blocks] + own + [np.zeros(-n % 4, np.uint8)]
        return (told,
                b"".join(a.tobytes() for a in small), [memoryview(a).cast("B") for a in big if a.size])


def pack(result):
    """A line_of_sight() result as the pieces (bytes-like) of its file and of the answer to the page."""
    steps, small, heights = result["prof"].buffers()
    text = json.dumps({**{k: v for k, v in result.items() if k != "prof"}, "steps": steps}, separators=(",", ":")).encode()
    text += b" " * (-(4 + len(text)) % 8)
    return [len(text).to_bytes(4, "little") + text + small, *heights]


def unpack(data):
    """The result from its bytes (tests and tools; the page has its own)."""
    n = int.from_bytes(data[:4], "little")
    result, at = json.loads(data[4:4 + n]), 4 + n
    s = result.pop("steps")

    def read(kind, count):
        nonlocal at
        a = np.frombuffer(data, kind, count, at)
        at += a.nbytes
        return a
    ids, steps, end = (read("<i4", s["rays"]) for _ in range(3))
    own = read("u1", s["rays"]) & 3
    at += -s["rays"] % 4
    h = [read("<i4" if s["wide"] else "<i2", m) for m in s["total"]]
    for m in s.get("high", ()):
        read("<i4" if s["wide"] else "<i2", m)
    if at != len(data):
        raise ValueError("damaged line of sight file")
    none = np.zeros(s["rays"])
    result["prof"] = Profiles(s["bin_m"], [(ids, Block(steps, end, own, h, none, none))])
    return result
