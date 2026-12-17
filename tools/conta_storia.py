#!/usr/bin/env python3
"""Quanti personaggi, battaglie ed eventi storici hanno gli indizi per un quiz? (dati di Wikidata, CC0)

Uso (dal proprio computer, serve Internet; solo libreria standard di Python 3.9+):
    python conta_storia.py --etichette          # PRIMA DI TUTTO: stampa il nome inglese di ogni codice Wikidata usato, per controllarli
    python conta_storia.py                      # tutte e tre le categorie
    python conta_storia.py --solo personaggi    # personaggi | battaglie | eventi
    python conta_storia.py --selftest

Le richieste vanno a QLever (https://qlever.dev, copia di Wikidata, molto piu' veloce del servizio ufficiale).
Per ogni categoria: una richiesta con l'elenco delle voci (con il numero di pagine Wikipedia: piu' pagine = piu' noto),
una per ogni indizio (data, luogo, professione...) con le voci che lo hanno, e una per ogni tipo (professione per i personaggi,
tipo di conflitto o di evento) per decidere quali indizi mostrare.
Tutto quello che scarica resta in storia-cache-conteggio.json: se una richiesta fallisce basta rilanciare, riparte da li'.
Scrive storia-conteggi.json (riassunto) e storia-grezzo.json (le voci, per estrai_storia.py).

Scelte:
  - personaggi: solo persone DEFUNTE (hanno una data di morte); gli scrittori "puri" sono esclusi (ci sono gia' in LitMyst).
    Uno che e' anche re, generale o scienziato resta: il tipo e' il primo che corrisponde nell'ordine della lista.
  - battaglie: battaglie, guerre, assedi, operazioni militari, guerre civili; l'epoca (antiche, medievali, mondiali) si ricava dalla data.
  - eventi: rivoluzioni, trattati, incoronazioni, disastri, massacri, eventi storici generici. Le battaglie sono gia' nell'altra categoria.
"""
import argparse, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

ENDPOINT = 'https://qlever.dev/api/wikidata'
UA = 'StoriaDataBuilder/0.1 (info.fc.developer@gmail.com)'
PREFISSI = ('PREFIX wd: <http://www.wikidata.org/entity/> PREFIX wdt: <http://www.wikidata.org/prop/direct/> '
            'PREFIX wikibase: <http://wikiba.se/ontology#> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> ')

