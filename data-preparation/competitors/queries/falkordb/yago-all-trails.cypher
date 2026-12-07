1,MATCH p=(source:Vertex)-[:isMarriedTo]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/Argentina"}) RETURN DISTINCT p LIMIT 100000
2,MATCH p=(source:Vertex)-[:hasChild]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/Japan"}) RETURN DISTINCT p LIMIT 100000
3,MATCH p=(source:Vertex)-[:influences]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/Sweden"}) RETURN DISTINCT p LIMIT 100000
4,MATCH p=(source:Vertex)-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/United_States"}) RETURN DISTINCT p LIMIT 100000
5,MATCH p=(source:Vertex)-[:hasSuccessor]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/India"}) RETURN DISTINCT p LIMIT 100000
6,MATCH p=(source:Vertex)-[:hasPredecessor]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/Germany"}) RETURN DISTINCT p LIMIT 100000
7,MATCH p=(source:Vertex)-[:hasAcademicAdvisor]->()-[:livesIn]->()-[:isLocatedIn*1..]->()-[:dealsWith*1..]->(target:Vertex {iri: "http://yago-knowledge.org/resource/Netherlands"}) RETURN DISTINCT p LIMIT 100000
