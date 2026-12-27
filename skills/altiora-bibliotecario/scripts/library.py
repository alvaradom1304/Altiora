#!/usr/bin/env python3
"""Metadata-only local retrieval. No model calls, package installs or code evaluation."""
import argparse
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                   if not unicodedata.combining(c))


def field(header, key):
    match = re.search(r'^' + re.escape(key) + r':\s*(.*?)(?=^\S|\Z)', header,
                      re.MULTILINE | re.DOTALL)
    if not match:
        return ''
    value = ' '.join(match.group(1).strip().split())
    if value.startswith(('>-', '|-', '>', '|')):
        value = value.lstrip('>|- ').strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def skill_metadata(path):
    # Only the header is needed, never the procedural body or credentials.
    with path.open(encoding='utf-8-sig') as stream:
        if stream.readline().strip() != '---':
            return None
        header = ''
        for line in stream:
            if line.strip() == '---':
                break
            header += line
            if len(header) > 16384:
                return None
        else:
            return None
    name, description = field(header, 'name'), field(header, 'description')
    if not name or not description:
        return None
    return {'kind': 'skill', 'name': name, 'description': description,
            'path': str(path.resolve())}


def linked(path):
    # Python 3.11 lacks Path.is_junction; Windows reparse points include junctions.
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0)
                                     & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def walk_error(error):
    raise error


def build(roots):
    entries, seen, recorded_roots = [], set(), []
    for root in roots:
        root = Path(os.path.abspath(root))
        if not root.is_dir():
            raise ValueError('Root not found: ' + str(root))
        if any(linked(parent) for parent in (root, *root.parents)):
            raise ValueError('Linked root is not supported: ' + str(root))
        if str(root) in recorded_roots:
            continue
        recorded_roots.append(str(root))
        for folder, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
            dirs[:] = sorted(d for d in dirs if d not in {
                '.git', 'node_modules', 'references', 'assets', '__pycache__'
            } and not linked(Path(folder) / d))
            for name in sorted(files):
                path = Path(folder) / name
                if linked(path) or str(path.resolve()) in seen:
                    continue
                item = None
                if name == 'SKILL.md':
                    item = skill_metadata(path)
                elif path.suffix == '.md' and path.parent.name == 'agents':
                    item = skill_metadata(path)
                    if item:
                        item['kind'] = 'agent-definition'
                elif path.suffix == '.toml':
                    # tomllib never executes instructions; Python 3.11+ for agent files.
                    try:
                        import tomllib
                        data = tomllib.loads(path.read_text(encoding='utf-8-sig'))
                    except (ImportError, ValueError):
                        continue
                    if isinstance(data.get('name'), str) and isinstance(data.get('description'), str):
                        item = {'kind': 'agent-definition', 'name': data['name'],
                                'description': data['description'], 'path': str(path.resolve())}
                if item:
                    entries.append(item)
                    seen.add(str(path.resolve()))
    return {'schema_version': 1, 'scope': 'local_metadata_snapshot_not_runtime_capabilities',
            'roots': recorded_roots,
            'entries': sorted(entries, key=lambda e: (e['kind'], e['name'], e['path']))}


