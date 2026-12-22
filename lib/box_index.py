"""The place index of a building database (SQLite's R-tree `idx`), written and read in one go.

One INSERT per building is the slowest part of making such a file. With all boxes at hand the tree is written
as SQLite keeps it (sqlite.org/rtree.html, "shadow tables"): full nodes, neighbours next to each other, bottom to
top. The boxes in it are those of the newest SQLite (older ones make them a step or so wider: both hold the
building); its own rtreecheck() is in the tests.
Used by build_city.py (the city) and outlines.py (downloaded areas).
"""
import struct

import numpy as np

SOME = 50_000      # rows at a time: as Python's numbers they take far more memory


def by_place(x, y):
    """An order in which neighbours are near each other (a Z curve)."""
    def spread(v):
        v = ((v - v.min()) / max(v.max() - v.min(), 1e-300) * 65535).astype(np.uint64)
        for shift, mask in ((16, 0x0000FFFF0000FFFF), (8, 0x00FF00FF00FF00FF), (4, 0x0F0F0F0F0F0F0F0F), (2, 0x3333333333333333),
                            (1, 0x5555555555555555)):
            v = (v | v << np.uint64(shift)) & np.uint64(mask)
        return v
    return np.argsort(spread(x) | spread(y) << np.uint64(1), kind="stable")


def rounded(deg, up):
    """4-byte numbers, rounded outwards so that the box holds the building."""
    near = deg.astype(np.float32)
    return np.where(near < deg, np.nextafter(near, np.float32(np.inf)), near) if up else \
        np.where(near > deg, np.nextafter(near, np.float32(-np.inf)), near)


def fill_index(db, box, order=None):
    """Fill the empty R-tree idx with the boxes (min and max lon, min and max lat; degrees, or whole 1e-7 degrees) of
    the ids 1, 2, ... order: in which neighbours are next to each other (None: they are already)."""
    width = db.execute("SELECT length(data) FROM idx_node WHERE nodeno = 1").fetchone()[0]
    room = (width - 4) // 24
    cells = np.zeros(len(box), [("id", ">i8"), ("box", ">f4", 4)])
    cells["id"] = np.arange(1, len(box) + 1)
    for k in range(4):
        cells["box"][:, k] = rounded(box[:, k] / 1e7 if box.dtype.kind == "i" else box[:, k], k % 2)
    if order is not None:
        cells = cells[order]
    depth, number = 0, 2                    # node 1 is the root
    while True:
        first = np.arange(0, len(cells), room)
        count = np.diff(np.append(first, len(cells))).astype(np.intp)
        top = len(first) == 1
        ids = np.array([1]) if top else np.arange(number, number + len(first))
        number += len(first)
        data = memoryview(cells).cast("B")
        db.executemany("INSERT OR REPLACE INTO idx_node VALUES(?,?)", (   # its depth (the root's counts), how many, they, zeros
            (n, (struct.pack(">HH", depth if top else 0, c) + data[24 * a:24 * (a + c)]).ljust(width, b"\0"))
            for n, a, c in zip(ids.tolist(), first.tolist(), count.tolist())))
        own, above = cells["id"].astype(np.int64), np.repeat(ids, count)
        if order is not None and not depth:   # a table is written fastest in the order of its ids
            back = np.argsort(own)
            own, above = own[back], above[back]
        for k in range(0, len(cells), SOME):
            db.executemany(f"INSERT INTO {'idx_parent' if depth else 'idx_rowid'} VALUES(?,?)",
                           zip(own[k:k + SOME].tolist(), above[k:k + SOME].tolist()))
        if top:
            return
        b = cells["box"].astype(np.float32)
        cells = np.zeros(len(first), cells.dtype)
        cells["id"] = ids
        for k in range(4):
            cells["box"][:, k] = (np.maximum if k % 2 else np.minimum).reduceat(b[:, k], first)
        depth += 1


def _cells(data, width):
    """The boxes in the nodes `data` (bytes one after the other, width each)."""
    raw = np.frombuffer(data, np.uint8).reshape(-1, width)
    count, room = raw[:, 2].astype(int) * 256 + raw[:, 3], (width - 4) // 24
    cells = np.ascontiguousarray(raw[:, 4:4 + 24 * room]).view([("id", ">i8"), ("box", ">f4", 4)])
    return cells[np.arange(room) < count[:, None]]


def read_index(db):
    """All of an R-tree idx: (ids in order, their boxes as float32), five times faster than SELECT."""
    leaves = [d for d, in db.execute("SELECT data FROM idx_node WHERE nodeno IN (SELECT DISTINCT nodeno FROM idx_rowid)")]
    if not leaves:
        return np.zeros(0, np.int64), np.zeros((0, 4), np.float32)
    cells = _cells(b"".join(leaves), len(leaves[0]))
    cells = cells[np.argsort(cells["id"])]
    return cells["id"].astype(np.int64), cells["box"].astype(np.float32)


def bounds(db):
    """West, south, east and north of everything in idx, out of its root (None: empty)."""
    data, = db.execute("SELECT data FROM idx_node WHERE nodeno = 1").fetchone()
    b = _cells(data, len(data))["box"].astype(float)
    return (*b[:, ::2].min(0).tolist(), *b[:, 1::2].max(0).tolist()) if len(b) else None
