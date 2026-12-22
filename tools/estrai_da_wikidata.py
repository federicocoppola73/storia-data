#!/usr/bin/env python3
"""Alternativa a estrai_storia.py quando QLever risponde 429: legge le stesse voci direttamente da Wikidata, senza QLever.

Parte dallo stesso storia-grezzo.json (le voci scelte sono identiche) e scrive lo stesso storia-dati.json: dopo si procede come sempre
(pubblica_storia.py, ecc.). Due modi per avere i dati:

  --fonte api    (predefinito) API ufficiale di Wikidata (wbgetentities, 50 voci per richiesta): circa 200 richieste per le voci piu'
                 altre 400-600 per i nomi dei luoghi e dei paesi collegati. Decine di minuti, nessun file da scaricare.
  --fonte dump   dump completo di Wikidata (latest-all.json.gz, 100-150 GB compressi), letto a flusso senza decomprimerlo su disco:
                    py tools/estrai_da_wikidata.py --fonte dump --dump https://dumps.wikimedia.org/wikidatawiki/entities/latest-all.json.gz
                 oppure da un file gia' scaricato (--dump C:\\dati\\latest-all.json.gz) o dallo standard input (--dump -).
                 Servono 2 passate (voci, poi nomi dei luoghi collegati): qualche ora ciascuna. Se l'API funziona, non serve.

Altre opzioni come estrai_storia.py (--solo, --max, --con-secondari, --grezzo, --out). I dati letti si conservano in storia-wd.json:
se lo script si ferma basta rilanciarlo, riparte da li'.
Nota: in questo formato gli anni a.C. sono quelli di Wikidata (490 a.C. = -0490), quindi non c'e' lo scarto di un anno che puo' esserci
con QLever (dove 490 a.C. puo' comparire come -0489).
"""
import argparse, bz2, gzip, io, json, os, re, sys, time, urllib.parse, urllib.request

import conta_storia as C
import estrai_storia as E
from conta_storia import CATEGORIE

API = 'https://www.wikidata.org/w/api.php'
AGENTE = 'storia-data/1.0 (https://github.com/federicocoppola73/storia-data; info.fc.developer@gmail.com)'
LINGUE = E.LINGUE
RE_ID = re.compile(rb'^\{"type": ?"item", ?"id": ?"(Q\d+)"')
RE_Q = re.compile(r'^Q\d+$')


def proprieta(cat, nome, senza=()):
    """Per ogni indizio: (genere, [proprieta' da leggere in ordine])."""
    indizi = {n: p for n, p in cat['indizi'].items() if n not in senza}
    for ind in E.EXTRA.get(nome, {}):
        indizi.setdefault(ind, None)
    out = {}
    for ind, perc in indizi.items():
        g = E.genere(ind)
        if g == 'data':
            out[ind] = (g, E.DATE[ind])
        elif g == 'punto':
            out[ind] = (g, ['P625'])
        elif g == 'file':
            out[ind] = (g, ['P18'])
        else:
            out[ind] = (g, [('^' if m.startswith('^') else '') + m.lstrip('^wdt:') for m in perc.split('|')])
    return out


def tutte_le_proprieta():
    return sorted({p for nome, cat in CATEGORIE.items() for _, (_, ps) in proprieta(cat, nome).items() for p in ps if not p.startswith('^')})


def inverse():
    """Proprieta' lette al contrario (i comandanti di una battaglia sono le persone che dicono di aver partecipato ad essa)."""
    return {p[1:] for nome, cat in CATEGORIE.items() for _, (_, ps) in proprieta(cat, nome).items() for p in ps if p.startswith('^')}


def valore(snak, qualificatori):
    """Un'asserzione di Wikidata in forma semplice: codice, {"v","pr","c"} (data), [lat, lon] o nome file. None se non utilizzabile."""
    if snak.get('snaktype') != 'value':
        return None
    dv = snak.get('datavalue') or {}
    t, v = dv.get('type'), dv.get('value')
    if t == 'wikibase-entityid':
        if isinstance(v, dict) and v.get('id'):
            return v['id']
        return 'Q%s' % v['numeric-id'] if isinstance(v, dict) and v.get('numeric-id') else None
    if t == 'time' and isinstance(v, dict):
        circa = any(((q.get('datavalue') or {}).get('value') or {}).get('id') == E.CIRCA for q in qualificatori.get('P1480', []))
        return {'v': v.get('time'), 'pr': v.get('precision'), 'c': 1 if circa else 0}
    if t == 'globecoordinate' and isinstance(v, dict):
        return [v.get('latitude'), v.get('longitude')]
    if t == 'string' and isinstance(v, str):
        return v
    return None