def check(catalog):
    """Explicit metadata rescan; does not refresh files or certify runtime availability."""
    if not isinstance(catalog, dict) or catalog.get('schema_version') != 1 or not isinstance(catalog.get('entries'), list):
        return {'status': 'INVALID_CATALOG'}
    if 'roots' not in catalog:
        return {'status': 'LEGACY_REBUILD_REQUIRED'}
    roots = catalog['roots']
    if not isinstance(roots, list) or not roots or any(not isinstance(r, str) or not Path(r).is_absolute() for r in roots):
        return {'status': 'INVALID_CATALOG'}
    fields = ('kind', 'name', 'description', 'path')
    for entry in catalog['entries']:
        if (not isinstance(entry, dict) or
                any(not isinstance(entry.get(key), str) or not entry[key] for key in fields) or
                not Path(entry['path']).is_absolute()):
            return {'status': 'INVALID_CATALOG'}
    before = {e['path']: {key: e[key] for key in fields} for e in catalog['entries']}
    if len(before) != len(catalog['entries']):
        return {'status': 'INVALID_CATALOG'}
    try:
        fresh = build(roots)
    except (OSError, ValueError):
        return {'status': 'UNVERIFIED', 'reason': 'Source unavailable, unreadable or linked; no freshness claim.'}
    after = {e['path']: e for e in fresh['entries']}
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    changed = sorted(path for path in before.keys() & after.keys() if before[path] != after[path])
    return {'status': 'STALE' if added or removed or changed else 'METADATA_CURRENT',
            'entries': len(before), 'current_entries': len(after),
            'added': added, 'removed': removed, 'changed': changed,
            'scope': 'metadata_only_not_runtime_capabilities'}


ALIASES = {
    'ahorrar': 'coste costo contexto tokens economy',
    'barato': 'coste costo economy',
    'bibliotecario': 'seleccionar skills enrutar capacidades',
    'after': 'adobe after effects mcp integration',
    'seguridad': 'security seguridad',
    'excel': 'spreadsheet spreadsheets excel',
    'diapositivas': 'presentations slides',
    'animacion': 'motion animation gsap',
    'investigar': 'research investigacion',
    'web': 'web frontend nextjs',
    'redactar': 'copywriting',
    # Continuidad de personaje en video con IA (clips cortos, fotogramas, ficha).
    'clip': 'video continuity cinematic',
    'clips': 'video continuity cinematic',
    'fotograma': 'video storyboarding frames',
    'fotogramas': 'video storyboarding frames',
    'reel': 'video',
    'reels': 'video',
    'videos': 'video',
    'personaje': 'video character continuity',
    'continuidad': 'continuity video',
    # «Validar» una entrega pide revisión de calidad independiente.
    'validar': 'qa quality review',
}

# Terms that mark a request as audiovisual. Used only to resolve ambiguous words.
VISUAL_TERMS = {'video', 'videos', 'clip', 'clips', 'fotograma', 'fotogramas', 'reel', 'reels',
                'escena', 'escenas', 'personaje', 'rodaje', 'cinematic', 'storyboarding',
                'vestuario'}

# «Validar» means delivery QA only next to something delivered; validating demand,
# prices or an idea is research.
RESEARCH_TERMS = {'usuario', 'usuarios', 'cliente', 'clientes', 'compra'}
DELIVERY_TERMS = VISUAL_TERMS | {'entrega', 'entregable', 'recorrido', 'render', 'prototipo'}

# Function words are not evidence of a pertinent capability. Without filtering,
# a generic request such as "quiero que me ayudes con esto" ranks unrelated
# descriptions merely because they contain "que" or "para".
STOP_WORDS = set('''a al algo ante como con de del el ella ello en entre es esa ese
esto esta este favor hay la las lo los me mi mis no o para pero por porque que
quiero se sin solo su sus te tengo tu un una unas uno unos y ayudes ayuda
the a an and are as at be by can could for from have help i in is it me my of
on or please that the their this to use want we with you your'''.split())


def indexed_terms(value):
    identifiers = set(re.findall(r'[\w-]+', normalize(value)))
    return identifiers | {part for token in identifiers
                          for part in re.split(r'[-_]+', token) if part}


