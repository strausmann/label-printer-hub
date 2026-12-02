---
title: Drucker anschließen
description: Welche Drucker Labelyard ansteuert, was das Netz erlauben muss und wie du einen Drucker in der Weboberfläche hinzufügst.
sidebar:
  label: Drucker und Hardware
---

Labelyard erreicht jeden Drucker über das Netz. Drucker, die nur USB können, werden nicht unterstützt. Drucker fügst du in der Weboberfläche unter **Einstellungen > Drucker** hinzu, im laufenden Betrieb und ohne Neustart; Druckervariablen gibt es nicht.

## Banddrucker

Drucker der Brother PT-Serie und QL-Serie im Netz, zum Beispiel der PT-P750W und der QL-820NWB. Der Hub druckt über TCP-Port 9100 und liest den Zustand des Druckers, auch das eingelegte Band oder die Etikettenrolle, über SNMP (UDP-Port 161).

Der Brother QL-1110NWB ist das breite Modell derselben Familie. Er nimmt die DK-Endlosrollen des QL-820NWB (12, 29, 38, 50, 54 und 62 mm, Grocy-Etiketten druckst du also auf 62 mm) und die 102-mm-Rolle. Der Hub steuert ihn wie den QL-820NWB. Mit dem Hub hat aber noch niemand auf einem gedruckt, deshalb markiert ihn das Druckerformular als „nicht getestet“ ([#259](https://github.com/strausmann/labelyard/issues/259)). Wie bei jedem QL-Modell lehnt der Hub Rollen mit vorgestanzten Etiketten ab. Auf 102 mm läuft ein Etikett standardmäßig quer zur Rolle, mit denselben drei Anordnungen wie auf 62 mm, nur größer gezeichnet:

![Ein Etikett auf 102-mm-Band, quer zur Rolle mit der Anordnung Kompakt: links der QR-Code, daneben Inventarnummer, Titel und zwei Detailzeilen (vom Hub gezeichnet, nicht gedruckt)](../../../../assets/printers/ql102-across-compact.png)

Die Adresse eines Druckers findest du in den DHCP-Zuteilungen deines Routers, im Display oder auf der Webseite des Druckers, oder du suchst dein Netz nach den beiden Ports ab:

```bash
nmap -p 9100,161 192.0.2.0/24 --open
```

Prüf vom Host aus, auf dem der Hub läuft, bevor du den Drucker hinzufügst:

```bash
# Drucken
nc -zv <druckeradresse> 9100
# Zustand; die Antwort nennt Hersteller und Modell
snmpwalk -v 2c -c public <druckeradresse> 1.3.6.1.4.1.2435.2.3.9.1.1.7.0
```

Antwortet SNMP nicht, öffne die Webseite des Druckers und schalte SNMPv1/v2c mit der Community `public` ein (bei vielen Modellen unter **Network > Protocols > SNMP**).

### Als nicht getestet markierte Modelle

Das Druckerformular markiert ein Modell als „nicht getestet“, wenn der Hub es wie ein getestetes Modell derselben Familie steuert, über dieselbe Druckbibliothek, aber mit dem Hub noch niemand darauf gedruckt hat. Es sollte funktionieren; bewiesen ist es nicht. Dein erster Druck ist der Test. Bitte melde ihn, ob er klappt oder nicht: für den QL-1110NWB in [#259](https://github.com/strausmann/labelyard/issues/259), für jedes andere Modell mit dem [Formular zur Druckerkompatibilität](https://github.com/strausmann/labelyard/issues/new?template=printer-compatibility.yml). Nenn das Modell, das Band oder die Rolle und was aus dem Drucker kam.

### Statuserkennung

Der Hub liest Zustand und Band eines Banddruckers nur dann über SNMP, wenn **Statuserkennung** für diesen Drucker eingeschaltet ist. Schalte sie im Druckerformular unter **Einstellungen > Drucker** ein und gib die **SNMP-Community** ein (`public`, solange du sie am Drucker nicht geändert hast). Der Hub speichert die Community und zeigt sie nie wieder an: Das Feld bleibt leer, und ein Hinweis sagt, dass eine gespeichert ist. Lass das Feld leer, um sie zu behalten, oder gib eine neue ein, um sie zu ersetzen. Änderst du Host oder Port, gib die Community erneut ein; der Hub schickt eine gespeicherte Community nicht an eine andere Adresse. Drucken funktioniert auch ohne Statuserkennung; die Übersicht zeigt den Drucker dann als nicht überwacht.

## Seitendrucker

Bürodrucker, die IPP sprechen, bedrucken Etikettenbögen. Füg sie als **Seitendrucker (IPP)** mit ihrer IPP-Adresse hinzu, zum Beispiel `ipp://printer.example.invalid:631/ipp/print`. Lies den Drucker vor dem Speichern einmal aus, damit der Hub seine Fächer kennt; dann schaltest du die Fächer ein, die du nutzt, und wählst ein Standardfach. Wie es weitergeht, steht unter [Bögen und Layouts](/de/using/sheets/).

## Nach dem Hinzufügen

- **Testdruck.** Jeder Drucker hat einen Testdruck, damit du sofort siehst, dass Adresse und Protokoll stimmen. Das Testetikett zeigt den Namen des Druckers, die Bandbreite, das Datum und ein 50-mm-Lineal – auf jedem Band, das der Drucker nimmt; ab 29 mm trägt es zusätzlich einen QR-Code zur Seite des Druckers.
- **Seitendrucker kalibrieren.** Ein Seitendrucker druckt selten genau dorthin, wo die Seite es vorgibt. Druck die Kalibrierseite, miss, wie weit er daneben liegt, und der Hub verschiebt jeden Druck aus diesem Fach um das Gegenteil. [Seitendrucker kalibrieren](/de/using/calibration/) führt dich Schritt für Schritt durch.
- **Den Zustand im Blick behalten.** Die Seite des Druckers zeigt seinen Zustand live: bereit, druckt, Deckel offen, Material leer.

Der Container muss das Netz der Drucker erreichen. Mit dem Standard-Bridge-Netz klappt das, solange der Host es erreicht; sonst prüf Routing und Firewalls zwischen Docker-Host und Druckern.
