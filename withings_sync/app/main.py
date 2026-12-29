"""Withings Sync: holt Messwerte nach Zeitplan und legt sie per MQTT in Home Assistant ab."""
import hashlib
import json
import logging
import os
import signal
import sys
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import paho.mqtt.client as mqtt
import requests

from measures import parse
from schedule import Schedule
from withings import LoginError, Withings, WithingsError

DATA = os.environ.get("DATA_DIR", "/data")
BASE = "withings_sync"
DEVICE = {"identifiers": [BASE], "name": "Withings", "manufacturer": "Withings",
          "model": "Withings-Konto"}
MIN_GAP = 60  # Sekunden zwischen zwei Abrufen per Schaltfläche
log = logging.getLogger("withings")


def mqtt_settings():
    if "MQTT_HOST" in os.environ:  # für Tests
        return {"host": os.environ["MQTT_HOST"], "port": int(os.environ["MQTT_PORT"])}
    r = requests.get("http://supervisor/services/mqtt", timeout=15,
                     headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"})
    r.raise_for_status()
    return r.json()["data"]


class App:
    def __init__(self, options):
        self.tz = ZoneInfo(os.environ.get("TZ") or "Europe/Berlin")
        self.client = Withings(options["email"], options["passwort"], options["benutzer_id"],
                               f"{DATA}/session.json",
                               **({"login_url": os.environ["LOGIN_URL"],
                                   "api_url": os.environ["API_URL"]}
                                  if "LOGIN_URL" in os.environ else {}))
        self.schedule = Schedule(f"{DATA}/plan.json", options["uhrzeiten"],
                                 options["zufall_minuten"], self.tz)
        # Kennung der Zugangsdaten: abgelehnte Anmeldungen nicht endlos wiederholen
        raw = json.dumps([options["email"], options["passwort"]]).encode()
        self.credentials = hashlib.pbkdf2_hmac("sha256", raw, BASE.encode(), 200_000).hex()
        self.wake, self.stop = threading.Event(), False
        self.last_run = None
        self.announced = {}
        s = mqtt_settings()
        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=BASE)
        if s.get("username"):
            self.mqtt.username_pw_set(s["username"], s.get("password"))
        if s.get("ssl"):
            self.mqtt.tls_set()
        self.mqtt.will_set(f"{BASE}/online", "offline", retain=True)
        self.mqtt.on_connect = self.on_connect
        self.mqtt.on_message = self.on_message
        self.mqtt.connect(s["host"], int(s["port"]))
        self.mqtt.loop_start()

    def on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            log.error("MQTT-Verbindung abgelehnt: %s", reason)
            return
        client.subscribe(f"{BASE}/abrufen")
        client.publish(f"{BASE}/online", "online", retain=True)

    def on_message(self, client, userdata, msg):
        if not msg.retain:
            self.wake.set()

    def announce(self, key, cfg, component="sensor"):
        full = {**cfg, "unique_id": f"{BASE}_{key}", "device": DEVICE,
                "default_entity_id": f"{component}.withings_{key}"}
        if component == "sensor":
            full["state_topic"] = f"{BASE}/{key}"
        payload = json.dumps(full, ensure_ascii=False)
        if self.announced.get(key) != payload:
            self.mqtt.publish(f"homeassistant/{component}/{BASE}/{key}/config", payload, retain=True)
            self.announced[key] = payload

    def status(self, text):
        self.mqtt.publish(f"{BASE}/status", text[:250], retain=True)

    def blocked(self):
        try:
            with open(f"{DATA}/abgelehnt", encoding="utf-8") as f:
                return f.read() == self.credentials
        except OSError:
            return False

    def fetch(self, force=False):
        self.last_run = datetime.now(self.tz)
        if not force and self.blocked():
            log.error("Withings hat diese Zugangsdaten zuletzt nicht angenommen. "
                      "Bitte Konfiguration prüfen, danach „Jetzt abrufen“ drücken.")
            self.status("Anmeldung fehlgeschlagen")
            return False
        try:
            values = parse(self.client.groups())
        except LoginError as err:
            log.error("%s", err)
            with open(f"{DATA}/abgelehnt", "w", encoding="utf-8") as f:
                f.write(self.credentials)
            self.status("Anmeldung fehlgeschlagen")
            return False
        except (WithingsError, requests.RequestException) as err:
            # Nur die Art des Fehlers, keine Adresse mit Parametern
            log.error("Abruf fehlgeschlagen: %s",
                      err if isinstance(err, WithingsError) else type(err).__name__)
            self.status("Abruf fehlgeschlagen")
            return False
        except (KeyError, TypeError, ValueError) as err:
            log.error("Antwort von Withings hat ein unerwartetes Format (%s).", type(err).__name__)
            self.status("Abruf fehlgeschlagen")
            return False
        new = self.publish_new(values)
        self.status("OK" if values else "Keine Messwerte")
        self.mqtt.publish(f"{BASE}/letzter_abruf", self.last_run.isoformat(), retain=True)
        log.info("%d Werte gelesen, %d neu.", len(values), new)
        with open(f"{DATA}/erfolg", "w", encoding="utf-8") as f:
            f.write(self.credentials)
        if os.path.exists(f"{DATA}/abgelehnt"):
            os.remove(f"{DATA}/abgelehnt")
        return True

    def publish_new(self, values):
        """Sendet nur neue Messungen, damit ein Abruf nicht wie ein Wiegen aussieht."""
        path = f"{DATA}/gesendet.json"
        try:
            with open(path, encoding="utf-8") as f:
                sent = json.load(f)
        except (OSError, ValueError):
            sent = {}
        new = 0
        # Zeitpunkte zuerst, damit sie beim Eintreffen der Werte schon stimmen
        for key, (cfg, value, date) in sorted(
                values.items(), key=lambda item: item[1][0].get("device_class") != "timestamp"):
            self.announce(key, cfg)
            if sent.get(key) != [date, value]:
                self.mqtt.publish(f"{BASE}/{key}", str(value), retain=True)
                sent[key] = [date, value]
                new += 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sent, f)
        return new

    def run(self):
        diag = {"entity_category": "diagnostic"}
        self.announce("status", {"name": "Status", "icon": "mdi:cloud-sync", **diag})
        self.announce("letzter_abruf", {"name": "Letzter Abruf", "device_class": "timestamp", **diag})
        self.announce("abrufen", {"name": "Jetzt abrufen", "icon": "mdi:refresh",
                                  "command_topic": f"{BASE}/abrufen",
                                  "availability_topic": f"{BASE}/online",
                                  "payload_available": "online",
                                  "payload_not_available": "offline"}, "button")
        if not os.path.exists(f"{DATA}/erfolg"):
            self.fetch(force=True)
        while not self.stop:
            now = datetime.now(self.tz)
            slot = self.schedule.next(now)
            log.info("Nächster Abruf: %s", slot.astimezone(self.tz).strftime("%d.%m. %H:%M"))
            pressed = self.wake.wait((slot - now).total_seconds())
            self.wake.clear()
            if self.stop:
                break
            since = (datetime.now(self.tz) - self.last_run).total_seconds() if self.last_run else MIN_GAP
            if pressed and since < MIN_GAP:
                log.info("Letzter Abruf ist keine Minute her, übersprungen.")
                continue
            self.fetch(force=pressed)
        info = self.mqtt.publish(f"{BASE}/online", "offline", retain=True)
        info.wait_for_publish(5)
        self.mqtt.disconnect()
        self.mqtt.loop_stop()

    def shutdown(self, *_):
        self.stop = True
        self.wake.set()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%d.%m. %H:%M:%S")
    with open(f"{DATA}/options.json", encoding="utf-8") as f:
        options = json.load(f)
    if not (options.get("email") and options.get("passwort") and options.get("benutzer_id")):
        log.error("Bitte E-Mail, Passwort und Benutzer-ID in der Konfiguration eintragen.")
        sys.exit(1)
    app = App(options)
    signal.signal(signal.SIGTERM, app.shutdown)
    signal.signal(signal.SIGINT, app.shutdown)
    app.run()


if __name__ == "__main__":
    main()
