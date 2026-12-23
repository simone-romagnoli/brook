# Dettatura vocale a parola chiave per Linux/KDE

Istruzioni per Claude Code. Leggi tutto prima di scrivere codice, poi procedi
una fase alla volta. Alla fine di ogni fase mostra il risultato delle verifiche
e **fermati ad aspettare il mio ok**.

Nome provvisorio del progetto e del comando: `brook`.

Tutte queste istruzioni sono in italiano, ma ogni pezzo di codice deve essere rigorosamente in inglese.
Anche interfaccia, istruzioni, qualsiasi cosa deve essere in inglese ad esclusione di queste istruzioni.

## 1. Cosa deve fare

Un'applicazione sempre attiva in background che scrive quello che dico nel punto
in cui si trova il cursore, in **qualsiasi** programma: editor, terminale,
browser, file di testo.

1. Dico **"brook start"**: inizia a trascrivere.
2. Parlo. Mentre parlo, il testo compare dove sta il cursore.
3. Dico **"brook stop"**: finisce di scrivere le ultime parole e torna in attesa.
4. Una barretta in alto mostra lo stato e mi permette di spegnere l'ascolto.

## 2. Regole che non si possono violare

- **Non inviare mai niente.** Il programma non preme mai Invio, in nessun caso e
  con nessuna opzione. Prima di scrivere, sostituisci ogni a capo, tabulazione e
  carattere di controllo con uno spazio.
- **"brook start" e "brook stop" non devono comparire nel testo scritto.** Ciò che dico dopo
  "brook stop" non va trascritto.
- **Trascrivi solo tra "brook start" e "brook stop".** Una pausa lunga non ferma la
  dettatura: la ferma solo "brook stop" o lo spegnimento manuale.
- **Tutto in locale.** Nessun audio o testo esce dal PC. La rete serve solo a
  scaricare i modelli durante l'installazione.
- **Niente tracce.** Non salvare audio e non scrivere nei log il testo dettato.
- **Spento significa spento.** Con l'ascolto disattivato il microfono va chiuso
  davvero, non solo ignorato.
- **La barretta non deve mai rubare il focus** alla finestra in cui scrivo.

## 3. Il mio ambiente

- Linux con KDE Plasma, shell bash.
- Processore AMD Ryzen serie 3000 con grafica integrata "Picasso".
  **Nessuna GPU utilizzabile**: tutto deve girare su CPU.
- Lingua dettata: italiano, con termini tecnici in inglese.

Rileva tu il resto prima di iniziare e riportamelo:

```bash
cat /etc/os-release | head -3
echo "$XDG_SESSION_TYPE / $XDG_CURRENT_DESKTOP"
plasmashell --version
python3 --version
nproc; free -h
pactl info | grep -i "server name"
command -v xdotool ydotool kwin-type wl-copy xclip arecord parec
```

## 4. Tecnologie

| Compito | Scelta | Motivo |
|---|---|---|
| Parole chiave | **Vosk**, `vosk-model-small-it-0.22` (circa 50 MB), con grammatica ristretta | Le parole si cambiano nel file di configurazione, senza addestrare niente |
| Trascrizione | **Nemotron 3.5 ASR Streaming** multilingue 0.6B (chunk 560 ms, `int8`) con **sherpa-onnx**, CPU | Testo in tempo reale, mentre parlo |
| Interfaccia | **PySide6-Essentials** | Barretta e icona nella tray |
| Audio | `parec` o `arecord` come processo figlio, 16 kHz mono 16 bit | Leggero; terminare il processo chiude davvero il microfono |
| Avvio automatico | servizio **systemd utente** | Riparte da solo dopo un errore |

Note utili:

- Versioni fissate in `pyproject.toml`, installate su Python 3.13:
  `vosk==0.3.45`, `sherpa-onnx==2.0.4`, `PySide6-Essentials==6.9.3`, `numpy>=2`.
  `faster-whisper==1.2.1` e `av<19` servono solo agli script della fase 0:
  l'applicazione non li usa.
- Modello: `sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11`
  (download 475 MB, licenza OpenMDW-1.1), con SHA-256 verificato.
- Passa a sherpa-onnx array numpy `float32`, non file.
- Misurato sul mio PC con 4 thread: fattore tempo reale circa 0,6, circa 1 GB di
  RAM, circa 1,2 s di ritardo del testo rispetto alla voce.
- Se una scelta si rivela sbagliata sul mio PC, dimmelo con i dati e proponi
  un'alternativa. Non cambiarla in silenzio.

## 5. Come funziona

### Stati

```text
SPENTO  <-- clic sulla barretta -->  ATTESA
ATTESA  -- "brook start" -->  DETTATURA
DETTATURA  -- "brook stop" -->  CHIUSURA (scrive le ultime parole)  -->  ATTESA
qualsiasi stato  -- clic o comando -->  SPENTO (scarta l'audio in corso)
```

### Parole chiave

- Usa un `KaldiRecognizer` con grammatica `["brook start", "brook stop", "[unk]"]`,
  costruita dalla configurazione.
