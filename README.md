# storia-data

Dati per l'app di quiz storico (Chronicle Hound): personaggi, battaglie ed eventi, da Wikidata (CC0) via QLever.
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

## Fase 2 - estrazione (`tools/estrai_storia.py`)

```
python tools/estrai_storia.py                    # tutte le categorie
python tools/estrai_storia.py --solo battaglie
python tools/estrai_storia.py --max 3000         # al massimo 3000 voci per categoria (le piu' note)
```

Usa `storia-grezzo.json` del conteggio. Per le voci con gli indizi completi scarica valori e nomi in 5 lingue (en, it, es, fr, de)
e scrive `storia-dati.json`. Le date hanno la precisione: `{"y": anno, "p": precisione, "m": mese, "d": giorno, "c": 1 se circa}`;
anni a.C. negativi; precisione 11 giorno, 10 mese, 9 anno, 8 decennio, 7 secolo. Il campo `cr` e' 1 se la data principale e' precisa
almeno all'anno (solo queste voci vanno nei giochi di ordinamento cronologico).

## Prossima fase

- `tools/pubblica_storia.py`: file finali per l'app (dopo aver visto i numeri).

### Se QLever risponde 429

Il conteggio riparte dalla cache, quindi basta rilanciarlo. Per avere comunque un riassunto anche quando una classe non si scarica:

```
python tools/conta_storia.py --parziale
```

La classe che fallisce viene saltata (con un avviso) e le altre vanno avanti. Poi si rilancia senza `--parziale` per completarla.

## Accadde oggi (fase 2b)

Dopo `estrai_storia.py`:

```
python tools/genera_oggi.py
```

Crea `oggi.json` con, per ogni giorno del calendario, i fatti piu' noti con data esatta (nascite e morti di personaggi, inizio di guerre ed eventi). Il file va copiato in `storia-app/src/data/oggi.json`. I giorni senza fatti usano il giorno piu' vicino.
