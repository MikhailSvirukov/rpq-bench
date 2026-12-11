#!/usr/bin/env python3
"""Integration test using the compiled public API, no external datasets."""
import json
import csv
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as temporary:
    base = Path(temporary)
    matrices = base / 'matrices'
    queries = base / 'queries'
    matrices.mkdir()
    queries.mkdir()
    (matrices / '7.txt').write_text('%%MatrixMarket matrix coordinate pattern general\n3 3 2\n1 2\n2 3\n')
    for number, endpoints, label in [(1, '1 0', 7), (2, '0 3', 7), (3, '0 0', 7), (4, '3 0', -7)]:
        query = queries / str(number)
        query.mkdir()
        (query / 'meta.txt').write_text(f'{endpoints}\n1 1\n1 2\n1 {label}\n')
        (query / f'{label}.txt').write_text('%%MatrixMarket matrix coordinate pattern general\n2 2 1\n1 2\n')
    for verify in (False, True):
        for semantics in ('all', 'simple', 'trails', 'shortest'):
            output = base / f'{semantics}-{verify}'
            command = [sys.executable, str(root / 'scripts/rpq_paths_bench.py'), str(queries), str(matrices),
                       '--build-dir', str(root / 'build'), '--semantics', semantics,
                       '--warmup', '1', '--iterations', '2', '--output', str(output)]
            if verify:
                command.append('--verify')
            subprocess.run(command, check=True)
            lines = (output / 'results.tsv').read_text().splitlines()
            assert lines[0] == 'query\ttime_seconds\tpaths', lines
            assert [line.split('\t')[::2] for line in lines[1:]] == [['1', '1'], ['2', '1'], ['4', '1']] * 2, lines
            metadata = json.loads((output / 'run.json').read_text())
            assert metadata['exit_code'] == 0 and metadata['verify'] == verify
            assert (output / 'profile-results.tsv').is_file()
            with (output / 'profile-results.tsv').open() as stream:
                profile_rows = list(csv.DictReader(stream, delimiter='\t'))
            profile_queries = [row['value'] for row in profile_rows if row['metric'] == 'query']
            assert profile_queries == ['1','2','4'] * 3, profile_queries
            # A header or invocation identity alone does not prove that the
            # instrumented algorithm was linked. Require actual work in both
            # phases and a successful final status for every warmup/measured call.
            calls = {}
            for row in profile_rows:
                calls.setdefault((row['pid'], row['call']), []).append(row)
            assert len(calls) == 9, calls.keys()
            for rows in calls.values():
                assert any(row['phase'] == 'traverse' and row['metric'] == 'product_records'
                           and int(row['value']) > 0 for row in rows), rows
                assert any(row['phase'] == 'reconstruct' and row['metric'] == 'loaded_cells'
                           and int(row['value']) > 0 for row in rows), rows
                assert any(row['phase'] == 'query' and row['event'] == 'end'
                           and row['metric'] == 'status' and float(row['value']) == 0
                           for row in rows), rows
            assert (output / 'jit-errors.log').is_file()
            assert (output / 'samples.tsv').exists() == verify
    # Restarting after a failed invocation must append algorithm metrics rather
    # than erase the completed calls from an earlier process.
    resumed_profile = base / 'resumed-profile.tsv'
    (base / 'resume-jit').mkdir()
    direct = [str(root / 'build/rpq_paths_benchmark'), '--profile', str(resumed_profile),
              '--jit-cache', str(base / 'resume-jit')]
    for resume_at in (0, 1):
        subprocess.run([*direct, '--resume-at', str(resume_at), 'all', '0', '2',
                        '1', '7', str(matrices / '7.txt'), str(queries / '1')],
                       check=True, capture_output=True, text=True)
    with resumed_profile.open() as stream:
        resumed_rows = list(csv.DictReader(stream, delimiter='\t'))
    assert [row['value'] for row in resumed_rows if row['metric'] == 'query'] == ['1'] * 3
    assert len({(row['pid'], row['call']) for row in resumed_rows}) == 3
    assert resumed_profile.read_text().count('pid\tcall\tphase\t') == 1
    bad_profile_path = base / 'missing-directory' / 'profile-results.tsv'
    bad = subprocess.run([str(root / 'build/rpq_paths_benchmark'), '--profile', str(bad_profile_path),
                          'all', '0', '1', '1', '7', str(matrices / '7.txt'), str(queries / '1')],
                         capture_output=True, text=True)
    assert bad.returncode != 0 and str(bad_profile_path) in bad.stderr
    # Real C diagnostics are opt-in and do not contaminate the result table.
    output = base / 'progress'
    result = subprocess.run([sys.executable, str(root / 'scripts/rpq_paths_bench.py'),
                             str(queries / '1'), str(matrices), '--process',
                             '--jit-cache', str(base / 'jit cache'),
                             '--output', str(output)], capture_output=True, text=True)
    assert json.loads((output / 'run.json').read_text())['jit_cache'] == str(base / 'jit cache')
    assert (base / 'jit cache' / 'src').is_dir()
    assert result.returncode == 0, result.stderr
    assert result.stderr == (output / 'errors.log').read_text()
    assert '[process]' not in result.stdout
    stages = ['initializing LAGraph/GraphBLAS', 'initialization complete',
              'loading graph matrix 1/1', 'reading Matrix Market',
              'setting row-major storage', 'materializing', 'creating LAGraph graph',
              'ready (info=0)', 'graph loading complete', 'query 1: measured pass 1',
              'running algorithm', 'algorithm returned (info=0)']
    previous = -1
    for stage in stages:
        previous = result.stderr.index(stage, previous + 1)
    assert '[process]' not in (base / 'all-False/errors.log').read_text()
    # A named query folder is accepted directly, including paths with spaces.
    single = base / 'single query'
    single.mkdir()
    for path in (queries / '1').iterdir():
        (single / path.name).write_bytes(path.read_bytes())
    for verify in (False, True):
        for semantics in ('all', 'simple', 'trails', 'shortest'):
            output = base / f'single-{semantics}-{verify}'
            command = [sys.executable, str(root / 'scripts/rpq_paths_bench.py'),
                       str(single), str(matrices), '--semantics', semantics,
                       '--warmup', '1', '--iterations', '2', '--output', str(output)]
            if verify:
                command.append('--verify')
            subprocess.run(command, check=True)
            lines = (output / 'results.tsv').read_text().splitlines()
            assert [line.split('\t')[::2] for line in lines[1:]] == [['single query', '1']] * 2, lines
            metadata = json.loads((output / 'run.json').read_text())
            assert metadata['exit_code'] == 0 and metadata['verify'] == verify
            assert metadata['build']['lagraph_commit'] == metadata['lagraph_commit']
    # The new result ABI returns shared prefix chains.  Exercise two paths
    # sharing 0->1, repeated freeing across passes, and real memory markers.
    shared = base / 'shared prefixes'
    shared.mkdir()
    (shared / 'meta.txt').write_text('1 0\n1 1\n1 3\n1 7\n')
    (shared / '7.txt').write_text('%%MatrixMarket matrix coordinate pattern general\n3 3 2\n1 2\n2 3\n')
    shared_matrix = base / 'shared-graph.mtx'
    shared_matrix.write_text('%%MatrixMarket matrix coordinate pattern general\n4 4 3\n1 2\n2 3\n2 4\n')
    import csv
    for semantics in ('all', 'simple', 'trails', 'shortest'):
        output = base / f'shared-{semantics}'
        command = [sys.executable, str(root / 'scripts/rpq_paths_bench.py'),
                   str(shared), f'7={shared_matrix}', '--semantics', semantics,
                   '--warmup', '1', '--iterations', '2', '--verify', '--memory',
                   '--output', str(output)]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr + (output / 'errors.log').read_text()
        assert result.stdout == (output / 'results.tsv').read_text()
        assert [row.split('\t')[::2] for row in result.stdout.splitlines()[1:]] == [['shared prefixes', '2']] * 2
        metadata = json.loads((output / 'run.json').read_text())
        assert metadata['exit_code'] == 0
        assert metadata['build']['lagraph_commit'] == metadata['lagraph_commit']
        with (output / 'memory.tsv').open() as stream:
            observations = list(csv.DictReader(stream, delimiter='\t'))
        assert len(observations) == 3 and all(row['status'] == 'ok' for row in observations), observations
        assert [row['phase'] for row in observations] == ['warmup', 'measured', 'measured'], observations
    # Two-step words must reverse both their label order and NFA transitions
    # for SD. Mixed signs test direction cancellation; +/-7 share one cached
    # graph label and must remain safe across queries and repeated passes.
    prepared = base / 'prepared directions'
    prepared.mkdir()
    prepared_matrices = base / 'prepared matrices'
    prepared_matrices.mkdir()
    (prepared_matrices / '7.txt').write_text(
        '%%MatrixMarket matrix coordinate pattern general\n4 4 2\n1 2\n1 3\n')
    (prepared_matrices / '8.txt').write_text(
        '%%MatrixMarket matrix coordinate pattern general\n4 4 2\n4 2\n4 3\n')
    cases = [(1, '1 0', (7, -8)), (2, '0 4', (7, -8)),
             (3, '4 0', (8, -7)), (4, '0 1', (8, -7)),
             (5, '1 0', (7, -7)), (6, '0 1', (7, -7))]
    for number, endpoints, labels in cases:
        directory = prepared / str(number)
        directory.mkdir()
        (directory / 'meta.txt').write_text(
            f'{endpoints}\n1 1\n1 3\n2 {labels[0]} {labels[1]}\n')
        for state, label in enumerate(labels, 1):
            (directory / f'{label}.txt').write_text(
                f'%%MatrixMarket matrix coordinate pattern general\n3 3 1\n{state} {state + 1}\n')
    for semantics in ('all', 'simple', 'trails', 'shortest'):
        output = base / f'prepared-{semantics}'
        result = subprocess.run(
            [sys.executable, str(root / 'scripts/rpq_paths_bench.py'),
             str(prepared), str(prepared_matrices), '--semantics', semantics,
             '--warmup', '1', '--iterations', '2', '--verify', '--process',
             '--output', str(output)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        expected = [[str(number), '0' if semantics == 'simple' and number >= 5 else '2']
                    for number, _, _ in cases]
        assert [row.split('\t')[::2] for row in result.stdout.splitlines()[1:]] == expected * 2
        # Preparing a graph transpose happens once, outside algorithm markers.
        for label in (7, 8):
            marker = f'graph label {label}: materializing transpose'
            assert result.stderr.count(marker) == 1, result.stderr
        assert result.stderr.index('graph label 8: materializing transpose') < result.stderr.index(
            f'query {prepared / "1"}: running algorithm')
    # Block the next query on a FIFO: the previous row must already be in
    # the output file while the driver is still running, even with buffering.
    import os
    import time
    blocked = base / 'blocked'
    blocked.mkdir()
    os.mkfifo(blocked / 'meta.txt')
    live_results = base / 'live.tsv'
    with live_results.open('w') as stream:
        process = subprocess.Popen([str(root / 'build/rpq_paths_benchmark'),
                                    'trails', '0', '1', '1', '7', str(matrices / '7.txt'),
                                    str(queries / '1'), str(blocked), str(queries / '4')],
                                   stdout=stream, stderr=subprocess.PIPE, text=True)
        writer = None
        try:
            deadline = time.monotonic() + 10
            while writer is None:
                try:
                    writer = os.open(blocked / 'meta.txt', os.O_WRONLY | os.O_NONBLOCK)
                except OSError as exc:
                    import errno
                    if exc.errno != errno.ENXIO:
                        raise
                    assert process.poll() is None, 'driver exited before next query'
                    assert time.monotonic() < deadline, 'driver did not reach next query'
                    time.sleep(0.01)
            assert process.poll() is None
            lines = live_results.read_text().splitlines()
            assert lines[0] == 'query\ttime_seconds\tpaths', lines
            assert len(lines) == 2 and lines[1].split('\t')[::2] == ['1', '1'], lines
            assert float(lines[1].split('\t')[1]) >= 0
            # Let the blocked query fail, then ensure later queries still run.
            os.write(writer, b'invalid metadata\n')
            os.close(writer)
            writer = None
            _, errors = process.communicate(timeout=10)
            assert process.returncode != 0 and 'blocked' in errors, errors
            lines = live_results.read_text().splitlines()
            assert [line.split('\t')[::2] for line in lines[1:]] == [['1', '1'], ['4', '1']], lines
        finally:
            if writer is not None:
                os.close(writer)
            if process.poll() is None:
                process.kill()
            process.communicate()
    # Python filters constant-constant without failing the remaining batch.
    fixed = queries / '5'
    fixed.mkdir()
    (fixed / 'meta.txt').write_text('1 3\n1 1\n1 2\n1 7\n')
    (fixed / '7.txt').write_text((queries / '1/7.txt').read_text())
    output = base / 'failed'
    result = subprocess.run([sys.executable, str(root / 'scripts/rpq_paths_bench.py'), str(queries),
                             str(matrices), '--output', str(output), '--verify'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert [line.split('\t')[0] for line in result.stdout.splitlines()[1:]] == ['1','2','4']
    assert str(fixed) not in (output / 'run.json').read_text()
    assert 'fixed source and destination' not in result.stderr
    import shutil
    shutil.rmtree(fixed)
    # Exercise archive download/extraction through local file URLs as well.
    qzip = shutil.make_archive(str(base / 'q'), 'zip', queries)
    mzip = shutil.make_archive(str(base / 'm'), 'zip', matrices)
    subprocess.run([sys.executable, str(root / 'scripts/download_data.py'),
                    '--queries-url', Path(qzip).as_uri(), '--matrices-url', Path(mzip).as_uri(),
                    '--output', str(base / 'downloaded'), '--verify'], check=True)
print('Smoke tests passed: single/batch queries, four semantics with/without --verify, prepared SD/backward queries, unsupported-endpoint filtering, repeated passes, download.')
