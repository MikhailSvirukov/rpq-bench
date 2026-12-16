"""Readable MQL labels must agree with the exported graph alphabet."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('mql_competitor_queries', TOOLS/'prepare_queries.py')
queries = importlib.util.module_from_spec(spec)
spec.loader.exec_module(queries)


class MqlQueriesTest(unittest.TestCase):
    def test_readable_labels_preserve_modes_inverses_and_triples(self):
        query = queries.parse_query('3', '<Q111> <P31>/(^<P279>|<P131>)* ?target')
        for semantic, mode in [('simple','ALL ACYCLIC'), ('trails','ALL TRAILS'),
                               ('shortest','ALL SHORTEST WALKS')]:
            text = queries.mql(query, semantic)
            self.assertIn(mode + ' ?path', text)
            self.assertIn('(:P31/((^:P279|:P131))*)', text)
            self.assertTrue(text.startswith('MATCH (Q111)=['))
            self.assertTrue(text.endswith('RETURN ?path'))
            self.assertNotIn(':R', text)
        triple=queries.pathfinder_triple(query)
        self.assertEqual(triple,'<Q111> (<P31>/((^<P279>|<P131>))*) ?target')
        self.assertNotIn('MATCH',triple)
        self.assertNotIn('LIMIT',triple)

    def test_export_and_query_types_match_and_validation_reads_them(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root/'input'
            (source/'graph').mkdir(parents=True)
            (source/'vertices.txt').write_text('<Q111> 1\n<Q222> 2\n<Q999> 3\n')
            (source/'edges.txt').write_text('<P31> 1\n<P279> 2\n')
            (source/'graph/1.mtx').write_text('%%MatrixMarket matrix coordinate pattern general\n3 3 2\n1 2\n2 1\n')
            (source/'graph/2.mtx').write_text('%%MatrixMarket matrix coordinate pattern general\n3 3 1\n1 1\n')
            (source/'format.json').write_text(json.dumps(dict(
                entity_uri_prefix='http://www.wikidata.org/entity/',
                predicate_uri_prefix='http://www.wikidata.org/prop/direct/')))
            dest = root/'quad'
            proc = subprocess.run([sys.executable, str(TOOLS/'lagraph_to_millenniumdb.py'),
                                   str(source), str(dest), '--validate'], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads((dest/'conversion.json').read_text())
            self.assertEqual(report['validation']['vertices'], 3)
            self.assertEqual(report['validation']['edges'], 3)
            self.assertEqual([report['labels'][str(i)]['type'] for i in [1,2]], ['P31','P279'])
            lines = (dest/'graph.qm').read_text().splitlines()
            self.assertEqual(lines[:3], ['Q111 :Vertex', 'Q222 :Vertex', 'Q999 :Vertex'])
            self.assertEqual(lines[-3:], ['Q111->Q222 :P31', 'Q222->Q111 :P31', 'Q111->Q111 :P279'])
            self.assertNotIn('iri:', '\n'.join(lines))
            self.assertNotIn('id:', '\n'.join(lines))
            self.assertEqual(report['compatible_with'], ['millenniumdb', 'pathfinder'])
            query = queries.parse_query('1', '<Q111> <P31>/^<P279> ?target')
            self.assertIn('(:P31/^:P279)', queries.mql(query, 'trails'))


if __name__ == '__main__':
    unittest.main()
