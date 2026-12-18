"""Sugerencias de revisión; jamás modifica los datos originales."""
import re
from collections import defaultdict
from difflib import SequenceMatcher
from series_import import key
from series_group import analyze

ABBREVIATIONS = {'col.': 'coleccion', 'colecc.': 'coleccion',
                 'bibl.': 'biblioteca', 'bibliot.': 'biblioteca',
                 'ed.': 'editorial'}
NUMBER = re.compile(r'\s*[,;]\s*(?:n(?:\.?[°o]|\.)|num\.?|numero|vol\.?|tomo)\s*(\d+[a-z]?)\s*$', re.I)

def signature(value):
    value = key(value)
    for short, long in ABBREVIATIONS.items():
        value = re.sub(r'(?<!\w)' + re.escape(short) + r'(?!\w)', long, value)
    return ' '.join(re.findall(r'\w+', value))

def number_proposal(value):
    normalized = key(value)
    match = NUMBER.search(normalized)
    if match and normalized[:match.start()].strip():
        # Normalization can change offsets; use the normalized title only as evidence.
        return normalized[:match.start()].strip(), match.group(1)
    return None

def suggest(db, threshold=0.92):
    if not 0.85 <= threshold <= 1:
        raise ValueError('Umbral fuera del intervalo permitido')
    groups, issues = analyze(db)
    buckets = defaultdict(list)
    results = []
    for group, occurrences in groups.items():
        scope, tag, ind, title, parts, issn, heading = group
        if len(scope) != 1 or tag != '490':
            continue
        sig = signature(title)
        if not sig:
            continue
        # Never compare incompatible structured headings or identifiers.
        buckets[(scope,ind,parts,issn,heading)].append((group,sig))
        numbered = number_proposal(title)
        if numbered and not parts:
            results.append(dict(kind='embedded_number', source=group,
                                proposed_title=numbered[0], number=numbered[1],
                                reason='Numeración explícita al final; revisar $v'))
    for entries in buckets.values():
        # Blocking by length; avoid comparing all catalog titles globally.
        entries.sort(key=lambda item: (len(item[1]),item[1],item[0][3]))
        for i,(left,a) in enumerate(entries):
            for j in range(i+1,len(entries)):
                right,b = entries[j]
                if 2*len(a)/(len(a)+len(b)) < threshold:
                    break
                if left == right:
                    continue
                # Numeric differences can denote distinct collections.
                if re.findall(r'\d+',a) != re.findall(r'\d+',b):
                    continue
                if a == b:
                    reason = 'Puntuación o abreviatura normalizada'
                    score = 1.0
                elif min(len(a),len(b)) >= 12:
                    score = SequenceMatcher(None,a,b,autojunk=False).ratio()
                    reason = 'Similitud ortográfica; identidad no verificada'
                else:
                    continue
                if score >= threshold:
                    results.append(dict(kind='variant',source=left,target=right,
                                        score=round(score,4),reason=reason))
    return results
