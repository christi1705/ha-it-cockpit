"""IT-Cockpit: sammelt Kosten der IT-Dienste und zeigt sie per Ingress an. Nur Standardbibliothek."""
import json, os, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import infra

HERE = Path(__file__).parent
DATA = Path(os.environ.get("COCKPIT_DATA", "/data"))
TOKEN = os.environ.get("SUPERVISOR_TOKEN")
ALLOWED = os.environ.get("COCKPIT_ALLOW", "172.30.32.2")  # nur Ingress

state, lock = {"dienste": [], "stand": None}, threading.Lock()


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def http(url, headers=None, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"User-Agent": "it-cockpit/0.1", "Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def month_start():
    return datetime.now(timezone.utc).strftime("%Y-%m-01T00:00:00Z")


def usd_rate(opts):
    try:  # EZB-Referenzkurs
        return float(http("https://api.frankfurter.app/latest?from=USD&to=EUR")["rates"]["EUR"])
    except Exception:
        return float(opts.get("usd_eur_fallback", 0.9))


billed = {}


def scaleway(o, rate):
    total, seen, page, parts = 0.0, 0, 1, {}
    billed.clear()
    while True:
        q = urllib.parse.urlencode({"organization_id": o["scaleway_organization_id"], "page": page, "page_size": 100})
        d = http(f"https://api.scaleway.com/billing/v2beta1/consumptions?{q}", {"X-Auth-Token": o["scaleway_secret_key"]})
        rows = d.get("consumptions") or []
        for c in rows:
            v = c.get("value") or {}
            eur = int(v.get("units") or 0) + int(v.get("nanos") or 0) / 1e9
            if v.get("currency_code") == "USD":
                eur *= rate
            total += eur
            what = " · ".join(filter(None, (c.get("product_name"), c.get("resource_name"))))
            if what:
                billed[what] = billed.get(what, 0) + eur
            key = c.get("category_name") or "Sonstiges"
            parts[key] = parts.get(key, 0) + eur
        seen, page = seen + len(rows), page + 1
        if not rows or seen >= int(d.get("total_count") or 0):
            break
    total -= float(d.get("total_discount_untaxed_value") or 0)
    top = sorted(parts.items(), key=lambda x: -x[1])[:3]
    return total, ", ".join(f"{k} {v:.2f} €" for k, v in top)


def bunny(o, rate):
    d = http("https://api.bunny.net/billing", {"AccessKey": o["bunny_api_key"]})
    return float(d["ThisMonthCharges"]) * rate, f"Guthaben {float(d['Balance']):.2f} $"


def anthropic(o, rate):
    if not o["anthropic_admin_key"].startswith("sk-ant-admin"):
        raise ValueError("kein Admin-Key")
    cents, page = 0.0, None
    while True:
        q = {"starting_at": month_start(), "limit": 31}
        if page:
            q["page"] = page
        d = http("https://api.anthropic.com/v1/organizations/cost_report?" + urllib.parse.urlencode(q),
                 {"x-api-key": o["anthropic_admin_key"], "anthropic-version": "2023-06-01"})
        cents += sum(float(r["amount"]) for b in d["data"] for r in b["results"])
        if not d.get("has_more"):
            break
        page = d["next_page"]
    return cents / 100 * rate, f"{cents / 100:.2f} $ laut Kostenreport"


SOURCES = [
    ("Scaleway", scaleway, ("scaleway_secret_key", "scaleway_organization_id"), "https://console.scaleway.com/billing"),
    ("Bunny", bunny, ("bunny_api_key",), "https://dash.bunny.net/account/billing"),
    ("Claude API", anthropic, ("anthropic_admin_key",), "https://platform.claude.com/cost"),
]


def ha(path, body=None):
    return http("http://supervisor/core/api/" + path, {"Authorization": f"Bearer {TOKEN}"}, body)


def ha_updates():
    if not TOKEN:
        return None
    try:
        return [s["attributes"].get("friendly_name", s["entity_id"])
                for s in ha("states") if s["entity_id"].startswith("update.") and s["state"] == "on"]
    except Exception:
        return None


def fixed(o):
    today, out = date.today(), []
    for f in o.get("fixkosten") or []:
        monthly = float(f["betrag"]) / (12 if f["intervall"] == "jaehrlich" else 1)
        days = (date.fromisoformat(f["faellig"]) - today).days if f.get("faellig") else None
        out.append({**f, "monat": round(monthly, 2), "tage": days})
    return out


def refresh():
    o = load(DATA / "options.json", {})
    old = {d["name"]: d for d in state["dienste"]}
    rate, month, services = usd_rate(o), date.today().strftime("%Y-%m"), []
    for name, fn, keys, url in SOURCES:
        s = {"name": name, "url": url, "kosten": None, "info": "", "status": "aus"}
        if all(o.get(k) for k in keys):
            try:
                cost, s["info"] = fn(o, rate)
                s.update(kosten=round(cost, 2), status="ok")
            except Exception as e:  # Fehler eines Dienstes darf die anderen nicht stoppen
                code = f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__
                if str(e) == "kein Admin-Key":
                    code = "normaler API-Key, nötig ist ein Admin-Key sk-ant-admin…"
                elif code == "HTTP 401":
                    code = "HTTP 401, Key ungültig"
                s.update(status="fehler", info=f"Abruf fehlgeschlagen: {code}")
                prev = old.get(name)
                if prev and prev.get("monatsschluessel") == month and prev.get("kosten") is not None:
                    s.update(kosten=prev["kosten"], info=s["info"] + ", letzter Wert")
        else:
            s["info"] = "Zugangsdaten fehlen in der Konfiguration"
        s["monatsschluessel"] = month
        services.append(s)

    fix = fixed(o)
    variable = sum(s["kosten"] or 0 for s in services)
    fix_sum = sum(f["monat"] for f in fix)
    history = load(DATA / "history.json", {})
    history[month] = {"gesamt": round(variable + fix_sum, 2),
                      "unvollstaendig": any(s["status"] != "ok" for s in services)}
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "history.json").write_text(json.dumps(history))
    infrastruktur = infra.collect(o, http)
    for provider in infrastruktur:
        if provider["name"] == "Scaleway":
            provider["items"] += [{"name": k, "info": f"abgerechnet diesen Monat: {v:.2f} €", "status": ""}
                                  for k, v in sorted(billed.items())]
    result = {"infra": infrastruktur, "stand": datetime.now().astimezone().isoformat(timespec="minutes"), "dienste": services, "fix": fix,
              "variabel": round(variable, 2), "fixsumme": round(fix_sum, 2), "gesamt": history[month]["gesamt"],
              "verlauf": dict(sorted(history.items())[-12:]), "updates": ha_updates(), "kurs": rate}
    state.update(result)
    publish(result)


