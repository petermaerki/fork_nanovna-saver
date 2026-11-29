# Chat: NanoVNA SAA2 -- serielle Kommunikation und Browser-Auswertung

**Datum:** 29. November 2026

------------------------------------------------------------------------

## Nutzer: Erkläre Kommunikation seriell zu NanoVNA SAA2

## ChatGPT

Der **NanoVNA SAA2** kommuniziert mit dem PC über eine serielle
USB-Verbindung. Für den PC sieht das Gerät normalerweise wie ein
virtueller COM-Port aus (unter Linux beispielsweise `/dev/ttyACM0`).

Wichtig ist: Es handelt sich nicht um eine klassische serielle
RS232-Verbindung, sondern um **USB CDC (USB Communications Device
Class)**. Die Daten werden über USB übertragen, aber aus Sicht der
Software wie über eine serielle Schnittstelle behandelt.

### 1. Kommunikationsaufbau

``` text
PC – NanoVNA Saver
  Python / pyserial
       ↕
USB CDC – virtueller serieller Port
       ↕
NanoVNA SAA2 Firmware
  Befehlsverarbeitung und Messwerterfassung
```

### 2. Wie läuft die Kommunikation ab?

Grundsätzlich gibt es zwei Richtungen:

-   **PC → NanoVNA:** Der PC sendet Befehle, beispielsweise zur
    Einstellung der Start- und Stoppfrequenz oder zur Anforderung eines
    Sweeps.
-   **NanoVNA → PC:** Das Gerät liefert Messdaten zurück, beispielsweise
    Frequenzpunkte und komplexe S-Parameter.

Die Kommunikation ist typischerweise befehlsorientiert: Der PC fordert
etwas an, das Gerät antwortet.

### 3. Binärprotokoll

Der SAA2 verwendet ein registerbasiertes Binärprotokoll. Es gibt keine
lesbaren Befehle wie `scan 1M 30M 100`.

Die wichtigsten Befehle:

  Opcode   Funktion   Aufbau
  -------- ---------- --------------------------
  `0x10`   READ       Opcode, Adresse
  `0x11`   READ2      Opcode, Adresse
  `0x12`   READ4      Opcode, Adresse
  `0x18`   READFIFO   Opcode, Adresse, Anzahl
  `0x20`   WRITE      Opcode, Adresse, Wert
  `0x21`   WRITE2     Opcode, Adresse, 2 Bytes
  `0x22`   WRITE4     Opcode, Adresse, 4 Bytes
  `0x0D`   INDICATE   Statusabfrage

Beispiel:

``` text
20 23 01
```

Bedeutet: Schreibe den Wert `0x01` in das Register `0x23`.

Die Befehle haben unterschiedliche Längen. Es gibt weder Zeilenumbrüche
noch Trennzeichen zwischen den Befehlen.

### 4. Wie werden Messdaten übertragen?

Der SAA2 verwendet einen FIFO für die Messdaten.

Der grundsätzliche Ablauf ist:

1.  PC konfiguriert den Frequenzbereich.
2.  PC konfiguriert die Anzahl der Messpunkte.
3.  PC startet bzw. konfiguriert den Sweep.
4.  Der SAA2 führt die Messung durch.
5.  PC liest die Messdaten aus dem FIFO.
6.  Die Daten werden vom PC interpretiert und in S-Parameter
    umgerechnet.

Die Messdaten liegen binär vor. Es werden unter anderem Real- und
Imaginärteile der Messsignale übertragen.

### 5. Python: Serielle Verbindung

``` python
import serial

ser = serial.Serial(
    port="/dev/ttyACM0",
    baudrate=115200,
    timeout=1
)

# Beispiel: WRITE Register 0x23 mit Wert 0x01
ser.write(bytes([0x20, 0x23, 0x01]))

ser.close()
```

Die Baudrate ist bei USB CDC normalerweise nicht maßgeblich für die
tatsächliche Übertragungsgeschwindigkeit.

Wichtig: Ein anderes Programm wie NanoVNA-Saver darf nicht gleichzeitig
den seriellen Port geöffnet haben.

### 6. Dokumentation und Quellcode

