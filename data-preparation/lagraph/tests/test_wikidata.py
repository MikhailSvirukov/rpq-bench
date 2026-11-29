import bz2
import contextlib
import gzip
import importlib.util
import io
import json
import lzma
from pathlib import Path
import random
import os
import signal
import time
import sqlite3
import subprocess
import sys
from unittest import mock
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1]/'convert_wikidata.py'
spec = importlib.util.spec_from_file_location('wikidata_convert', MODULE)
converter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(converter)
E = converter.ENTITY_PREFIX
D = converter.DIRECT_PREFIX


def triple(a, p, b):
    return f'<{E}{a}> <{p}> <{E}{b}> .\n'


def fixture():
    return [
        triple('Q10',D+'P31','Q20'),
        triple('Q20',D+'P31','Q10'),  # a real reciprocal edge, not a derived inverse
        triple('Q10',D+'P31','Q10'),  # self-loop
        triple('Q10',D+'P279','Q20'),
        triple('Q20',D+'P5','Q10'),
        triple('Q10',D+'P31','Q20'),
        triple(r'Q10',D+'P31','Q20'),  # same triple with Unicode IRI escapes
        triple('Q99','http://www.w3.org/1999/02/22-rdf-syntax-ns#type','Q88'),
        triple('Q77','http://www.wikidata.org/prop/P31','Q66'),
        triple('Q55','http://www.wikidata.org/prop/statement/P31','Q44'),
        f'<{E}Q33> <{D}P31> "Q999 # not a comment"@en . # trailing comment\n',
        f'<{E}Q32> <{D}P31> "1"^^<http://www.w3.org/2001/XMLSchema#integer> .\n',
        f'_:blank <{D}P31> <{E}Q22> .\n',
        triple('Q21',D+'P31','P99'),
        triple('Q90','%'+D+'P31','Q91'),
        f'<{E}Q92> ^<{D}P31> <{E}Q93> .\n',
        triple('Q94',D+'P31_r','Q95'),
        triple('Q96',D+'^P31','Q97'),
        triple('Q98','http://schema.org/about','Q100'),
        triple('Q2','http://example.org/#metadata','Q3'),
    ]


def mapping(path):
    return {term:int(number) for term,number in
            (line.split() for line in path.read_text().splitlines())}


def matrix(path):
    lines=[line for line in path.read_text().splitlines() if not line.startswith('%')]
    n,m,count=map(int,lines[0].split())
    pairs=[tuple(map(int,line.split())) for line in lines[1:]]
    assert n==m and count==len(pairs) and len(pairs)==len(set(pairs))
    return n,pairs