def publish(r):
    if not TOKEN:
        return
    values = {"gesamt": ("IT-Kosten Monat", r["gesamt"])}
    for s in r["dienste"]:
        if s["kosten"] is not None:
            values[s["name"].lower().replace(" ", "_")] = (f"IT-Kosten {s['name']}", s["kosten"])
    for key, (label, value) in values.items():
        try:
            ha(f"states/sensor.it_kosten_{key}", {"state": value, "attributes": {
                "friendly_name": label, "unit_of_measurement": "EUR", "device_class": "monetary", "icon": "mdi:cash"}})
        except Exception as e:
            print("Sensor nicht geschrieben:", key, type(e).__name__)


def safe_refresh():
    with lock:
        try:
            refresh()
        except Exception as e:
            print("Aktualisierung fehlgeschlagen:", repr(e))


def loop():
    while True:
        safe_refresh()
        time.sleep(3600 * int(load(DATA / "options.json", {}).get("refresh_hours", 6)))


class Handler(BaseHTTPRequestHandler):
    def send(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def handle_one(self, post):
        if ALLOWED != "*" and self.client_address[0] != ALLOWED:
            return self.send_error(403)
        path = self.path.split("?")[0]
        if post and path == "/api/refresh":
            safe_refresh()
        if path in ("/api/data", "/api/refresh"):
            return self.send(json.dumps(state).encode(), "application/json")
        if not post and path == "/":
            return self.send((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        self.send_error(404)

    def do_GET(self):
        self.handle_one(False)

    def do_POST(self):
        self.handle_one(True)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
