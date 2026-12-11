"""Check readable types, endpoint maps and complete-path trail restrictions."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('competitor_queries', TOOLS/'prepare_queries.py')
queries = importlib.util.module_from_spec(spec)
spec.loader.exec_module(queries)
from lagraph_io import readable_relation_type, relation_type


class FalkorQueriesTest(unittest.TestCase):
    def test_numeric_endpoint_is_looked_up_in_graph_map(self):
        query = queries.parse_query('3', '<Q111> <P31>/<P279>?/<P279>? ?target')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'vertices.txt'
            path.write_text('<Q111> 97\n<Q222> 1\n')
            queries.bind_vertex_ids([query], path, 'http://www.wikidata.org/entity/')
        text = queries.falkor_trails(query)
        self.assertIn('(source:Vertex {id: 97})', text)
        self.assertIn('-[:P31]->()-[:P279*0..2]->', text)
        self.assertNotIn('iri:', text)
        self.assertNotIn(' WHERE ', text)  # disjoint types need no extra edge check
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'vertices.txt'; path.write_text('<Q222> 1\n')
            with self.assertRaisesRegex(ValueError, 'missing query vertices'):
                queries.bind_vertex_ids([query], path, 'http://www.wikidata.org/entity/')

    def test_pokec_does_not_assume_original_ids_are_dense_ids(self):
        query = queries.parse_query('1', '<1632803> <friend> ?target')
        query.update(bounds=(1,30), bounded_label='friend')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'vertices.txt'
            path.write_text('<1632803> 42\n')
            queries.bind_vertex_ids([query], path, '')
        text = queries.falkor_trails(query)
        self.assertIn('{id: 42}', text)
        self.assertIn('[:friend*1..30]', text)
        self.assertNotIn('1632803', text)

    def test_cross_segment_edge_reuse_is_rejected(self):
        query = queries.parse_query('1', '<Q111> <P31>/<P279>*/<P31>* ?target')
        text = queries.falkor_trails(query)
        self.assertIn('single(other IN relationships(p) WHERE id(other)=id(edge))', text)
        self.assertIn('RETURN DISTINCT p', text)
        # Adjacent repeats form one native trail segment.
        text = queries.falkor_trails(queries.parse_query('2', '<Q111> <P31>/<P31>* ?t'))
        self.assertIn(':P31*1..', text)
        self.assertNotIn(' WHERE ', text)

    def test_readable_relation_names_match_exporter(self):
        for uri, name in [('http://www.wikidata.org/prop/direct/P31','P31'),
                          ('http://yago-knowledge.org/resource/livesIn','livesIn'),
                          ('friend','friend')]:
            self.assertEqual(readable_relation_type(uri), name)
        value = 'https://other.example/P31'
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            readable_relation_type(value)

    def test_general_alternatives_and_inverses_keep_dfa_filter(self):
        query = queries.parse_query('1', '?s (<P31>/<P279>|^<P31>)* <Q111>')
        self.assertIsNone(queries.falkor_chain(query))
        text = queries.falkor_trails(query)
        self.assertIn(' AS transitions ', text)
        self.assertIn('startNode(', text)
        self.assertIn('endNode(', text)
        self.assertIn('MATCH (target:Vertex {iri: ', text)
        self.assertIn(' WHERE any(finalState', text)


if __name__ == '__main__':
    unittest.main()
