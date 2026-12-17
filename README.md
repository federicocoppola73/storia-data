# storia-data

Dati per l'app di quiz storico (nome provvisorio "Storia"): personaggi, battaglie ed eventi, da Wikidata (CC0) via QLever.
Gli script si lanciano dal proprio computer (serve Internet; solo libreria standard di Python 3.9+).

## Fase 1 - conteggio (`tools/conta_storia.py`)

```
python tools/conta_storia.py --etichette     # controllo dei codici Wikidata usati (da fare per primo)
python tools/conta_storia.py                 # tutte le categorie (personaggi, battaglie, eventi)
python tools/conta_storia.py --solo battaglie
```

Scrive `storia-conteggi.json` (riassunto: voci, voci con gli indizi completi, per indizio, per tipo, per fascia di pagine Wikipedia)
e `storia-grezzo.json` (le voci, per lo script di estrazione). I download restano in `storia-cache-conteggio.json`:
se una richiesta fallisce basta rilanciare. Dopo aver cambiato le classi in `CATEGORIE`, usare `--ricomincia`.

Scelte: solo personaggi defunti; scrittori "puri" esclusi (sono in LitMyst); le sottocategorie (assedi, rivoluzioni, trattati...)
sono tipi interni che decidono quali indizi mostrare, non un filtro per il giocatore; l'epoca di una guerra (antica, medievale,
mondiale) si ricava dalla data.

## Prossime fasi

- `tools/estrai_storia.py`: nomi nelle 5 lingue (en, it, es, fr, de), date con supporto agli anni a.C., immagini, indizi.
- `tools/pubblica_storia.py`: file finali per l'app.
