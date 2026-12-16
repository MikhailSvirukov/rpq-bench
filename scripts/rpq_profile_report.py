#!/usr/bin/env python3
"""Split one RPQ profile dump into small, readable TSV tables (standard library)."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import statistics
import sys

IDENTITY = 'invocation query pass warmup pid call complete'.split()
MATRIX = ('phase event matrix cells_peak cells_last nonempty_peak records_peak records_last '
          'records_per_cell_max matrix_peak_MiB matrix_last_MiB blocks_chain_max '
          'reachable_blocks_peak reachable_peak_MiB format_last sparsity_last').split()
OPERATION = 'phase operation call_ms wait_ms total_ms'.split()
BLOOM = ('context checks bloom_negative bloom_false_positive found blocks_searched comparisons '
         'false_positive_pct_among_absent exact_lookup_pct').split()
WORK = ('pairs propagate_calls active_returns max_depth accepted reject_semantics reject_length '
        'reject_shortest activate_steps visit_inserts visit_erases').split()
CACHE = ('memo_cells loaded_cells dependencies prefixes prefix_max memo_attempts memo_duplicates '
         'read_blocks read_records matrix_lookups record_attempts record_unique record_duplicates '
         'record_probes record_rehashes record_clears record_wrap_clears record_capacity_peak').split()
MEMORY = 'memo dependency node result output_index visited profile_buffer record_table'.split()
TIMES = 'prepare_ms join_ms memo_ms publish_ms first_answer_ms matrix_lookup_ms record_hash_ms record_clear_ms'.split()
ANSWERS = ('answers answers_before_filter publish_attempts publish_duplicates published_length_sum '
           'published_length_max count_limit targets').split()
SUMMARY = 'status paths total_ms stage1_ms stage2_ms iterations'.split()
TABLES = {
    '01_queries.tsv': SUMMARY,
    '02_query_times.tsv': 'total_ms setup_ms stage1_ms stage2_ms cleanup_ms snapshot_ms io_ms'.split(),
    '03_query_operations.tsv': OPERATION,
    '04_query_matrices.tsv': MATRIX,
    '05_query_P_and_C.tsv': ('P_cells_final P_triples_final P_blocks_final P_blocks_final_MiB P_chain_max '
        'C_triples_peak temporary_pool_peak_MiB new_triples duplicate_triples temporary_allocations '
        'temporary_records_written union_duplicates saved_matrices saved_records saved_blocks '
        'saved_matrix_MiB saved_block_MiB matrix_list_MiB saved_slots saved_unused_slots').split(),
    '06_reconstruction_work.tsv': WORK,
    '07_reconstruction_cache.tsv': CACHE,
    '08_reconstruction_memory.tsv': [name + '_MiB' for name in MEMORY],
    '09_reconstruction_times.tsv': TIMES,
    '10_reconstruction_answers.tsv': ANSWERS,
    '11_query_bloom_P.tsv': BLOOM,
    '12_iterations.tsv': ('iteration iteration_ms snapshot_ms cleanup_ms frontier_in frontier_out '
        'P_before_triples P_after_triples C_triples added_triples duplicate_triples front_before_select '
        'front_after_select Seen_cells saved_matrices saved_records saved_matrix_MiB saved_block_MiB '
        'retained_records freed_temp_MiB').split(),
    '13_iteration_operations.tsv': ['iteration'] + OPERATION,
    '14_iteration_matrices.tsv': ['iteration'] + MATRIX,
    '15_iteration_bloom_P.tsv': ['iteration'] + BLOOM,
    '16_label_operations.tsv': ['iteration', 'label'] + OPERATION,
    '17_label_matrices.tsv': ['iteration', 'label'] + MATRIX,
    '18_samples_progress.tsv': ['sample', 'elapsed_ms', 'event'] + WORK + ['prefixes', 'published', 'memo_duplicates'],
    '19_samples_memory.tsv': ['sample', 'elapsed_ms', 'event'] + [name + '_MiB' for name in MEMORY],
    '20_failed_queries.tsv': SUMMARY,
}
LONG = 'phase event metric sum max last observations'.split()
for phase in ('query', 'traverse', 'reconstruct'):
    TABLES[f'all_query_{phase}.tsv'] = LONG
TABLES['all_iteration_metrics.tsv'] = ['iteration'] + LONG
TABLES['all_label_metrics.tsv'] = ['iteration', 'label'] + LONG
TABLES['all_sample_metrics.tsv'] = ['sample'] + LONG
MIB = Decimal(1048576)


def number(value):
    try:
        value = Decimal(value)
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


class Stats:
    def __init__(self):
        self.values = {}
        self.clock = 0
        self.elapsed_ms = None

    def add(self, row):
        key = row['phase'], row['event'], row['metric']
        self.clock += 1
        self.elapsed_ms = row['elapsed_ms']
        value = None if key == ('query', 'begin', 'query') else number(row['value'])
        entry = self.values.setdefault(key, dict(sum=None, max=None, last=None, observations=0, tick=0))
        entry.update(last=row['value'] if value is None else value, tick=self.clock,
                     observations=entry['observations'] + 1)
        if value is not None:
            entry['sum'] = (entry['sum'] or Decimal(0)) + value
            entry['max'] = value if entry['max'] is None else max(value, entry['max'])

    def get(self, metric, phase=None, event=None, kind='last'):
        entries = [v for (p, e, m), v in self.values.items()
                   if m == metric and (phase is None or p == phase) and (event is None or e == event)]
        if not entries:
            return None
        if kind == 'last':
            return max(entries, key=lambda v: v['tick'])['last']
        values = [v[kind] for v in entries if v[kind] is not None]
        return (sum(values, Decimal(0)) if kind == 'sum' else max(values)) if values else None


def records(path, warnings):
    with path.open(newline='') as stream:
        header = stream.readline().rstrip('\r\n').split('\t')
        required = {'phase', 'iteration', 'label', 'event', 'elapsed_ms', 'metric', 'value'}
        if set(header) not in (required, required | {'pid', 'call'}) or len(set(header)) != len(header):
            raise ValueError(f'{path}: unexpected or empty profile header')
        for line_no, line in enumerate(stream, 2):
            fields = line.rstrip('\r\n').split('\t')
            if fields == header:
                warnings.append(f'Line {line_no}: repeated header ignored.')
                continue
            if len(fields) != len(header) or not line.endswith('\n'):
                warnings.append(f'Line {line_no}: incomplete/malformed record ignored.')
                continue
            row = dict(zip(header, fields))
            if (not row['iteration'].isdecimal() or
                    not row['label'].removeprefix('-').isdecimal() or number(row['elapsed_ms']) is None):
                warnings.append(f'Line {line_no}: invalid record identifiers/time ignored.')
                continue
            yield row


def calls(rows):
    query, iterations, labels, samples = Stats(), {}, {}, {}
    key = None
    for row in rows:
        current = row.get('pid', ''), row.get('call', '')
        begin = row['phase'] == 'query' and row['event'] == 'begin' and row['metric'] == 'schema'
        if query.values and (current != key or begin):
            yield key, query, iterations, labels, samples
            query, iterations, labels, samples = Stats(), {}, {}, {}
        key = current
        query.add(row)
        phase, event = row['phase'], row['event']
        iteration, label = int(row['iteration']), int(row['label'])
        if phase == 'traverse' and iteration > 0:
            iterations.setdefault(iteration, Stats()).add(row)
            if label >= 0:
                labels.setdefault((iteration, label), Stats()).add(row)
        if phase == 'reconstruct' and event in ('sample', 'final'):
            samples.setdefault((iteration, event), Stats()).add(row)
    if query.values:
        yield key, query, iterations, labels, samples


def mib(value):
    return value / MIB if isinstance(value, Decimal) else None


def ratio(a, b):
    return 100 * a / b if isinstance(a, Decimal) and isinstance(b, Decimal) and b > 0 else None


def operations(stats):
    events = dict.fromkeys((p, e) for p, e, _ in stats.values)
    controls = {'begin', 'end', 'setup_end', 'iteration_end', 'products_done', 'sample', 'final'}
    for phase, event in events:
        values = {name: stats.get(name, phase, event, 'sum') for name in ('call_ms', 'wait_ms', 'total_ms')}
        if event not in controls and any(v is not None for v in values.values()):
            yield dict(phase=phase, operation=event, **values)


def matrices(stats):
    keys = dict.fromkeys((p, e, m[:-6]) for p, e, m in stats.values if m.endswith('_nvals'))
    fields = dict(cells_peak=('nvals','max'), cells_last=('nvals','last'), nonempty_peak=('nonempty','max'),
                  records_peak=('records','max'), records_last=('records','last'),
                  records_per_cell_max=('records_max','max'), matrix_peak_MiB=('matrix_bytes','max'),
                  matrix_last_MiB=('matrix_bytes','last'), blocks_chain_max=('chain_max','max'),
                  reachable_blocks_peak=('reachable_blocks','max'), reachable_peak_MiB=('reachable_bytes','max'),
                  format_last=('format','last'), sparsity_last=('sparsity','last'))
    for phase, event, matrix in keys:
        values = {}
        for column, (metric, kind) in fields.items():
            value = stats.get(matrix + '_' + metric, phase, event, kind)
            values[column] = mib(value) if column.endswith('_MiB') else value
        yield dict(phase=phase, event=event, matrix=matrix, **values)


def bloom(stats):
    for context in ('front', 'merge'):
        values = {name: stats.get(context + '_' + name, 'traverse', 'iteration_end', 'sum')
                  for name in BLOOM[1:7]}
        checks, found = values['checks'], values['found']
        absent = checks - found if checks is not None and found is not None else None
        exact = checks - values['bloom_negative'] if checks is not None and values['bloom_negative'] is not None else None
        yield dict(context=context, **values,
                   false_positive_pct_among_absent=ratio(values['bloom_false_positive'], absent),
                   exact_lookup_pct=ratio(exact, checks))


def emit_call(report, invocation, data):
    key, q, iterations, labels, samples = data
    def get(metric, phase=None, event=None, kind='last'):
        return q.get(metric, phase, event, kind)
    identity = dict(invocation=invocation, pid=key[0], call=key[1],
                    **{name: get(name, 'query', 'begin') for name in ('query','pass','warmup')},
                    complete=int(get('status', 'query', 'end') is not None))
    def write(filename, values):
        report.write(filename, dict(identity, **values))
    summary = dict(status=get('status','query','end'), paths=get('paths','query','end'),
                   total_ms=get('total_ms','query','end'), stage1_ms=get('total_ms','traverse','end'),
                   stage2_ms=get('total_ms','reconstruct','end'), iterations=get('iterations','traverse','end'))
    write('01_queries.tsv', summary)
    if not identity['complete'] or summary['status'] != 0:
        write('20_failed_queries.tsv', summary)
    write('02_query_times.tsv', dict(total_ms=summary['total_ms'], setup_ms=get('total_ms','query','setup_end'),
        stage1_ms=summary['stage1_ms'], stage2_ms=summary['stage2_ms'],
        **{name:get(name,'query','end') for name in ('cleanup_ms','snapshot_ms','io_ms')}))
    for row in operations(q): write('03_query_operations.tsv', row)
    for row in matrices(q): write('04_query_matrices.tsv', row)
    storage = dict(P_cells_final=get('P_nvals','traverse'), P_triples_final=get('P_records','traverse'),
        P_blocks_final=get('P_owned_blocks','traverse'), P_blocks_final_MiB=mib(get('P_owned_bytes','traverse')),
        P_chain_max=get('P_chain_max','traverse',kind='max'), C_triples_peak=get('C_records','traverse',kind='max'),
        temporary_pool_peak_MiB=mib(get('pool_bytes','traverse',kind='max')))
    for column, metric in [('new_triples','p_added_records'),('duplicate_triples','p_duplicate_records'),
                           ('temporary_allocations','temp_allocations'),('temporary_records_written','temp_records_written'),
                           ('union_duplicates','union_duplicates')]:
        storage[column] = get(metric,'traverse','iteration_end','sum')
    for name in ('saved_matrices','saved_records','saved_blocks','saved_slots','saved_unused_slots'):
        storage[name] = get(name,'traverse','save_C')
    for name in ('saved_matrix','saved_block','matrix_list'):
        storage[name+'_MiB'] = mib(get(name+'_bytes','traverse','save_C'))
    write('05_query_P_and_C.tsv', storage)
    final = lambda metric: get(metric,'reconstruct','final')
    for filename, names in [('06_reconstruction_work.tsv',WORK), ('07_reconstruction_cache.tsv',CACHE),
                            ('09_reconstruction_times.tsv',TIMES), ('10_reconstruction_answers.tsv',ANSWERS)]:
        write(filename, {name:final(name) for name in names})
    write('08_reconstruction_memory.tsv',{name+'_MiB':mib(final(name+'_bytes')) for name in MEMORY})
    for row in bloom(q): write('11_query_bloom_P.tsv',row)
    for iteration, stats in sorted(iterations.items()):
        g = stats.get
        row = dict(iteration=iteration, iteration_ms=g('iteration_ms','traverse','iteration_end'),
            snapshot_ms=g('snapshots_ms','traverse','iteration_end'), cleanup_ms=g('cleanup_ms','traverse','iteration_end'),
            frontier_in=g('frontier_nvals','traverse','begin'), frontier_out=g('frontier_out','traverse','iteration_end'),
            P_before_triples=g('P_records','traverse','begin'), P_after_triples=g('P_records','traverse','P_merge'),
            C_triples=g('C_records','traverse','products_done'), added_triples=g('p_added_records','traverse','iteration_end'),
            duplicate_triples=g('p_duplicate_records','traverse','iteration_end'),
            front_before_select=g('next_frontier_nvals','traverse','front_union'),
            front_after_select=g('next_frontier_nvals','traverse','front_select'), Seen_cells=g('Seen_nvals','traverse'),
            saved_matrices=g('saved_matrices','traverse','save_C'),saved_records=g('saved_records','traverse','save_C'),
            saved_matrix_MiB=mib(g('saved_matrix_bytes','traverse','save_C')),
            saved_block_MiB=mib(g('saved_block_bytes','traverse','save_C')),
            retained_records=g('retained_records','traverse','iteration_end'),
            freed_temp_MiB=mib(g('freed_temp_bytes','traverse','iteration_end')))
        write('12_iterations.tsv',row)
        for row in operations(stats):write('13_iteration_operations.tsv',dict(iteration=iteration,**row))
        for row in matrices(stats):write('14_iteration_matrices.tsv',dict(iteration=iteration,**row))
        for row in bloom(stats):write('15_iteration_bloom_P.tsv',dict(iteration=iteration,**row))
        report.long('all_iteration_metrics.tsv',identity,stats,dict(iteration=iteration))
    for (iteration,label),stats in sorted(labels.items()):
        for row in operations(stats):write('16_label_operations.tsv',dict(iteration=iteration,label=label,**row))
        for row in matrices(stats):write('17_label_matrices.tsv',dict(iteration=iteration,label=label,**row))
        report.long('all_label_metrics.tsv',identity,stats,dict(iteration=iteration,label=label))
    for (sample,event),stats in sorted(samples.items()):
        row=dict(sample=sample,event=event,elapsed_ms=stats.elapsed_ms)
        for name in TABLES['18_samples_progress.tsv'][3:]:row[name]=stats.get(name,'reconstruct',event)
        write('18_samples_progress.tsv',row)
        row=dict(sample=sample,event=event,elapsed_ms=stats.elapsed_ms,
                 **{name+'_MiB':mib(stats.get(name+'_bytes','reconstruct',event)) for name in MEMORY})
        write('19_samples_memory.tsv',row)
        report.long('all_sample_metrics.tsv',identity,stats,dict(sample=sample))
    for phase in ('query','traverse','reconstruct'):
        report.long(f'all_query_{phase}.tsv',identity,q,{},phase)
    return dict(identity,**summary)


class Report:
    def __init__(self, path, stack):
        self.writers, self.counts = {}, Counter()
        for filename, columns in TABLES.items():
            stream=stack.enter_context((path/filename).open('w',newline=''))
            writer=csv.DictWriter(stream,fieldnames=IDENTITY+columns,delimiter='\t',lineterminator='\n',extrasaction='ignore')
            writer.writeheader()
            self.writers[filename]=writer

    def write(self, filename, row):
        def readable(key, value):
            if not isinstance(value, Decimal):
                return value
            if value == 0:
                return '0'
            text = format(value, '.6f' if key.endswith('_MiB') else 'f')
            return text.rstrip('0').rstrip('.') if '.' in text else text
        self.writers[filename].writerow({key:readable(key,value) for key,value in row.items()})
        self.counts[filename]+=1

    def long(self, filename, identity, stats, coordinates, phase=None):
        for (p,e,m),entry in stats.values.items():
            if phase is None or phase==p or (phase=='query' and p not in ('query','traverse','reconstruct')):
                self.write(filename,dict(identity,**coordinates,phase=p,event=e,metric=m,
                    **{key:entry[key] for key in ('sum','max','last','observations')}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dump',type=Path,help='one profile-results.tsv file')
    parser.add_argument('--output',type=Path,required=True,help='new report directory; never overwritten')
    args=parser.parse_args()
    if not args.dump.is_file():parser.error('dump is not a file')
    if args.output.exists():parser.error('output already exists')
    args.output.mkdir(parents=True)
    warnings, summaries = [], []
    with ExitStack() as stack:
        report=Report(args.output,stack)
        for invocation,data in enumerate(calls(records(args.dump,warnings)),1):
            summaries.append(emit_call(report,invocation,data))
    times=[row['total_ms'] for row in summaries if row['complete'] and row['status']==0
           and row['warmup'] in (None,Decimal(0)) and row['total_ms'] is not None]
    summary=dict(calls=len(summaries),complete=sum(row['complete'] for row in summaries),
                 successful_measured_with_time=len(times),
                 total_ms=str(sum(times,Decimal(0))) if times else None,
                 median_ms=str(statistics.median(times)) if times else None,
                 mean_ms=str(sum(times,Decimal(0))/len(times)) if times else None)
    (args.output/'manifest.json').write_text(json.dumps(dict(source=str(args.dump.resolve()),summary=summary,
        tables={name:report.counts[name] for name in TABLES},warnings=warnings),indent=2)+'\n')
    (args.output/'warnings.txt').write_text('\n'.join(warnings)+ ('\n' if warnings else ''))
    lines=['# RPQ profile report','',f'Source: `{args.dump.resolve()}`','',
           f'Calls: {summary["calls"]}; complete: {summary["complete"]}.',
           'Successful measured calls with time: '+str(len(times))+'.',
           f'Total: {summary["total_ms"]} ms; median: {summary["median_ms"]} ms; mean: {summary["mean_ms"]} ms.','',
           'Start with 01_queries.tsv, then 03_query_operations.tsv and 05_query_P_and_C.tsv.',
           'Tables 06–10 explain reconstruction; 12–17 show iterations and labels; 18–19 show progress.',
           'Table 20 lists failed or unfinished calls. All all_* tables preserve every observed metric.','',
           'Missing values are blank, not zero. Times are milliseconds; MiB = bytes / 1048576.',
           'Reconstruction counters are cumulative: summaries use final snapshots, never their sum.',
           'complete=1 means an end status exists; success additionally requires status=0.',
           'A successful call can stop at its answer limit. Snapshot/I/O times already belong to the call.',
           'This single dump cannot establish which scheduled queries have no profile, RSS or external benchmark times.',
           'The historical 21–23 coverage/process-memory/external-result tables require additional files and are not fabricated.',
           'Current matrix-list profiles use saved C matrices and Seen; legacy P/Bloom columns may be blank or zero.',
           'See docs/profiling/README.md in the profile branch for column definitions.','',
           '| File | Rows |','|---|---:|']
    lines += [f'| {name} | {report.counts[name]} |' for name in TABLES]
    if warnings:lines += ['','## Input warnings','']+warnings
    (args.output/'README.md').write_text('\n'.join(lines)+'\n')
    print(f'Report: {args.output}; calls: {len(summaries)}; warnings: {len(warnings)}')
    for warning in warnings:print(warning,file=sys.stderr)


if __name__=='__main__':
    main()
