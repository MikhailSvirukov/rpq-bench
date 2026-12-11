"""Read the original bounded Pokec workload from BFFV/PathFinder."""
from pathlib import Path
import re

DEFAULT_SOURCE=Path(__file__).resolve().parents[1]/'competitors/sources/pokec-pathfinder.txt'
QUERY=re.compile(r'([1-9][0-9]*),MATCH \(P([1-9][0-9]*)\)=\[ALL TRAILS \?p '
                 r':Knows\{([0-9]+),([0-9]+)\}\]=>\(\?n\) RETURN \?p LIMIT 100000;?')


def read_workload(path=DEFAULT_SOURCE):
    """Retain source IDs and inclusive bounds; no graph ID is inferred."""
    result=[]
    seen=set()
    for number,line in enumerate(Path(path).read_text().splitlines(),1):
        if not line.strip():
            continue
        match=QUERY.fullmatch(line.strip())
        if match is None:
            raise ValueError(f'{path}:{number}: expected the PathFinder Pokec bounded-trail query format')
        ident,source,low,high=map(int,match.groups())
        if ident in seen or not 1<=low<=high<=100000:
            raise ValueError(f'{path}:{number}: duplicate ID or invalid path-length bounds')
        seen.add(ident)
        result.append(dict(id=str(ident),source=str(source),lower=low,upper=high,original=line.strip()))
    if not result:
        raise ValueError(f'{path}: empty workload')
    return result


def sparql(row,label='friend'):
    """Expand R{m,n} as m mandatory steps followed by n-m optional steps.

    This is an exact regular-language conversion, including the upper bound.
    The original numeric Pokec ID is looked up in vertices.txt by the caller.
    """
    if not label or any(c.isspace() or c in '<>' for c in label):
        raise ValueError('invalid Pokec label name')
    required=[f'<{label}>']*row['lower']
    optional=[f'(<{label}>)?']*(row['upper']-row['lower'])
    return f"<{row['source']}> "+'/'.join(required+optional)+' ?target'
