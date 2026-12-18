#!/usr/bin/env python3
"""Controllo veloce dei tipi dei personaggi: per alcune persone note mostra le professioni (P106) e a quali tipi
corrisponderebbero secondo conta_storia.py. Serve a capire perche' filosofi e scrittori risultavano a zero.

Uso:  python tools/diagnosi_tipi.py     (una sola richiesta a QLever)
"""
import conta_storia as C

PERSONE = {'Q859': 'Platone', 'Q868': 'Aristotele', 'Q1067': 'Dante', 'Q692': 'Shakespeare', 'Q5879': 'Goethe',
           'Q6101': 'Marco Polo', 'Q7322': 'Colombo', 'Q517': 'Napoleone', 'Q762': 'Leonardo', 'Q935': 'Newton',
           'Q9358': 'Nietzsche', 'Q1001': 'Gandhi'}


def main():
    tipi = C.CATEGORIE['personaggi']['tipi']
    ids = ' '.join('wd:' + q for q in PERSONE)
    # 1) professioni dirette
    r = C.sparql('SELECT ?x ?o ?l WHERE { VALUES ?x { %s } ?x wdt:P106 ?o . ?o rdfs:label ?l . FILTER(LANG(?l)="en") }' % ids)
    if r is None:
        print('Richiesta non riuscita (429?): riprova tra qualche minuto.')
        return
    prof = {}
    for x in r:
        prof.setdefault(C.qid(x['x']['value']), []).append(x['l']['value'])
    # 2) per ogni tipo, chi corrisponde (stessa logica di conta_storia.query_blocco)
    trovati = {q: [] for q in PERSONE}
    for t, classi in tipi.items():
        k = ' '.join('wd:' + c for c in classi)
        rr = C.sparql('SELECT DISTINCT ?x WHERE { VALUES ?x { %s } VALUES ?k { %s } ?x wdt:P106 ?o . ?o wdt:P279* ?k }' % (ids, k))
        if rr is None:
            print(f'  (tipo {t}: richiesta non riuscita)')
            continue
        for x in rr:
            trovati[C.qid(x['x']['value'])].append(t)
    print()
    for q, nome in PERSONE.items():
        print(f"{nome:12} professioni: {', '.join(prof.get(q, ['?']))}")
        print(f"{'':12} tipi trovati: {', '.join(trovati[q]) or 'nessuno'}")


if __name__ == '__main__':
    main()
