---
title: Bögen und Layouts
description: Mit einem Seitendrucker auf Etikettenbögen drucken, belegte Felder im Blick behalten und Bandetiketten setzen.
---

Ein Seitendrucker bedruckt Etikettenbögen: A4- oder Letter-Seiten mit einem Raster aus Etiketten. Labelyard merkt sich jeden echten Bogen, damit ein halb genutzter Bogen zurück ins Fach kann und später weiter befüllt wird.

## Bogentypen

Ein **Bogentyp** beschreibt ein Produkt: Seitengröße, Zahl der Zeilen und Spalten und die Maße eines Felds. Unter **Bögen** legst du einen an oder importierst einen. Bogentypen haben Versionen: Wenn du ein Maß korrigierst, fügst du eine Version hinzu, und Bögen, die schon in Gebrauch sind, behalten die Version, mit der sie gedruckt wurden.

Bogentypen mit dem Vermerk **geprüft** wurden auf echten Bögen vermessen. Labelyard 1.7.0 bringt Avery Zweckform 6121, 3490 und L4737REV mit (bei 3490 kommt der Bogencode auf die Rückseite des Trägerpapiers, siehe [Wo der Bogencode hinkommt](#wo-der-bogencode-hinkommt)) und korrigiert L4731REV (Bögen, die du schon hast, behalten die alte Messung). Einen Typ, den du unter demselben Schlüssel selbst angelegt oder importiert hast, übernimmt Labelyard mit deinem Präfix und behält die älteren Versionen; die Glocke sagt es dir einmal. Ein übernommener Typ gilt ab dann als mitgeliefert.

Einen Bogentyp kannst du in eine Datei exportieren und in diesem oder einem anderen Hub importieren, damit ein Produkt nur einmal vermessen werden muss.

### Das Bogenarchiv: installierte Typen und der Katalog

Das **Bogenarchiv** hat zwei Reiter.

**Katalog** listet die Bogentypen, die Labelyard mitbringt. Suche nach Hersteller, Produktcode oder Etikettengröße (für eine Größe tippst du `45,7 x 21,2`), wähle eine Seitengröße oder einen Hersteller, und hake **Nur geprüfte** an, um Einträge auszublenden, die noch niemand an einem echten Bogen geprüft hat. Jeder Eintrag sagt, ob er **Geprüft** ist (mit dem Tag) oder **Noch nicht geprüft**, und **Details zeigen** öffnet sein Raster mit den Maßen und der Herkunft der Werte. **Hinzufügen** installiert einen Eintrag mit einem Klick. Ein installierter Eintrag zeigt **Installiert**; hat der Katalog eine neuere Version eines Typs, den du nicht geändert hast, zeigt er **Aktualisieren**, das den Typ mit der Änderung öffnet. Verwendet ein anderer Typ schon das Code-Präfix des Eintrags, bietet der Eintrag ein freies Präfix an, mit dem er stattdessen hinzukommt.

Eine neue Installation startet ohne Bogentypen: Der Reiter **Installiert** sagt das dann und öffnet den Katalog. Eine Installation, die von einer früheren Version aktualisiert wurde, behält alle ihre Typen.

**Installiert** listet deine Typen mit ihrer Nutzung: wie viele Bögen sie haben, wie viele davon freie Zellen haben, wie viele freie Etiketten übrig sind, wann zuletzt ein Bogen des Typs benutzt wurde, und einen Zustand: **In Gebrauch**, **Früher benutzt** oder **Unbenutzt**. Filtere nach Zustand oder nach **Nicht benutzt seit** einem Tag, und sortiere nach Schlüssel, Nutzung oder letzter Benutzung.

**Aktualisierungen aus dem Katalog.** Ein Typ, den du nicht geändert hast, zeigt **Aktualisierung verfügbar** mit den Maßen, die die neue Version ändert, alt und neu nebeneinander, und **Auf Katalogversion N aktualisieren**. Bögen, die du schon hast, behalten die Version, mit der sie angelegt wurden. Ändert die Aktualisierung auch das Trägerdesign, das ein anderer Typ mitbenutzt, wird dieser Typ mit aktualisiert und unter **Ebenfalls aktualisiert** genannt. Ein Typ, den du selbst geändert hast, sagt nur, dass der Katalog eine neuere Version hat; exportiere ihn zum Vergleich, oder lösche ihn und füge ihn neu hinzu.

**Löschen.** Jeder Typ ohne Bögen lässt sich löschen, auch ein Typ aus dem Katalog. Solange ein Typ Bögen hat, wartet **Typ löschen**, und das Archiv bietet stattdessen **Archivieren** an. **Unbenutzte Typen entfernen** listet genau die Typen ohne jeden Bogen, keiner ist angehakt; hake die an, die weg sollen. Bogencodes werden nie doppelt vergeben: Ein wieder hinzugefügter Typ setzt seine Nummerierung fort.

**Versionen.** Der Reiter **Versionen** eines Typs listet seine Versionen, die neueste zuerst, jede mit den Maßen, die sie gegenüber der Version davor geändert hat (alt → neu), wer sie angelegt hat und wann, und ihrer Änderungsnotiz. Ein Admin holt die Maße einer älteren Version mit **Als neue Version wiederherstellen** zurück: Das legt eine neue Version mit der Notiz „Restored from version N“ an, und Bögen behalten die Version, mit der sie angelegt wurden. Solange ein Bogen eine neuere Version nutzt, wird die ältere nur angezeigt.

**Vom Typ zu seinen Bögen und zurück.** Die Details eines Typs listen seine Bögen, zuerst die in Gebrauch, dann die aufgebrauchten; verworfene Bögen erscheinen mit **Verworfene zeigen**. Jeder Code öffnet seinen Bogen, und **In der Bogenliste zeigen** öffnet **Bögen**, gefiltert nach dem Typ. Umgekehrt nennt jeder Bogen seinen Typ mit der Version, mit der er angelegt wurde, in der Liste und auf seiner Seite, als Link zum Typ im Archiv.

Jeder Bogentyp hat einen eigenen Schalter **QR-Codes auf Etiketten**, in den Details des Typs im **Bogenarchiv**. Ein neuer Typ beginnt mit eingeschaltetem Schalter, wenn die kürzere Seite eines Etiketts mindestens 10 mm misst: Auf Etiketten mit 25,4 × 10 mm lässt sich ein QR-Code mit einer kurzen Nummer daneben drucken und scannen. Ist der Schalter aus, werden die Etiketten dieses Typs ohne QR-Code gedruckt, auch das ID-Etikett des Bogens, und die Druckvorschau kennzeichnet diese Felder mit „Nur der Code auf diesem Bogentyp“. Bereits angelegte Typen behalten ihre Einstellung.

## Bögen und ihr ID-Etikett

Jeder echte Bogen bekommt einen eigenen Code. Wenn du einen Bogen hinzufügst, kannst du gleich ein ID-Etikett dafür drucken, damit du ihn später scannen kannst. Ein Bogen weiß, welche seiner Felder frei und welche belegt sind.

- **Freie Felder** nehmen die nächsten Etiketten auf.
- **Unbestätigte Felder** gehören zu einem Auftrag mit unklarem Ergebnis, zum Beispiel wenn der Drucker mitten auf der Seite ausgefallen ist. Schau dir den Bogen an und bestätige einzeln, welche davon gedruckt wurden. Sind es zwei oder mehr, erledigen **Alle als gedruckt bestätigen** und **Alle als nicht gedruckt bestätigen** das in einem Zug; der Hub fragt vorher nach und nennt, um wie viele Zellen es geht. Haben sich diese Zellen inzwischen geändert (eine weitere ist unbestätigt oder eine wurde anderswo erledigt, auch wenn die Zahl gleich blieb), wird nichts geschrieben, und du prüfst die Liste noch einmal.
- **Verwerfen** nimmt einen Bogen aus der Auswahl. Sein Code wird nie wieder vergeben; schon gedruckte Etiketten bleiben gedruckt.

## Wo der Bogencode hinkommt

Der Bogencode erkennt einen Bogen, wenn du ihn scannst, zum Beispiel `A3490-0001`. Jeder Bogentyp legt fest, wo der Hub ihn druckt; ändern kannst du das im **Bogenarchiv**, Reiter **Bogencode**. Die gewählte Stelle steht als eine Karte mit **Gewählt** da (**Automatisch gewählt**, solange der Typ die automatische Wahl behält); die Zeile **Andere Möglichkeiten** darunter wechselt zu einer anderen:

- **Im Rand**: Der Code kommt in den freien Rand um die Etiketten, mit dem ersten Druck auf den Bogen. Kein zusätzlicher Durchgang.
- **Rückseite des Trägerpapiers**: Der Code kommt auf die Rückseite des Trägerpapiers, in einem eigenen Durchgang.
- **Eine Etikettenzelle**: Eine Zelle des Bogens trägt den Code und nimmt kein Etikett auf. Du wählst die Zelle; die Planung lässt sie aus, und ist sie schon belegt, nimmt der Code die erste freie Zelle.

Ein neuer Bogentyp wählt automatisch: den Rand, wenn auf dem Drucker ein Rand von 4 mm passt, sonst die Rückseite. Die Karte zeigt diese Stelle als **Standard für diesen Bogen**. Avery Zweckform 3490 hat keinen nutzbaren Rand, deshalb kommt sein Code auf die Rückseite.

**Einen Bogen mit dem Code auf der Rückseite aktivieren.** Wenn du so einen Bogen hinzufügst, führt dich der Hub in drei Schritten: Bogen an der langen Kante umdrehen und mit der oberen Kante zuerst einlegen, Bogencode drucken, dann prüfen. Der Code gilt erst als gedruckt, wenn du **Ja, ist gedruckt** antwortest: Ein fertiger Auftrag sagt nichts über verschmierten Toner. Ist er verschmiert, druckt **Noch einmal drucken** auf denselben Bogen. Schließt du den Dialog, bevor du bestätigst, bietet die Seite des Bogens später **Rückseite drucken** an. Bis dahin markiert die Bogenliste den Bogen mit **Rückseite fehlt**, und der gleichnamige Filter zeigt nur diese Bögen. Beim ersten Mal fragt der Hub, wie das Fach das Papier nimmt (siehe [Wie ein Fach das Papier nimmt](/de/using/printers/#wie-ein-fach-das-papier-nimmt)).

**Trägerdesigns.** Viele Trägerpapiere tragen auf der Rückseite einen Herstelleraufdruck. Ein Trägerdesign nennt dessen freie Streifen, und der Code kommt in den ersten Streifen, der ihn aufnimmt. Labelyard bringt das Design von Avery Zweckform ultragrip mit und verknüpft es mit 3490 und 6121. Ist die Rückseite gewählt, wählst du im selben Reiter ein Design oder unbedrucktes Trägerpapier; **Automatisch** unter den anderen Möglichkeiten stellt einen Typ wieder auf die automatische Wahl; ein Design anlegen oder ändern geht über die API (`/api/v1/backing-designs`).

**Der Bogencode im Rand.** Ist der Rand gewählt, zeigt der Reiter **Lage im Rand**: den **Randstreifen** (**Automatisch** nimmt den größten freien; ein gewählter Randstreifen ist eine Regel, und ein Drucker ohne Platz dort druckt keinen Code in den Rand), **Beginnen von** (**Links oder oben**, **Rechts oder unten**) und den **Abstand von diesem Ende**, also vom Ende des Etikettenrasters bis zum Anfang des Codes, in Schritten von 0,5 mm. Das Feld nimmt Komma oder Punkt. **Lage speichern** speichert nur diese drei. Darunter listet **Auf deinen Druckern** jeden aktivierten Seitendrucker mit dem Fach, das seine Bögen nutzen; **Prüfen mit Fach** in einer Zeile prüft diesen Drucker mit einem anderen seiner Fächer, und **Gewählte Stelle** folgt ihm: **Passt** mit der Stelle und dem, was gedruckt wird (QR + Code + Typtext, QR + Code oder der Code als Text), oder **Passt nicht** mit dem Grund in Worten und seinem Code (`too_small`, `overlaps_preprint`, `outside_printable`, `no_margin_band`). **Gewählte Stelle** zeichnet die Vorderseite des Bogens mit dem Code dort, wo der gewählte Drucker ihn hinsetzt.

**Vorgedruckte Bereiche.** Viele Bögen tragen auch auf der Vorderseite einen Herstelleraufdruck, ein Logo oder eine Produktzeile im Rand. Du trägst sie unter **Details bearbeiten** eines Typs bei **Vorgedruckte Bereiche** ein: **Bereich hinzufügen** fragt x, y, Breite und Höhe in mm von der linken oberen Ecke des Bogens und eine Notiz, wenn du willst; ein Typ hat höchstens 16 Bereiche. Eine **Herstellervorgabe** setzt ihre Bereiche über deine eigenen, markiert mit **Vorgabe**; **Vorgabe lösen und Kopie behalten** macht sie zu deinen eigenen, damit du sie ändern kannst. Der Hub hält Bogencode, QR-Code und Einzugsmarke aus jedem Bereich heraus. Ein Bereich darf kein Etikett überdecken: Der Dialog warnt schon beim Tippen, und **Details speichern** lehnt ihn ab, nennt den Bereich und markiert ihn in der Liste (`preprint_zone_overlaps_cell`). Die Zeichnung neben dem Formular zeigt die Bereiche schraffiert und den geplanten Bogencode umrandet, und die Druckvorschau zeigt die Bereiche schraffiert über der Seite. Unter **Lage des Bogencodes** stehen im selben Formular auch Randstreifen, Beginn und Abstand.

Ein Bogen, den du im Druckdialog anfängst oder den ein Grocy-Etikett öffnet, folgt seinem Typ genauso. Ein Bogen mit dem Code im Rand, dessen Code nie gedruckt wurde, etwa ein 3490-Bogen von vor 1.7.0, kann auf die Rückseite wechseln, wenn sein Typ den Code dorthin legt: Öffne ihn und wähle **Rückseite drucken**. Ein Bogen, dessen Code du von Hand aufgebracht hast, behält ihn und bekommt den Code zusätzlich auf die Rückseite (siehe unten).

**Das Feld Bogencode.** Die Seite jedes Bogens hat neben dem Raster ein Feld **Bogencode**. Es nennt, wo der Code ist (in einer Zelle, im Rand, von Hand aufgebracht, auf der Rückseite des Trägerpapiers) und ob er gedruckt ist. Hat ein Bogen einen Code auf der Rückseite oder ist einer gewünscht, zeigt das Feld **Rückseite: fehlt**. Nach deiner Bestätigung steht dort **Rückseite: bestätigt**. Ein Bogen, der nie einen Code auf der Rückseite wollte, hat diese Zeile nicht und gilt nicht als **Rückseite fehlt**. Mit einem Schlüssel, der drucken darf, siehst du die Knöpfe:

- **Randcode erneut drucken** druckt den Code noch einmal in den Rand eines Bogens mit Randcode, etwa wenn der erste verschmiert oder abgeschnitten ist. Leg den Bogen so ein, wie er beim ersten Mal hineinging, und wähle Drucker und Fach. Gedruckt wird nur der Code: Keine Zelle wird belegt, kein Etikett gedruckt. Der Hub wählt den Rand für diesen Drucker und dieses Fach neu. Auf einem anderen Drucker kann der Code deshalb in einer anderen Ecke landen als der erste. Ist noch ein Randcode auf dem Weg zum Drucker, wird ein zweiter abgelehnt.
- **Rückseite drucken** geht auch bei einem Bogen, dessen Code schon in einer Zelle oder im Rand gedruckt ist. Das gilt auch für jeden Bogen, dessen Code du von Hand aufgebracht hast. Der Code bleibt, wo er ist, und kommt zusätzlich auf die Rückseite. Bis du mit **Ja, die Rückseite ist gedruckt** bestätigst, markiert die Liste den Bogen mit **Rückseite fehlt**.

## Auf einen Bogen drucken

Wähle **Auf einen Bogen drucken**, nimm den Bogen (oder scanne seinen Code) und die Felder. Die Vorschau zeigt, wohin jedes Etikett kommt. Passt nicht alles drauf, bleibt der Rest für den nächsten Bogen im [Warenkorb](/de/using/cart/), oder die Vorschau plant ihn auf dem nächsten.

Hat ein anderes Gerät Felder desselben Bogens belegt, während du geschaut hast, sagt dir der Hub das und bittet dich, den neuen Plan zu prüfen, bevor er druckt.

**Was auf einer Zelle ist.** Seit 1.8.0 merkt sich ein Bogen, was auf jede Zelle gedruckt wurde. Das Raster auf der Seite des Bogens zeigt es in Worten: das Symbol der Integration, den Verweis und die erste Zeile des Etiketts. Auf dem Handy zeigen die Zellen nur das Symbol. Tippe auf eine Zelle, um sie zu öffnen: Der Hub zeichnet das Etikett jetzt aus dem, was er beim Reservieren der Zelle gespeichert hat, und hebt kein Bild auf. Unter der Zeichnung stehen der Artikel, der Zweck, wann es gedruckt wurde, und das Layout. **Noch einmal drucken** öffnet den Druckdialog mit diesem Etikett, und dieser Bogen ist schon gewählt. Ein Artikel einer Integration wird dabei neu nachgeschlagen, jedes andere Etikett wird aus dem Gespeicherten gedruckt, mit seinen Listenzeilen und den Daten seiner Spule. **In … öffnen** erscheint, wenn die Integration eine öffentliche Webadresse hat. Zellen, die vor 1.8.0 bedruckt wurden, zeigen **Nicht erfasst**: Der Hub hat nicht aufbewahrt, was darauf ist. Zellen, die du von Hand markiert hast, zeigen **Von Hand markiert**, und die Zelle mit dem Bogencode zeigt **Bogencode**. Jeder Schlüssel, der den Bogen lesen darf, sieht, was auf seinen Zellen ist. Für **Noch einmal drucken** braucht es einen Schlüssel, der drucken darf.

**Der Auftrag einer Zelle.** In der API nennt eine Zelle den Auftrag, der sie reserviert oder bedruckt hat (`job_id`). Das ist ein Verweis, keine Berechtigung: `GET /api/v1/jobs/{id}` antwortet mit `404` für einen Schlüssel, der den Drucker des Auftrags nicht nutzen darf (`allowed_printer_ids`), und für einen Auftrag, den ein anderer einfacher Schlüssel abgeschickt hat, genau wie für einen unbekannten Auftrag. Ein Schlüssel, der den Bogen lesen darf, aber nicht den Drucker, sieht die Nummer des Auftrags und nichts von seinem Inhalt.

## Layouts

Ein Layout bestimmt, was ein Etikett zeigt: einen QR-Code, einen Code, einen Titel und eine Detailzeile, in Kombinationen von „Nur Code“ bis „QR-Code, Code, Titel und Detail“. Layouts, die ein Feld brauchen, das der Eintrag nicht hat, werden vor dem Druck abgelehnt, mit dem fehlenden Feld benannt. Auf einem Bogentyp mit ausgeschalteten QR-Codes druckt ein QR-Layout nur seinen Text (siehe [Bogentypen](#bogentypen)).
