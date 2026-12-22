#!/usr/bin/env python3
"""Fase 3: dal file storia-dati.json (estrai_storia.py) crea i file finali per l'app in generated/wikidata-storia/.

Uso (dalla cartella storia-data):
    python tools/pubblica_storia.py                  # scrive generated/wikidata-storia/ (personaggi, battaglie, eventi, nomi, manifest)
    python tools/pubblica_storia.py --dati altro.json --out altra-cartella
    python tools/pubblica_storia.py --selftest
poi:  git add -A && git commit -m "Dati di storia" && git push

L'app scarica manifest.json e, se la versione e' cambiata, i file con la loro impronta sha256 (vedi downloadedData.ts): per aggiornare
i dati non serve una nuova versione negli store. Una copia va anche inclusa nell'app (tools/dati/incorpora_dati.py).

Formato dei file (chiavi corte per tenerli leggeri):
  personaggi.json, battaglie.json, eventi.json   liste di voci:
      i   codice Wikidata            l   pagine Wikipedia (notorieta')        lv  livello: 1 facile, 2 medio, 3 difficile
      t   tipo interno               n   nomi [en, it, es, fr, de] (un nome vuoto vale l'inglese)
      cr  1 se la data principale e' precisa almeno all'anno (solo queste voci vanno nei giochi di ordinamento cronologico)
      + gli indizi con le chiavi di CHIAVI qui sotto. Date: {"y": anno, "p": precisione, "m", "d", "c": 1 se circa} (anni a.C. negativi;
        p: 11 giorno, 10 mese, 9 anno, 8 decennio, 7 secolo). Luoghi, persone, paesi ecc.: liste di codici Wikidata (si leggono in nomi.json).
        Coordinate: [latitudine, longitudine]. Immagine: nome del file su Wikimedia Commons.
  nomi.json   {codice: [en, it, es, fr, de]} per tutti i codici citati negli indizi.
Il livello si calcola qui dalla notorieta': il terzo piu' noto di ogni categoria e' facile, il terzo di mezzo medio, il resto difficile.
"""
import argparse, hashlib, json, os, sys

LINGUE = ['en', 'it', 'es', 'fr', 'de']
FONTE = 'Wikidata (CC0 1.0), https://www.wikidata.org'
CARTELLA = os.path.join('generated', 'wikidata-storia')
CATEGORIE = ['personaggi', 'battaglie', 'eventi']

# indizio -> chiave corta (uguale in tutte le categorie)
CHIAVI = {
    'nascita': 'na', 'morte': 'mo', 'luogo_nascita': 'ln', 'luogo_morte': 'lm', 'professione': 'pr', 'cittadinanza': 'ci', 'titolo': 'ti',
    'conflitto': 'co', 'causa_morte': 'cm', 'opera': 'op',
    'inizio': 'in', 'data': 'da', 'fine': 'fi', 'luogo': 'lu', 'paese': 'pa', 'coordinate': 'xy', 'partecipanti': 'pt', 'vincitore': 'vi',
    'parte_di': 'pd', 'comandanti': 'cd', 'causa': 'ca', 'conseguenza': 'cs',
    'immagine': 'im',
}
DATE = {'nascita', 'morte', 'inizio', 'data', 'fine'}
ENTITA = {'luogo_nascita', 'luogo_morte', 'professione', 'cittadinanza', 'titolo', 'conflitto', 'causa_morte', 'opera',
          'luogo', 'paese', 'partecipanti', 'vincitore', 'parte_di', 'comandanti', 'causa', 'conseguenza'}


def nomi_lista(n):
    """{"en": ..., "it": ...} -> [en, it, es, fr, de]; i nomi mancanti restano vuoti (valgono l'inglese)."""
    return [(n or {}).get(l, '') for l in LINGUE]


def livelli(voci):
    """Mappa codice -> livello (1/2/3) dalla notorieta': un terzo per livello."""
    ordinate = sorted(voci, key=lambda v: (-v['l'], v['i']))
    n = len(ordinate)
    return {v['i']: 1 if k < n / 3 else 2 if k < 2 * n / 3 else 3 for k, v in enumerate(ordinate)}