# Ogni categoria:
#   classi    classi Wikidata di partenza (si prendono le istanze della classe e di tutte le sottoclassi); 'diretta' = solo istanze dirette
#   extra     condizione in piu' sulle voci (per i personaggi: deve avere una data di morte)
#   fasce     fasce di pagine Wikipedia (la piu' bassa e' la soglia)
#   tipo_prop proprieta' che dice di che tipo e' la voce (professione, oppure "istanza di")
#   tipi      nome -> classi; il tipo di una voce e' il primo che corrisponde nell'ordine; escludi_tipi non entrano nel gioco
#   indizi    nome -> percorso SPARQL (si possono usare alternative "|" e relazioni inverse "^")
#   completa  regola per "ha abbastanza indizi"
CATEGORIE = {
    'personaggi': {
        'classi': ['Q5'], 'diretta': True,
        'extra': '?x wdt:P570 ?morte .',
        'fasce': [(80, 9999), (60, 79), (45, 59), (35, 44)],
        'tipo_prop': 'wdt:P106',
        'tipi': {
            'sovrano': ['Q116', 'Q12097', 'Q2304859'],       # monarca, re, sovrano
            'condottiero': ['Q189290', 'Q47064', 'Q83460', 'Q3242115'],   # ufficiale, militare, generale, rivoluzionario
            'politico': ['Q82955', 'Q193391', 'Q372436'],    # politico, diplomatico, statista
            'religioso': ['Q2259532', 'Q250867', 'Q1234713', 'Q19546'],   # chierico, sacerdote cattolico, teologo, papa
            'scienziato': ['Q901', 'Q170790', 'Q169470', 'Q11063', 'Q593644', 'Q864503', 'Q205375'],   # scienziato, matematico, fisico, astronomo, chimico, biologo, inventore
            'filosofo': ['Q4964182'],
            'artista': ['Q483501', 'Q1028181', 'Q1281618', 'Q42973', 'Q639669', 'Q36834'],   # artista, pittore, scultore, architetto, musicista, compositore
            'esploratore': ['Q11900058'],                     # esploratore
            'scrittore': ['Q36180', 'Q49757', 'Q6625963', 'Q214917', 'Q4853732', 'Q11774202'],   # scrittore, poeta, romanziere, drammaturgo, autore per ragazzi, saggista
        },
        'escludi_tipi': ['scrittore'],
        'indizi': {'nascita': 'wdt:P569', 'luogo_nascita': 'wdt:P19', 'luogo_morte': 'wdt:P20', 'professione': 'wdt:P106',
                   'cittadinanza': 'wdt:P27', 'carica': 'wdt:P39', 'titolo': 'wdt:P97', 'conflitto': 'wdt:P607',
                   'causa_morte': 'wdt:P509', 'opera': 'wdt:P800', 'immagine': 'wdt:P18'},
        # completa: nascita, professione, paese o luogo di nascita e almeno un altro tra luogo di morte, carica, titolo, conflitto, causa, opera
        'completa': lambda f: f['nascita'] and f['professione'] and (f['cittadinanza'] or f['luogo_nascita'])
                    and any(f[n] for n in ('luogo_morte', 'carica', 'titolo', 'conflitto', 'causa_morte', 'opera')),
    },
    'battaglie': {
        'classi': ['Q178561', 'Q198', 'Q188055', 'Q645883', 'Q8465'],   # battaglia, guerra, assedio, operazione militare, guerra civile
        'fasce': [(40, 9999), (25, 39), (15, 24)],
        'tipo_prop': 'wdt:P31',
        'tipi': {'assedio': ['Q188055'], 'guerra_civile': ['Q8465'], 'battaglia': ['Q178561'], 'guerra': ['Q198'], 'operazione': ['Q645883']},
        'escludi_tipi': [],
        'indizi': {'inizio': 'wdt:P580|wdt:P585', 'fine': 'wdt:P582', 'luogo': 'wdt:P276|wdt:P131', 'paese': 'wdt:P17', 'coordinate': 'wdt:P625',
                   'partecipanti': 'wdt:P710', 'vincitore': 'wdt:P1346', 'parte_di': 'wdt:P361', 'comandanti': '^wdt:P607|^wdt:P598',
                   'immagine': 'wdt:P18'},
        # completa: una data, un luogo (o paese o coordinate) e almeno uno tra partecipanti, vincitore, parte di una guerra
        'completa': lambda f: f['inizio'] and (f['luogo'] or f['paese'] or f['coordinate']) and (f['partecipanti'] or f['vincitore'] or f['parte_di']),
    },
    'eventi': {
        'classi': ['Q10931', 'Q124734', 'Q45382', 'Q131569', 'Q625298', 'Q209715', 'Q3199915', 'Q8065', 'Q3839081', 'Q44512', 'Q12184', 'Q7944', 'Q13418847'],
        'fasce': [(40, 9999), (25, 39), (15, 24)],
        'tipo_prop': 'wdt:P31',
        'tipi': {
            'rivoluzione': ['Q10931', 'Q124734', 'Q45382'],   # rivoluzione, rivolta, colpo di stato
            'trattato': ['Q131569', 'Q625298'],               # trattato, trattato di pace
            'incoronazione': ['Q209715'],
            'disastro': ['Q8065', 'Q3839081', 'Q44512', 'Q12184', 'Q7944'],   # disastro naturale, disastro, epidemia, pandemia, terremoto
            'massacro': ['Q3199915'],
            'storico': ['Q13418847'],                         # evento storico generico
        },
        'escludi_tipi': [],
        'indizi': {'data': 'wdt:P585|wdt:P580', 'fine': 'wdt:P582', 'luogo': 'wdt:P276|wdt:P131', 'paese': 'wdt:P17', 'coordinate': 'wdt:P625',
                   'partecipanti': 'wdt:P710', 'parte_di': 'wdt:P361', 'causa': 'wdt:P828', 'conseguenza': 'wdt:P1542', 'immagine': 'wdt:P18'},
        # completa: una data, un luogo (o paese o coordinate) e almeno uno tra partecipanti, parte di, causa, conseguenza
        'completa': lambda f: f['data'] and (f['luogo'] or f['paese'] or f['coordinate']) and (f['partecipanti'] or f['parte_di'] or f['causa'] or f['conseguenza']),
    },
}


PAUSA = 4   # secondi tra una richiesta e l'altra (QLever risponde 429 se si va troppo veloci)


