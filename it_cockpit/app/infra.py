"""Nur lesende Bestandsaufnahme bei Scaleway und Bunny.
Es werden ausschließlich unkritische Felder übernommen (die Antworten enthalten teils Passwörter)."""
import urllib.error
from concurrent.futures import ThreadPoolExecutor

ZONES = [f"{r}-{n}" for r in ("fr-par", "nl-ams", "pl-waw") for n in (1, 2, 3)]
REGIONS = ["fr-par", "nl-ams", "pl-waw"]

# Bezeichnung, Pfad, Orte, Schlüssel in der Antwort, Parameter für die Organisation
SCALEWAY = [
    ("Server", "instance/v1/zones/{}/servers", ZONES, "servers", "organization"),
    ("Bare Metal", "baremetal/v1/zones/{}/servers", ZONES, "servers", "organization_id"),
    ("Container", "containers/v1/regions/{}/containers", REGIONS, "containers", "organization_id"),
    ("Function", "functions/v1beta1/regions/{}/functions", REGIONS, "functions", "organization_id"),
    ("Kubernetes", "k8s/v1/regions/{}/clusters", REGIONS, "clusters", "organization_id"),
    ("Datenbank", "rdb/v1/regions/{}/instances", REGIONS, "instances", "organization_id"),
    ("Registry", "registry/v1/regions/{}/namespaces", REGIONS, "namespaces", "organization_id"),
    ("Mail-Domain", "transactional-email/v1alpha1/regions/{}/domains", ["fr-par"], "domains", "organization_id"),
    ("DNS-Zone", "domain/v2beta1/dns-zones", [""], "dns_zones", "organization_id"),
]


def why(e):
    if isinstance(e, urllib.error.HTTPError):
        return "keine Berechtigung" if e.code in (401, 403) else f"HTTP {e.code}"
    return type(e).__name__


def scaleway(o, http):
    head = {"X-Auth-Token": o["scaleway_secret_key"]}

    def fetch(job):
        label, path, place, key, org = job
        items, page = [], 1
        try:
            while True:
                d = http(f"https://api.scaleway.com/{path.format(place)}?{org}={o['scaleway_organization_id']}"
                         f"&page={page}&{'per_page=100' if label == 'Server' else 'page_size=100'}", head)
                rows = d.get(key) or []
                for x in rows:
                    name = x.get("name") or x.get("domain") or ".".join(filter(None, (x.get("subdomain"), x.get("domain")))) or "?"
                    detail = [label, x.get("commercial_type") or x.get("node_type") or x.get("version") or x.get("runtime"), place]
                    state = x.get("state") or x.get("status") or ""
                    items.append({"typ": label, "name": name, "info": " · ".join(filter(None, detail[1:])), "status": str(state)})
                if len(rows) < 100:
                    return items, None
                page += 1
        except urllib.error.HTTPError as e:
            if e.code in (404, 501):  # Produkt in dieser Region nicht vorhanden
                return items, None
            return items, f"{label}: {why(e)}"
        except Exception as e:
            return items, f"{label}: {why(e)}"

    jobs = [(label, path, place, key, org) for label, path, places, key, org in SCALEWAY for place in places]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(fetch, jobs))
    items = [i for r, _ in results for i in r]
    return items, sorted({err for _, err in results if err})


def bunny(o, http):
    head = {"AccessKey": o["bunny_api_key"]}
    items, errors = [], []

    def listing(path):
        d = http("https://api.bunny.net/" + path, head)
        if isinstance(d, list):
            return d
        rows, page = d.get("Items") or [], 1
        while d.get("HasMoreItems"):
            page += 1
            d = http(f"https://api.bunny.net/{path}?page={page}&perPage=1000", head)
            rows += d.get("Items") or []
        return rows

    def mb(v):
        v = float(v or 0) / 1e6
        return f"{v / 1000:.1f} GB" if v >= 1000 else f"{v:.0f} MB"

    kinds = [
        ("Pull Zone", "pullzone", lambda x: (x["Name"],
            [", ".join(h["Value"] for h in x.get("Hostnames") or [] if not h.get("IsSystemHostname")),
             mb(x.get("MonthlyBandwidthUsed")) + " Traffic"], "deaktiviert" if x.get("Enabled") is False else "")),
        ("Storage Zone", "storagezone", lambda x: (x["Name"],
            [x.get("Region"), mb(x.get("StorageUsed")), f"{x.get('FilesStored', 0)} Dateien"], "")),
        ("DNS-Zone", "dnszone", lambda x: (x["Domain"], [f"{len(x.get('Records') or [])} Einträge"], "")),
        ("Edge Script", "compute/script", lambda x: (x["Name"], [], "")),
    ]
    for label, path, pick in kinds:
        try:
            for x in listing(path):
                name, detail, state = pick(x)
                item = {"typ": label, "name": name, "info": " · ".join(filter(None, detail)), "status": state}
                if label == "Pull Zone":  # Verknüpfungen für den Plan
                    item.update(info=mb(x.get("MonthlyBandwidthUsed")) + " Traffic", storage=x.get("StorageZoneId"), script=x.get("MiddlewareScriptId"),
                                hosts=[h["Value"] for h in x.get("Hostnames") or [] if not h.get("IsSystemHostname")])
                if label == "Storage Zone":
                    item.update(id=x.get("Id"), region=x.get("Region"))
                if label == "Edge Script":
                    item["id"] = x.get("Id")
                items.append(item)
        except Exception as e:
            errors.append(f"{label}: {why(e)}")
    return items, errors


def collect(o, http):
    out = []
    for name, fn, keys in (("Scaleway", scaleway, ("scaleway_secret_key", "scaleway_organization_id")),
                           ("Bunny", bunny, ("bunny_api_key",))):
        if all(o.get(k) for k in keys):
            items, errors = fn(o, http)
            out.append({"name": name, "items": items, "fehler": errors})
    return out