def converti(voci):
    """Le voci di una categoria nel formato dell'app; restituisce (lista, codici_citati)."""
    lv = livelli(voci)
    citati, out = set(), []
    for v in sorted(voci, key=lambda v: (-v['l'], v['i'])):
        if not v.get('n', {}).get('en'):
            continue
        r = {'i': v['i'], 'l': v['l'], 'lv': lv[v['i']], 't': v.get('t', 'altro'), 'n': nomi_lista(v['n']), 'cr': 1 if v.get('cr') else 0}
        for ind, val in v.get('v', {}).items():
            chiave = CHIAVI.get(ind)
            if not chiave or val in (None, [], ''):
                continue
            if ind in ENTITA:
                val = list(val)
                citati.update(val)
            r[chiave] = val
        out.append(r)
    return out, citati


def costruisci(dati):
    """-> (liste per categoria, nomi.json). Le entita' senza nome inglese si tolgono anche dagli indizi."""
    liste, citati = {}, set()
    for cat in CATEGORIE:
        liste[cat], c = converti(dati.get('voci', {}).get(cat, []))
        citati |= c
    nomi = {q: nomi_lista(e.get('n')) for q, e in dati.get('entita', {}).items() if q in citati and (e.get('n') or {}).get('en')}
    for cat in CATEGORIE:           # indizi che puntano a entita' senza nome: via
        for r in liste[cat]:
            for ind in ENTITA:
                k = CHIAVI[ind]
                if k in r:
                    r[k] = [q for q in r[k] if q in nomi]
                    if not r[k]:
                        del r[k]
    return liste, nomi