def sparql(q, tries=6):
    url = ENDPOINT + '?' + urllib.parse.urlencode({'query': PREFISSI + q})
    for n in range(tries):
        attesa = 15 * (n + 1)
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=300) as r:
                dati = json.load(r)['results']['bindings']
            time.sleep(PAUSA)
            return dati
        except urllib.error.HTTPError as e:
            if e.code == 429:   # troppe richieste: aspetta quanto dice il server, altrimenti sempre di piu'
                try:
                    attesa = max(attesa, int(e.headers.get('Retry-After', 0)) + 5, 60 * (n + 1))
                except ValueError:
                    attesa = max(attesa, 60 * (n + 1))
            print(f'    tentativo {n + 1} fallito ({str(e)[:100]}); riprovo tra {attesa}s', file=sys.stderr)
        except Exception as e:
            print(f'    tentativo {n + 1} fallito ({str(e)[:100]}); riprovo tra {attesa}s', file=sys.stderr)
        time.sleep(attesa)
    return None


def qid(uri):
    m = re.search(r'/([QP]\d+)$', uri or '')
    return m.group(1) if m else None


def soglia(cat):
    return min(lo for lo, _ in cat['fasce'])


def filtro(cat):
    """Parte comune: le voci della categoria con abbastanza pagine Wikipedia (e, per i personaggi, defunte)."""
    sotto = ('?x wikibase:sitelinks ?links . FILTER(?links >= %d) ' % soglia(cat)) + cat.get('extra', '')
    if cat.get('diretta'):
        return '?x wdt:P31 wd:%s . %s' % (cat['classi'][0], sotto)
    classi = ' '.join('wd:' + c for c in cat['classi'])
    # Prima i tipi (la classe e le sue sottoclassi: poche centinaia), poi le voci di quei tipi: piu' leggero di P31/P279* su tutto
    return f'VALUES ?c {{ {classi} }} ?t wdt:P279* ?c . ?x wdt:P31 ?t . {sotto}'


def query_voci(cat):
    return f'SELECT DISTINCT ?x ?links WHERE {{ {filtro(cat)} }}'


def query_proprieta(cat, percorso):
    return f'SELECT DISTINCT ?x WHERE {{ {filtro(cat)} ?x {percorso} ?v }}'


def query_tipo(cat, classi):
    k = ' '.join('wd:' + c for c in classi)
    return f"SELECT DISTINCT ?x WHERE {{ {filtro(cat)} VALUES ?k {{ {k} }} ?o wdt:P279* ?k . ?x {cat['tipo_prop']} ?o }}"


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    c.setdefault('voci', {})
    c.setdefault('prop', {})
    c.setdefault('tipo', {})
    c['_file'] = nome
    return c


def elenca(cache, nome, cat):
    if nome not in cache['voci']:
        print('  elenco delle voci ...', flush=True)
        righe = sparql(query_voci(cat))
        if righe is None:
            return None
        cache['voci'][nome] = {qid(r['x']['value']): int(r['links']['value']) for r in righe if qid(r['x']['value'])}
        salva(cache)
    return cache['voci'][nome]


def controlla_indizi(cache, nome, cat):
    """Per ogni indizio le voci che lo hanno. Restituisce {indizio: set di id} e gli indizi non riusciti."""
    fatti = cache['prop'].setdefault(nome, {})
    mancati = []
    for ind, perc in cat['indizi'].items():
        if perc not in fatti:
            print(f'  indizio {ind} ({perc}) ...', flush=True)
            righe = sparql(query_proprieta(cat, perc))
            if righe is None:
                mancati.append(ind)
                print('    SALTATO (richiesta fallita)')
                continue
            fatti[perc] = sorted({qid(r['x']['value']) for r in righe} - {None})
            salva(cache)
            time.sleep(1)
    return {ind: set(fatti.get(perc, [])) for ind, perc in cat['indizi'].items()}, mancati


def controlla_tipi(cache, nome, cat):
    """Per ogni tipo le voci che ne fanno parte. Restituisce {tipo: set di id} e i tipi non riusciti."""
    fatti = cache['tipo'].setdefault(nome, {})
    mancati = []
    for t, classi in cat['tipi'].items():
        if t not in fatti:
            print(f'  tipo {t} ...', flush=True)
            righe = sparql(query_tipo(cat, classi))
            if righe is None:
                mancati.append(t)
                print('    SALTATO (richiesta fallita)')
                continue
            fatti[t] = sorted({qid(r['x']['value']) for r in righe} - {None})
            salva(cache)
            time.sleep(1)
    return {t: set(fatti.get(t, [])) for t in cat['tipi']}, mancati


