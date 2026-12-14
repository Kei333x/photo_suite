# Photo Suite

Suite di strumenti foto per Windows: conversione HEIC e altri formati, ottimizzazione, collage, rinomina in blocco, pulizia dei metadati e gestione delle carte PSA tramite AI.

**Avvio:** doppio clic su `PhotoSuite.exe`. Non serve Python installato.

---

## Come si usa

1. **Aggiungi i file**: trascinali (o trascina intere cartelle) nella finestra, usa *+ Aggiungi file* / *+ Cartella*, oppure trascinali direttamente sull'icona dell'exe. Spunta *Sottocartelle* per includere anche il contenuto delle sottocartelle.
2. **Scegli lo strumento** dal menu a sinistra.
3. **Imposta le opzioni** nel pannello a destra e premi il pulsante in basso.

Le azioni si applicano **ai file selezionati**; se non ne selezioni nessuno, **a tutti** i file della lista (la riga sotto la lista indica sempre a cosa si applicheranno).
A fine operazione la barra di stato mostra il risultato e il pulsante **Apri cartella** apre la cartella di destinazione.

### Scorciatoie

| Tasto | Azione |
|---|---|
| `Ctrl+O` | Aggiungi file |
| `Ctrl+A` | Seleziona tutti i file |
| `Canc` | Rimuovi i file selezionati dalla lista (non dal disco) |
| Doppio clic | Apri il file con il visualizzatore di Windows |
| ▲ ▼ | Sposta i file selezionati (l'ordine conta per i collage) |

---

## Strumenti

### ⇄ Converti e ottimizza
- **Formati letti:** HEIC/HEIF, JPG, PNG, WEBP, AVIF, TIFF, BMP, GIF, JFIF.
- **Formati in uscita:** JPG, PNG, WEBP, AVIF oppure *Originale* (stesso formato, utile per ridimensionare o comprimere soltanto).
- **Qualità** da 40 a 100 (formati con perdita).
- **Ridimensiona** per lato lungo (non ingrandisce mai), larghezza, altezza o percentuale.
- **Peso massimo per file** in KB: la qualità viene ridotta automaticamente fino a rientrare nel limite e, se non basta, viene ridotta anche la risoluzione.
- **Metadati:** mantieni, rimuovi solo il GPS oppure rimuovi tutto.
- **Filigrana** di testo, con posizione e opacità regolabili.
- **Destinazione:** accanto agli originali, nella sottocartella `convertite`, oppure in una cartella a scelta; suffisso opzionale (es. `_web`). I file esistenti non vengono mai sovrascritti (si aggiunge `_1`, `_2`, …).
- **Elimina originali** dopo la conversione (chiede conferma).
- **Preset rapidi:**

| Preset | Impostazioni |
|---|---|
| HEIC → JPG | JPG qualità 95, dimensioni e metadati invariati |
| Web | WEBP 80, lato lungo 1920 px, nessun metadato |
| Email | JPG 75, lato lungo 1280 px, max 500 KB, senza GPS |
| Social | JPG 90, larghezza 1080 px, nessun metadato |
| Vinted/eBay | JPG 85, lato lungo 1600 px, nessun metadato |

L'orientamento della foto (rotazione EXIF degli smartphone) viene sempre applicato correttamente.

### ▦ Collage
- **Unico collage:** tutti i file in un'unica immagine; ti chiede dove salvarla (JPG o PNG).
- **A coppie:** un collage ogni 2 file, nell'ordine della lista (es. fronte + retro), salvato come `NomePrimoFile_collage.jpg` accanto al primo file.
- **Disposizione:** griglia (colonne automatiche o da 1 a 6), orizzontale o verticale.
- **Adattamento:** *Adatta* mostra l'intera immagine, *Riempi* ritaglia per riempire la cella.
- **Spaziatura, margine** e **colore di sfondo** regolabili.
- **Anteprima** prima di salvare.

### ✎ Rinomina in blocco
Schema del nome con segnaposto (cliccali per inserirli):

| Segnaposto | Significato |
|---|---|
| `{nome}` | nome originale |
| `{n}` / `{n:03}` | numero progressivo (`{n:03}` → 001, 002, …) |
| `{data}` / `{ora}` | data e ora di scatto EXIF (se manca, la data di modifica del file) |
| `{cartella}` | nome della cartella |
| `{larghezza}` / `{altezza}` | dimensioni in pixel |

Sono disponibili anche numero iniziale, trova/sostituisci e maiuscole/minuscole. L'anteprima si aggiorna mentre scrivi.
**↶ Annulla** ripristina l'ultima rinomina (anche quelle fatte da *Carte PSA*), finché l'app resta aperta.

### ⌖ Metadati e privacy
- Mostra i dati del file selezionato: fotocamera, obiettivo, data di scatto, esposizione e **posizione GPS** (segnalata con ⚠).
- **Rimuovi tutti** i metadati oppure **solo il GPS**.
- Salva una **copia `_clean`** oppure **sovrascrive** l'originale.
- Sui JPEG la pulizia avviene **senza ricompressione**: la qualità resta identica. Il profilo colore viene sempre mantenuto.

### ★ Carte PSA · AI
Per le foto di carte gradate PSA (richiede una chiave OpenRouter, vedi *Impostazioni*).

1. **Analizza:** l'AI riconosce fronte/retro, nome, numero della carta, seriale (cert) e voto. Analizza 4 foto in parallelo e non ripete l'analisi su file già analizzati.
2. **Rinomina:** `Nome_Numero_XXX_front.jpg` / `Nome_Numero_XXX_back.jpg` (XXX = ultime 3 cifre del seriale).
3. **Collage:** fronte | retro affiancati, salvati come `Nome_Numero_Seriale.jpg` nella cartella del fronte.

Fronte e retro vengono abbinati **tramite il seriale**, in qualsiasi ordine. Se nel lotto c'è solo il retro, il nome viene preso da un file `…_XXX_front` già presente nella stessa cartella.
I passi 2 e 3 eseguono automaticamente l'analisi, se non è già stata fatta.

### ⚙ Impostazioni
- **Chiave API OpenRouter** e **modello** (predefinito `google/gemini-2.5-flash`), con il pulsante *Verifica chiave*.
- Tema **scuro/chiaro** (selettore in basso a sinistra).

Le impostazioni (chiave, ultime opzioni usate, tema) sono salvate in `%APPDATA%\PhotoSuite\settings.json`, **non** dentro l'exe. In alternativa la chiave può essere fornita con la variabile d'ambiente `OPENROUTER_API_KEY`.

---

## Per lo sviluppo

### Struttura

```
photo_suite\
├── PhotoSuite.py        punto di avvio
├── build.bat            crea l'exe con PyInstaller
├── requirements.txt
├── assets\              icona (icon.ico, icon.png)
└── photo_suite\
    ├── core.py          elaborazione immagini: conversione, collage, rinomina, metadati
    ├── ai.py            analisi delle carte PSA via OpenRouter
    ├── settings.py      lettura e scrittura di settings.json
    └── ui.py            interfaccia (customtkinter + tkinterdnd2)
```

`core.py` e `ai.py` non dipendono dall'interfaccia e si possono usare anche da script.

### Eseguire dal sorgente
```
pip install -r requirements.txt
python PhotoSuite.py [file o cartelle da caricare]
```
Testato con Python 3.14, Pillow 12, pillow-heif 1.4 e customtkinter 6.

### Creare l'exe
```
build.bat
```
Produce `dist\PhotoSuite.exe` (file unico, circa 42 MB).

---

## Problemi comuni

| Problema | Soluzione |
|---|---|
| *Chiave API mancante* o errore 401 nelle Carte PSA | Inserisci o rigenera la chiave in Impostazioni e premi *Verifica chiave* |
| Un file compare come «illeggibile» | Il file è danneggiato o non è un'immagine supportata |
| Il primo avvio dell'exe è lento | È normale: l'exe a file unico si estrae in una cartella temporanea |
| Windows SmartScreen blocca l'exe | *Ulteriori informazioni* → *Esegui comunque* (l'exe non è firmato digitalmente) |

## Cronologia
- **1.0** — Prima versione: unisce Collage Maker e HEIC to JPG. Nuova interfaccia, conversione multi-formato con preset, rinomina con annullamento, pulizia dei metadati e flusso PSA con una sola chiamata AI per foto.
