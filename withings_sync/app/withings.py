"""Anmeldung und Abruf bei Withings über die Schnittstelle der Website."""
import json
import os
import re
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

LOGIN_URL = "https://account.withings.com/new_workflow/login"
API_URL = "https://scalews.withings.com/cgi-bin/"
APP = {"appname": "hmw", "apppfm": "web"}
TIMEOUT = 30


class WithingsError(Exception):
    """Abruf fehlgeschlagen."""


class LoginError(WithingsError):
    """Anmeldung nicht möglich."""


class Withings:
    def __init__(self, email, password, user_id, cookie_file,
                 login_url=LOGIN_URL, api_url=API_URL):
        self.email, self.password, self.user_id = email, password, user_id
        self.cookie_file, self.login_url, self.api_url = cookie_file, login_url, api_url
        self.http = requests.Session()
        self.http.headers["Accept-Language"] = "de"
        self._load_cookies()

    def _load_cookies(self):
        try:
            with open(self.cookie_file, encoding="utf-8") as f:
                data = json.load(f)
            if data["email"] == self.email:
                for c in data["cookies"]:
                    self.http.cookies.set(**c)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save_cookies(self):
        cookies = [{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
                   for c in self.http.cookies]
        fd = os.open(self.cookie_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"email": self.email, "cookies": cookies}, f)

    def _cookie(self, name):
        return next((c.value for c in self.http.cookies if c.name == name and c.value), None)

    def login(self):
        """Füllt die Formulare der Reihe nach aus: E-Mail, dann Passwort."""
        self.http.cookies.clear()
        r = self.http.get(self.login_url, timeout=TIMEOUT,
                          params={"r": "https://app.withings.com/", "appname": "hmw"})
        sent_email = sent_password = False
        for _ in range(6):
            r.raise_for_status()
            if sent_password and (self._cookie("session_key") or self._cookie("session_token")):
                self._save_cookies()
                return
            form = self._form(r.text)
            if form is None:
                break
            data, kinds = {}, set()
            for field in form.find_all(["input", "button"]):
                name, kind = field.get("name"), (field.get("type") or "text").lower()
                if kind == "password":
                    kinds.add("password")
                    if name:
                        data[name] = self.password
                elif kind == "email" or name == "email":
                    if kind != "hidden":
                        kinds.add("email")
                    if name:
                        data[name] = self.email
                elif kind in ("text", "tel", "number"):
                    kinds.add("other")
                elif kind == "checkbox" and not field.has_attr("checked"):
                    continue
                elif name:
                    data[name] = field.get("value", "")
            if "password" in kinds:
                if sent_password:
                    raise LoginError("Withings hat E-Mail oder Passwort abgelehnt.")
                sent_password = True
            elif "email" in kinds:
                if sent_email:
                    raise LoginError("Withings kennt diese E-Mail-Adresse nicht.")
                sent_email = True
            elif "other" in kinds:
                # Standardmäßig fragt Withings nach einem Mail-Code, verlinkt aber die Passwortseite
                link = None if sent_password else form.find("a", href=re.compile(r"/password_check\b"))
                if link:
                    r = self.http.get(self._checked(urljoin(r.url, link["href"])),
                                      timeout=TIMEOUT, headers={"Referer": r.url})
                    continue
                raise LoginError("Withings verlangt einen Code und bietet keine Passwort-Anmeldung an. "
                                 "Damit ist kein automatischer Abruf möglich.")
            else:
                break
            target = self._checked(urljoin(r.url, form.get("action") or r.url))
            r = self.http.post(target, data=data, timeout=TIMEOUT, headers={"Referer": r.url})
        raise LoginError(f"Unerwartete Seite bei der Anmeldung ({urlsplit(r.url).path}). "
                         "Vermutlich hat Withings den Ablauf geändert.")

    def _checked(self, url):
        """Zugangsdaten gehen nur an die Anmeldeseite von Withings."""
        want, got = urlsplit(self.login_url), urlsplit(url)
        if (got.scheme, got.netloc) != (want.scheme, want.netloc):
            raise LoginError("Unerwartetes Anmeldeziel, es wurde nichts gesendet.")
        return url

    @staticmethod
    def _form(html):
        forms = [f for f in BeautifulSoup(html, "html.parser").find_all("form")
                 if (f.get("method") or "").lower() == "post"]
        return next((f for f in forms if f.find("input", type=["password", "email"])),
                    forms[0] if forms else None)

    def _call(self, service, params):
        data = {**params, **APP}
        token = self._cookie("session_token")
        if token:
            data["session_token"] = requests.utils.unquote(token)
        r = self.http.post(self.api_url + service, data=data, timeout=TIMEOUT)
        if r.status_code in (401, 403):
            return {"status": r.status_code}
        r.raise_for_status()
        try:
            return r.json()
        except ValueError as err:
            raise WithingsError("Withings hat keine lesbare Antwort geliefert.") from err

    def groups(self):
        """Neueste Messgruppen plus Körpergröße. Meldet sich nur bei Bedarf neu an."""
        query = {"action": "getmeas", "userid": self.user_id, "limit": 500}
        fresh = False
        if not (self._cookie("session_key") or self._cookie("session_token")):
            self.login()
            fresh = True
        res = self._call("measure", query)
        if res.get("status") != 0 and not fresh:
            self.login()
            res = self._call("measure", query)
        if res.get("status") != 0:
            raise WithingsError(f"Withings meldet Status {res.get('status')}. "
                                "Stimmt die Benutzer-ID?")
        height = self._call("measure", {**query, "meastype": 4, "limit": 1})
        self._save_cookies()
        return (res["body"].get("measuregrps", [])
                + (height.get("body") or {}).get("measuregrps", []))
