# Modular Screensaver

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Validate](https://github.com/Hettinger91/Modular-Screensaver-/actions/workflows/validate.yml/badge.svg)](https://github.com/Hettinger91/Modular-Screensaver-/actions/workflows/validate.yml)

Konfigurierbarer Bildschirmschoner für Home-Assistant-Dashboards – ideal für Wand-Tablets.
Komplett über die Oberfläche einstellbar, keine Ressource, kein YAML, keine Karte nötig.

![Screenshot](images/screenshot.png)

## Funktionen

- Startet nach einstellbarer Zeit ohne Berührung, Tippen oder eine Taste beendet ihn (der Tipp löst nichts im Dashboard aus)
- **Uhr** (24 h / 12 h, optional Sekunden, Größe einstellbar) und **Datum**
- **Wetter** (beliebige `weather`-Entität) mit **Vorhersage** (1–7 Tage)
- **Werte beliebiger Entitäten** als Kacheln (Symbol, Name, Wert)
- **Hinweise**: Entitäten, die nur erscheinen, wenn sie aktiv sind (Fenster offen, Bewegung, Rauch, DWD-Warnstufe > 0 …) –
  bei DWD-Warnungen werden die Warnungstexte angezeigt
- **Zusatzbild** unten links, z. B. QR-Code fürs Gäste-WLAN – immer oder nur, wenn eine Entität aktiv ist
- **Klingel & Aufwecken**: beendet den Schoner, sobald eine Entität aktiv wird, und öffnet auf Wunsch eine Seite oder ein Popup
- Liegt auch über geöffneten Dialogen
- Hintergrund schwarz, dunkler Verlauf oder eigenes Bild; Schriftfarbe; Software-Abdunkelung
- **Einbrennschutz**: Inhalt wandert langsam
- Nur für bestimmte **Benutzer** und/oder bestimmte **Dashboards** (Einstellungsseiten sind immer ausgenommen)
- **Display-Helligkeit** über eine Licht-Entität (z. B. TouchKio): dimmen beim Start, zurück beim Tippen,
  **Nachtmodus** (Display aus / nur dimmen) in einem Zeitfenster
- Entitäten für Automationen:
  - `switch.modular_screensaver_aktiv` – Schoner ein/aus
  - `binary_sensor.modular_screensaver_sichtbar` – Schoner wird gerade angezeigt
- Dienste `modular_screensaver.show` und `modular_screensaver.hide` (z. B. beim Klingeln ausblenden)
- Änderungen an den Einstellungen wirken sofort, ohne Neuladen des Tablets

## Installation (HACS)

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Hettinger91&repository=Modular-Screensaver-&category=integration)

1. Button oben klicken – oder HACS → ⋮ → **Benutzerdefinierte Repositories** →
   `https://github.com/Hettinger91/Modular-Screensaver-`, Typ **Integration**
2. „Modular Screensaver“ herunterladen, Home Assistant **neu starten**
3. Einstellungen → Geräte & Dienste → **Integration hinzufügen** → „Modular Screensaver“
4. Bei der Integration auf **Konfigurieren** klicken und die Bereiche einstellen:
   - **Allgemein** – Zeit, Benutzer, Dashboards
   - **Inhalt** – Uhr, Datum, Wetter, Entitäten, Hinweise
   - **Aussehen** – Hintergrund, Farbe, Größe, Einbrennschutz
   - **Display** – Helligkeits-Entität, Nachtmodus
   - **Klingel & Aufwecken** – Entitäten und Ziel (z. B. `#klingel`)
5. Das Tablet einmal neu laden (nach der Installation und nach jedem Update).

## Tipps

- Für ein Wand-Tablet einen eigenen Benutzer anlegen und unter *Allgemein → Nur für diese Benutzer* nur diesen wählen.
  Dann bekommt dein PC/Handy keinen Schoner.
- Dashboards einschränken: kommagetrennte URL-Anfänge, z. B. `/dashboard-home, /wand-tablet`.
- Eigenes Hintergrundbild: Datei nach `/config/www/` legen und als `/local/datei.jpg` eintragen.
- Klingel: am einfachsten unter *Klingel & Aufwecken* eintragen. Alternativ per Automation:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.klingel
    to: "on"
actions:
  - action: modular_screensaver.hide
```

## Fehlersuche

In der Browser-Konsole des Tablets `modularScreensaver()` eingeben – zeigt, ob der Schoner für diesen
Benutzer/Pfad aktiv ist und welche Einstellungen ankommen.

## Hinweis bei Umstieg von einem alten Screensaver-Skript

Ein bisheriges eigenes Screensaver-Modul (Dashboard-Ressource) vorher entfernen, sonst laufen beide.

## Voraussetzungen

Home Assistant 2025.1 oder neuer. Getestet mit 2026.10.

## Änderungen

### 1.1.0

- Neu: Klingel & Aufwecken mit optionalem Ziel, Zusatzbild (z. B. Gäste-WLAN-QR), Beenden per Tastatur
- Behoben: Schoner lag unter geöffneten Dialogen
- Behoben: Display wurde bei kurzen Verbindungsabbrüchen hell, auch nachts
- Behoben: Display blieb dunkel, wenn es beim Aufwecken kurz nicht erreichbar war (wird jetzt wiederholt)
- Behoben: Bei ausgeschaltetem Schoner setzte jeder HA-Neustart die Display-Helligkeit
- Behoben: Nachts „Nichts ändern“ setzte beim Aufwecken trotzdem die Helligkeit
- Behoben: Vorhersage fehlte, wenn die Wetter-Entität erst später verfügbar war
- Behoben: Attribut `devices` des Sensors war bei mehreren Geräten falsch; Umschalten des Einbrennschutzes wirkte nicht sofort

## Lizenz

MIT