def tipo_di(i, cat, per_tipo):
    for t in cat['tipi']:      # l'ordine della lista decide
        if i in per_tipo[t]:
            return t
    return 'altro'


def riassunto(voci, ha, per_tipo, cat):
    flag = {i: {n: i in ha[n] for n in cat['indizi']} for i in voci}
    tipo = {i: tipo_di(i, cat, per_tipo) for i in voci}
    ok = {i for i in voci if cat['completa'](flag[i]) and tipo[i] not in cat['escludi_tipi']}
    esclusi = sum(1 for i in voci if tipo[i] in cat['escludi_tipi'])
    out = {'voci': len(voci), 'complete': len(ok), 'esclusi_per_tipo': esclusi,
           'per_indizio': {n: sum(1 for i in voci if i in ha[n]) for n in cat['indizi']},
           'per_tipo': {}, 'per_fascia': {}}
    for t in list(cat['tipi']) + ['altro']:
        sel = [i for i in voci if tipo[i] == t]
        out['per_tipo'][t] = {'voci': len(sel), 'complete': sum(1 for i in sel if i in ok)}
    for lo, hi in cat['fasce']:
        sel = [i for i, l in voci.items() if lo <= l <= hi]
        out['per_fascia'][f'{lo}-{hi if hi < 9999 else "oltre"}'] = {'voci': len(sel), 'complete': sum(1 for i in sel if i in ok)}
    return out, flag, tipo


