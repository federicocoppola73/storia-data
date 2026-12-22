#!/usr/bin/env python3
"""Fase 2 dei dati di storia: per le voci con gli indizi completi scarica i valori veri e i nomi in 5 lingue (Wikidata via QLever, CC0).

Prima si lancia conta_storia.py (produce storia-grezzo.json: elenco delle voci, tipo e indizi). Poi, dalla stessa cartella:
    python estrai_storia.py                    # tutte le categorie
    python estrai_storia.py --solo battaglie   # personaggi | battaglie | eventi
    python estrai_storia.py --max 3000         # al massimo 3000 voci per categoria (le piu' note)
    python estrai_storia.py --selftest

Le date si salvano con la loro PRECISIONE: {"y": anno, "p": precisione, "m": mese, "d": giorno, "c": 1 se "circa"}.
  y negativo = avanti Cristo (-480 = 480 a.C.); p: 11 = giorno, 10 = mese, 9 = anno, 8 = decennio, 7 = secolo, 6 = millennio.
  m e d ci sono solo se la precisione li comprende. Per i secoli e i decenni "y" e' l'anno che Wikidata registra: l'app deve scrivere
  "V secolo a.C." o "anni 1450", non l'anno. Il campo "cr" vale 1 se la data principale (nascita / inizio / data) e' precisa almeno
  all'anno: solo quelle voci vanno nei giochi di ordinamento cronologico.
Tutto quello che scarica resta in storia-cache.json: se una richiesta fallisce basta rilanciare, riparte da li'. Scrive storia-dati.json.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.parse

import conta_storia as C
from conta_storia import CATEGORIE, qid

LINGUE = ['en', 'it', 'es', 'fr', 'de']
IN_LINGUE = 'FILTER(LANG(?l) IN (' + ', '.join(f'"{l}"' for l in LINGUE) + '))'
PREFISSI_EXTRA = ('PREFIX p: <http://www.wikidata.org/prop/> PREFIX psv: <http://www.wikidata.org/prop/statement/value/> '
                  'PREFIX pq: <http://www.wikidata.org/prop/qualifier/> ')
BLOCCO = 800        # voci per richiesta
MIN_BLOCCO = 100    # sotto questa misura un blocco che fallisce non si divide piu'
LIMITI = {'personaggi': 4500, 'battaglie': 2500, 'eventi': 2200}   # voci per categoria se non dai --max
PAUSA = 0          # secondi di attesa dopo ogni richiesta riuscita (--pausa), per non farsi bloccare con 429
# Indizi secondari che QLever fa fatica a servire (429 continui): per ora non si scaricano (--con-secondari per rimetterli).
SECONDARI = {'personaggi': ['carica'], 'battaglie': ['vincitore']}
MAX_ENTITA = 8      # al massimo tanti valori per indizio (partecipanti, comandanti...)
CIRCA = 'Q5727902'  # "circa" nella qualifica "circostanza" (P1480)

# Indizi che sono date: proprieta' da provare in ordine (la prima che c'e' vince).
DATE = {'nascita': ['P569'], 'morte': ['P570'], 'inizio': ['P580', 'P585'], 'fine': ['P582'], 'data': ['P585', 'P580']}
EXTRA = {'personaggi': {'morte': None}}      # date da scaricare anche se non sono tra gli indizi del conteggio
DATA_PRINCIPALE = {'personaggi': 'nascita', 'battaglie': 'inizio', 'eventi': 'data'}


def genere(ind):
    if ind in DATE:
        return 'data'
    return {'coordinate': 'punto', 'immagine': 'file'}.get(ind, 'entita')


def leggi_data(v, pr, circa=False):
    """Data di Wikidata + precisione -> {"y","p","m","d","c"} (None se inutilizzabile)."""
    m = re.match(r'^([+-]?)(\d+)-(\d\d)-(\d\d)', v or '')
    try:
        pr = int(float(pr))
    except (TypeError, ValueError):
        return None
    if not m or not 6 <= pr <= 11:
        return None
    y = int(m.group(2)) * (-1 if m.group(1) == '-' else 1)
    mese, giorno = int(m.group(3)), int(m.group(4))
    if pr >= 10 and mese == 0:
        pr = 9
    if pr >= 11 and giorno == 0:
        pr = 10
    d = {'y': y, 'p': pr}
    if pr >= 10:
        d['m'] = mese
    if pr >= 11:
        d['d'] = giorno
    if circa:
        d['c'] = 1
    return d


def leggi(tipo, raw):
    if tipo == 'punto':
        m = re.match(r'^Point\(\s*(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s*\)$', raw or '', re.I)
        return [round(float(m.group(2)), 3), round(float(m.group(1)), 3)] if m else None   # [latitudine, longitudine]
    if tipo == 'file':    # indirizzo di Wikimedia Commons -> solo il nome del file
        nome = urllib.parse.unquote((raw or '').rsplit('/', 1)[-1]).strip()
        return nome or None
    return None


def salva(cache):
    json.dump(cache, open(cache['_file'], 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


def nuova_cache(nome):
    c = json.load(open(nome, encoding='utf-8')) if os.path.exists(nome) else {}
    c.setdefault('q', {})
    c['_file'] = nome
    return c


def esegui(cache, chiave, query, campi, tries=6):
    """Una richiesta (o il suo risultato gia' in cache): righe come liste di valori nell'ordine di `campi`. None se fallisce."""
    if chiave not in cache['q']:
        print(f'  {chiave} ...', flush=True)
        righe = C.sparql(query, tries)
        if righe is None:
            print('    SALTATA (richiesta fallita; rilancia lo script)')
            return None
        cache['q'][chiave] = [[r.get(c, {}).get('value') for c in campi] for r in righe]
        print(f'    {len(cache["q"][chiave])} righe')
        salva(cache)
        if PAUSA:
            time.sleep(PAUSA)
    return cache['q'][chiave]


def a_blocchi(cache, chiave, query, campi, ids):
    """Come esegui(), ma `query` contiene %BASE%: la si spezza in blocchi di identificativi (VALUES ?x)."""
    if chiave in cache['q']:
        return cache['q'][chiave]
    viste, righe, parziali = set(), [], []
    # Un blocco che continua a fallire (429 o troppo pesante) si dimezza e si riprova, fino a MIN_BLOCCO identificativi.
    lavoro = [ids[i:i + BLOCCO] for i in range(0, len(ids), BLOCCO)]
    while lavoro:
        pezzo = lavoro.pop(0)
        blocco = 'VALUES ?x { ' + ' '.join('wd:' + q for q in pezzo) + ' }'
        k = f'{chiave}#{hashlib.sha1(blocco.encode()).hexdigest()[:10]}'
        divisibile = len(pezzo) > MIN_BLOCCO
        parte = esegui(cache, k, query.replace('%BASE%', blocco), campi, 3 if divisibile else 6)
        if parte is None:
            if not divisibile:
                return None
            meta = len(pezzo) // 2
            print(f'    blocco di {len(pezzo)} voci diviso in {meta} + {len(pezzo) - meta}', flush=True)
            lavoro[:0] = [pezzo[:meta], pezzo[meta:]]
            continue
        parziali.append(k)
        for r in parte:
            if tuple(r) not in viste:
                viste.add(tuple(r))
                righe.append(r)
    cache['q'][chiave] = righe
    for k in parziali:
        cache['q'].pop(k, None)
    salva(cache)
    return righe


def aggiungi_nomi(et, q, testo, lingua):
    if q and testo and lingua in LINGUE:
        et.setdefault(q, {})[lingua] = testo


def scegli(voci, cat, massimo, senza=()):
    """Le voci complete piu' note. Gli indizi in `senza` non si scaricano: contano come assenti."""
    spenti = {n: False for n in senza}
    ok = [(i, v) for i, v in voci.items() if cat['completa']({**v, **spenti}) and v.get('tipo') not in cat['escludi_tipi']]
    ok.sort(key=lambda t: -t[1]['links'])
    return ok[:massimo] if massimo else ok


def scarica(cache, nome, cat, ids, senza=()):
    """Valori di tutti gli indizi e nomi delle voci. Restituisce (valori, nomi_voci, nomi_entita) oppure None se manca qualcosa."""
    indizi = {n: p for n, p in cat['indizi'].items() if n not in senza}
    for ind in EXTRA.get(nome, {}):
        indizi.setdefault(ind, None)
    valori, et_voci, et_ent = {}, {}, {}
    righe = a_blocchi(cache, f'{nome}:nomi', f'SELECT ?x ?l (LANG(?l) AS ?lang) WHERE {{ %BASE% ?x rdfs:label ?l {IN_LINGUE} }}', ['x', 'l', 'lang'], ids)
    if righe is None:
        return None
    for x, l, lang in righe:
        aggiungi_nomi(et_voci, qid(x), l, lang)
    for ind, perc in indizi.items():
        g = genere(ind)
        dest = valori.setdefault(ind, {})
        if g == 'data':
            for n, prop in enumerate(DATE[ind]):
                q = (f'{PREFISSI_EXTRA}SELECT ?x ?v ?pr ?c WHERE {{ %BASE% ?x p:{prop} ?s . ?s a wikibase:BestRank ; psv:{prop} ?n . '
                     f'?n wikibase:timeValue ?v ; wikibase:timePrecision ?pr . OPTIONAL {{ ?s pq:P1480 ?c }} }}')
                righe = a_blocchi(cache, f'{nome}:{ind}:{prop}', q, ['x', 'v', 'pr', 'c'], ids)
                if righe is None:
                    return None
                for x, v, pr, c in righe:
                    d = leggi_data(v, pr, qid(c) == CIRCA)
                    if d and qid(x):
                        dest.setdefault(qid(x), []).append((n, -d['p'], d))     # prima la proprieta' preferita, poi la piu' precisa
        elif g in ('punto', 'file'):
            prop = 'P625' if g == 'punto' else 'P18'
            righe = a_blocchi(cache, f'{nome}:{prop}', f'SELECT ?x ?v WHERE {{ %BASE% ?x wdt:{prop} ?v }}', ['x', 'v'], ids)
            if righe is None:
                return None
            for x, v in righe:
                val = leggi(g, v)
                if val is not None and qid(x):
                    dest.setdefault(qid(x), []).append(val)
        else:   # entita': in una sola richiesta il valore e i suoi nomi nelle 5 lingue
            q = f'SELECT ?x ?e ?l (LANG(?l) AS ?lang) WHERE {{ %BASE% ?x {perc} ?e . OPTIONAL {{ ?e rdfs:label ?l {IN_LINGUE} }} }}'
            righe = a_blocchi(cache, f'{nome}:{perc}', q, ['x', 'e', 'l', 'lang'], ids)
            if righe is None:
                return None
            for x, e, l, lang in righe:
                if qid(x) and qid(e):
                    if qid(e) not in dest.setdefault(qid(x), []):
                        dest[qid(x)].append(qid(e))
                    aggiungi_nomi(et_ent, qid(e), l, lang)
    return valori, et_voci, et_ent


def costruisci(valori, et_voci, scelte, cat, nome):
    """Voci pulite: nome, notorieta', tipo, valori letti. Scarta quelle senza nome inglese, non piu' complete o con date impossibili."""
    out, scartate = [], 0
    for i, v in scelte:
        vals = {}
        for ind, per_voce in valori.items():
            letti = per_voce.get(i)
            if not letti:
                continue
            g = genere(ind)
            if g == 'data':
                vals[ind] = sorted(letti, key=lambda t: t[:2])[0][2]
            elif g == 'entita':
                vals[ind] = letti[:MAX_ENTITA]
            else:
                vals[ind] = letti[0]
        completo = {n: bool(vals.get(n)) for n in cat['indizi']}
        nomi = et_voci.get(i, {})
        if 'en' not in nomi or not cat['completa'](completo):
            continue
        # date impossibili (errori di Wikidata): la voce non si usa
        n, m = vals.get('nascita'), vals.get('morte')
        if n and m and (n['y'] > m['y'] or (n['p'] >= 9 and m['p'] >= 9 and m['y'] - n['y'] > 125)):
            scartate += 1
            continue
        if vals.get('fine') and vals.get('inizio') and vals['fine']['y'] < vals['inizio']['y']:
            del vals['fine']
        principale = vals.get(DATA_PRINCIPALE[nome])
        out.append({'i': i, 'l': v['links'], 't': v.get('tipo', 'altro'), 'n': nomi, 'v': vals, 'cr': 1 if principale and principale['p'] >= 9 else 0})
    return out, scartate


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--solo', choices=list(CATEGORIE))
    ap.add_argument('--grezzo', default='storia-grezzo.json')
    ap.add_argument('--cache', default='storia-cache.json')
    ap.add_argument('--out', default='storia-dati.json')
    ap.add_argument('--max', type=int, default=0, help="al massimo N voci per categoria (le piu' note); 0 = limiti predefiniti (4500/2500/2200)")
    ap.add_argument('--ricomincia', action='store_true', help="scarta quanto gia' scaricato per le categorie scelte (dopo aver rifatto il conteggio)")
    ap.add_argument('--endpoint', help='indirizzo di QLever da usare')
    ap.add_argument('--pausa', type=int, default=0, help='secondi di attesa dopo ogni richiesta riuscita (es. 20 se QLever risponde 429)')
    ap.add_argument('--con-secondari', action='store_true', help='scarica anche gli indizi secondari (carica dei personaggi, vincitore delle battaglie)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    global PAUSA
    PAUSA = a.pausa
    if a.selftest:
        return selftest()
    if a.endpoint:
        C.ENDPOINT = a.endpoint
    grezzo = json.load(open(a.grezzo, encoding='utf-8'))
    cache = nuova_cache(a.cache)
    risultato, et_ent, riepilogo = {}, {}, {}
    for nome, cat in CATEGORIE.items():
        if (a.solo and nome != a.solo) or nome not in grezzo:
            continue
        if a.ricomincia:
            for chiave in [k for k in cache['q'] if k.startswith(nome + ':')]:
                del cache['q'][chiave]
        senza = () if a.con_secondari else SECONDARI.get(nome, ())
        scelte = scegli(grezzo[nome], cat, a.max or LIMITI.get(nome, 0), senza)
        print(f'\n== {nome}: {len(scelte)} voci complete ==')
        res = scarica(cache, nome, cat, [i for i, _ in scelte], senza)
        if res is None:
            print('  CATEGORIA NON COMPLETATA: rilancia lo script')
            continue
        valori, et_voci, ent = res
        for q, n in ent.items():
            et_ent.setdefault(q, {}).update(n)
        voci, scartate = costruisci(valori, et_voci, scelte, cat, nome)
        risultato[nome] = voci
        riepilogo[nome] = {'voci': len(voci), 'ordinabili': sum(v['cr'] for v in voci), 'scartate_date_impossibili': scartate}
        print(f"  {len(voci)} voci pronte, {riepilogo[nome]['ordinabili']} con la data principale precisa (per l'ordinamento cronologico), {scartate} scartate per date impossibili")
    riferiti = {q for voci in risultato.values() for v in voci for ind, val in v['v'].items() if genere(ind) == 'entita' for q in val}
    entita = {q: {'n': et_ent[q]} for q in riferiti if q in et_ent}
    if os.path.exists(a.out):   # con --solo si aggiorna soltanto cio' che e' stato rifatto, il resto resta com'era
        prima = json.load(open(a.out, encoding='utf-8'))
        risultato = {**prima['voci'], **risultato}
        entita = {**prima['entita'], **entita}
    json.dump({'creato': time.strftime('%Y-%m-%d'), 'fonte': 'Wikidata (CC0 1.0), https://www.wikidata.org', 'voci': risultato, 'entita': entita},
              open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('\nRIASSUNTO')
    for nome, r in riepilogo.items():
        print(f'  {nome}: {r}')
    print(f'  {len(entita)} luoghi, persone, professioni e paesi collegati')
    print(f'Salvato {a.out}')


def selftest():
    assert leggi_data('1452-04-15T00:00:00Z', 11) == {'y': 1452, 'p': 11, 'm': 4, 'd': 15}
    assert leggi_data('-0480-01-01T00:00:00Z', 9, True) == {'y': -480, 'p': 9, 'c': 1}
    assert leggi_data('+1400-00-00T00:00:00Z', '7') == {'y': 1400, 'p': 7}
    assert leggi_data('1500-00-00T00:00:00Z', 10) == {'y': 1500, 'p': 9} or leggi_data('1500-00-00T00:00:00Z', 10)['p'] == 9
    assert leggi_data('boh', 9) is None and leggi_data('1500-01-01T00:00:00Z', 3) is None
    assert leggi('punto', 'POINT(11.254167 43.771389)') == [43.771, 11.254] and leggi('punto', 'boh') is None
    assert leggi('file', 'http://commons.wikimedia.org/wiki/Special:FilePath/Battle%20of%20Marathon.jpg') == 'Battle of Marathon.jpg'
    ent = lambda i: {'value': 'http://www.wikidata.org/entity/' + i}
    val = lambda s: {'value': s}
    # Giro completo con QLever finto: due battaglie, una completa (Maratona) e una senza data.
    DATE_D = {'P580': [('Q10', '-0490-09-12T00:00:00Z', '11', None)], 'P585': []}
    ENT = {'wdt:P276|wdt:P131': [('Q10', 'Q100', 'Marathon', 'en'), ('Q10', 'Q100', 'Maratona', 'it'), ('Q11', 'Q101', 'Roma', 'it')],
           'wdt:P710': [('Q10', 'Q200', 'Athens', 'en'), ('Q10', 'Q201', 'Persia', 'en')]}
    NOMI = [('Q10', 'Battle of Marathon', 'en'), ('Q10', 'Battaglia di Maratona', 'it'), ('Q11', 'Some siege', 'en')]

    def finto(q, tries=3):
        ids = set(re.findall(r'wd:(Q\d+)', re.search(r'VALUES \?x \{([^}]*)\}', q).group(1)))
        if 'wikibase:timeValue' in q:
            prop = re.search(r'p:(P\d+) \?s', q).group(1)
            return [{'x': ent(x), 'v': val(v), 'pr': val(pr)} for x, v, pr, c in DATE_D.get(prop, []) if x in ids]
        if 'OPTIONAL { ?e rdfs:label' in q:
            perc = re.search(r'\?x ([^ ?]\S*) \?e', q).group(1)
            return [{'x': ent(x), 'e': ent(e), 'l': val(l), 'lang': val(lang)} for x, e, l, lang in ENT.get(perc, []) if x in ids]
        if 'wdt:P625' in q or 'wdt:P18' in q:
            return []
        return [{'x': ent(x), 'l': val(l), 'lang': val(lang)} for x, l, lang in NOMI if x in ids]
    C.sparql = finto
    C.time = type('T', (), {'sleep': staticmethod(lambda s: None), 'strftime': staticmethod(time.strftime)})
    cat = CATEGORIE['battaglie']
    grezzo = {'Q10': {'links': 90, 'tipo': 'battaglia', **{n: True for n in cat['indizi']}},
              'Q11': {'links': 50, 'tipo': 'assedio', **{n: False for n in cat['indizi']}}}
    grezzo['Q11']['luogo'] = True    # il conteggio lo dava per completo? No: manca la data -> non e' scelto
    scelte = scegli(grezzo, cat, 0)
    assert [i for i, _ in scelte] == ['Q10'], scelte
    tmp = '/tmp/storia-estrai-selftest.json'
    if os.path.exists(tmp):
        os.remove(tmp)
    cache = nuova_cache(tmp)
    valori, et_voci, et_ent = scarica(cache, 'battaglie', cat, ['Q10', 'Q11'])
    voci, scartate = costruisci(valori, et_voci, scegli({**grezzo, 'Q11': grezzo['Q11']}, cat, 0), cat, 'battaglie')
    assert len(voci) == 1 and scartate == 0, voci
    v = voci[0]
    assert v['i'] == 'Q10' and v['t'] == 'battaglia' and v['cr'] == 1 and v['n']['it'] == 'Battaglia di Maratona', v
    assert v['v']['inizio'] == {'y': -490, 'p': 11, 'm': 9, 'd': 12} and v['v']['partecipanti'] == ['Q200', 'Q201'] and v['v']['luogo'] == ['Q100'], v
    assert et_ent['Q100'] == {'en': 'Marathon', 'it': 'Maratona'}, et_ent
    # una seconda esecuzione usa la cache: nessuna richiesta
    C.sparql = lambda q, tries=3: 1 / 0
    assert scarica(nuova_cache(tmp), 'battaglie', cat, ['Q10', 'Q11']) is not None
    # persone con date impossibili: la voce si scarta
    p = CATEGORIE['personaggi']
    valori = {n: {} for n in p['indizi']}
    valori['nascita'] = {'Q1': [(0, -11, {'y': 1900, 'p': 11})]}
    valori['morte'] = {'Q1': [(0, -11, {'y': 1850, 'p': 11})]}
    for n in ('professione', 'cittadinanza', 'luogo_morte'):
        valori[n] = {'Q1': ['Q9']}
    voci, scartate = costruisci(valori, {'Q1': {'en': 'X'}}, [('Q1', {'links': 99, 'tipo': 'politico'})], p, 'personaggi')
    assert voci == [] and scartate == 1
    os.remove(tmp)
    print('ok')


if __name__ == '__main__':
    main()
