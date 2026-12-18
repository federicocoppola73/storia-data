#!/usr/bin/env python3
"""Fase 2b: dal file storia-dati.json ricava "Accadde oggi": per ogni giorno del calendario i fatti con data esatta.

Uso:  python tools/genera_oggi.py            -> scrive oggi.json (da copiare in storia-app/src/data/oggi.json)
      python tools/genera_oggi.py --per-giorno 4
      python tools/genera_oggi.py --selftest

Per ogni giorno (MM-GG) tiene i fatti piu' noti, al massimo --per-giorno. Tipi:
  n = nasce un personaggio, m = muore un personaggio, b = inizio di una guerra o battaglia, e = evento.
Entrano solo le date precise al giorno (precisione 11 di Wikidata): niente "intorno al 1500".
"""
import argparse, json, os, sys

DATI = 'storia-dati.json'
USCITA = 'oggi.json'
# (categoria, indizio con la data, tipo)
FONTI = [('personaggi', 'nascita', 'n'), ('personaggi', 'morte', 'm'), ('battaglie', 'inizio', 'b'), ('eventi', 'data', 'e')]
LINGUE = ['it', 'en', 'es', 'fr', 'de']


def giorni_nel_mese(m, y):
    if m == 2:
        return 29        # accettiamo il 29 febbraio: ogni anno ha un giorno "bisestile" nel file
    return 30 if m in (4, 6, 9, 11) else 31


def estrai(dati, per_giorno):
    giorni = {}
    for cat, indizio, k in FONTI:
        for v in dati.get('voci', {}).get(cat, []):
            d = v.get('v', {}).get(indizio)
            if not d or d.get('p', 0) < 11 or not d.get('m') or not d.get('d'):
                continue
            if d.get('c'):          # "circa": non e' una data sicura
                continue
            if not 1 <= d['m'] <= 12 or not 1 <= d['d'] <= giorni_nel_mese(d['m'], d['y']):
                continue
            nomi = {l: n for l, n in v['n'].items() if l in LINGUE}
            if 'en' not in nomi:
                continue
            giorni.setdefault('%02d-%02d' % (d['m'], d['d']), []).append({'y': d['y'], 'k': k, 'q': v['i'], 'l': v.get('l', 0), 'n': nomi})
    out = {}
    for g, lista in giorni.items():
        lista.sort(key=lambda e: -e['l'])
        scelti, visti = [], set()
        for e in lista:
            if e['q'] in visti:
                continue
            visti.add(e['q'])
            scelti.append({k: e[k] for k in ('y', 'k', 'q', 'n')})
            if len(scelti) >= per_giorno:
                break
        out[g] = scelti
    return out


def copertura(out):
    tutti = ['%02d-%02d' % (m, d) for m in range(1, 13) for d in range(1, giorni_nel_mese(m, 2000) + 1)]
    mancanti = [g for g in tutti if g not in out]
    return len(tutti) - len(mancanti), len(tutti), mancanti


def selftest():
    dati = {'voci': {
        'personaggi': [
            {'i': 'Q1', 'l': 90, 'n': {'en': 'A', 'it': 'A'}, 'v': {'nascita': {'y': 1452, 'p': 11, 'm': 4, 'd': 15}, 'morte': {'y': 1519, 'p': 11, 'm': 5, 'd': 2}}},
            {'i': 'Q2', 'l': 50, 'n': {'en': 'B'}, 'v': {'nascita': {'y': 1400, 'p': 9}}},                                   # niente giorno
            {'i': 'Q3', 'l': 40, 'n': {'en': 'C'}, 'v': {'nascita': {'y': -480, 'p': 11, 'm': 4, 'd': 15, 'c': 1}}},         # circa
            {'i': 'Q4', 'l': 30, 'n': {'en': 'D'}, 'v': {'nascita': {'y': 1700, 'p': 11, 'm': 4, 'd': 15}}},
            {'i': 'Q5', 'l': 99, 'n': {'it': 'E'}, 'v': {'nascita': {'y': 1700, 'p': 11, 'm': 4, 'd': 15}}},                 # senza nome inglese
        ],
        'battaglie': [{'i': 'Q9', 'l': 70, 'n': {'en': 'Battle', 'fr': 'Bataille'}, 'v': {'inizio': {'y': -490, 'p': 11, 'm': 9, 'd': 12}}}],
        'eventi': [{'i': 'Q8', 'l': 10, 'n': {'en': 'X'}, 'v': {'data': {'y': 1900, 'p': 11, 'm': 13, 'd': 1}}}],              # mese impossibile
    }}
    o = estrai(dati, 2)
    assert list(o['04-15'][i]['q'] for i in range(2)) == ['Q1', 'Q4'], o       # ordinati per notorieta', al massimo 2
    assert o['05-02'][0]['k'] == 'm' and o['09-12'][0]['k'] == 'b' and o['09-12'][0]['y'] == -490, o
    assert '04-15' in o and len(o) == 3, o
    s, t, man = copertura(o)
    assert (s, t) == (3, 366), (s, t)
    print('ok')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-giorno', type=int, default=4)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.exists(DATI):
        sys.exit(f'Manca {DATI}: prima lancia estrai_storia.py')
    dati = json.load(open(DATI, encoding='utf-8'))
    out = estrai(dati, a.per_giorno)
    json.dump(out, open(USCITA, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    s, t, man = copertura(out)
    print(f'Giorni coperti: {s} su {t}. Fatti totali: {sum(len(x) for x in out.values())}. Salvato {USCITA}')
    if man:
        print('Giorni senza fatti (l\'app usera\' il giorno piu\' vicino):', ', '.join(man[:40]) + (' ...' if len(man) > 40 else ''))


if __name__ == '__main__':
    main()
