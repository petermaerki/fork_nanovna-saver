Varianten

- hinzufügen zu NanoVna Saver
- eigenes Ding

## Links

* uvx --from git+https://github.com/NanoVNA-Saver/nanovna-saver NanoVNASaver
* ```bash
  uv venv
  source .venv/bin/activate

  uv pip install git+https://github.com/NanoVNA-Saver/nanovna-saver.git
  python
  >>> NanoVNASaver
  ```

## Implementation

* Variante local stdin/stdout: Proof of concept NanoVNA
* Variante local QT
* Variante local NiceGUI (lokaler http-server prozess. Zugriff via http://localhost:8000)
* BLOCKER Variante browser pyscript (analog https://github.com/petermaerki/magloop_field)
* Variante browser pyscript (analog https://github.com/petermaerki/magloop_field)
  * Reimplement full VNA logic in pydiode
  * Will never work on local installations

# Eigenes Ding
ISP-MagLoopMeter
Genau eine Seite.
Minimalistisch, wie ein Multimeter.
Linux und Windows.
Wer mehr möchte: NanoVna Saver

Webseite statt installation?

Vorteile: flexibel, schnell.
Nachteil: weniger verbreitet. Kein Beitrag NanoVNA

## Device
Nach dem Aufstarten wird nach möglichen Devices gesucht. Falls es eines hat: verbinden.
Keines: "es hat keines, anschliessen und neu starten"
Mehrere: Anzeige "bitte nur eines anschliessen und neu starten."

# 50 ms


## Kalibration
Keine Kalibration vorhanden:
Kalibration nur SOL
Drei tasten und smith:
"Short"
"Open"
"Load"
Drei linien im Smith. 
Filenamen, Taste save.

Wird in bestimmten Folder abgespeichert. Web-cookie?

Es hat ein Kalibratonsfile:
Wird geladen und gebraucht.
Filename wird angezeigt.

Der typische Benuter macht das genau einmal. Von da an ist es fix.

## Gebrauch
SW starten. Es wird sofort gescannt und angezeigt.
Checkbox weg: stop sweep, sweep wo es nicht stört.
Eingabefrequenz: set f Hz

Weitere optionen versteckt in einem File welches beim Starten gelesen wird.





