# Withings Sync

Meldet sich mit deinem eigenen Withings-Login an, holt die neuesten Messwerte
und legt sie per MQTT als Gerät „Withings“ in Home Assistant an.

## Einrichtung

1. Unter **Konfiguration** E-Mail, Passwort und Benutzer-ID eintragen. Die
   Benutzer-ID ist die Zahl in der Adresse `app.withings.com/<ID>/timeline`.
2. App starten. Beim ersten Start wird sofort abgerufen, danach nach Zeitplan.
3. Im **Protokoll** steht, ob Anmeldung und Abruf geklappt haben.

## Zeitplan

`uhrzeiten` und `zufall_minuten`: Standard ist 10:00 und 13:00 Uhr, jeweils
zufällig bis zu 30 Minuten früher oder später. Ein Neustart ändert die für
heute ausgelosten Zeiten nicht. Verpasste Abrufe werden nicht nachgeholt.
Die Schaltfläche „Jetzt abrufen“ holt sofort.

## Gut zu wissen

- Pro Messwert wird der neueste Stand übernommen. Der Verlauf in Home
  Assistant zeigt den Zeitpunkt des Abrufs, der Sensor „Letzte Messung“ den
  der Messung.
- Gesendet wird nur, was neu gemessen wurde. „Letztes Wiegen“ und „Letzte
  Körperanalyse“ nennen den Zeitpunkt für Gewicht bzw. Körperzusammensetzung,
  etwa für die Weitergabe an Health Connect.
- Messungen, die Withings keiner Person sicher zuordnen konnte, werden
  ausgelassen.
- Pulswellengeschwindigkeit und Nervenwerte sind Rohwerte und deshalb
  zunächst deaktiviert.
- Withings bietet diesen Weg nicht offiziell an. Er kann durch Änderungen an
  der Website ausfallen und gegen die Nutzungsbedingungen verstoßen.
- Withings verschickt bei jeder neuen Anmeldung einen Code per Mail. Die App
  braucht ihn nicht, sie wählt „Stattdessen mit Passwort anmelden“. Weil sie
  die Sitzung behält, sollte so eine Mail nur gelegentlich kommen.
- Bei aktivierter Zwei-Faktor-Anmeldung funktioniert der Abruf nicht.
