# IT-Cockpit

Monatskosten von Scaleway und Bunny, dazu eigene Fixkosten (Domains, Nabu Casa) und offene HA-Updates.

## Infrastruktur

Nur lesend. Scaleway: Server, Bare Metal, Container, Functions, Kubernetes, Datenbanken, Registry, Mail-Domains, DNS-Zonen
sowie alles, was diesen Monat abgerechnet wird. Der Key braucht dafür Leserechte auf die jeweiligen Produkte.
Bunny: Pull Zones, Storage Zones, DNS-Zonen, Edge Scripts.

## Zugangsdaten (Tab „Konfiguration")

- **Scaleway**: IAM → Application mit Policy `BillingReadOnly` (Organisation) → API-Key. Secret Key und Organization ID eintragen.
- **Bunny**: API-Key mit Recht `Billing.Read`.
- **domainssaubillig**: keine API eingebunden, deshalb als Fixkosten:

```yaml
- name: christian-weisenburger.de
  kategorie: Domain
  betrag: 12.0      # echten Jahrespreis eintragen
  intervall: jaehrlich
  faellig: "2027-03-01"
```

`ziel` (optional) nennt die Domain, auf die weitergeleitet wird.
`faellig` ist optional; unter 30 Tagen wird der Eintrag markiert. Nach Verlängerung das Datum anpassen.

Einträge mit `kategorie: Home Assistant` werden getrennt von den Web-Diensten ausgewiesen.

## Sensoren

`sensor.it_kosten_gesamt`, `..._scaleway`, `..._bunny`, `..._web`, `..._home_assistant` (nach einem HA-Neustart erst mit dem nächsten Abruf wieder da).

## Grenzen

Verbrauchsbeträge ohne Steuer-Prüfung, USD wird mit dem aktuellen EZB-Kurs umgerechnet. Der Verlauf beginnt mit der Installation.
