# Igir GUI

Frontend desktop per [Igir](https://igir.io/), costruito in Python con FastAPI e `pywebview`. L'interfaccia viene servita solo su `127.0.0.1` e si apre in una finestra nativa.

## Requisiti

- Python 3.10 o successivo
- Node.js LTS/npm nel `PATH` per il fallback `npx igir@latest`, oppure un eseguibile Igir scaricato localmente
- Backend di `pywebview` disponibile sul sistema (su Windows WebView2; normalmente già incluso in Windows 10/11)
- `uv`, installabile seguendo la [guida ufficiale](https://docs.astral.sh/uv/getting-started/installation/)

## Avvio

```powershell
uv sync
uv run app.py
```

Per avviare solo il server web (senza finestra desktop):

```powershell
uv run uvicorn app:app --host 127.0.0.1 --port 8000
```

Questo comando serve solo per lo sviluppo via browser; per la finestra standalone usare `uv run app.py`.

## Build Windows EXE

Da PowerShell, nella cartella del progetto:

```powershell
.\build.ps1
```

Lo script sincronizza anche il gruppo di dipendenze `build` e crea l'eseguibile standalone `dist\IgirGUI.exe` con PyInstaller. L'icona Windows e l'icona della finestra vengono generate da `resources\igir-gui.ico`; il browser usa la variante SVG in `static\igir-gui.svg`. La prima build può richiedere più tempo; per avviare il programma serve WebView2 installato su Windows.

## Uso

All'avvio, seleziona un eseguibile Igir oppure lascia vuoto il campo per usare `npx`, quindi premi **Verifica prerequisiti**. La verifica esegue Igir con `--help` (Igir mostra la versione nel banner e non supporta `--version`); solo se il comando termina correttamente si sbloccano configurazione e profili. Con `npx`, il primo controllo può scaricare la versione corrente e richiede una connessione internet.

1. Inserisci input ROM e, quando richiesto dai comandi, i DAT e la directory di output. Nella finestra desktop puoi usare **Sfoglia** per selezionare cartelle o file dal filesystem; le selezioni multiple si aggiungono ai percorsi già inseriti.
2. Scegli le operazioni e le opzioni; l'anteprima CLI viene aggiornata automaticamente.
3. Usa **Anteprima** per verificare la configurazione senza eseguire Igir. Il pulsante **Avvia** chiede conferma prima di lanciare il processo.
4. Segui stdout/stderr nel registro; **Stop** invia una richiesta di terminazione al processo.
5. Salva e riusa profili. Seleziona un profilo esistente per aggiornarlo con **Salva**; usa **Salva con nome** per crearne uno nuovo (se il nome esiste già, la GUI chiede conferma prima di sovrascriverlo). I profili sono memorizzati in `%APPDATA%\IgirGUI\profiles.json` su Windows o `~/.config/IgirGUI/profiles.json` su Linux/macOS.
6. Nella sezione **Aggiornamenti Igir**, controlla la versione pubblicata su npm. Se usi `npx`, **Aggiorna Igir** scarica/risolve la versione `latest` e ne mostra la versione nel registro. Se hai impostato un eseguibile personalizzato, la GUI può confrontarne la versione ma l'aggiornamento del binario va eseguito manualmente secondo il metodo con cui è stato installato.
7. Nella sezione **Scarica DAT**, Redump consente di scegliere il sistema, mentre TOSEC e MAME scaricano l'ultima release pubblica. **Usa la cartella DATs in Igir** aggiunge al comando il percorso che contiene i download.

I DAT vengono salvati in `DATs\` accanto al progetto avviato da sorgente o accanto all'EXE. Gli archivi vengono scaricati in modo atomico e verificati prima di essere conservati. No-Intro apre la pagina ufficiale DAT-o-MATIC: il sito richiede che l'utente legga e accetti i propri termini, quindi il download va avviato manualmente e salvato in `DATs\No-Intro`.

Fonti: [DAT-o-MATIC](https://datomatic.no-intro.org/index.php?page=download&op=daily&s=64), [Redump](https://redump.info/downloads), [TOSEC](https://www.tosecdev.org/downloads/category/22-datfiles), [MAME ListXML](https://www.mamedev.org/release.html). I siti e le release sono gestiti dai rispettivi progetti e possono cambiare; la GUI segnala gli errori di rete o di formato nel registro.

Se l'interfaccia segnala che `npx` non è riconosciuto, installa Node.js LTS dalla [pagina ufficiale](https://nodejs.org/en/download/) e riavvia Igir GUI (serve a ricaricare il `PATH`). In alternativa, seleziona un eseguibile Igir dal campo **Eseguibile Igir**: non sarà necessario Node.js/npm.

I comandi vengono passati a `subprocess` come argomenti distinti (senza shell), mentre il testo mostrato è la forma quotata per il sistema operativo. Le opzioni sono adattate all'interfaccia CLI documentata da Igir; verificare la compatibilità con la versione installata prima di una scrittura distruttiva.

## Log e diagnostica

L'applicazione scrive log rotanti in `logs\igir-gui.log` (fino a 5 file di backup, 5 MiB ciascuno). Nella GUI puoi scegliere il livello `DEBUG`, `INFO`, `WARNING` o `ERROR` e scaricare un bundle ZIP con log e informazioni essenziali di runtime. `DEBUG` include gli argomenti Igir e le righe di output; può quindi contenere percorsi locali e va condiviso solo dopo averlo controllato.

Quando esegui il sorgente, i log si trovano nella cartella `logs` del progetto; con l'EXE vengono creati nella cartella `logs` accanto a `dist\IgirGUI.exe`.

## Gestione ambiente con uv

Le dipendenze e i vincoli del progetto sono definiti in `pyproject.toml`; `uv.lock` blocca le versioni risolte. Dopo aver modificato le dipendenze, esegui `uv lock` e poi `uv sync`. Per lanciare i test: `uv run python -m unittest discover -s tests -v`.

## Struttura

- `app.py`: avvio finestra e API FastAPI locale
- `igir_gui/command.py`: configurazione tipizzata e builder argv
- `igir_gui/dats.py`: cataloghi e download verificati delle release DAT pubbliche
- `igir_gui/updates.py`: controllo versione npm e aggiornamento della versione npx
- `igir_gui/logging_config.py`: log rotanti e livelli configurabili
- `igir_gui/profiles.py`: persistenza JSON dei profili
- `igir_gui/runner.py`: gestione processo Igir e eventi log
- `static/`: frontend HTML/CSS/JavaScript
- `build.ps1`: build PyInstaller per Windows
- `tests/`: test mirati al builder CLI

## Nota di sicurezza

Igir opera sui file indicati. In particolare `move`, `clean`, `--overwrite` e `--overwrite-invalid` possono spostare o modificare dati. Controlla sempre percorsi e anteprima prima di avviare.