-   [NanoRFE -- Herstellerseite](https://www.nanorfe.com/)
-   [SAA2 User Manual -- Appendix II: USB data
    interface](https://www.randl.com/man2/nanovna/saa2n.pdf)
-   [NanoVNA2-Firmware auf
    GitHub](https://github.com/nanovna/NanoVNA2-firmware)

Für eine schnelle Resonanzsuche sind besonders die Konfiguration des
Sweeps und das Auslesen des FIFO interessant.

------------------------------------------------------------------------

## Nutzer: Sind andere VNA ähnlich?

## ChatGPT

Ja, aber es gibt deutliche Unterschiede. Der SAA2 ist mit seinem
direkten binären Registerprotokoll eher speziell. Viele andere VNAs
verwenden einen standardisierten Fernsteuerungsmechanismus namens
**SCPI**.

### Vergleich verschiedener VNA

  Gerät / Hersteller   Schnittstelle    Protokoll
  -------------------- ---------------- ------------------------------
  NanoVNA-H / H4       USB Serial       Textbasiertes UART-Protokoll
  NanoVNA SAA2 / V2    USB Serial       Binäres Registerprotokoll
  LibreVNA             USB              Eigenes USB-Protokoll
  Siglent SNA / SVA    USB, LAN         SCPI
  Rigol VNA            USB, LAN         SCPI
  Keysight PNA / ENA   USB, LAN, GPIB   SCPI, VISA, teilweise COM
  Copper Mountain      USB, LAN         SCPI

### 1. SCPI -- der Industriestandard

Bei vielen professionellen VNAs sieht die Kommunikation beispielsweise
so aus:

``` text
:SENS1:FREQ:STAR 1MHz
:SENS1:FREQ:STOP 30MHz
:SENS1:SWE:POIN 201
:INIT:IMM
*OPC?
:CALC1:DATA? SDATA
```

Das sind ASCII-Befehle. Man kann sie relativ einfach mit Python und
PyVISA senden.

Die Messdaten können ebenfalls binär übertragen werden, beispielsweise
als 32-Bit-Floats.

### 2. Was ist schneller?

Interessant ist die Unterscheidung zwischen:

-   Geschwindigkeit der eigentlichen Messung
-   Geschwindigkeit der Datenübertragung
-   Zeit für die Befehlsverarbeitung

SCPI ist nicht grundsätzlich langsam. Auch SCPI-Geräte können Messdaten
sehr effizient binär übertragen.

Der SAA2 hat den Vorteil, dass man relativ direkt auf die Messhardware
zugreifen kann.

### 3. Für die Resonanzsuche

Drei Eigenschaften sind besonders wichtig:

  -----------------------------------------------------------------------
  Eigenschaft                         Bedeutung
  ----------------------------------- -----------------------------------
  Sweep-Konfiguration                 Frequenzbereich schnell ändern

  Messdatenzugriff                    Möglichst wenige Daten übertragen

  Einzelmessung / Streaming           Neue Messwerte ohne vollständigen
                                      Sweep erhalten
  -----------------------------------------------------------------------

Gerade der letzte Punkt ist interessant für eine Anwendung mit einer
magnetischen Loop.

------------------------------------------------------------------------

## Nutzer: Ich möchte VNA im Browser auswerten. PyScript, möglichst unkompliziert alle möglichen VNA

## ChatGPT

Ich würde das als **browserbasierte, herstellerunabhängige
VNA-Auswertesoftware** aufbauen. PyScript ist dafür durchaus geeignet.

Der entscheidende Architekturentscheid: Ich würde die VNA-Kommunikation
von der eigentlichen Auswertung vollständig trennen.

Damit kannst du später neue VNAs unterstützen, ohne die Auswertesoftware
umzuschreiben.

### 1. Vorgeschlagene Architektur

``` text
Browser – VNA Analyzer
  PyScript · Python · NumPy · SciPy · Matplotlib
                 ↕
        Unified VNA Interface
  Frequenz · S11 · S21 · S12 · S22
                 ↕
       Geräte-/Dateiadapter
       /       |        \
     SAA2    SCPI     Touchstone
   USB Binary USB/LAN    File Import
```

Der grosse Vorteil: Die Auswertung kennt überhaupt nicht mehr den
Hersteller des VNA. Sie bekommt immer dieselbe Datenstruktur.

### 2. Einheitliches Datenmodell

Ich würde als gemeinsames Format ein NumPy-basiertes Modell verwenden:

``` python
class VNAData:
    frequency: np.ndarray

    s11: np.ndarray
    s21: np.ndarray
    s12: np.ndarray
    s22: np.ndarray
```

Die S-Parameter sind komplexe Arrays.

Damit kannst du unabhängig vom Gerät rechnen:

-   Smith Chart
-   Impedanz und Admittanz
-   Resonanzfrequenz
-   Bandbreite und Q-Faktor
-   Gruppenlaufzeit
-   Magnitude und Phase
-   Zeitbereichstransformation

### 3. Die eigentliche Schwierigkeit: VNA-Kommunikation

Hier muss man unterscheiden:

  -------------------------------------------------------------------------
  Verbindung              Browser-Zugriff           Aufwand
  ----------------------- ------------------------- -----------------------
  USB Serial / CDC        Web Serial API            Gering bis mittel

  USB-TMC                 WebUSB, geräteabhängig    Mittel bis hoch

  LAN / SCPI              Direkt aus Browser oft    Mittel
                          möglich, aber             
                          CORS/WebSocket-Probleme   

  GPIB                    Nicht direkt              Hoch

  Touchstone-Datei        Datei öffnen              Sehr gering
  -------------------------------------------------------------------------

Eine wichtige Einschränkung: **PyScript kann nicht einfach
`import serial` oder `import pyvisa` verwenden.** Diese Bibliotheken
benötigen Betriebssystemzugriff, den Pyodide im Browser nicht
bereitstellt. Für serielle Geräte gibt es stattdessen die Web Serial
API.

Web Serial funktioniert insbesondere mit Chromium-basierten Browsern und
benötigt HTTPS oder localhost. Es ist keine universelle
Browser-Schnittstelle für sämtliche Messgeräte.

### 4. Zwei Betriebsarten

**Modus A -- Datei importieren**

-   Touchstone `.s1p`, `.s2p`, `.s4p`
-   CSV
-   Herstellerunabhängig
-   Läuft vollständig im Browser

**Modus B -- Live-Verbindung zum VNA**

-   SAA2: eigenes USB-Protokoll
-   SCPI-Geräte: gemeinsamer SCPI-Treiber
-   Andere Geräte: spezifische Adapter
-   Einheitliche Messdaten für die Auswertung

Für Modus B würde ich einen kleinen lokalen Python-Dienst einsetzen.
Dieser kann PyVISA, PySerial und herstellerspezifische Bibliotheken
verwenden. Der Browser kommuniziert mit ihm über WebSocket.

Das ist wesentlich universeller als zu versuchen, sämtliche Geräte
direkt aus PyScript anzusprechen.

### 5. Technischer Aufbau

``` text
Browser / PyScript
  Bedienoberfläche, Auswertung, Grafiken
                 ↕
Lokaler Python-Service
  FastAPI + WebSocket
                 ↕
       +---------+---------+
       |                   |
     PyVISA           Gerätetreiber
 SCPI / USB-TMC       SAA2 / LibreVNA
 USB / LAN / GPIB     weitere Geräte
```

Ich würde das Datenmodell etwas allgemeiner gestalten:

``` python
@dataclass
class VNAData:
    frequency: np.ndarray
    s: np.ndarray
    ports: int
    metadata: dict
```

Dabei hat `s` die Dimension:

``` python
(n_frequency, n_ports, n_ports)
```

So funktioniert dasselbe Modell für 1-, 2- und 4-Port-VNAs.

### 6. Empfohlene Projektstruktur

``` text
vna/
    interface.py
    saa2.py
    nanovna_h.py
    librevna.py
    scpi.py
    touchstone.py

analysis/
    impedance.py
    resonance.py
    bandwidth.py
    smith_chart.py
```

**Empfehlung:** PyScript für die Auswertung, lokaler Python-Service für
die Hardware und Touchstone als universelles Austauschformat.

------------------------------------------------------------------------

## Nutzer: Kann ich vom PC aus bereits um die Kalibration korrigierte Daten auslesen?

## ChatGPT

Ja. **Bei den meisten VNAs kannst du die bereits kalibrierten Messdaten
auslesen.** Du musst dabei allerdings zwischen Rohdaten und korrigierten
Messdaten unterscheiden.

Ein VNA misst zunächst komplexe Rohdaten. Die Kalibrierung (SOL, SOLT,
usw.) liefert Korrekturparameter, mit denen systematische Messfehler
herausgerechnet werden.

Vereinfacht:

\[ S\_{`\mathrm{corrected}`{=tex}} = f(S\_{`\mathrm{raw}`{=tex}},
`\text{calibration coefficients}`{=tex}) \]

Wenn die Firmware oder das VNA-Messsystem die Korrektur bereits
anwendet, kannst du die korrigierten S-Parameter direkt abfragen.

### 1. Konkret beim NanoVNA SAA2

Hier gibt es eine wichtige Einschränkung:

Das USB-Protokoll des SAA2 liefert über den `valuesFIFO` ausdrücklich
**unkalibrierte Rohdaten**.

-   32 Bytes pro Messpunkt.
-   Real- und Imaginärteile der gemessenen Signale.
-   Keine Anwendung der User-Kalibrierung.
-   Die gespeicherten Kalibrierdaten sind über diese USB-Schnittstelle
    nicht zugänglich.

Das bedeutet: Wenn du den SAA2 direkt aus Python ausliest, musst du die
Kalibrierung selbst anwenden.

### 2. Andere NanoVNA-Modelle

Das ist unterschiedlich:

  -----------------------------------------------------------------------
  Gerät                               USB-Daten
  ----------------------------------- -----------------------------------
  SAA2                                Rohdaten, unkorrigiert

  NanoVNA-H                           Je nach Firmware und Kommando
                                      korrigierte Daten möglich

  NanoVNA-F                           Firmwareabhängig

  Professionelle SCPI-VNAs            Normalerweise korrigierte
                                      S-Parameter abrufbar
  -----------------------------------------------------------------------

Beim klassischen NanoVNA gibt es beispielsweise die Möglichkeit, mit
`data` korrigierte Messdaten abzufragen.

### 3. Konsequenz für die Browser-Anwendung

Ich würde die Kalibrierung grundsätzlich in deiner eigenen Software
implementieren.

Vorteile:

-   Einheitliches Verhalten bei allen VNAs.
-   Du kannst Kalibrierdaten speichern.
-   Du kannst auch Rohdaten nachträglich korrigieren.
-   Du bist nicht von der Firmware abhängig.

Für den SAA2 musst du allerdings zunächst die Rohdaten in komplexe
Messwerte umrechnen und die Kalibrierparameter selbst bestimmen.

Ich würde im Datenmodell immer beide Varianten vorsehen:

``` python
raw_data
corrected_data
calibration
```

------------------------------------------------------------------------

## Nutzer: NanoVNA SAA2 / V2: Link to the reference documentation of the protocol with version numbers of the protocol. Link to the implementation in NanoVnaSaver

## ChatGPT

Hier sind die konkreten Referenzen für den **NanoVNA SAA2 / V2**.

### 1. Protokoll-Referenzdokumentation

**S-A-A-2 User Guide -- UG1101**

-   [Original-Handbuch als PDF
    (englisch)](https://www.randl.com/man2/nanovna/saa2n.pdf)
-   [Deutsche Version als
    PDF](https://saure.org/cq-nrw/wp-content/uploads/2020/03/NanoVNA_2.0_deutsch.pdf)

Relevanter Abschnitt: **Appendix II -- USB data interface**, ab Seite 32
(PDF-Seite beachten).

Im vorherigen Antwortversuch wurden folgende Versions-/Registerangaben
genannt:

  Eigenschaft           Angabe
  --------------------- -----------------
  Dokument              UG1101, 2020/01
  USB Wire Protocol     `0x01`
  Device Variant SAA2   `0x02`
  Hardware Revision     Register `0xF2`
  Firmware Major        Register `0xF3`
  Firmware Minor        Register `0xF4`
  Protocol Version      Register `0xF1`

Hinweis: Die Protokollversion `0x01` ist nicht die Firmwareversion. Die
Versionsangaben sollten anhand des jeweiligen Handbuchstands und
Quellcodes überprüft werden.

### 2. Implementierung in NanoVNA-Saver

**NanoVNA-Saver -- direkte Links zum Quellcode:**

-   [NanoVNA_V2.py --
    Protokollimplementierung](https://github.com/NanoVNA-Saver/nanovna-saver/blob/main/src/NanoVNASaver/Hardware/NanoVNA_V2.py)
-   [Serial.py -- serielle
    Kommunikation](https://github.com/NanoVNA-Saver/nanovna-saver/blob/main/src/NanoVNASaver/Hardware/Serial.py)
-   [VNA.py -- gemeinsame
    VNA-Basisklasse](https://github.com/NanoVNA-Saver/nanovna-saver/blob/main/src/NanoVNASaver/Hardware/VNA.py)

Besonders interessant in `NanoVNA_V2.py`:

  Bereich    Funktion
  ---------- ----------------------------------
  31--52     Opcodes und Registeradressen
  79--108    Initialisierung
  110--139   Geräteinformationen und Features
  141--145   Frequenzberechnung
  147--165   FIFO-Daten dekodieren
  166--228   Messdaten auslesen
  230--253   Firmware- und Hardwareversion
  255--285   Sweep konfigurieren

Die Zeilenangaben beziehen sich auf den zuvor genannten Stand des
Quellcodes und können sich im aktuellen Repository verschieben.

### 3. Firmware-Implementierung als zusätzliche Referenz

Auch die Gegenseite des Protokolls ist verfügbar:

-   [NanoVNA V2 Firmware --
    main2.cpp](https://github.com/nanovna/NanoVNA2-firmware/blob/master/src/main2.cpp)
-   [NanoVNA-App --
    NanoVNA_v2_comms.h](https://github.com/nanovna/NanoVNA2-firmware/blob/master/src/NanoVNA_v2_comms.h)

Damit kannst du nachvollziehen, was das Gerät tatsächlich mit den
empfangenen Befehlen macht und wie die Antworten aufgebaut werden.

**Empfehlung:** Für deine Browser-Anwendung ist `NanoVNA_V2.py` ein
guter Ausgangspunkt. Insbesondere `readValues()` und
`_read_pointstoread()` sind die entscheidenden Stellen für den
Datenempfang.

Beachte die GPL-3.0-Lizenz von NanoVNA-Saver, falls du Code direkt
übernimmst.
