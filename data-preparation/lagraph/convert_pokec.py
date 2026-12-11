#!/usr/bin/env python3
"""Convert the SNAP Pokec directed edge list and node catalogue to LAGraph."""
from graph_store import GraphStore, open_text, options, cli
from pathlib import Path


def node_id(text):
    if not text.isascii() or not text.isdecimal() or not 0 <= int(text) <= 2**63-1:
        raise ValueError(f'invalid nonnegative signed-64-bit node ID: {text!r}')
    return str(int(text))


def records(path):
    with open_text(path) as stream:
        for number, line in enumerate(stream, 1):
            if line.strip() and not line.lstrip().startswith('#'):
                yield number, line.strip()


def convert(args):
    if args.nodes is None and args.num_vertices is None:
        raise ValueError('--nodes or --num-vertices is required to preserve isolated vertices')
    if args.nodes is not None and args.num_vertices is not None:
        raise ValueError('use only one vertex catalogue option')
    if args.num_vertices is not None and (args.num_vertices < 1 or args.id_base not in (0,1)
            or args.num_vertices+args.id_base-1 > 2**63-1):
        raise ValueError('invalid vertex ID range')
    if not args.label or any(c.isspace() or c in '<>#' for c in args.label):
        raise ValueError('--label must be a nonempty forward relation name without whitespace or #')
    store = GraphStore(args.output,args.work_dir,args.batch_size,args.cache_mb)
    try:
        if args.nodes:
            for number, line in records(args.nodes):
                try:
                    store.vertex(node_id(line.split()[0]))
                except ValueError as error:
                    raise ValueError(f'{args.nodes}:{number}: {error}') from error
                store.stats['node_catalogue_rows'] += 1
                store.tick()
        else:
            for ident in range(args.id_base,args.id_base+args.num_vertices):
                store.vertex(str(ident))
                store.tick()
        store.flush()
        # The source node catalogue is authoritative: do not silently grow it
        # when the relationships and profiles come from different snapshots.
        for number, line in records(args.source):
            parts = line.split()
            if len(parts) != 2:
                raise ValueError(f'{args.source}:{number}: expected two node IDs')
            try:
                source, target = map(node_id,parts)
            except ValueError as error:
                raise ValueError(f'{args.source}:{number}: {error}') from error
            for term in (source,target):
                if store.db.execute('SELECT 1 FROM vertices WHERE term=?',(term,)).fetchone() is None:
                    raise ValueError(f'{args.source}:{number}: node {term} is absent from the node catalogue')
            store.stats['input_triples'] += 1
            store.edge(args.label,source,target)
            store.tick()
        # Pokec has a single label even for an empty relationship file.
        store.label(args.label)
        return store.finish(numeric_vertices=True, metadata=dict(source=str(args.source.resolve()),
            node_catalogue=str(args.nodes.resolve()) if args.nodes else dict(first=args.id_base,count=args.num_vertices),
            format='SNAP directed edge list',filters=dict(duplicate_key=['source','label','target'],
                self_loops='retained',reciprocal_edges='retained',inverse_labels='not present in this input format')))
    finally:
        store.close()


if __name__ == '__main__':
    parser = options(__doc__)
    catalog = parser.add_mutually_exclusive_group(required=True)
    catalog.add_argument('--nodes', type=Path,
        help='Pokec profiles or node list: first whitespace-separated field is the original ID')
    catalog.add_argument('--num-vertices', type=int, help='explicit full ID domain; preserves all isolated vertices')
    parser.add_argument('--id-base', type=int, choices=[0,1], default=1, help='first raw ID with --num-vertices')
    parser.add_argument('--label', default='friend')
    cli(parser,convert)