- Accetta una parola chiave solo se nel risultato **finale** di Vosk entrambe le
  parole hanno confidenza almeno 0,9 (`SetWords`).
  - Inizio: quando la frase compare nei risultati parziali per 5 blocchi
    consecutivi da 100 ms, chiedi subito il risultato finale (`FinalResult`) e
    controlla la confidenza.
  - Fine: aspetta il risultato finale di Vosk, senza forzarlo.
  - Misurato in fase 0 (20 ripetizioni isolate per frase e 5 minuti di parlato):
    inizio 2 mancate su 20 e 0 falsi avvii, circa 0,5 s di ritardo; fine 0
    mancate e 1 falso arresto, circa 0,8 s. Le soglie sono scelte sugli stessi
    dati: ricontrollale nell'uso reale.
- In ATTESA conta solo la parola di inizio. In DETTATURA conta solo quella di fine.
- All'avvio controlla che le due parole siano nel vocabolario del modello
  (`model.vosk_model_find_word` o l'avviso di Vosk). Se una manca, mostra un
  errore chiaro: non partire facendo finta di niente.

### Taglio dell'audio

- Attiva i tempi delle parole (`SetWords`).
- La dettatura inizia dalla **fine** di "brook start": "brook start scrivi ciao" detto senza
  pause deve produrre "Scrivi ciao". Tieni un piccolo buffer circolare.
- La dettatura termina all'**inizio** di "brook stop".
- Come seconda sicurezza, elimina la parola chiave se compare ai bordi del testo
  trascritto. Non toccare parole simili nel mezzo della frase.

### Trascrizione

- Usa un `OnlineRecognizer` di sherpa-onnx con
  `stream.set_option("language", "it")`, 4 thread.
- Il modello si carica all'avvio (circa 4 s) e resta in memoria, ma riceve audio
  solo in DETTATURA e CHIUSURA.
- Il testo è solo in aggiunta: le parole già emesse non vengono riviste, quindi
  si scrivono man mano e non serve mai cancellare.
- **Trattieni le ultime parole.** "brook stop" viene riconosciuto in ritardo: per
  non scriverlo, scrivi il testo solo dopo circa 1 secondo (almeno quanto serve a
  Vosk per decidere, e mai meno delle ultime due parole). Se arriva "brook stop",
  scarta la frase e tutto ciò che segue, poi scrivi il resto. Se non arriva,
  scrivi le parole trattenute, anche se sto facendo una pausa. Questo ritardo si
  somma a quello del modello.
- In CHIUSURA dai al modello un po' di silenzio per fargli emettere le ultime
  parole che precedono "brook stop".
- Trascrivi in un thread separato, con una coda che mantiene l'ordine. La cattura
  audio e l'interfaccia non devono mai bloccarsi.
- Metti uno spazio tra una dettatura e la successiva.
- Limite noto: punteggiatura e maiuscole in italiano sono incostanti.

### Scrittura nella finestra attiva

È la parte più rischiosa. Isolala dietro un'interfaccia unica `scrivi(testo)` con
più implementazioni, scelta in automatico o dalla configurazione.

Metodo scelto in fase 0: **xdotool** (sessione X11, verifica superata).

- **X11:** `xdotool type --clearmodifiers -- "testo"`.
- **Wayland:** `wtype` **non funziona** su KDE, perché KWin non implementa il
  protocollo richiesto. Prova in quest'ordine e tieni il primo che supera i test:
  1. `kwin-type`, se disponibile o installabile in modo pulito;
  2. appunti + incolla: copia il testo negli appunti **e** nella selezione
     primaria con `wl-copy`, poi invia `Shift+Insert` con `ydotool`. Funziona sia
     negli editor sia in Konsole, dove `Ctrl+V` non va bene.
- Non usare `ydotool type` per il testo: ragiona con la tastiera americana e
  sbaglia le lettere accentate.
- Se usi gli appunti, ripristina il contenuto precedente e fai in modo che
  Klipper non salvi il testo dettato (tipo MIME `x-kde-passwordManagerHint`).
- Il servizio `ydotoold` richiede accesso a `/dev/uinput`. Spiegami cosa comporta
  e chiedimi conferma prima di cambiare gruppi o regole udev.

## 6. Interfaccia

Una barretta come quella di Teams quando si condivide lo schermo:

- circa 180x28 px, in alto al centro, senza bordi, angoli arrotondati, sempre in
  primo piano, trascinabile; ricorda la posizione;
- la possibilità di cambiare lingua di trascrizione tra italiano e inglese;
- un pallino colorato, un testo breve e un pulsante:

| Stato | Colore | Testo |
|---|---|---|
| SPENTO | grigio | Spento |
| ATTESA | verde | In attesa |
| DETTATURA | rosso | Sto scrivendo |
| CHIUSURA | giallo | Un attimo... |
| errore | arancione | breve descrizione |

- Clic sul pulsante: accende o spegne l'ascolto.
- Clic destro: apri configurazione, riavvia, nascondi barretta, esci.
- Icona nella tray con le stesse voci, per ritrovare la barretta se è nascosta.

Su Wayland una finestra normale non può scegliere la propria posizione né restare
in primo piano. Avvia l'interfaccia con `QT_QPA_PLATFORM=xcb`, cioè tramite
XWayland. Imposta `WindowStaysOnTopHint`, `FramelessWindowHint`, `Tool`,
`WindowDoesNotAcceptFocus` e `WA_ShowWithoutActivating`.

## 7. Configurazione

File `~/.config/brook/config.toml`, creato con questi valori se manca:

```toml
[parole]
inizio = "brook start"
fine = "brook stop"

[trascrizione]
lingua = "it"
thread = 4

[audio]
dispositivo = ""         # vuoto = microfono predefinito

[scrittura]
metodo = "auto"          # auto, xdotool, kwin-type, incolla

[interfaccia]
mostra_barretta = true
acceso_all_avvio = true
```

Con valori non validi, indica la riga sbagliata e cosa ci si aspetta.

## 8. Comandi

```bash
brook start
brook stop
brook status
brook test       # controlla microfono, modelli e scrittura
```

Comunicano con l'applicazione tramite un socket Unix in `$XDG_RUNTIME_DIR`, con
permessi 0600. Deve poter girare una sola istanza alla volta.

## 9. Installazione

- `install.sh` in bash: si può rieseguire senza danni, non usa `sudo` di nascosto
  ed elenca i pacchetti di sistema mancanti con il comando per installarli.
- Crea un ambiente virtuale in `~/.local/share/brook/`, scarica lì i modelli,
  mette il comando in `~/.local/bin/` e la voce nel menu di KDE.
- Installa e abilita un servizio systemd utente legato a
  `graphical-session.target`, con `Restart=on-failure`.
- `uninstall.sh` rimuove tutto; chiede prima di cancellare la configurazione.
- Le dipendenze Python hanno versioni fissate in `pyproject.toml`.

## 10. Fasi

### Fase 0: verifiche sul mio PC (nessuna applicazione)

Script piccoli, da buttare. Servono a scoprire subito cosa non funziona.

1. **Scrittura:** scrivi `Perché no? È così: città, €10` in Kate, Konsole,
   browser e IntelliJ IDEA. Io metto a fuoco la finestra, tu lanci con 5 secondi
   di ritardo.
2. **Parole chiave:** controlla che "brook start" e "brook stop" siano riconosciute. Fammi
   registrare 20 volte ciascuna e 5 minuti di parlato normale senza dirle.
   Riportami parole mancate e falsi avvii.
3. **Velocità:** misura `tiny`, `base` e `small` su frasi vere di 5 e 10 secondi.
   Riportami tempo, RAM e testo ottenuto.

Mostrami una tabella con i risultati e proponi modello e metodo di scrittura.
**Non continuare senza il mio ok.** Cancella le registrazioni alla fine.

Esito (fase chiusa): scrittura con `xdotool`; parole chiave "brook start" e
"brook stop" con Vosk e soglia di confidenza; trascrizione con Nemotron al posto
di Whisper; registrazioni cancellate.

### Fase 1: motore

Audio, parole chiave, taglio, trascrizione. Output solo sul terminale.
Test automatici su file audio, senza microfono.

### Fase 2: scrittura nelle finestre

Collega il motore al metodo scelto nella fase 0.

### Fase 3: barretta, tray e comandi

### Fase 4: installazione e servizio

Prova installazione, riavvio della sessione, disinstallazione.

## 11. Criteri di accettazione

- [ ] "brook start ... brook stop" scrive il testo giusto in Kate, Konsole, browser e IDEA.
- [ ] "brook start" e "brook stop" non compaiono mai nel testo.
- [ ] Dettando in Claude Code il testo resta nel prompt e non parte.
- [ ] Un test automatico verifica che nessun percorso produca Invio, `\n` o `\r`.
- [ ] Le lettere accentate e l'apostrofo sono corretti.
- [ ] Cliccare la barretta non toglie il cursore dalla finestra in cui scrivo.
- [ ] Da SPENTO il microfono non risulta in uso (`pactl list source-outputs`).
- [ ] Cambiando le parole nella configurazione e riavviando, funzionano le nuove.
- [ ] In ATTESA usa in media meno del 10% di un core. Se non ci arrivi, riportami
      il valore misurato.
- [ ] Staccando e riattaccando il microfono, l'applicazione si riprende da sola.
- [ ] Dopo il riavvio della sessione è attiva senza che io faccia niente.

## 12. Come lavorare

- Python 3.11 o superiore, codice semplice, pochi file, niente astrazioni inutili.
- Un commit per fase. Un `README.md` breve con installazione, uso e problemi noti.
- Se qualcosa non puoi verificarlo da solo (microfono, focus, schermo), dimmi
  esattamente cosa provare. Non dichiararlo funzionante.
- Non aggiungere funzioni che non sono in questo documento. Proponimele a parte.