class ConversionTest(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        self.source=self.root/'dump.nt'
        self.source.write_text('# fixture\n\n'+''.join(fixture()))

    def run_conversion(self, name='output', **kwargs):
        with contextlib.redirect_stderr(io.StringIO()):
            return converter.convert(self.source,self.root/name,cache_mb=1,**kwargs)

    def test_filters_maps_dimensions_and_counts(self):
        report=self.run_conversion(batch_size=1)
        self.assertEqual(report['input_triples'],20)
        self.assertEqual(report['removed_hash_predicate'],2)
        self.assertEqual(report['removed_explicit_reverse'],4)
        self.assertEqual(report['removed_non_direct_predicate'],3)
        self.assertEqual(report['removed_non_q_endpoint'],4)
        self.assertEqual(report['retained_before_dedup'],7)
        self.assertEqual(report['duplicates_removed'],2)
        self.assertEqual(report['unique_edges'],5)
        self.assertEqual(report['self_loops'],1)
        self.assertEqual(report['labels'],3)
        expected_vertices={2,3,10,20,21,22,32,33,44,55,66,77,88,90,91,92,93,94,95,96,97,98,99,100}
        self.assertEqual(report['vertices'],len(expected_vertices))
        self.assertEqual(report['isolated_vertices'],len(expected_vertices)-2)
        graph=self.root/'output'
        ids=mapping(graph/'vertices.txt')
        self.assertEqual(ids,{f'<Q{q}>':i+1 for i,q in enumerate(sorted(expected_vertices))})
        reverse={i:q for q,i in ids.items()}
        decoded=set()
        for label,index in {'<P5>':1,'<P31>':2,'<P279>':3}.items():
            n,pairs=matrix(graph/'graph'/f'{index}.mtx')
            self.assertEqual(n,len(expected_vertices))
            decoded.update((reverse[u],label,reverse[v]) for u,v in pairs)
        self.assertEqual(decoded,{('<Q10>','<P31>','<Q20>'),('<Q20>','<P31>','<Q10>'),
            ('<Q10>','<P31>','<Q10>'),('<Q10>','<P279>','<Q20>'),('<Q20>','<P5>','<Q10>')})
        self.assertEqual(json.loads((self.root/'output/report.json').read_text())['duplicates_removed'],2)

    def test_input_order_and_batch_size_do_not_change_ids(self):
        self.run_conversion('a',batch_size=1)
        lines=fixture()
        random.Random(4).shuffle(lines)
        self.source.write_text(''.join(lines))
        self.run_conversion('b',batch_size=100)
        for path in (self.root/'a').rglob('*'):
            if path.is_file() and path.name not in ('report.json','report.txt'):
                self.assertEqual(path.read_bytes(),(self.root/'b'/path.relative_to(self.root/'a')).read_bytes())

    def test_compression_magic_bytes(self):
        data=self.source.read_bytes()
        for name,compress in [('gzip',gzip.compress),('bzip',bz2.compress),('xz',lzma.compress)]:
            with self.subTest(name=name):
                self.source.write_bytes(compress(data))
                self.assertEqual(self.run_conversion(name)['duplicates_removed'],2)

    def test_invalid_input_is_not_silently_skipped(self):
        self.source.write_text(self.source.read_text()+'not an RDF triple\n')
        with self.assertRaisesRegex(ValueError,'complete N-Triples'):
            self.run_conversion()
        self.assertFalse((self.root/'output').exists())
        report=self.run_conversion('skip-invalid',skip_invalid=True)
        self.assertEqual(report['invalid_lines_skipped'],1)
        self.assertEqual(report['unique_edges'],5)

    def test_existing_output_untouched(self):
        self.run_conversion()
        with self.assertRaisesRegex(ValueError,'already exists'):
            self.run_conversion()
        self.assertEqual(mapping(self.root/'output/edges.txt')['<P31>'],2)

    def test_only_isolates_rejected_explicitly(self):
        self.source.write_text(triple('Q1','http://example.org/#meta','Q2'))
        with self.assertRaisesRegex(ValueError,'no canonical direct P labels'):
            self.run_conversion()
        self.assertFalse((self.root/'output').exists())

    def test_empty_direct_labels_and_all_isolated_vertices(self):
        self.source.write_text(f'<{E}Q1> <{D}P1559> "literal" .\n')
        report=self.run_conversion()
        self.assertEqual(report['vertices'],1)
        self.assertEqual(report['isolated_vertices'],1)
        self.assertEqual(report['unique_edges'],0)
        self.assertEqual(report['labels'],1)
        self.assertEqual(report['empty_labels'],1)
        self.assertEqual(matrix(self.root/'output/graph/1.mtx'),(1,[]))
        self.assertEqual(mapping(self.root/'output/edges.txt'),{'<P1559>':1})

    def checkpoint(self):
        with sqlite3.connect(self.root/'output.work/graph.sqlite') as connection:
            return json.loads(connection.execute('SELECT payload FROM checkpoint').fetchone()[0])

    def test_interrupted_ingest_resumes_exact_committed_prefix(self):
        original=converter.require_free
        calls=[0]
        def low_disk(path,needed):
            calls[0]+=1
            if calls[0]==3:
                raise OSError('simulated low disk after one committed batch')
            return original(path,needed)
        with mock.patch.object(converter,'require_free',side_effect=low_disk):
            with self.assertRaisesRegex(OSError,'simulated low disk'):
                self.run_conversion(batch_size=2)
        state=self.checkpoint()
        self.assertFalse(state['input_complete'])
        self.assertEqual(state['stats']['source_lines'],2)
        report=self.run_conversion(batch_size=3,resume=True,keep_work=True)
        self.assertEqual(report['input_triples'],20)
        self.assertEqual(report['duplicates_removed'],2)
        self.assertEqual(report['unique_edges'],5)
        self.assertEqual(report['vertices'],24)
        self.assertTrue(self.checkpoint()['input_complete'])

    def test_export_resume_never_reopens_completed_input(self):
        with mock.patch.object(converter,'write_outputs',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_conversion()
        self.assertTrue(self.checkpoint()['input_complete'])
        self.source.unlink()
        with mock.patch.object(converter,'open_binary',side_effect=AssertionError('input reread')):
            report=self.run_conversion(resume=True)
        self.assertEqual(report['unique_edges'],5)
        self.assertFalse((self.root/'output.work').exists())

    def test_resume_rejects_changed_source(self):
        with mock.patch.object(converter,'require_free',side_effect=OSError('low disk')):
            with self.assertRaises(OSError):
                self.run_conversion()
        self.source.write_text(self.source.read_text()+'# changed\n')
        with self.assertRaisesRegex(ValueError,'source file changed'):
            self.run_conversion(resume=True)

    def test_numbering_checkpoint_is_reused_after_export_interruption(self):
        original=converter.write_outputs
        def interrupt_after_numbering(*args):
            original(*args)
            raise KeyboardInterrupt()
        with mock.patch.object(converter,'write_outputs',side_effect=interrupt_after_numbering):
            with self.assertRaises(KeyboardInterrupt):
                self.run_conversion()
        self.assertEqual(self.checkpoint()['phase'],'numbered')
        report=self.run_conversion(resume=True)
        self.assertEqual(report['unique_edges'],5)

    def test_parallel_cli_matches_sequential_for_plain_and_gzip(self):
        self.run_conversion('sequential',batch_size=2)
        data=self.source.read_bytes()
        for name,payload in [('plain',data),('gzip',gzip.compress(data))]:
            with self.subTest(name=name):
                self.source.write_bytes(payload)
                result=subprocess.run([sys.executable,str(MODULE),str(self.source),
                    '--output',str(self.root/name),'--workers','2','--batch-size','2',
                    '--cache-mb','1'],capture_output=True,text=True,timeout=20)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn('INPUT COMPLETE (EOF)',result.stderr)
                report=json.loads((self.root/name/'report.json').read_text())
                self.assertEqual(report['duplicates_removed'],2)
                self.assertEqual(report['parser_workers'],2)
                for path in (self.root/'sequential').rglob('*'):
                    if path.is_file() and path.name not in ('report.json','report.txt'):
                        self.assertEqual(path.read_bytes(),(self.root/name/path.relative_to(self.root/'sequential')).read_bytes())

    def test_compressed_partial_ingest_resume(self):
        self.source.write_bytes(gzip.compress(self.source.read_bytes()))
        original=converter.require_free
        calls=[0]
        def low_disk(path,needed):
            calls[0]+=1
            if calls[0]==4:
                raise OSError('simulated low disk')
            return original(path,needed)
        with mock.patch.object(converter,'require_free',side_effect=low_disk):
            with self.assertRaises(OSError):
                self.run_conversion(batch_size=3)
        report=self.run_conversion(batch_size=2,resume=True)
        self.assertEqual(report['duplicates_removed'],2)
        self.assertEqual(report['input_triples'],20)

    @unittest.skipUnless(os.name=='posix','requires POSIX process-group signals')
    def test_real_sigint_and_parallel_resume(self):
        self.source.write_text(triple('Q10',D+'P31','Q20')*30000)
        output=self.root/'signal-output'
        work=self.root/'signal-work'
        command=[sys.executable,str(MODULE),str(self.source),'--output',str(output),
                 '--work-dir',str(work),'--workers','2','--batch-size','1000','--cache-mb','1']
        process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 text=True,start_new_session=True)
        try:
            deadline=time.monotonic()+10
            while True:
                if (work/'graph.sqlite').exists():
                    try:
                        with sqlite3.connect((work/'graph.sqlite').as_uri()+'?mode=ro',uri=True,timeout=0.05) as c:
                            state=json.loads(c.execute('SELECT payload FROM checkpoint').fetchone()[0])
                        if 0<state['stats']['input_triples']<30000 and not state['input_complete']:
                            break
                    except (sqlite3.Error,TypeError):
                        pass
                self.assertIsNone(process.poll(),'conversion ended before an interruptible checkpoint')
                self.assertLess(time.monotonic(),deadline)
                time.sleep(0.005)
            os.killpg(process.pid,signal.SIGINT)
            stdout,stderr=process.communicate(timeout=20)
            self.assertIn(process.returncode,(130,-signal.SIGINT),stderr)
            self.assertFalse(output.exists())
            self.assertTrue((work/'graph.sqlite').exists())
            resumed=subprocess.run(command+['--resume'],capture_output=True,text=True,timeout=20)
            self.assertEqual(resumed.returncode,0,resumed.stderr)
            report=json.loads((output/'report.json').read_text())
            self.assertEqual(report['input_triples'],30000)
            self.assertEqual(report['unique_edges'],1)
            self.assertEqual(report['duplicates_removed'],29999)
            self.assertTrue(report['input_complete'])
        finally:
            if process.poll() is None:
                os.killpg(process.pid,signal.SIGKILL)
            process.communicate()

    def test_canonical_namespace_is_not_collapsed_with_other_schemes(self):
        self.source.write_text(''.join(fixture())+triple('Q10','https://www.wikidata.org/prop/direct/P31','Q20'))
        report=self.run_conversion()
        self.assertEqual(report['removed_non_direct_predicate'],4)
        self.assertEqual(report['unique_edges'],5)


if __name__=='__main__':
    unittest.main()