def nomi_di(ent):
    """Nomi nelle 5 lingue; dove manca la lingua vale l'etichetta "mul" (nome uguale in tutte le lingue, es. 'Marie Curie')."""
    et = ent.get('labels') or {}
    mul = (et.get('mul') or {}).get('value')
    out = {}
    for l in LINGUE:
        t = (et.get(l) or {}).get('value') or mul
        if t:
            out[l] = t
    return out


def riduci(ent, props):
    """Di una voce di Wikidata tiene i nomi nelle 5 lingue e le asserzioni utili (solo quelle di rango migliore)."""
    nomi = nomi_di(ent)
    claims = ent.get('claims') or {}
    c = {}
    for p in props:
        stmts = [s for s in claims.get(p, []) if s.get('rank') != 'deprecated']
        migliori = [s for s in stmts if s.get('rank') == 'preferred'] or stmts
        vals = [valore(s.get('mainsnak') or {}, s.get('qualifiers') or {}) for s in migliori]
        vals = [v for v in vals if v is not None]
        if vals:
            c[p] = vals
    return {'n': nomi, 'c': c}


# ---- fonti -------------------------------------------------------------------------------------------------------

def da_api(ids, props, cosa, ritorno):
    """Legge `ids` dall'API a gruppi di 50; per ogni voce trovata chiama ritorno(id, entita). `cosa` = 'claims|labels' o 'labels'."""
    ids = list(ids)
    for k in range(0, len(ids), 50):
        gruppo = ids[k:k + 50]
        url = API + '?' + urllib.parse.urlencode({'action': 'wbgetentities', 'ids': '|'.join(gruppo), 'props': cosa, 'languages': '|'.join(LINGUE + ['mul']),
                                                  'format': 'json', 'maxlag': 5})
        dati = None
        for prova in range(8):
            try:
                dati = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENTE}), timeout=90))
                if 'error' in dati:
                    raise RuntimeError(dati['error'].get('info', 'errore'))
                break
            except Exception as e:      # 429, maxlag, rete: si aspetta sempre piu' a lungo
                attesa = min(300, 10 * 2 ** prova)
                print(f'    richiesta fallita ({e}); riprovo tra {attesa}s', flush=True)
                time.sleep(attesa)
                dati = None
        if dati is None:
            raise SystemExit('API non raggiungibile: rilancia piu\' tardi (i dati gia\' letti sono salvati).')
        for i, ent in (dati.get('entities') or {}).items():
            if 'missing' not in ent:
                ritorno(i, ent)
        yield k + len(gruppo)
        time.sleep(1)


def apri_dump(sorgente):
    if sorgente == '-':
        raw = sys.stdin.buffer
    elif sorgente.startswith('http'):
        raw = urllib.request.urlopen(urllib.request.Request(sorgente, headers={'User-Agent': AGENTE}), timeout=120)
    else:
        raw = open(sorgente, 'rb')
    return io.BufferedReader(bz2.BZ2File(raw) if sorgente.endswith('.bz2') else gzip.GzipFile(fileobj=raw), 1 << 22)


def da_dump(sorgente, volute, ritorno, inverso=None):
    """Legge il dump a flusso (una voce per riga) e chiama ritorno(id, entita) per le voci in `volute`. Si ferma quando le ha trovate tutte."""
    volute = set(volute)
    trovate, righe, t0 = 0, 0, time.time()
    chiavi = [('"%s"' % p).encode() for p in inverse()] if inverso else []
    for riga in apri_dump(sorgente):
        righe += 1
        m = RE_ID.match(riga)
        if m and m.group(1).decode() in volute:
            ritorno(m.group(1).decode(), json.loads(riga.rstrip(b',\r\n')))
            trovate += 1
            if trovate == len(volute) and not inverso:
                break
        elif chiavi and m and any(c in riga for c in chiavi):    # altra voce che cita una delle nostre (es. persona che ha partecipato a una battaglia)
            inverso(m.group(1).decode(), json.loads(riga.rstrip(b',\r\n')))
        if righe % 1000000 == 0:
            print(f'  {righe // 1000000} milioni di righe lette, {trovate}/{len(volute)} voci trovate, {int((time.time() - t0) / 60)} minuti', flush=True)
    print(f'  fine lettura: {trovate}/{len(volute)} voci trovate')