def find(catalog, query, limit=5):
    text = normalize(query)
    query_identifiers = set(re.findall(r'[\w-]+', text))
    # Preserve explicit finance intent in Spanish rather than relying on generic words.
    if re.search(r'\b(?:flujos?|flow)\s+de\s+(?:caja|efectivo)\b', text):
        query_identifiers.add('cash-flow-analysis')
    # A Google business listing is local SEO; otherwise «google» only matches cloud skills.
    if re.search(r'\b(?:perfil|ficha)\s+de\s+google\b(?!\s+(?:flow|ads|cloud|analytics|sheets)\b)', text):
        query_identifiers.add('local-seo')
    # An ad explicitly made in Flow is visual even without the word video. Up to five words
    # may sit in between («anuncio para Instagram con Flow»), within the same clause;
    # «flow de caja», «flow de compra» or a checkout keep their own meaning.
    ad_in_flow = re.search(r'\b(?:anuncios?|publicidad|spots?)'
                           r'(?:\s+(?!(?:y|e|o|u|ni|checkout|pagos?|cobros?)\b)[\w-]+){0,5}?'
                           r'\s+(?:en|con|usando)\s+(?:google\s+)?flow\b'
                           r'(?!\s+(?:mensual\s+)?(?:de\s+)?(?:caja|efectivo|compras?|pagos?|cobros?|ventas?'
                           r'|trabajo|registro|conversion(?:es)?|usuarios?|checkout|financiero|operativo)\b)', text)
    if ad_in_flow:
        query_identifiers.add('ai-video-direction')
    words = query_identifiers - STOP_WORDS
    if ad_in_flow:
        words.add('video')
    # Flow (video tool) and local (filming location) are ambiguous by themselves.
    # «caja» alone is not finance: it is also a product box.
    if words & VISUAL_TERMS:
        if re.search(r'\b(?:user|checkout)\s+flow\b', text):
            query_identifiers.add('user-flow')
        if not words & {'cash', 'finanzas', 'financiero', 'liquidez', 'cash-flow-analysis'}:
            words.discard('flow')
        # «Google Flow» names the video tool; any other mention of Google is a listing signal.
        local_intent = (words & {'seo', 'posicionamiento', 'busqueda', 'busquedas', 'maps', 'local-seo'}
                        or re.search(r'\bnegocios?\s+local', text)
                        or re.search(r'\bgoogle\b(?!\s+flow\b)', text))
        if not local_intent:
            words.discard('local')
    else:
        # «Continuidad» also means business continuity; expand it only for visual work.
        words.discard('continuidad')
    expanded = set(words)
    for word in words:
        if word == 'validar' and (words & RESEARCH_TERMS or not words & DELIVERY_TERMS):
            continue
        expanded.update(ALIASES.get(word, '').split())
    ranked = []
    for entry in catalog['entries']:
        name = normalize(entry['name'])
        name_terms = indexed_terms(entry['name'])
        description_terms = indexed_terms(entry['description'])
        score = sum((4 if word in name_terms else 1 if word in description_terms else 0)
                    for word in expanded if len(word) > 2)
        if name in query_identifiers:
            score += 20
        if score:
            ranked.append((score, entry))
    return [dict(entry, retrieval_score=score) for score, entry in
            sorted(ranked, key=lambda x: (-x[0], x[1]['name'], x[1]['path']))[:limit]]


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('build')
    create.add_argument('--root', action='append', required=True)
    create.add_argument('--output', required=True)
    for name in ('find', 'check'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--catalog', required=True)
        if name == 'find':
            cmd.add_argument('query')
            cmd.add_argument('--limit', type=int, default=5, choices=range(1, 11))
    args = parser.parse_args()
    if args.command == 'build':
        catalog = build(args.root)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(catalog, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        result = {'status': 'BUILT', 'entries': len(catalog['entries']), 'output': str(output.resolve())}
    else:
        try:
            catalog = json.loads(Path(args.catalog).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            if args.command != 'check':
                raise
            print(json.dumps({'status': 'INVALID_CATALOG'}))
            return 1
        if args.command == 'find':
            result = {'status': 'CANDIDATES_ONLY', 'candidates': find(catalog, args.query, args.limit)}
        else:
            result = check(catalog)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if args.command == 'check' and result['status'] != 'METADATA_CURRENT' else 0


if __name__ == '__main__':
    sys.exit(main())