def scrivi(cartella, liste, nomi, creato):
    os.makedirs(cartella, exist_ok=True)
    file_ = []
    for nome, dati in dict(liste, nomi=nomi).items():
        nomefile = nome + '.json'
        blob = json.dumps(dati, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        open(os.path.join(cartella, nomefile), 'wb').write(blob)
        file_.append({'nome': nomefile, 'byte': len(blob), 'sha256': hashlib.sha256(blob).hexdigest()})
    versione = hashlib.sha256(''.join(f['sha256'] for f in file_).encode()).hexdigest()[:12]
    manifest = {'versione': versione, 'creato': creato, 'fonte': FONTE,
                'voci': {k: len(v) for k, v in liste.items()}, 'entita': len(nomi), 'file': file_}
    open(os.path.join(cartella, 'manifest.json'), 'w', encoding='utf-8').write(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n')
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--dati', default='storia-dati.json')
    ap.add_argument('--out', default=CARTELLA)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    dati = json.load(open(a.dati, encoding='utf-8'))
    mancanti = [c for c in CATEGORIE if not dati.get('voci', {}).get(c)]
    if mancanti:
        sys.exit(f"In {a.dati} mancano le categorie: {', '.join(mancanti)}. Finisci prima l'estrazione (estrai_storia.py).")
    liste, nomi = costruisci(dati)
    manifest = scrivi(a.out, liste, nomi, dati.get('creato', ''))
    print('Pubblicato in', a.out, '- versione', manifest['versione'])
    for f in manifest['file']:
        print(f"  {f['nome']}: {f['byte'] / 1e6:.2f} MB")
    print('  voci:', manifest['voci'], '- entita:', manifest['entita'])
    controllo_anni(liste)
    for cat in CATEGORIE:
        ordinabili = sum(r['cr'] for r in liste[cat])
        print(f'  {cat}: {ordinabili} per i giochi di ordinamento cronologico; livelli', {k: sum(1 for r in liste[cat] if r['lv'] == k) for k in (1, 2, 3)})


CONTROLLO_ANNI = {   # personaggi noti con anni a.C. certi (nascita, morte): serve a verificare che non ci sia lo scarto di un anno
    'Q1048': ('Giulio Cesare', -100, -44), 'Q8409': ('Alessandro Magno', -356, -323), 'Q913': ('Socrate', -470, -399),
    'Q1405': ('Augusto', -63, 14), 'Q7186': ('Marie Curie', 1867, 1934), 'Q517': ('Napoleone', 1769, 1821)}


def controllo_anni(liste):
    """Stampa le date di alcuni personaggi di cui si conosce l'anno, per accorgersi di errori di conversione."""
    voci = {r['i']: r for r in liste['personaggi']}
    print("  controllo anni (nascita / morte attese tra parentesi):")
    for q, (nome, n, m) in CONTROLLO_ANNI.items():
        r = voci.get(q)
        if not r:
            print(f'    {nome}: non e\' tra le voci')
            continue
        print(f"    {nome}: nascita {(r.get('na') or {}).get('y')} ({n}), morte {(r.get('mo') or {}).get('y')} ({m})")


def selftest():
    import tempfile
    d = {'creato': '2026-12-22', 'entita': {'Q100': {'n': {'en': 'Marathon', 'it': 'Maratona'}}, 'Q200': {'n': {'it': 'Atene'}}, 'Q300': {'n': {'en': 'Greece'}}},
         'voci': {
             'personaggi': [{'i': 'Q1', 'l': 90, 't': 'sovrano', 'n': {'en': 'A', 'it': 'Aa'}, 'cr': 1,
                             'v': {'nascita': {'y': 1900, 'p': 11, 'm': 1, 'd': 2}, 'professione': ['Q300'], 'immagine': 'a.jpg'}},
                            {'i': 'Q2', 'l': 50, 't': 'altro', 'n': {'it': 'senza inglese'}, 'cr': 0, 'v': {}},
                            {'i': 'Q3', 'l': 40, 't': 'artista', 'n': {'en': 'C'}, 'cr': 0, 'v': {'luogo_nascita': ['Q200'], 'professione': ['Q300']}}],
             'battaglie': [{'i': 'Q10', 'l': 80, 't': 'battaglia', 'n': {'en': 'Battle of Marathon', 'it': 'Battaglia di Maratona'}, 'cr': 1,
                            'v': {'inizio': {'y': -490, 'p': 11, 'm': 9, 'd': 12}, 'luogo': ['Q100'], 'coordinate': [38.1, 23.9], 'partecipanti': ['Q200', 'Q300']}}],
             'eventi': [{'i': 'Q20', 'l': 60, 't': 'trattato', 'n': {'en': 'Treaty'}, 'cr': 0, 'v': {'data': {'y': 1500, 'p': 7}, 'paese': ['Q300']}}]}}
    liste, nomi = costruisci(d)
    assert [r['i'] for r in liste['personaggi']] == ['Q1', 'Q3'], liste['personaggi']       # senza nome inglese: via; ordine per notorieta'
    q1, q3 = liste['personaggi']
    assert q1['n'] == ['A', 'Aa', '', '', ''] and q1['na'] == {'y': 1900, 'p': 11, 'm': 1, 'd': 2} and q1['im'] == 'a.jpg' and q1['pr'] == ['Q300'], q1
    assert 'ln' not in q3 and q3['pr'] == ['Q300'], q3          # Q200 non ha il nome inglese: l'indizio sparisce
    assert nomi == {'Q100': ['Marathon', 'Maratona', '', '', ''], 'Q300': ['Greece', '', '', '', '']}, nomi
    b = liste['battaglie'][0]
    assert b['in']['y'] == -490 and b['xy'] == [38.1, 23.9] and b['pt'] == ['Q300'] and b['lu'] == ['Q100'] and b['lv'] == 1 and b['cr'] == 1, b
    assert liste['eventi'][0]['da'] == {'y': 1500, 'p': 7} and liste['eventi'][0]['pa'] == ['Q300']
    assert [livelli([{'i': str(k), 'l': 100 - k} for k in range(6)])[str(k)] for k in range(6)] == [1, 1, 2, 2, 3, 3]
    with tempfile.TemporaryDirectory() as t:
        m = scrivi(t, liste, nomi, '2026-12-22')
        assert m['voci'] == {'personaggi': 2, 'battaglie': 1, 'eventi': 1} and len(m['file']) == 4 and len(m['versione']) == 12, m
        for f in m['file']:
            assert hashlib.sha256(open(os.path.join(t, f['nome']), 'rb').read()).hexdigest() == f['sha256']
        assert scrivi(t, liste, nomi, '2026-12-22')['versione'] == m['versione']     # stesso contenuto, stessa versione
    print('ok')


if __name__ == '__main__':
    main()
