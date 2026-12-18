"""Propuestas conservadoras, sin editar las menciones ni aprobar autoridades."""
import json
from collections import Counter, defaultdict
from series_import import key


def analyze(db):
    groups = defaultdict(list)
    issues = Counter()
    for bib, ordinal, tag, title, raw, publishers in db.execute('''
        SELECT m.bib,m.ordinal,m.tag,m.title,m.original,s.publishers
        FROM series_mentions m JOIN series_source s ON s.bib=m.bib
        ORDER BY m.bib,m.ordinal'''):
        original = json.loads(raw)
        pubs = tuple(sorted({key(p) for p in json.loads(publishers) if key(p)}))
        if not key(title):
            issues['missing_title'] += 1
            continue
        if not pubs:
            issues['missing_publisher'] += 1
        elif len(pubs) > 1:
            issues['multiple_publishers'] += 1
        # Preserve structured subseries, name-title headings and identifiers.
        parts = tuple((c,key(v)) for c,v in original['parts'])
        issn = tuple(sorted({key(v) for v in original['issn'] if key(v)}))
        # Keep controlled access points separate from untraced statements.
        heading = tuple((c,key(v)) for c,v in original['subfields']
                        if c not in {'v','x','0','1','5','6','8'}) if tag != '490' else ()
        scope = pubs if len(pubs)==1 else ('unresolved',bib)
        k = (scope,tag,tuple(original['indicators']),key(title),parts,issn,heading)
        groups[k].append((bib,ordinal,title))
    return groups, issues


def proposals(db):
    groups, issues = analyze(db)
    variants = []
    parents = []
    index = defaultdict(list)
    for k, occurrences in groups.items():
        scope,tag,ind,title,parts,issn,heading = k
        if len(scope)!=1 or tag!='490' or parts or issn:
            continue
        forms = Counter(t for _,_,t in occurrences)
        if len(forms)>1:
            variants.append((k,forms))
        index[(scope,ind,title)].append(k)
    # Only propose a split if the prefix independently occurs in the same context.
    for (scope,ind,title), children in index.items():
        for i in range(len(title)-1):
            if title[i:i+2] not in ('. ', ': '):
                continue
            prefix,suffix = title[:i].strip(),title[i+2:].strip()
            if prefix and suffix:
                for parent in index.get((scope,ind,prefix),[]):
                    for child in children:
                        parents.append((parent,child,suffix))
    return groups, issues, variants, parents