# ---- archivio e conversione ----------------------------------------------------------------------------------------

def carica_archivio(nome):
    if os.path.exists(nome):
        return json.load(open(nome, encoding='utf-8'))
    return {'voci': {}, 'etichette': {}}


def salva_archivio(arch, nome):
    json.dump(arch, open(nome + '.tmp', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(nome + '.tmp', nome)


def riferite(arch, ids):
    """Codici dei luoghi, paesi, professioni... citati dalle voci `ids` (al massimo MAX_ENTITA per indizio, come in estrai_storia)."""
    out = set()
    for nome, cat in CATEGORIE.items():
        for ind, (g, ps) in proprieta(cat, nome).items():
            if g != 'entita':
                continue
            for i in ids:
                v = arch['voci'].get(i)
                if v:
                    visti = []
                    for p in ps:
                        fonte = arch.get('inversi', {}).get(i, []) if p.startswith('^') else v['c'].get(p, [])
                        visti += [x for x in fonte if isinstance(x, str) and RE_Q.match(x) and x not in visti]
                    out.update(visti[:E.MAX_ENTITA])
    return out


def scarica_da_archivio(arch):
    """Sostituisce estrai_storia.scarica: stessi risultati (valori, nomi delle voci, nomi dei collegati), ma letti dall'archivio."""
    def scarica(cache, nome, cat, ids, senza=()):
        valori, et_voci, et_ent = {}, {}, {}
        for ind, (g, ps) in proprieta(cat, nome, senza).items():
            dest = valori.setdefault(ind, {})
            for i in ids:
                v = arch['voci'].get(i)
                if not v:
                    continue
                if v['n']:
                    et_voci[i] = v['n']
                if g == 'data':
                    for n, p in enumerate(ps):
                        for val in v['c'].get(p, []):
                            d = E.leggi_data(val.get('v'), val.get('pr'), bool(val.get('c'))) if isinstance(val, dict) else None
                            if d:
                                dest.setdefault(i, []).append((n, -d['p'], d))
                elif g == 'punto':
                    for val in v['c'].get('P625', []):
                        if isinstance(val, list) and None not in val:
                            dest.setdefault(i, []).append([round(val[0], 3), round(val[1], 3)])
                elif g == 'file':
                    for val in v['c'].get('P18', []):
                        if isinstance(val, str) and val.strip():
                            dest.setdefault(i, []).append(val.strip())
                else:
                    for p in ps:
                        for e in (arch.get('inversi', {}).get(i, []) if p.startswith('^') else v['c'].get(p, [])):
                            if isinstance(e, str) and RE_Q.match(e) and e not in dest.setdefault(i, []):
                                dest[i].append(e)
                                for lang, testo in arch['etichette'].get(e, {}).items():
                                    et_ent.setdefault(e, {})[lang] = testo
        return valori, et_voci, et_ent
    return scarica


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fonte', choices=['api', 'dump'], default='api')
    ap.add_argument('--dump', help='file, indirizzo o - (standard input) del dump di Wikidata (con --fonte dump)')
    ap.add_argument('--archivio', default='storia-wd.json')
    ap.add_argument('--selftest', action='store_true')
    mio, resto = ap.parse_known_args(argv)
    if mio.selftest:
        return selftest()
    cond = argparse.ArgumentParser(add_help=False)
    cond.add_argument('--solo', choices=list(CATEGORIE))
    cond.add_argument('--grezzo', default='storia-grezzo.json')
    cond.add_argument('--max', type=int, default=0)
    cond.add_argument('--con-secondari', action='store_true')
    a, _ = cond.parse_known_args(resto)
    if mio.fonte == 'dump' and not mio.dump:
        ap.error('con --fonte dump serve --dump (file, indirizzo o -)')
    grezzo = json.load(open(a.grezzo, encoding='utf-8'))
    scelte = {}
    for nome, cat in CATEGORIE.items():
        if (a.solo and nome != a.solo) or nome not in grezzo:
            continue
        senza = () if a.con_secondari else E.SECONDARI.get(nome, ())
        scelte[nome] = [i for i, _ in E.scegli(grezzo[nome], cat, a.max or E.LIMITI.get(nome, 0), senza)]
    tutte = [i for ids in scelte.values() for i in ids]
    print(f'{len(tutte)} voci da leggere da Wikidata ({mio.fonte})')
    arch = carica_archivio(mio.archivio)
    if mio.fonte == 'api':
        print("  nota: con l'API non si leggono i comandanti delle battaglie (servirebbe il dump); gli altri indizi si'")
    props = tutte_le_proprieta()
    mancanti = [i for i in tutte if i not in arch['voci']]
    if mancanti:
        print(f'  {len(mancanti)} voci non ancora lette')
        def dentro(i, ent):
            arch['voci'][i] = riduci(ent, props)
        if mio.fonte == 'api':
            for fatte in da_api(mancanti, props, 'claims|labels', dentro):
                if fatte % 500 < 50:
                    salva_archivio(arch, mio.archivio)
                    print(f'  {fatte}/{len(mancanti)}', flush=True)
        else:
            inv = arch.setdefault('inversi', {})
            def inverso(q, ent):
                for p in inverse():
                    for stmt in (ent.get('claims') or {}).get(p, []):
                        t = valore(stmt.get('mainsnak') or {}, {})
                        if isinstance(t, str) and t in volute and q not in inv.setdefault(t, []):
                            inv[t].append(q)
            volute = set(mancanti)
            da_dump(mio.dump, mancanti, dentro, inverso)
        salva_archivio(arch, mio.archivio)
    voci_ok = [i for i in tutte if i in arch['voci']]
    print(f'  {len(voci_ok)} voci nell\'archivio ({len(tutte) - len(voci_ok)} non trovate su Wikidata)')
    da_nomi = [q for q in sorted(riferite(arch, voci_ok)) if q not in arch['etichette']]
    if da_nomi:
        print(f'  {len(da_nomi)} nomi di luoghi, paesi, professioni da leggere')
        def nome_dentro(i, ent):
            arch['etichette'][i] = nomi_di(ent)
        if mio.fonte == 'api':
            for fatte in da_api(da_nomi, props, 'labels', nome_dentro):
                if fatte % 1000 < 50:
                    salva_archivio(arch, mio.archivio)
                    print(f'  {fatte}/{len(da_nomi)}', flush=True)
        else:
            da_dump(mio.dump, da_nomi, nome_dentro)
        for q in da_nomi:
            arch['etichette'].setdefault(q, {})
        salva_archivio(arch, mio.archivio)
    E.scarica = scarica_da_archivio(arch)
    E.main(resto)


def selftest():
    ent = lambda i, **kw: {'type': 'item', 'id': i, **kw}
    lab = lambda **kw: {l: {'language': l, 'value': v} for l, v in kw.items()}
    sn = lambda t, v: {'snaktype': 'value', 'datavalue': {'type': t, 'value': v}}
    st = lambda snak, rank='normal', q=None: {'mainsnak': snak, 'rank': rank, 'qualifiers': q or {}}
    marathon = ent('Q10', labels=lab(en='Battle of Marathon', it='Battaglia di Maratona', ja='x'), claims={
        'P580': [st(sn('time', {'time': '-0490-09-12T00:00:00Z', 'precision': 11}))],
        'P276': [st(sn('wikibase-entityid', {'id': 'Q100'}))],
        'P710': [st(sn('wikibase-entityid', {'id': 'Q200'})), st(sn('wikibase-entityid', {'id': 'Q201'})),
                 st(sn('wikibase-entityid', {'id': 'Q999'}), 'deprecated')],
        'P625': [st(sn('globecoordinate', {'latitude': 38.1544, 'longitude': 23.9628}))],
        'P18': [st(sn('string', 'Marathon.jpg'))]})
    assert nomi_di(ent('Q1', labels=lab(mul='Marie Curie', it='Maria Curie'))) == {'en': 'Marie Curie', 'it': 'Maria Curie', 'es': 'Marie Curie', 'fr': 'Marie Curie', 'de': 'Marie Curie'}
    r = riduci(marathon, tutte_le_proprieta())
    assert r['n'] == {'en': 'Battle of Marathon', 'it': 'Battaglia di Maratona'}, r
    assert r['c']['P710'] == ['Q200', 'Q201'] and r['c']['P580'][0] == {'v': '-0490-09-12T00:00:00Z', 'pr': 11, 'c': 0}, r
    # rango preferito vince, "circa" riconosciuto
    caesar = ent('Q1048', labels=lab(en='Julius Caesar'), claims={'P570': [
        st(sn('time', {'time': '-0044-03-15T00:00:00Z', 'precision': 11})),
        st(sn('time', {'time': '-0044-00-00T00:00:00Z', 'precision': 9}), 'preferred', {'P1480': [sn('wikibase-entityid', {'id': E.CIRCA})]})]})
    c = riduci(caesar, ['P570'])
    assert len(c['c']['P570']) == 1 and c['c']['P570'][0]['c'] == 1 and c['c']['P570'][0]['pr'] == 9, c
    # il flusso del dump: una voce per riga, con "[" e "]" attorno
    righe = [b'[\n'] + [json.dumps(e).encode() + b',\n' for e in (ent('Q1', labels={}), marathon, ent('Q11', labels={}), caesar)] + [b']\n']
    tmp = '/tmp/storia-dump-selftest.json.gz'
    with gzip.open(tmp, 'wb') as f:
        f.writelines(righe)
    trovate = {}
    da_dump(tmp, ['Q10', 'Q1048'], lambda i, e: trovate.__setitem__(i, e))
    assert set(trovate) == {'Q10', 'Q1048'} and trovate['Q10']['labels']['it']['value'] == 'Battaglia di Maratona'
    os.remove(tmp)
    # conversione completa fino alle voci pronte
    arch = {'voci': {'Q10': r}, 'inversi': {'Q10': ['Q300']}, 'etichette': {'Q300': {'en': 'Miltiades'}, 'Q100': {'en': 'Marathon', 'it': 'Maratona'}, 'Q200': {'en': 'Athens'}, 'Q201': {'en': 'Persia'}}}
    assert riferite(arch, ['Q10']) == {'Q100', 'Q200', 'Q201', 'Q300'}
    cat = CATEGORIE['battaglie']
    valori, et_voci, et_ent = scarica_da_archivio(arch)(None, 'battaglie', cat, ['Q10', 'Q11'])
    scelte = [('Q10', {'links': 90, 'tipo': 'battaglia'})]
    voci, scartate = E.costruisci(valori, et_voci, scelte, cat, 'battaglie')
    assert len(voci) == 1 and scartate == 0, (voci, valori)
    v = voci[0]
    assert v['v']['inizio'] == {'y': -490, 'p': 11, 'm': 9, 'd': 12} and v['v']['luogo'] == ['Q100'] and v['v']['partecipanti'] == ['Q200', 'Q201'], v
    assert v['v']['coordinate'] == [38.154, 23.963] and v['v']['immagine'] == 'Marathon.jpg' and v['cr'] == 1, v
    assert et_ent['Q100'] == {'en': 'Marathon', 'it': 'Maratona'}, et_ent
    assert v['v']['comandanti'] == ['Q300'], v
    # dump con inversi: una persona che cita la battaglia
    miltiade = ent('Q300', labels=lab(en='Miltiades'), claims={'P607': [st(sn('wikibase-entityid', {'id': 'Q10'}))]})
    with gzip.open(tmp, 'wb') as f:
        f.writelines([b'[\n'] + [json.dumps(e).encode() + b',\n' for e in (marathon, miltiade)] + [b']\n'])
    inv = []
    da_dump(tmp, ['Q10'], lambda i, e: None, lambda q, e: inv.append(q))
    assert inv == ['Q300'], inv
    os.remove(tmp)
    print('ok')


if __name__ == '__main__':
    main()
