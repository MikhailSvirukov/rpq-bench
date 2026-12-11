#!/usr/bin/env python3
"""Read-only inspection of Q111 --P31--> Q844911 in a bulk-imported PathFinder DB.

Supports the Quad Model v0 catalog and 4096-byte uncompressed B+tree leaves
used by BFFV/PathFinder. Physical leaf order is assumed to be the sorted order
produced by pf-import, before any database updates. No server is needed.
"""
import argparse
from pathlib import Path
import struct
import sys

PAGE = 4096


def named(text):
    raw = text.encode('ascii')
    if not 1 <= len(raw) <= 7:
        raise ValueError('this inspector supports only inline names (1..7 ASCII bytes)')
    return (0x20 << 56) | int.from_bytes(raw.ljust(7, b'\0'), 'big')


def display(value):
    if value >> 56 == 0x20:
        return (value & ((1 << 56) - 1)).to_bytes(7, 'big').rstrip(b'\0').decode('ascii')
    return f'0x{value:016x}'


def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError('truncated file')
    return data


def catalog(path):
    with path.open('rb') as stream:
        fields = struct.unpack('<16Q', read_exact(stream, 128))
        if fields[:2] != (0, 0):
            raise ValueError(f'unsupported model/version {fields[:2]}; expected PathFinder Quad v0')
        # Skip node-label counts; the edge-type counts immediately follow.
        offset = 128 + 16 * fields[7]
        if offset + 16 * fields[10] > path.stat().st_size:
            raise ValueError('catalog counters exceed the file size')
        stream.seek(offset)
        counts = dict(struct.unpack('<QQ', read_exact(stream, 16)) for _ in range(fields[10]))
    print(f'Catalog connections: {fields[4]}')
    print(f'Catalog edge types: {fields[10]}')
    print(f'Catalog P31 count: {counts.get(named("P31"), 0)}')


def lookup(path, columns, lower, upper):
    size = path.stat().st_size
    if size == 0 or size % PAGE:
        raise ValueError(f'{path}: invalid leaf file size {size}')
    row_size = 8 * columns
    maximum = (PAGE - 8) // row_size
    with path.open('rb') as stream:
        def page(number):
            stream.seek(number * PAGE)
            raw = read_exact(stream, PAGE)
            count, next_page = struct.unpack_from('<II', raw)
            if count > maximum:
                raise ValueError(f'{path}: page {number} has invalid count {count}')
            rows = [struct.unpack_from('<' + 'Q' * columns, raw, 8 + row_size * i)
                    for i in range(count)]
            if rows != sorted(rows):
                raise ValueError(f'{path}: page {number} is not sorted')
            return rows

        # Bypass .dir and the engine's search code: search the physical .leaf.
        lo, hi = 0, size // PAGE
        while lo < hi:
            middle = (lo + hi) // 2
            rows = page(middle)
            if not rows:
                if size != PAGE:
                    raise ValueError(f'{path}: empty page inside a nonempty index')
                return []
            if rows[-1] < lower:
                lo = middle + 1
            else:
                hi = middle
        found = []
        for number in range(lo, size // PAGE):
            for row in page(number):
                if row > upper:
                    return found
                if row >= lower:
                    found.append(row)
                    if len(found) == 5:
                        return found
        return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path, help='the exact database directory passed to pf-server')
    args = parser.parse_args()
    root = args.database.resolve()
    print(f'Database: {root}')
    catalog(root / 'catalog.dat')
    source, target, label = map(named, ('Q111', 'Q844911', 'P31'))
    end = (1 << 64) - 1
    checks = [
        ('type_from_to_edge', (label, source, 0, 0), (label, source, end, end)),
        ('type_to_from_edge', (label, target, 0, 0), (label, target, end, end)),
        ('from_to_type_edge', (source, target, label, 0), (source, target, label, end)),
    ]
    for name, lower, upper in checks:
        path = root / (name + '.leaf')
        rows = lookup(path, 4, lower, upper)
        print(f'{name}: {len(rows)} matching records (at most 5 shown), {path.stat().st_size} bytes')
        for row in rows:
            print('  ' + ', '.join(map(display, row)))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, UnicodeError) as error:
        print(f'inspection failed: {error}', file=sys.stderr)
        raise SystemExit(1)
