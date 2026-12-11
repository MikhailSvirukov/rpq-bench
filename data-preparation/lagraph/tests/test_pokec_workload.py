"""Preserve all 330 PathFinder Pokec sources and inclusive length bounds."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LAGRAPH=Path(__file__).resolve().parents[1]
TOOLS=LAGRAPH.parent
sys.path.insert(0,str(LAGRAPH))
from pokec_workload import DEFAULT_SOURCE,read_workload


class PokecWorkloadTest(unittest.TestCase):
    def test_original_grid_and_all_native_statements(self):
        rows=read_workload()
        self.assertEqual([int(q['id']) for q in rows],list(range(1,331)))
        self.assertEqual(len({q['source'] for q in rows}),11)
        for high in range(1,31):
            group=rows[(high-1)*11:high*11]
            self.assertEqual([(q['lower'],q['upper']) for q in group],[(1,high)]*11)
            self.assertEqual([q['source'] for q in group],[q['source'] for q in rows[:11]])
        for engine in ('millenniumdb','pathfinder','falkordb'):
            modes=['trails'] if engine=='falkordb' else ['acyclic','trails','shortest']
            for mode in modes:
                extension='cypher' if engine=='falkordb' else 'mql'
                path=TOOLS/'competitors/queries'/engine/f'pokec-all-{mode}.{extension}'
                lines=path.read_text().splitlines()
                self.assertEqual(len(lines),330)
                for expected,line in zip(rows,lines):
                    ident,statement=line.split(',',1)
                    self.assertEqual(ident,expected['id'])
                    if engine == 'falkordb':
                        self.assertIn('iri: "'+expected['source']+'"',statement)
                        self.assertIn(':friend*',statement)
                    else:
                        self.assertIn('iri:"'+expected['source']+'"',statement)
                        self.assertIn(':friend{',statement)
                    self.assertTrue(statement.endswith(' LIMIT 100000'))
                    suffix=(f"*{expected['lower']}..{expected['upper']}" if engine=='falkordb'
                            else f"{{{expected['lower']},{expected['upper']}}}")
                    self.assertIn(suffix,statement)
                    if engine!='falkordb':
                        self.assertIn(dict(acyclic='ALL ACYCLIC',trails='ALL TRAILS',
                                           shortest='ALL SHORTEST WALKS')[mode],statement)

    def test_lagraph_compilation_looks_up_vertices_and_preserves_language(self):
        rows=read_workload()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            # Deliberately use IDs different from the original Pokec numbers.
            vertices={value:i+1 for i,value in enumerate(sorted({q['source'] for q in rows}))}
            (root/'vertices.txt').write_text(''.join(f'<{v}> {i}\n' for v,i in vertices.items()))
            (root/'edges.txt').write_text('<friend> 17\n')
            (root/'format.json').write_text(json.dumps(dict(entity_uri_prefix='',predicate_uri_prefix='')))
            output=root/'queries'
            result=subprocess.run([sys.executable,str(LAGRAPH/'prepare_pokec_queries.py'),
                '--vertices',str(root/'vertices.txt'),'--edges',str(root/'edges.txt'),
                '--output',str(output)],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads((output/'summary.json').read_text())['ready'],330)
            for row in rows:
                folder=output/row['id']
                meta=(folder/'meta.txt').read_text().splitlines()
                self.assertEqual(meta[0],f"{vertices[row['source']]} 0")
                self.assertEqual(meta[3],'1 17')
                finals=set(map(int,meta[2].split()[1:]))
                records=[line for line in (folder/'17.txt').read_text().splitlines() if not line.startswith('%')]
                transitions={a:b for a,b in (map(int,line.split()) for line in records[1:])}
                state=1
                for length in range(32):
                    self.assertEqual(state in finals,1<=length<=row['upper'],(row['id'],length))
                    state=transitions.get(state)


if __name__=='__main__':
    unittest.main()
