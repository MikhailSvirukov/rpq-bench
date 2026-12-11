#!/usr/bin/env python3
"""Convert YAGO2s Full/Simple Turtle or N-Triples to a LAGraph graph.

One complete triple per line; @base/@prefix directives are supported. General
multiline Turtle, collections, comma and semicolon abbreviations are rejected.
Use Full Turtle for all seven YAGO RPQs: Simple Turtle omits the metafacts
carrying hasPredecessor/hasSuccessor. Named fact IDs in the YAGO namespace are
preserved as vertices; fact-ID comment lines are ignored, not converted to edges.
"""
import re
from urllib.parse import urljoin
from graph_store import GraphStore, open_text, options, cli
from convert_wikidata import iri_value

RESOURCE = 'http://yago-knowledge.org/resource/'
PREFIX = re.compile(r'^(?:@prefix|PREFIX)\s+([A-Za-z_][A-Za-z0-9_.-]*|):\s*<([^>]*)>\s*\.?\s*$')
BASE = re.compile(r'^(?:@base|BASE)\s*<([^>]*)>\s*\.?\s*$')
IRI = r'<(?:[^<>"{}|`\\\x00-\x20]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*>'
PNAME = r'(?:[A-Za-z_][A-Za-z0-9_.-]*|):[^\s<>";,)]+?'
BNODE = r'_:[A-Za-z0-9_][^\s]*'
NAME = '(?:'+IRI+'|'+PNAME+')'
LITERAL = r'"(?:[^"\\\r\n]|\\[tbnrf"\x27\\]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*"(?:@[A-Za-z]+(?:-[A-Za-z0-9]+)*|\^\^'+NAME+r')?'
TRIPLE = re.compile(r'^\s*(?P<s>'+NAME+'|'+BNODE+r')\s+(?P<p>[\^%]?'+NAME+r'|a)\s+(?P<o>'+NAME+'|'+BNODE+'|'+LITERAL+r')\s*\.\s*(?:#.*)?$')
REVERSE = re.compile(r'(?:.+_(?:r|rev|reverse|bar)|(?:rev|reverse|bar)_.+)\Z')


def expand(token, base, prefixes):
    if token.startswith(('"','_:')):
        return None
    if token.startswith('<'):
        value = iri_value(token)
        if value.startswith(('^','%')):
            return value
        # Do not normalize absolute IRIs or decode percent escapes.
        return value if re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:',value) else urljoin(base,value)
    if token == 'a':
        return 'http://www.w3.org/1999/02/22-rdf-syntax-ns#type'
    prefix,local = token.split(':',1)
    if prefix not in prefixes:
        raise ValueError(f'unknown Turtle prefix {prefix!r}')
    if '\\' in local:
        raise ValueError('escaped prefixed local names are not supported; use a full IRI')
    return prefixes[prefix]+local


def triples(path):
    base, prefixes = RESOURCE, {}
    with open_text(path) as stream:
        for number, line in enumerate(stream,1):
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            try:
                match = PREFIX.fullmatch(line.strip())
                if match:
                    prefixes[match[1]] = expand('<'+match[2]+'>',base,prefixes)
                    continue
                match = BASE.fullmatch(line.strip())
                if match:
                    base = expand('<'+match[1]+'>',base,prefixes)
                    continue
                match = TRIPLE.fullmatch(line.rstrip('\r\n'))
                if match is None:
                    raise ValueError('expected one complete YAGO Turtle/N-Triples triple')
                predicate = match['p']
                inverse = predicate.startswith(('^','%'))
                if inverse:
                    predicate = predicate[1:]
                yield (expand(match['s'],base,prefixes),expand(predicate,base,prefixes),
                       expand(match['o'],base,prefixes),inverse)
            except ValueError as error:
                raise ValueError(f'{path}:{number}: {error}') from error


def resource(iri):
    if iri is None or not iri.startswith(RESOURCE) or len(iri) == len(RESOURCE) or '#' in iri:
        return None
    return iri[len(RESOURCE):]


def convert(args):
    store = GraphStore(args.output,args.work_dir,args.batch_size,args.cache_mb)
    try:
        for source,predicate,target,inverse in triples(args.source):
            a,b = resource(source),resource(target)
            store.vertex(a)
            store.vertex(b)
            label = resource(predicate)
            local = predicate.rsplit('/',1)[-1]
            store.stats['input_triples'] += 1
            if '#' in predicate:
                store.stats['removed_hash_predicate'] += 1
            elif inverse or predicate.startswith(('^','%')) or local.startswith(('^','%')) or REVERSE.fullmatch(local):
                store.stats['removed_explicit_reverse'] += 1
            elif label is None:
                store.stats['removed_non_resource_predicate'] += 1
            else:
                store.label(label)
                if a is None or b is None:
                    store.stats['removed_non_resource_endpoint'] += 1
                else:
                    store.edge(label,a,b)
            store.tick()
        return store.finish(entity_prefix=RESOURCE,predicate_prefix=RESOURCE,
            metadata=dict(source=str(args.source.resolve()),format='YAGO2s Full/Simple Turtle / N-Triples',
                filters=dict(vertices='YAGO resource IRIs registered before edge filtering',
                    edges='resource--forward resource predicate-->resource',
                    duplicate_key=['source','predicate','target'],self_loops='retained',
                    reciprocal_edges='retained',redirects='not merged',percent_encoding='not decoded')))
    finally:
        store.close()


if __name__ == '__main__':
    cli(options(__doc__),convert)
