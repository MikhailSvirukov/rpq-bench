"""Missing graph relations preserve nullable RPQs without on-disk zero matrices."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
DRIVER=ROOT/'build/rpq_paths_benchmark'
HEADER='%%MatrixMarket matrix coordinate pattern general\n%%GraphBLAS type bool\n'


@unittest.skipUnless(DRIVER.is_file(),'requires a built C driver')
class EmptyRelationsTest(unittest.TestCase):
    def test_nullable_nonnullable_and_mixed_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            graph=root/'graph'
            graph.mkdir()
            (graph/'7.mtx').write_text(HEADER+'3 3 1\n1 2\n')
            (root/'format.json').write_text(json.dumps(dict(graph_directory='graph',omitted_empty_label_ids=[99])))
            workload=root/'queries'
            expected={}
            for number,(ends,kind) in enumerate((('1 0','star'),('0 2','star'),
                    ('1 0','positive'),('0 2','positive'),('1 0','mixed'),('0 2','mixed'),
                    ('1 0','inverse')),1):
                q=workload/str(number)
                q.mkdir(parents=True)
                mixed=kind=='mixed'
                label=-99 if kind=='inverse' else 99
                states=2 if kind in ('mixed','positive') else 1
                final=2 if states==2 else 1
                labels=[99,7] if mixed else [label]
                (q/'meta.txt').write_text(f'{ends}\n1 1\n1 {final}\n{len(labels)} '+
                                         ' '.join(map(str,labels))+'\n')
                edge='2 2' if mixed else '1 2' if kind=='positive' else '1 1'
                (q/f'{label}.txt').write_text(HEADER+f'{states} {states} 1\n{edge}\n')
                if mixed:
                    (q/'7.txt').write_text(HEADER+'2 2 1\n1 2\n')
                expected[str(number)]='0' if kind=='positive' else '1'
            for semantic in ('all','simple','trails','shortest'):
                for verify in (False,True):
                    command=[sys.executable,str(ROOT/'scripts/rpq_paths_bench.py'),str(workload),str(graph),
                             '--build-dir',str(DRIVER.parent),'--semantics',semantic,
                             '--output',str(root/f'{semantic}-{verify}')]
                    if verify:
                        command.append('--verify')
                    result=subprocess.run(command,capture_output=True,text=True,timeout=30)
                    self.assertEqual(result.returncode,0,result.stderr)
                    rows=[line.split('\t') for line in result.stdout.splitlines()[1:]]
                    self.assertEqual({row[0]:row[2] for row in rows},expected,result.stdout)


if __name__=='__main__':
    unittest.main()
