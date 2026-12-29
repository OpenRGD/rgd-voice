# OpenRGD Voice Studio

Laboratorio audio locale e indipendente da robot, microfono, speaker e host.
Supporta STT locale e cloud, TTS locale e cloud, confronto A/B, controlli
espressivi e stima dei consumi. Nessun accesso ai motori o alla seriale robot.

## Avvio

Usa un ambiente Python dedicato e le dipendenze provider revisionate per il
tuo sistema. Sono richiesti gli strumenti audio host compatibili con
PulseAudio; FFmpeg è opzionale per gli effetti. Nessuna installazione di pesi
automatica.

    python -m pip install -e .
    python -m unittest discover -s tests -v
    RGD_VOICE_VISUAL_FEEDBACK=0 python server.py

Apri http://127.0.0.1:8765.

- Dispositivi audio: seleziona e salva ingresso e uscita espliciti.
- Catalogo: scarica soltanto i modelli desiderati.
- Laboratorio: registra/trascrivi, genera/riproduci una voce; il cloud
  richiede consenso esplicito.
- Salva voce predefinita: profilo audio del contesto configurato, non
  identità robotica verificata. Non cambia l'account del provider.
- Benchmark e costi: risultati e stime locali; i test automatici non
  certificano qualità acustica o connettività fisica.

Configurazione, compatibilità, migrazione e VAD facoltativo:
[VOICE-UNIVERSAL-01A](docs/VOICE-UNIVERSAL-01A.md).

La porta resta locale. Nessuna installazione tramite Console o ownership
PERIPH è ancora attestata. I report storici dei prototipi non sono
istruzioni operative per una nuova installazione.
