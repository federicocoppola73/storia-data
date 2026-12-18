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
Le richieste pesanti (elenco delle voci) sono una per classe; indizi e tipi si controllano a blocchi di 600 voci, una richiesta per blocco.
Tutto quello che scarica resta in storia-cache-conteggio.json: se una richiesta fallisce basta rilanciare, riparte da li'.
Scrive storia-conteggi.json (riassunto) e storia-grezzo.json (le voci, per estrai_storia.py).

Scelte:
  - personaggi: solo persone DEFUNTE (hanno una data di morte); gli scrittori "puri" sono esclusi (ci sono gia' in LitMyst).
    Uno che e' anche re, generale o scienziato resta: il tipo e' il primo che corrisponde nell'ordine della lista.
  - battaglie: battaglie, guerre, assedi, operazioni militari, guerre civili; l'epoca (antiche, medievali, mondiali) si ricava dalla data.
  - eventi: rivoluzioni, trattati, incoronazioni, disastri, massacri, eventi storici generici. Le battaglie sono gia' nell'altra categoria.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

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
        'forti': ['sovrano', 'condottiero', 'esploratore', 'politico'],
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


BLOCCO = 600   # voci per richiesta
PAUSA = 4   # secondi tra una richiesta e l'altra (QLever risponde 429 se si va troppo veloci)


def sparql(q, tries=6):
    parametri = urllib.parse.urlencode({'query': PREFISSI + q})
    # le richieste lunghe (blocchi di identificativi) vanno nel corpo (POST), le corte nell'indirizzo
    url, corpo = (ENDPOINT, parametri.encode()) if len(parametri) > 3000 else (ENDPOINT + '?' + parametri, None)
    for n in range(tries):
        attesa = 15 * (n + 1)
        try:
            req = urllib.request.Request(url, data=corpo, headers={'User-Agent': UA, 'Accept': 'application/sparql-results+json'})
            with urllib.request.urlopen(req, timeout=600) as r:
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


def filtro(cat, classi=None, fascia=None):
    """Parte comune: le voci delle classi con abbastanza pagine Wikipedia (e, per i personaggi, defunte).
    Con `fascia` = (minimo, massimo) la richiesta riguarda solo quelle voci: piu' piccola e leggera."""
    classi = classi or cat['classi']
    lo, hi = fascia or (soglia(cat), 9999)
    sotto = '?x wikibase:sitelinks ?links . FILTER(?links >= %d%s) ' % (lo, f' && ?links <= {hi}' if hi < 9999 else '') + cat.get('extra', '')
    if cat.get('diretta'):
        return '?x wdt:P31 wd:%s . %s' % (classi[0], sotto)
    k = ' '.join('wd:' + c for c in classi)
    # Prima i tipi (la classe e le sue sottoclassi: poche centinaia), poi le voci di quei tipi: piu' leggero di P31/P279* su tutto
    return f'VALUES ?c {{ {k} }} ?t wdt:P279* ?c . ?x wdt:P31 ?t . {sotto}'


def query_voci(cat, classi=None, fascia=None):
    return f'SELECT DISTINCT ?x ?links WHERE {{ {filtro(cat, classi, fascia)} }}'


def query_blocco(cat, ids):
    """Una sola richiesta per un blocco di voci: quali indizi hanno e di che tipo sono (leggera: parte da identificativi noti)."""
    base = 'VALUES ?x { ' + ' '.join('wd:' + i for i in ids) + ' }'
    parti = [f'{{ ?x {perc} ?v . BIND("i:{n}" AS ?i) }}' for n, perc in cat['indizi'].items()]
    for t, classi in cat['tipi'].items():
        k = ' '.join('wd:' + c for c in classi)
        parti.append(f"{{ VALUES ?k {{ {k} }} ?x {cat['tipo_prop']} ?o . ?o wdt:P279* ?k . BIND(\"t:{t}\" AS ?i) }}")
    return f'SELECT DISTINCT ?x ?i WHERE {{ {base} ' + ' UNION '.join(parti) + ' }'


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    for k in ('voci', 'classi', 'blocchi'):
        c.setdefault(k, {})
    c['_file'] = nome
    return c


PARZIALE = False


def elenca(cache, nome, cat):
    """Elenco delle voci, a pezzi: una richiesta per classe (e, per i personaggi, per fascia di pagine Wikipedia)."""
    if nome in cache['voci']:
        return cache['voci'][nome]
    fatte = cache['classi'].setdefault(nome, {})
    mancanti = []
    pezzi = [(c, f) for c in cat['classi'] for f in (cat['fasce'] if cat.get('diretta') else [None])]
    voci = {}
    for c, f in pezzi:
        chiave = c if f is None else f'{c}@{f[0]}-{f[1]}'
        if chiave not in fatte:
            print(f'  elenco delle voci, {chiave} ...', flush=True)
            righe = sparql(query_voci(cat, [c], f))
            if righe is None:
                print('    SALTATA (richiesta fallita)')
                if not PARZIALE:
                    return None
                mancanti.append(chiave)
                continue
            fatte[chiave] = {qid(r['x']['value']): int(r['links']['value']) for r in righe if qid(r['x']['value'])}
            print(f'    {len(fatte[chiave])} voci')
            salva(cache)
        for i, l in fatte[chiave].items():
            voci[i] = max(l, voci.get(i, 0))
    if mancanti:   # modo --parziale: l'elenco c'e' ma e' incompleto, non lo si salva come finito
        print(f'  ATTENZIONE: classi non scaricate per {nome}: {", ".join(mancanti)} (rilancia senza --parziale per completarle)')
        return voci
    cache['voci'][nome] = voci
    salva(cache)
    return voci


def controlla_blocchi(cache, nome, cat, voci):
    """Indizi e tipi di tutte le voci, a blocchi. Restituisce ({indizio: ids}, {tipo: ids}, numero di blocchi non riusciti)."""
    fatti = cache['blocchi'].setdefault(nome, {})
    ids = sorted(voci)
    mancati = 0
    for n in range(0, len(ids), BLOCCO):
        blocco = ids[n:n + BLOCCO]
        chiave = hashlib.sha1(' '.join(blocco).encode()).hexdigest()[:12]
        if chiave not in fatti:
            print(f'  voci {n + 1}-{n + len(blocco)} di {len(ids)}: indizi e tipi ...', flush=True)
            righe = sparql(query_blocco(cat, blocco))
            if righe is None:
                mancati += 1
                print('    SALTATO (richiesta fallita)')
                continue
            res = {}
            for r in righe:
                if qid(r['x']['value']):
                    res.setdefault(r['i']['value'], []).append(qid(r['x']['value']))
            fatti[chiave] = res
            salva(cache)
    ha = {n: set() for n in cat['indizi']}
    per_tipo = {t: set() for t in cat['tipi']}
    for res in fatti.values():
        for k, lista in res.items():
            if k.startswith('i:') and k[2:] in ha:
                ha[k[2:]].update(lista)
            elif k.startswith('t:') and k[2:] in per_tipo:
                per_tipo[k[2:]].update(lista)
    return ha, per_tipo, mancati


def tipo_di(i, cat, per_tipo):
    # un tipo escluso (es. scrittore) vince se la persona non ha anche un ruolo "forte" (sovrano, condottiero...):
    # cosi' Shakespeare o Goethe vengono esclusi, Napoleone, Marco Polo e Gandhi restano
    forti = cat.get('forti', [])
    if any(i in per_tipo[t] for t in cat['escludi_tipi']) and not any(i in per_tipo[t] for t in forti):
        return next(t for t in cat['escludi_tipi'] if i in per_tipo[t])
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
    ap.add_argument('--endpoint', help="indirizzo di QLever da usare (default %s; alternativa: https://qlever.cs.uni-freiburg.de/api/wikidata)" % ENDPOINT)
    ap.add_argument('--out', default='storia-conteggi.json')
    ap.add_argument('--grezzo', default='storia-grezzo.json')
    ap.add_argument('--cache', default='storia-cache-conteggio.json')
    ap.add_argument('--ricomincia', action='store_true', help="scarta quanto gia' scaricato per le categorie scelte (dopo aver cambiato le classi)")
    ap.add_argument('--parziale', action='store_true', help="se una classe non si scarica (429), la salta e va avanti con le altre; il riassunto sara' parziale")
    ap.add_argument('--etichette', action='store_true', help='stampa il nome inglese dei codici Wikidata usati e termina')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.endpoint:
        globals()['ENDPOINT'] = a.endpoint
    globals()['PARZIALE'] = a.parziale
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
            for k in ('voci', 'classi', 'blocchi'):
                cache[k].pop(nome, None)
        voci = elenca(cache, nome, cat)
        if voci is None:
            print('  ELENCO NON RIUSCITO: rilancia lo script')
            continue
        ha, per_tipo, mancati = controlla_blocchi(cache, nome, cat, voci)
        if mancati:
            print(f'  {mancati} BLOCCHI NON RIUSCITI: rilancia lo script (riparte da qui) per avere il conteggio di {nome}')
            continue
        riass[nome], flag, tipo = riassunto(voci, ha, per_tipo, cat)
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
    print(f'\nSalvati {a.out} e {a.grezzo}')


def selftest():
    ent = lambda i: {'value': 'http://www.wikidata.org/entity/' + i}
    p = CATEGORIE['personaggi']
    assert soglia(p) == 35 and soglia(CATEGORIE['battaglie']) == 15
    q = query_voci(p, ['Q5'])
    assert '?x wdt:P31 wd:Q5 .' in q and 'FILTER(?links >= 35)' in q and '?x wdt:P570 ?morte' in q, q
    assert 'FILTER(?links >= 60 && ?links <= 79)' in query_voci(p, ['Q5'], (60, 79))
    b = CATEGORIE['battaglie']
    qb = query_voci(b, ['Q198'])
    assert 'VALUES ?c { wd:Q198 }' in qb and '?t wdt:P279* ?c' in qb and 'FILTER(?links >= 15)' in qb, qb
    qk = query_blocco(b, ['Q1', 'Q2'])
    assert 'VALUES ?x { wd:Q1 wd:Q2 }' in qk and '?x ^wdt:P607|^wdt:P598 ?v . BIND("i:comandanti" AS ?i)' in qk and 'BIND("t:assedio" AS ?i)' in qk, qk
    assert '?x wdt:P31 ?o . ?o wdt:P279* ?k' in qk, qk
    for nome, c in CATEGORIE.items():
        assert c['classi'] and c['fasce'] and c['indizi'] and c['tipi'] and set(c['escludi_tipi']) <= set(c['tipi']), nome
        assert c['completa']({n: True for n in c['indizi']}) and not c['completa']({n: False for n in c['indizi']}), nome
    # flusso completo con risposte finte: 3 personaggi
    voci_finte = {'Q1': 150, 'Q2': 70, 'Q3': 36}
    dati = {'i:nascita': {'Q1', 'Q2', 'Q3'}, 'i:professione': {'Q1', 'Q2', 'Q3'}, 'i:cittadinanza': {'Q1', 'Q2', 'Q3'},
            'i:luogo_morte': {'Q1', 'Q2', 'Q3'}, 't:sovrano': {'Q1'}, 't:scrittore': {'Q2'}}   # Q1 re; Q2 solo scrittore; Q3 senza tipo

    def finto(q, tries=3):
        if q.startswith('SELECT DISTINCT ?x ?links'):
            lo, hi = (int(re.search(r'>= (\d+)', q).group(1)), int((re.search(r'<= (\d+)', q) or [0, 9999])[1]))
            return [{'x': ent(i), 'links': {'value': str(l)}} for i, l in voci_finte.items() if lo <= l <= hi]
        ids = set(re.findall(r'wd:(Q\d+)', re.search(r'VALUES \?x \{([^}]*)\}', q).group(1)))
        out = []
        for k in re.findall(r'BIND\("([^"]+)" AS \?i\)', q):
            out += [{'x': ent(i), 'i': {'value': k}} for i in dati.get(k, set()) & ids]
        return out
    globals()['sparql'] = finto
    globals()['time'] = type('T', (), {'sleep': staticmethod(lambda s: None)})
    tmp = '/tmp/storia-conta-selftest.json'
    if os.path.exists(tmp):
        os.remove(tmp)
    cache = nuova_cache(tmp)
    voci = elenca(cache, 'personaggi', p)
    assert voci == voci_finte
    ha, per_tipo, mancati = controlla_blocchi(cache, 'personaggi', p, voci)
    assert mancati == [] or mancati == 0
    r, flag, tipo = riassunto(voci, ha, per_tipo, p)
    assert tipo == {'Q1': 'sovrano', 'Q2': 'scrittore', 'Q3': 'altro'}, tipo
    assert r['voci'] == 3 and r['complete'] == 2 and r['esclusi_per_tipo'] == 1, r      # Q2 escluso perche' solo scrittore
    assert r['per_tipo']['sovrano'] == {'voci': 1, 'complete': 1} and r['per_fascia']['80-oltre'] == {'voci': 1, 'complete': 1}, r
    # una seconda esecuzione usa la cache: nessuna richiesta
    globals()['sparql'] = lambda q, tries=3: 1 / 0
    cache2 = nuova_cache(tmp)
    assert elenca(cache2, 'personaggi', p) == voci_finte and controlla_blocchi(cache2, 'personaggi', p, voci)[2] == 0
    os.remove(tmp)
    print('ok')


if __name__ == '__main__':
    main()
