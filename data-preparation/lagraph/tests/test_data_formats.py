"""Small data-level checks; no engine executables or large datasets required."""
from argparse import Namespace
import bz2
import contextlib
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(DATA))
import convert_pokec as pokec
import convert_yago as yago
import prepare_queries as queries


def mapping(path):
    return {a[1:-1]:int(b) for a,b in (line.rsplit(maxsplit=1) for line in path.read_text().splitlines())}


def colocate_maps(root):
    for name in ('vertices.txt','edges.txt'):
        (root/name).rename(root/'graph'/name)
    info=json.loads((root/'format.json').read_text())
    info.update(vertices_file='graph/vertices.txt',edges_file='graph/edges.txt')
    (root/'format.json').write_text(json.dumps(info))


def graph(root):
    vertices=mapping(root/'vertices.txt')
    labels=mapping(root/'edges.txt')
    reverse={i:v for v,i in vertices.items()}
    triples=set()
    for label,ident in labels.items():
        lines=[line for line in (root/'graph'/f'{ident}.mtx').read_text().splitlines() if not line.startswith('%')]
        n,m,count=map(int,lines[0].split())
        assert n == m == len(vertices) and count == len(lines)-1
        pairs=[tuple(map(int,line.split())) for line in lines[1:]]
        assert len(set(pairs)) == len(pairs)
        triples.update((reverse[a],label,reverse[b]) for a,b in pairs)
    return vertices,labels,triples


class FormatsTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def args(self,name,**kwargs):
        return Namespace(source=self.root/'input',output=self.root/name,work_dir=None,
                         batch_size=1,cache_mb=1,**kwargs)

    def run_pokec(self,name='pokec',profiles=True):
        args=self.args(name,nodes=self.root/'nodes' if profiles else None,
                       num_vertices=None if profiles else 5,id_base=1,label='friend')
        args.source.write_bytes(gzip.compress(b'# directed relationships\n1 2\n2 1\n1 1\n1 2\n'))
        (self.root/'nodes').write_text('1\tprofile\n2\tprofile\n10\tisolated profile\n')
        with contextlib.redirect_stderr(io.StringIO()):
            return pokec.convert(args)

    def test_pokec_exact_duplicates_isolates_loops_and_reciprocal_edges(self):
        report=self.run_pokec()
        vertices,labels,triples=graph(self.root/'pokec')
        self.assertEqual(vertices,{'1':1,'2':2,'10':3})
        self.assertEqual(labels,{'friend':1})
        self.assertEqual(triples,{('1','friend','2'),('2','friend','1'),('1','friend','1')})
        self.assertEqual((report['duplicates_removed'],report['isolated_vertices'],report['self_loops']),(1,1,1))

    def test_pokec_explicit_domain_and_unknown_profile_id(self):
        report=self.run_pokec(profiles=False)
        self.assertEqual(report['vertices'],5)
        self.assertEqual(report['isolated_vertices'],3)
        args=self.args('bad',nodes=self.root/'nodes',num_vertices=None,id_base=1,label='friend')
        args.source.write_text('1 99\n')
        with self.assertRaisesRegex(ValueError,'absent from the node catalogue'):
            pokec.convert(args)
        self.assertFalse(args.output.exists())

    def yago_fixture(self):
        return '''@base <http://yago-knowledge.org/resource/> .
@prefix y: <http://yago-knowledge.org/resource/> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
<Alice> <knows> <Bob> .
y:Bob y:knows y:Alice .
<Alice> <knows> <Alice> .
<Alice> <likes> <Bob> .
<Alice> <knows> <Bob> .
<Isolated> rdf:type <SchemaOnly> .
<OnlyLiteral> <emptyLabel> "not a vertex # Q123"@en .
<ExternalOnly> <knows> <http://example.org/Bob> .
<ReverseOnly> ^<knows> <OtherReverse> .
<ReverseTwo> <knows_r> <OtherReverseTwo> .
<ReverseThree> <%http://yago-knowledge.org/resource/knows> <OtherReverseThree> .
_:blank <knows> <BlankObject> .
<Percent%41> <knows> <PercentA> .
<A\\u006cice> <knows> <Bob> .
'''

    def test_yago_filters_before_shortening_and_isolate_registration(self):
        args=self.args('yago')
        args.source.write_bytes(bz2.compress(self.yago_fixture().encode()))
        with contextlib.redirect_stderr(io.StringIO()):
            report=yago.convert(args)
        vertices,labels,triples=graph(args.output)
        self.assertEqual(triples,{('Alice','knows','Bob'),('Bob','knows','Alice'),
            ('Alice','knows','Alice'),('Alice','likes','Bob'),('Percent%41','knows','PercentA')})
        self.assertEqual(set(labels),{'knows','likes','emptyLabel'})
        self.assertNotIn('http://example.org/Bob',vertices)
        self.assertIn('SchemaOnly',vertices)
        self.assertIn('OnlyLiteral',vertices)
        self.assertNotEqual(vertices['Percent%41'],vertices['PercentA'])
        self.assertEqual(report['removed_hash_predicate'],1)
        self.assertEqual(report['removed_explicit_reverse'],3)
        self.assertEqual(report['removed_non_resource_endpoint'],3)
        self.assertEqual(report['empty_labels'],1)
        self.assertEqual(report['duplicates_removed'],2)
        self.assertEqual(report['isolated_vertices'],len(vertices)-4)

    def test_yago_rejects_malformed_or_multiline_turtle(self):
        args=self.args('bad-yago')
        args.source.write_text('<Alice> <knows> <Bob> ;\n')
        with self.assertRaisesRegex(ValueError,'complete simple-Turtle'):
            yago.convert(args)
        self.assertFalse(args.output.exists())

    def test_query_maps_exact_namespaces_caret_and_original_numbers(self):
        args=self.args('yago')
        args.source.write_text(self.yago_fixture())
        with contextlib.redirect_stderr(io.StringIO()):
            yago.convert(args)
        colocate_maps(args.output)
        source=self.root/'queries.tsv'
        source.write_text('41,<http://yago-knowledge.org/resource/Alice> ^(<http://yago-knowledge.org/resource/knows>/<http://yago-knowledge.org/resource/likes>) ?x\n'
                          '42,?x <http://yago-knowledge.org/resource/knows> ?y\n'
                          '43,<http://example.org/Alice> <http://yago-knowledge.org/resource/knows> ?y\n'
                          '44,<http://yago-knowledge.org/resource/Alice> <http://yago-knowledge.org/resource/knows> <http://yago-knowledge.org/resource/Bob>\n')
        request=Namespace(queries=source,vertices=args.output/'graph/vertices.txt',edges=args.output/'graph/edges.txt',
                          output=self.root/'queries',local_names=True,skip_missing=True)
        summary=queries.convert(request)
        self.assertEqual(summary['ready'],1)
        self.assertEqual(summary['skipped_any_any'],1)
        self.assertEqual(summary['skipped_fixed_both'],1)
        self.assertEqual(summary['skipped_missing_mapping'],1)
        self.assertTrue((request.output/'41/meta.txt').exists())
        # Inverse of knows/likes consumes inverse likes, then inverse knows.
        tree=queries.PathParser('^(<knows>/<likes>)').parse()
        self.assertEqual(tree,('/',('label',('likes',True)),('label',('knows',True))))

    def test_competitor_exporters_validate_identical_topology_and_bad_count(self):
        self.run_pokec()
        scripts=DATA.parent/'competitors'
        for engine in ('millenniumdb','pathfinder','falkordb'):
            dest=self.root/engine
            result=subprocess.run([sys.executable,str(scripts/f'lagraph_to_{engine}.py'),
                str(self.root/'pokec'),str(dest),'--validate'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads((dest/'conversion.json').read_text())
            self.assertEqual((report['validation']['vertices'],report['validation']['edges']),(3,3))
            if engine == 'falkordb':
                self.assertEqual(report['labels']['1']['type'], 'friend')
                self.assertIn('--index Vertex:id', (dest/'IMPORT.txt').read_text())
                self.assertEqual((dest/'Vertex.csv').read_text().splitlines(),
                                 ['id:ID,iri:STRING', '1,1', '2,2', '3,10'])

        matrix=self.root/'pokec/graph/1.mtx'
        matrix.write_text(matrix.read_text().replace('3 3 3\n','3 3 99\n'))
        dest=self.root/'bad-export'
        result=subprocess.run([sys.executable,str(scripts/'lagraph_to_millenniumdb.py'),
            str(self.root/'pokec'),str(dest),'--validate'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(dest.exists())

    def test_competitor_exporters_resolve_maps_in_graph_from_metadata(self):
        self.run_pokec()
        colocate_maps(self.root/'pokec')
        # The full alphabet map may retain a zero relation whose matrix is
        # explicitly omitted. It must not turn an accidental missing file into
        # a silently empty nonzero relation.
        edges=self.root/'pokec/graph/edges.txt'
        edges.write_text(edges.read_text()+'<empty> 2\n')
        metadata=self.root/'pokec/format.json'
        info=json.loads(metadata.read_text())
        info['omitted_empty_label_ids']=[2]
        metadata.write_text(json.dumps(info))
        scripts=DATA.parent/'competitors'
        for engine in ('millenniumdb','pathfinder','falkordb'):
            dest=self.root/engine
            result=subprocess.run([sys.executable,str(scripts/f'lagraph_to_{engine}.py'),
                str(self.root/'pokec'),str(dest),'--validate'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads((dest/'conversion.json').read_text())
            self.assertEqual((report['validation']['vertices'],report['validation']['edges']),(3,3))


if __name__ == '__main__':
    unittest.main()