def etichette():
    """Stampa il nome inglese di ogni codice usato, per controllare che siano quelli giusti."""
    codici = {}
    for nome, cat in CATEGORIE.items():
        cs = list(cat['classi']) + [c for cl in cat['tipi'].values() for c in cl]
        ps = re.findall(r'P\d+', ' '.join(cat['indizi'].values()) + ' ' + cat['tipo_prop'] + ' ' + cat.get('extra', ''))
        for c in cs + ps:
            codici.setdefault(c, set()).add(nome)
    valori = ' '.join('wd:' + c for c in sorted(codici))
    righe = sparql(f'SELECT ?q ?l WHERE {{ VALUES ?q {{ {valori} }} ?q rdfs:label ?l . FILTER(LANG(?l) = "en") }}')
    if righe is None:
        print('Richiesta non riuscita: rilancia.')
        return
    nomi = {qid(r['q']['value']): r['l']['value'] for r in righe}
    for c in sorted(codici, key=lambda x: (x[0], int(x[1:]))):
        print(f"{c:>10}  {nomi.get(c, '??? NON TROVATO'):40} {', '.join(sorted(codici[c]))}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE))
    ap.add_argument('--out', default='storia-conteggi.json')
    ap.add_argument('--grezzo', default='storia-grezzo.json')
    ap.add_argument('--cache', default='storia-cache-conteggio.json')
    ap.add_argument('--ricomincia', action='store_true', help="scarta quanto gia' scaricato per le categorie scelte (dopo aver cambiato le classi)")
    ap.add_argument('--etichette', action='store_true', help='stampa il nome inglese dei codici Wikidata usati e termina')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.etichette:
        return etichette()
    cache = nuova_cache(a.cache)
    riass = json.load(open(a.out, encoding='utf-8')) if os.path.exists(a.out) else {}
    grezzo = json.load(open(a.grezzo, encoding='utf-8')) if os.path.exists(a.grezzo) else {}
    for nome, cat in CATEGORIE.items():
        if a.solo and nome != a.solo:
            continue
        print(f'\n== {nome} ==')
        if a.ricomincia:
            for k in ('voci', 'prop', 'tipo'):
                cache[k].pop(nome, None)
        voci = elenca(cache, nome, cat)
        if voci is None:
            print('  ELENCO NON RIUSCITO: rilancia lo script')
            continue
        ha, mancati = controlla_indizi(cache, nome, cat)
        per_tipo, tipi_mancati = controlla_tipi(cache, nome, cat)
        riass[nome], flag, tipo = riassunto(voci, ha, per_tipo, cat)
        riass[nome]['indizi_mancati'] = mancati
        riass[nome]['tipi_mancati'] = tipi_mancati
        grezzo[nome] = {i: {'nome': '', 'links': l, 'tipo': tipo[i], **flag[i]} for i, l in voci.items()}
        print(f"  {riass[nome]['voci']} voci, {riass[nome]['complete']} con gli indizi completi")
    json.dump(riass, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(grezzo, open(a.grezzo, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, r in riass.items():
        print(f"\n  {nome}: {r['voci']} voci, {r['complete']} con gli indizi completi (esclusi per tipo: {r['esclusi_per_tipo']})")
        print(f"    per indizio: {r['per_indizio']}")
        print(f"    per tipo:    {r['per_tipo']}")
        print(f"    per fascia:  {r['per_fascia']}")
        if r['indizi_mancati'] or r['tipi_mancati']:
            print('    DA RIFARE (rilancia lo script): indizi', r['indizi_mancati'], 'tipi', r['tipi_mancati'])
    print(f'\nSalvati {a.out} e {a.grezzo}')


def selftest():
    ent = lambda i: {'value': 'http://www.wikidata.org/entity/' + i}
    # le query sono ben formate
    p = CATEGORIE['personaggi']
    assert soglia(p) == 35 and soglia(CATEGORIE['battaglie']) == 15
    q = query_voci(p)
    assert '?x wdt:P31 wd:Q5 .' in q and 'FILTER(?links >= 35)' in q and '?x wdt:P570 ?morte' in q, q
    b = CATEGORIE['battaglie']
    qb = query_voci(b)
    assert 'VALUES ?c { wd:Q178561' in qb and '?t wdt:P279* ?c' in qb and 'FILTER(?links >= 15)' in qb, qb
    assert query_proprieta(b, b['indizi']['comandanti']).endswith('?x ^wdt:P607|^wdt:P598 ?v }')
    qt = query_tipo(p, p['tipi']['sovrano'])
    assert 'VALUES ?k { wd:Q116 wd:Q12097' in qt and '?o wdt:P279* ?k . ?x wdt:P106 ?o' in qt, qt
    for nome, c in CATEGORIE.items():
        assert c['classi'] and c['fasce'] and c['indizi'] and c['tipi'] and set(c['escludi_tipi']) <= set(c['tipi']), nome
        assert c['completa']({n: True for n in c['indizi']}) and not c['completa']({n: False for n in c['indizi']}), nome
    # flusso completo con risposte finte: 3 personaggi
    voci_finte = {'Q1': 150, 'Q2': 70, 'Q3': 36}
    ha_finto = {'wdt:P569': {'Q1', 'Q2', 'Q3'}, 'wdt:P106': {'Q1', 'Q2', 'Q3'}, 'wdt:P27': {'Q1', 'Q2', 'Q3'}, 'wdt:P20': {'Q1', 'Q2', 'Q3'}}
    tipi_finti = {'wd:Q116': {'Q1'}, 'wd:Q36180': {'Q2'}}   # Q1 e' un re; Q2 e' solo scrittore; Q3 senza tipo

    def finto(q, tries=3):
        if q.startswith('SELECT DISTINCT ?x ?links'):
            return [{'x': ent(i), 'links': {'value': str(l)}} for i, l in voci_finte.items()]
        if 'VALUES ?k' in q:
            primo = re.search(r'VALUES \?k \{ (wd:Q\d+)', q).group(1)
            return [{'x': ent(i)} for i in tipi_finti.get(primo, set())]
        perc = re.search(r'\?x (\S+) \?v', q).group(1)
        return [{'x': ent(i)} for i in ha_finto.get(perc, set())]
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None)})
    tmp = '/tmp/storia-conta-selftest.json'
    if os.path.exists(tmp):
        os.remove(tmp)
    cache = nuova_cache(tmp)
    voci = elenca(cache, 'personaggi', p)
    assert voci == voci_finte
    ha, mancati = controlla_indizi(cache, 'personaggi', p)
    per_tipo, tm = controlla_tipi(cache, 'personaggi', p)
    assert mancati == [] and tm == []
    r, flag, tipo = riassunto(voci, ha, per_tipo, p)
    assert tipo == {'Q1': 'sovrano', 'Q2': 'scrittore', 'Q3': 'altro'}, tipo
    assert r['voci'] == 3 and r['complete'] == 2 and r['esclusi_per_tipo'] == 1, r      # Q2 escluso perche' solo scrittore
    assert r['per_tipo']['sovrano'] == {'voci': 1, 'complete': 1} and r['per_fascia']['80-oltre'] == {'voci': 1, 'complete': 1}, r
    os.remove(tmp)
    print('ok')


if __name__ == '__main__':
    main()
