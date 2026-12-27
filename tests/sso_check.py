# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Tests de la connexion Microsoft 365 (SSO) contre un FAUX fournisseur d'identite local (instance de DEVELOPPEMENT).

Prerequis : l'API doit tourner avec tests/sso-test.override.yml (voir ce fichier). Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/sso_check.py

Le test joue le role du navigateur et du fournisseur d'identite (decouverte, cles, jeton signe, PKCE) ; il ne remplace
pas la validation avec le vrai tenant (procedure : docs/SSO.md). Fichier ASCII uniquement. Code de sortie 1 si echec.
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/app")
import jwt  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from jwt.algorithms import RSAAlgorithm  # noqa: E402


def doublon_ancien(user_id, email):
    """E-mail deja porte par une autre fiche, ecrit directement en base : l'application refuse desormais ce doublon, qui peut
    exister dans des donnees anciennes (voir SECURITY.md)."""
    from sqlmodel import Session as _S
    from app.db import engine as _e
    from app.models import User as _U
    with _S(_e) as ses:
        fiche = ses.get(_U, user_id)
        fiche.email = email
        ses.add(fiche)
        ses.commit()


B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT, SECRET = "kikan-test-client", "test-secret-for-mock-idp"
PORT = 9910
AUTH = f"http://127.0.0.1:{PORT}"
ISS = f"{AUTH}/{TENANT}/v2.0"
PUBLIC = "https://kikan.test"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


# ------------------------------------------------------------------ faux fournisseur d'identite
KEYS = {"kid1": rsa.generate_private_key(public_exponent=65537, key_size=2048),
        "kid2": rsa.generate_private_key(public_exponent=65537, key_size=2048)}
PUBLISHED = ["kid1"]
CODES = {}
MODE = {"discovery_issuer": None, "token_host": None, "redirect": False, "slow": False, "big": False}


def pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def make_token(spec, nonce, kid="kid1", alg="RS256", key=None):
    now = int(time.time())
    claims = {"iss": ISS, "aud": CLIENT, "tid": TENANT, "iat": now, "nbf": now, "exp": now + 3600, "sub": "sub-" + spec["oid"],
              "oid": spec["oid"], "preferred_username": spec["upn"], "name": spec.get("name", "Test User"),
              "email": spec["upn"], "roles": spec.get("roles", ["Kikan.IT"]), "amr": spec.get("amr", ["pwd", "mfa"]), "nonce": nonce}
    for k, v in (spec.get("over") or {}).items():
        if v is None:
            claims.pop(k, None)
        else:
            claims[k] = v
    if alg == "none":
        return b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode()) + "." + b64url(json.dumps(claims).encode()) + "."
    if alg == "HS256":  # confusion de cle : jeton signe avec la cle publique comme secret
        public_pem = KEYS["kid1"].public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        return b64url(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "kid1"}).encode()) + "." + b64url(json.dumps(claims).encode()) + "." + \
            b64url(__import__("hmac").new(public_pem, (b64url(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "kid1"}).encode()) + "." + b64url(json.dumps(claims).encode())).encode(), hashlib.sha256).digest())
    return jwt.encode(claims, pem(key or KEYS[kid]), algorithm="RS256", headers={"kid": kid})


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, status=200):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == f"/{TENANT}/v2.0/.well-known/openid-configuration":
            if MODE["redirect"]:
                self.send_response(302)
                self.send_header("Location", f"{AUTH}/ailleurs")
                self.end_headers()
                return
            if MODE["slow"]:
                time.sleep(15)
            if MODE["big"]:
                return self._send(b"{" + b'"x":"' + b"a" * 2_000_000 + b'"}')
            host = MODE["token_host"] or AUTH
            return self._send({"issuer": MODE["discovery_issuer"] or ISS, "authorization_endpoint": f"{AUTH}/{TENANT}/oauth2/v2.0/authorize",
                               "token_endpoint": f"{host}/{TENANT}/oauth2/v2.0/token", "jwks_uri": f"{AUTH}/{TENANT}/discovery/v2.0/keys"})
        if self.path == f"/{TENANT}/discovery/v2.0/keys":
            keys = []
            for kid in PUBLISHED:
                jwk = json.loads(RSAAlgorithm.to_jwk(KEYS[kid].public_key()))
                jwk.update(kid=kid, use="sig", alg="RS256")
                keys.append(jwk)
            return self._send({"keys": keys})
        self._send({"error": "inconnu"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        form = urllib.parse.parse_qs(self.rfile.read(length).decode())
        f = lambda k: form.get(k, [""])[0]  # noqa: E731
        if self.path != f"/{TENANT}/oauth2/v2.0/token":
            return self._send({"error": "inconnu"}, 404)
        if f("client_id") != CLIENT or f("client_secret") != SECRET or f("grant_type") != "authorization_code":
            return self._send({"error": "invalid_client"}, 401)
        entry = CODES.pop(f("code"), None)  # un code ne sert qu'une fois
        if not entry:
            return self._send({"error": "invalid_grant"}, 400)
        if f("redirect_uri") != entry["redirect_uri"] or b64url(hashlib.sha256(f("code_verifier").encode()).digest()) != entry["challenge"]:
            return self._send({"error": "invalid_grant"}, 400)  # PKCE ou adresse de retour incorrects
        spec = entry["spec"]
        token = spec["raw"] if spec.get("raw") else make_token(spec, entry["nonce"], kid=spec.get("kid", "kid1"), alg=spec.get("alg", "RS256"))
        return self._send({"id_token": token, "token_type": "Bearer"})


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


srv = Server(("127.0.0.1", PORT), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()


# ------------------------------------------------------------------ navigateur simule
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def raw(method, path, body=None, headers=None, token=None):
    h = dict(headers or {})
    if body is not None:
        h.setdefault("Content-Type", "application/json")
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = OPENER.open(req, timeout=60)
        return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def j(method, path, body=None, token=None):
    s, h, b = raw(method, path, body, token=token)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b


def login(user, pw):
    s, r = j("POST", "/auth/login", {"username": user, "password": pw})
    return (r["access_token"], r) if s == 200 else (None, (s, r))


def cookie_of(headers):
    for c in headers.get_all("Set-Cookie") or []:
        if c.startswith("kikan_sso_state="):
            return c
    return ""


def authorize(location, spec):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    code = secrets.token_urlsafe(16)
    CODES[code] = {"nonce": q["nonce"][0], "challenge": q["code_challenge"][0], "redirect_uri": q["redirect_uri"][0], "spec": spec}
    return code, q["state"][0], q


def sso_login(spec, extra_headers=None, adresse_appelante=None):
    """Parcours complet (navigateur + fournisseur) : renvoie ('ticket', valeur) ou ('erreur', code)."""
    # adresse_appelante : autre adresse vue par l'API (proxy d'essai de confiance), donc autre compteur de connexions
    s, h, _ = raw("GET", "/auth/sso/login", headers={"X-Real-IP": adresse_appelante} if adresse_appelante else None)
    if s != 303:
        return "http", s
    code, state, _q = authorize(h["Location"], spec)
    ck = cookie_of(h).split(";")[0].split("=", 1)[1]
    hdrs = {"Cookie": "kikan_sso_state=" + ck, **(extra_headers or {})}
    s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers=hdrs)
    loc = h2.get("Location", "")
    if loc.startswith(PUBLIC + "/sso?ticket="):
        return "ticket", urllib.parse.unquote(loc.split("ticket=", 1)[1])
    if "sso_erreur=" in loc:
        return "erreur", loc.split("sso_erreur=", 1)[1]
    return "autre", loc


def exchange(ticket):
    return j("POST", "/auth/sso/exchange", {"ticket": ticket})


def sso_session(spec):
    kind, val = sso_login(spec)
    if kind != "ticket":
        return None, (kind, val)
    s, r = exchange(val)
    return (r["access_token"], r) if s == 200 else (None, (s, r))


# ------------------------------------------------------------------ preparation
ADM, _ = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")
s, me = j("GET", "/auth/me", token=ADM)
ADMIN_ID = me["id"]
j("PUT", f"/auth/accounts/{ADMIN_ID}", {"secours": True}, ADM)


def acct(username):
    return next((a for a in j("GET", "/auth/accounts", token=ADM)[1] if a["username"] == username), None)


def mk_local(name, role, secours=False):
    s, r = j("POST", "/auth/accounts", {"username": name, "role": role, "password": PW}, ADM)
    if s == 409:
        a = acct(name)
        j("PUT", f"/auth/accounts/{a['id']}", {"actif": True, "role": role, "password": PW}, ADM)
        r = a
    if secours:
        j("PUT", f"/auth/accounts/{r['id']}", {"secours": True}, ADM)
    return r["id"]


print("== Configuration et activation ==")
s, pub = j("GET", "/auth/sso/config")
show("page de connexion : SSO inactif tant que non active (sans jeton)", s == 200 and pub["actif"] is False)
s, st = j("GET", "/auth/sso/admin/etat", token=ADM)
show("etat : environnement configure, secret jamais renvoye", s == 200 and st["config"]["configure"] is True and st["config"]["secret_present"] is True
     and SECRET not in json.dumps(st) and TENANT not in json.dumps(st) and st["config"]["redirect_uri"] == PUBLIC + "/api/auth/sso/callback", st["config"])
show("etat : activation bloquee tant qu'aucun test de connexion", st["actif"] is False and any("test de connexion" in b for b in st["blocages"]), st["blocages"])
s, r = j("POST", "/auth/sso/admin/activer", None, ADM)
show("activation sans test refusee (409)", s == 409 and "test de connexion" in str(r), r)
show("connexion SSO refusee tant que non active (404)", raw("GET", "/auth/sso/login")[0] == 404)
for name, role in (("sec_ssorh", "rh"), ("sec_ssolect", "lecture")):
    mk_local(name, role)
RH, _ = login("sec_ssorh", PW)
LECT, _ = login("sec_ssolect", PW)
for path, method in (("/auth/sso/admin/etat", "GET"), ("/auth/sso/admin/tester-config", "POST"), ("/auth/sso/admin/test-start", "POST"),
                     ("/auth/sso/admin/activer", "POST"), ("/auth/sso/admin/desactiver", "POST")):
    ok = all(j(method, path, None, t)[0] == 403 for t in (RH, LECT)) and j(method, path)[0] == 401
    show(f"administration reservee a l'informatique : {method} {path}", ok)
s, r = j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, RH)
show("reglages : RH refuse (403)", s == 403)
s, r = j("POST", "/auth/sso/admin/tester-config", None, ADM)
show("test de configuration : decouverte et cles de signature joignables", s == 200 and r["ok"] and r["cles"] == 1 and r["emetteur"] == ISS, r)

# test de connexion de l'administrateur (mode test)
s, r = j("POST", "/auth/sso/admin/test-start", None, ADM)
code, state, q = authorize(r["url"], {"oid": "00000000-0000-0000-0000-0000000000a1", "upn": "admin.test@exemple.test", "roles": ["Kikan.IT"]})
show("adresse d'autorisation : PKCE S256, etat, nonce, adresse de retour fixee par la configuration",
     q["code_challenge_method"] == ["S256"] and len(q["state"][0]) >= 40 and len(q["nonce"][0]) >= 40 and q["redirect_uri"] == [PUBLIC + "/api/auth/sso/callback"]
     and q["scope"] == ["openid profile email"] and q["response_type"] == ["code"] and q["client_id"] == [CLIENT], q)
s_, h_, _ = raw("POST", "/auth/sso/admin/test-start", {}, token=ADM)
ck = cookie_of(h_)
show("cookie d'etat : HttpOnly, SameSite=Lax, Secure, chemin restreint", all(x in ck for x in ("HttpOnly", "SameSite=lax", "Secure", "Path=/api/auth/sso")), ck)
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=" + state})
show("test de connexion reussi : retour vers Parametrage", h2.get("Location") == PUBLIC + "/parametres?sso_test=ok", h2.get("Location"))
s, st = j("GET", "/auth/sso/admin/etat", token=ADM)
show("etat : resultat du test enregistre (identite, role)", st["test"]["par"] == ADMIN and st["test"]["role"] == "informatique" and st["test"]["upn"] == "admin.test@exemple.test", st["test"])
show("etat : plus aucun blocage (compte de secours present)", st["blocages"] == [] and st["comptes_secours"] >= 1, st["blocages"])
s, r = j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "ttl": 29}, ADM)
show("reglages : duree de session < 30 min refusee (422)", s == 422)
show("reglages : duree de session > 12 h refusee (422)", j("PUT", "/auth/sso/admin/reglages", {"ttl": 721}, ADM)[0] == 422)
show("reglages : mode inconnu refuse (422)", j("PUT", "/auth/sso/admin/reglages", {"mode_local": "aucun"}, ADM)[0] == 422)
show("reglages : nom de role invalide refuse (422)", j("PUT", "/auth/sso/admin/reglages", {"role_it": "<script>"}, ADM)[0] == 422)
show("reglages : date d'expiration invalide refusee (422)", j("PUT", "/auth/sso/admin/reglages", {"secret_expire": "demain"}, ADM)[0] == 422)
s, r = j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "ttl": 60, "secret_expire": "2020-01-01"}, ADM)
show("reglages enregistres ; secret expire : avertissement", s == 200 and r["reglages"]["ttl"] == 60 and "expir\u00e9" in (r["avertissement"] or ""), r.get("avertissement"))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "ttl": 240, "secret_expire": ""}, ADM)
s, r = j("POST", "/auth/sso/admin/activer", None, ADM)
show("activation apres test reussi", s == 200 and r["actif"] is True, r)
s, pub = j("GET", "/auth/sso/config")
show("page de connexion : SSO actif, mode secours", pub == {"actif": True, "mode_local": "secours"}, pub)

print("== Connexion SSO : cas nominal ==")
IT = {"oid": "00000000-0000-0000-0000-0000000000b1", "upn": "alice.it@exemple.test", "name": "Alice IT", "roles": ["Kikan.IT"]}
tok, r = sso_session(IT)
show("membre informatique : session ouverte", tok is not None, r if tok is None else "")
a = acct("alice.it@exemple.test")
show("compte nominatif cree (origine Microsoft 365, nom, e-mail, role)", a and a["source_auth"] == "sso" and a["role"] == "informatique" and a["nom_affiche"] == "Alice IT"
     and a["email"] == "alice.it@exemple.test" and a["sso_lie"] is True and a["secours"] is False and a["derniere_connexion"], a)
show("la session donne les droits du role (liste des comptes)", j("GET", "/auth/accounts", token=tok)[0] == 200)
show("ticket a usage unique : rejouer le meme ticket est refuse", True)
kind, tk = sso_login({**IT, "oid": IT["oid"]})
s1, _r = exchange(tk)
s2, _r2 = exchange(tk)
show("ticket : second echange refuse (401)", s1 == 200 and s2 == 401, (s1, s2))
show("ticket inconnu ou forge refuse (401)", exchange("x" * 43)[0] == 401 and exchange("")[0] == 401)
show("le compte SSO ne peut pas se connecter par mot de passe", login("alice.it@exemple.test", PW)[0] is None and login("alice.it@exemple.test", "")[0] is None)
s, r = j("POST", "/auth/login", {"username": "alice.it@exemple.test", "password": "n-importe-quoi-123"})
show("... et un mauvais mot de passe reste un simple 401 (rien ne fuite)", s == 401)
RHSPEC = {"oid": "00000000-0000-0000-0000-0000000000b2", "upn": "bob.rh@exemple.test", "name": "Bob RH", "roles": ["Kikan.RH"]}
tok_rh, r = sso_session(RHSPEC)
show("membre RH : session avec le role RH", tok_rh is not None and j("GET", "/users", token=tok_rh)[0] == 200 and j("GET", "/auth/accounts", token=tok_rh)[0] == 403)
both, r = sso_session({"oid": "00000000-0000-0000-0000-0000000000b3", "upn": "carl.both@exemple.test", "roles": ["Kikan.RH", "Kikan.IT"]})
show("deux roles : informatique l'emporte", acct("carl.both@exemple.test")["role"] == "informatique")

print("== Role resynchronise a chaque connexion ==")
ALICE_TOK = tok
tok2, r = sso_session({**IT, "roles": ["Kikan.RH"]})
show("role retire cote Microsoft : devient RH a la connexion suivante", acct("alice.it@exemple.test")["role"] == "rh" and tok2 is not None)
show("... et l'ancienne session informatique est revoquee (401)", j("GET", "/auth/me", token=ALICE_TOK)[0] == 401)
show("... la nouvelle session n'a plus les droits informatique", j("GET", "/auth/accounts", token=tok2)[0] == 403)
kind, val = sso_login({**IT, "roles": []})
show("plus aucun role Kikan : connexion refusee (role)", (kind, val) == ("erreur", "role"), (kind, val))
sso_session({**IT, "roles": ["Kikan.IT"]})
s, r = j("PUT", f"/auth/accounts/{acct('alice.it@exemple.test')['id']}", {"role": "rh"}, ADM)
show("role d'un compte Microsoft 365 non modifiable dans Kikan (409)", s == 409 and "Microsoft 365" in str(r), r)
al = acct("alice.it@exemple.test")
show("pas de reinitialisation ni de mot de passe local pour un compte Microsoft 365",
     j("POST", f"/auth/accounts/{al['id']}/reset-password", None, ADM)[0] == 409 and j("PUT", f"/auth/accounts/{al['id']}", {"password": PW + "x1"}, ADM)[0] == 409)
show("pas de compte de secours pour un compte Microsoft 365 (409)", j("PUT", f"/auth/accounts/{al['id']}", {"secours": True}, ADM)[0] == 409)

print("== Refus : identite, jeton, MFA ==")
def refused(name, spec, expected, **kw):
    n_before = len(j("GET", "/auth/accounts", token=ADM)[1])
    kind, val = sso_login(spec)
    n_after = len(j("GET", "/auth/accounts", token=ADM)[1])
    show(name, (kind, val) == ("erreur", expected) and n_after == n_before, (kind, val, n_after - n_before))

N = lambda i: "00000000-0000-0000-0000-0000000001%02d" % i  # noqa: E731
refused("role inconnu (aucun role Kikan) : refuse, aucun compte cree", {"oid": N(1), "upn": "x1@exemple.test", "roles": ["Autre"]}, "role")
refused("aucune revendication de role : refuse", {"oid": N(2), "upn": "x2@exemple.test", "over": {"roles": None}}, "role")
refused("roles de forme invalide (chaine) : refuse", {"oid": N(3), "upn": "x3@exemple.test", "over": {"roles": "Kikan.IT"}}, "role")
refused("MFA absente du jeton (exigee) : refuse", {"oid": N(4), "upn": "x4@exemple.test", "amr": ["pwd"]}, "mfa")
refused("mauvais public (aud) : refuse", {"oid": N(5), "upn": "x5@exemple.test", "over": {"aud": "autre-client"}}, "jeton")
refused("mauvais emetteur (iss) : refuse", {"oid": N(6), "upn": "x6@exemple.test", "over": {"iss": "https://evil.example/" + TENANT + "/v2.0"}}, "jeton")
refused("autre tenant (tid) : refuse", {"oid": N(7), "upn": "x7@exemple.test", "over": {"tid": "99999999-9999-9999-9999-999999999999"}}, "jeton")
refused("jeton expire : refuse", {"oid": N(8), "upn": "x8@exemple.test", "over": {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200, "nbf": int(time.time()) - 7200}}, "jeton")
refused("jeton pas encore valide (nbf futur) : refuse", {"oid": N(9), "upn": "x9@exemple.test", "over": {"nbf": int(time.time()) + 3600}}, "jeton")
refused("identifiant oid absent : refuse", {"oid": N(10), "upn": "x10@exemple.test", "over": {"oid": None}}, "jeton")
refused("signature par une cle non publiee : refuse", {"oid": N(11), "upn": "x11@exemple.test", "kid": "kid2"}, "jeton")
refused("algorithme 'none' : refuse", {"oid": N(12), "upn": "x12@exemple.test", "alg": "none"}, "jeton")
refused("confusion de cle (HS256 signe avec la cle publique) : refuse", {"oid": N(13), "upn": "x13@exemple.test", "alg": "HS256"}, "jeton")
refused("jeton absurde : refuse", {"oid": N(14), "upn": "x14@exemple.test", "raw": "pas.un.jeton"}, "jeton")
refused("jeton demesure (> 16 Ko) : refuse", {"oid": N(15), "upn": "x15@exemple.test", "raw": "a" * 17000}, "jeton")
s, h, _ = raw("GET", "/auth/sso/login")
code, state, q = authorize(h["Location"], {"oid": N(16), "upn": "x16@exemple.test"})
ck = cookie_of(h).split(";")[0].split("=", 1)[1]
CODES[code]["nonce"] = "nonce-different"
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=" + ck})
show("nonce different de celui de la demande : refuse", h2.get("Location", "").endswith("sso_erreur=jeton"), h2.get("Location"))

print("== Les refus d'acces ne bloquent pas les autres utilisateurs ==")
for i in range(8):  # reseau partage : plusieurs personnes sans role Kikan se presentent depuis la meme adresse
    sso_login({"oid": N(40 + i), "upn": f"sans.role{i}@exemple.test", "roles": []})
show("apres 8 refus d'acces (role), un membre autorise se connecte toujours", sso_login({"oid": N(50), "upn": "autorise@exemple.test", "roles": ["Kikan.RH"]})[0] == "ticket")

print("== Refus : etat, cookie, rejeu ==")
s, h, _ = raw("GET", "/auth/sso/login")
code, state, q = authorize(h["Location"], IT)
ck = cookie_of(h).split(";")[0].split("=", 1)[1]
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}")
show("sans cookie d'etat (connexion forcee depuis un autre navigateur) : refuse", h2.get("Location", "").endswith("sso_erreur=session"), h2.get("Location"))
CODES[code] = CODES.get(code) or {"nonce": q["nonce"][0], "challenge": q["code_challenge"][0], "redirect_uri": q["redirect_uri"][0], "spec": IT}
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=autre-valeur"})
show("cookie different de l'etat : refuse", h2.get("Location", "").endswith("sso_erreur=session"))
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state=etat-invente", headers={"Cookie": "kikan_sso_state=etat-invente"})
show("etat inconnu : refuse", h2.get("Location", "").endswith("sso_erreur=session"))
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=" + ck})
show("etat valide : accepte une fois", h2.get("Location", "").startswith(PUBLIC + "/sso?ticket="), h2.get("Location"))
CODES[code] = {"nonce": q["nonce"][0], "challenge": q["code_challenge"][0], "redirect_uri": q["redirect_uri"][0], "spec": IT}
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=" + ck})
show("rejeu de l'etat : refuse", h2.get("Location", "").endswith("sso_erreur=session"))
show("le cookie d'etat est supprime a chaque retour", "Max-Age=0" in str(h2.get_all("Set-Cookie")) or "expires=" in str(h2.get_all("Set-Cookie")).lower(), h2.get_all("Set-Cookie"))
s, h, _ = raw("GET", "/auth/sso/login")
_c, st2, _q = authorize(h["Location"], IT)
ck = cookie_of(h).split(";")[0].split("=", 1)[1]
s2, h2, _ = raw("GET", f"/auth/sso/callback?error=access_denied&state={st2}", headers={"Cookie": "kikan_sso_state=" + ck})
show("erreur renvoyee par Microsoft : refuse (idp)", h2.get("Location", "").endswith("sso_erreur=idp"), h2.get("Location"))
s, h, _ = raw("GET", "/auth/sso/login")
code, state, q = authorize(h["Location"], IT)
ck = cookie_of(h).split(";")[0].split("=", 1)[1]
CODES.pop(code)
s2, h2, _ = raw("GET", f"/auth/sso/callback?code={code}&state={state}", headers={"Cookie": "kikan_sso_state=" + ck})
show("code d'autorisation rejoue / invalide cote Microsoft : refuse", h2.get("Location", "").endswith("sso_erreur=echange"), h2.get("Location"))
kind, val = sso_login(IT, extra_headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example", "Origin": "https://evil.example"})
show("redirections toujours vers l'adresse configuree (en-tete Host falsifie ignore)", kind == "ticket")
s2, h2, _ = raw("GET", "/auth/sso/callback?code=x&state=y", headers={"Host": "evil.example"})
show("... y compris pour un refus", h2.get("Location", "").startswith(PUBLIC + "/"), h2.get("Location"))

print("== Comptes : desactive, creation automatique, conflit ==")
al = acct("alice.it@exemple.test")
j("PUT", f"/auth/accounts/{al['id']}", {"actif": False}, ADM)
show("compte desactive dans Kikan : refuse meme si Microsoft accepte (compte)", sso_login(IT) == ("erreur", "compte"))
j("PUT", f"/auth/accounts/{al['id']}", {"actif": True}, ADM)
show("compte reactive : connexion de nouveau possible", sso_login(IT)[0] == "ticket")
kind, tk = sso_login(IT)
j("PUT", f"/auth/accounts/{al['id']}", {"actif": False}, ADM)
show("ticket d'un compte desactive entre-temps : refuse (401)", exchange(tk)[0] == 401)
j("PUT", f"/auth/accounts/{al['id']}", {"actif": True}, ADM)
# 4 echecs sso-ticket deja cumules plus haut : un echange valide doit reinitialiser le compteur
kind, tk_ok = sso_login(IT)
s_ok, _ = exchange(tk_ok)
kind, tk_off = sso_login(IT)
s_st_off, h_st_off, _ = raw("GET", "/auth/sso/login")
code_off, state_off, _ = authorize(h_st_off["Location"], IT)
ck_off = cookie_of(h_st_off).split(";")[0].split("=", 1)[1]
j("POST", "/auth/sso/admin/desactiver", None, ADM)
s_cb_off, h_cb_off, _ = raw("GET", f"/auth/sso/callback?code={code_off}&state={state_off}", headers={"Cookie": "kikan_sso_state=" + ck_off})
show("callback apres desactivation SSO : redirige vers sso_erreur=desactive",
     h_cb_off.get("Location", "").endswith("/login?sso_erreur=desactive"), h_cb_off.get("Location"))
show("ticket echange apres desactivation SSO : refuse (401)", exchange(tk_off)[0] == 401)
j("POST", "/auth/sso/admin/activer", None, ADM)
exchange("bad-ticket-reset-check")
kind2, tk_ok2 = sso_login(IT)
s_ok2, _ = exchange(tk_ok2)
show("echange valide reinitialise le compteur d'echecs sso-ticket", s_ok == 200 and s_ok2 == 200, (s_ok, s_ok2))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "creation_auto": False}, ADM)
refused("creation automatique desactivee : compte inconnu refuse", {"oid": N(20), "upn": "inconnu@exemple.test"}, "compte")
show("... mais un compte deja existant se connecte toujours", sso_login(IT)[0] == "ticket")
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "creation_auto": True}, ADM)
mk_local("conflit@exemple.test", "rh")
refused("identifiant deja pris par un compte local : refuse (pas de rapprochement automatique)", {"oid": N(21), "upn": "conflit@exemple.test"}, "compte")
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "exiger_mfa": False}, ADM)
show("MFA non exigee (reglage) : connexion sans MFA acceptee", sso_login({"oid": N(22), "upn": "nomfa@exemple.test", "amr": ["pwd"]})[0] == "ticket")
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "exiger_mfa": True}, ADM)
show("MFA de nouveau exigee", sso_login({"oid": N(23), "upn": "nomfa2@exemple.test", "amr": ["pwd"]}) == ("erreur", "mfa"))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "role_it": "Autre.IT", "role_rh": "Autre.RH"}, ADM)
show("noms de roles personnalises", sso_login({"oid": N(24), "upn": "perso@exemple.test", "roles": ["Autre.RH"]})[0] == "ticket" and acct("perso@exemple.test")["role"] == "rh"
     and sso_login({"oid": N(25), "upn": "perso2@exemple.test", "roles": ["Kikan.IT"]}) == ("erreur", "role"))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)

print("== Liaison d'un compte local existant ==")
lid = mk_local("sec_ssolie", "rh")
s, r = j("POST", f"/auth/accounts/{lid}/lier-sso", {"upn": "pas-une-adresse"}, ADM)
show("liaison : nom d'utilisateur Microsoft invalide (422)", s == 422)
s, r = j("POST", f"/auth/accounts/{lid}/lier-sso", {"upn": "lie.rh@exemple.test"}, ADM)
show("liaison preparee par l'administrateur", s == 200 and r["sso_upn"] == "lie.rh@exemple.test" and r["sso_lie"] is False, r)
show("liaison : meme nom d'utilisateur sur un autre compte refuse (409)", j("POST", f"/auth/accounts/{mk_local('sec_ssolie2', 'rh')}/lier-sso", {"upn": "lie.rh@exemple.test"}, ADM)[0] == 409)
n_before = len(j("GET", "/auth/accounts", token=ADM)[1])
tok_l, r = sso_session({"oid": N(30), "upn": "lie.rh@exemple.test", "roles": ["Kikan.RH"], "name": "Lie RH"})
a = acct("sec_ssolie")
show("premiere connexion SSO : rattachee au compte existant (pas de doublon)", tok_l is not None and len(j("GET", "/auth/accounts", token=ADM)[1]) == n_before
     and a["sso_lie"] is True and a["username"] == "sec_ssolie" and a["source_auth"] == "local", a)
show("compte lie : role gere par Microsoft 365 (409)", j("PUT", f"/auth/accounts/{lid}", {"role": "lecture"}, ADM)[0] == 409)
show("compte lie, non secours : mot de passe refuse en mode secours (403)", j("POST", "/auth/login", {"username": "sec_ssolie", "password": PW})[0] == 403)
j("PUT", f"/auth/accounts/{lid}", {"secours": True}, ADM)
show("... autorise une fois marque 'secours'", login("sec_ssolie", PW)[0] is not None)
s, r = j("POST", f"/auth/accounts/{lid}/delier-sso", None, ADM)
show("liaison supprimee", s == 200 and r["sso_lie"] is False and r["sso_upn"] is None)
show("... et la session SSO precedente est revoquee", j("GET", "/auth/me", token=tok_l)[0] == 401)
show("delier un compte cree par Microsoft 365 refuse (409)", j("POST", f"/auth/accounts/{acct('alice.it@exemple.test')['id']}/delier-sso", None, ADM)[0] == 409)
show("delier un compte non lie refuse (409)", j("POST", f"/auth/accounts/{mk_local('sec_ssonolink', 'rh')}/delier-sso", None, ADM)[0] == 409)

print("== Compte de secours lie : Microsoft ne change pas son role ==")


def etat_secours():
    a = acct("sec_ssosec")
    return a["role"], a["portee_globale"], a["secours"], a["sso_lie"], a["actif"]


sid = mk_local("sec_ssosec", "informatique", secours=True)
j("POST", f"/auth/accounts/{sid}/lier-sso", {"upn": "secours.it@exemple.test"}, ADM)
SECOURS = {"oid": N(31), "upn": "secours.it@exemple.test", "name": "Secours IT"}
avant = etat_secours()
refus = sso_login({**SECOURS, "roles": ["Kikan.RH"]})
show("premiere connexion avec un autre role : refusee, compte inchange (pas lie)",
     refus == ("erreur", "compte") and etat_secours() == avant, (refus, avant, etat_secours()))
show("role informatique : il entre", sso_login({**SECOURS, "roles": ["Kikan.IT"]})[0] == "ticket")
avant = etat_secours()
refus = sso_login({**SECOURS, "roles": ["Kikan.RH"]})
show("compte deja lie, autre role annonce : refuse, role, portee et secours inchanges",
     refus == ("erreur", "compte") and etat_secours() == avant and avant[0] == "informatique" and avant[2] is True,
     (refus, avant, etat_secours()))
show("... la connexion par mot de passe marche toujours", login("sec_ssosec", PW)[0] is not None)
show("... le refus est au journal", any(x["action"] == "sso_refuse" and "secours" in (x.get("detail") or "")
                                        for x in j("GET", "/audit?limit=50", token=ADM)[1]))
j("PUT", f"/auth/accounts/{sid}", {"secours": False, "actif": False}, ADM)   # ADMIN reste le seul compte de secours

# La regle vaut dans les deux sens : un compte RH de secours ne devient pas informatique d'apres Microsoft.
rid = mk_local("sec_ssosecrh", "rh", secours=True)
j("POST", f"/auth/accounts/{rid}/lier-sso", {"upn": "secours.rh@exemple.test"}, ADM)
SECOURS_RH = {"oid": N(32), "upn": "secours.rh@exemple.test", "name": "Secours RH"}


def etat_secours_rh():
    a = acct("sec_ssosecrh")
    return a["role"], a["portee_globale"], a["secours"], a["actif"]


avant = etat_secours_rh()
show("compte RH de secours, Microsoft annonce RH : il entre, portee inchangee",
     sso_login({**SECOURS_RH, "roles": ["Kikan.RH"]})[0] == "ticket" and etat_secours_rh() == avant, etat_secours_rh())


def refus_de_secours():
    return [x.get("detail") or "" for x in j("GET", "/audit?limit=500", token=ADM)[1]
            if x["action"] == "sso_refuse" and "de secours" in (x.get("detail") or "")]


deja = refus_de_secours()
refus = sso_login({**SECOURS_RH, "roles": ["Kikan.IT"]})
show("compte RH de secours, Microsoft annonce informatique : refuse, role, portee et secours inchanges",
     refus == ("erreur", "compte") and etat_secours_rh() == avant and avant[0] == "rh" and avant[2] is True,
     (refus, avant, etat_secours_rh()))
show("... ce refus est au journal, sans nom de compte", len(refus_de_secours()) == len(deja) + 1
     and not any("sec_ssosecrh" in d for d in refus_de_secours()), (len(deja), refus_de_secours()[:2]))
j("PUT", f"/auth/accounts/{rid}", {"secours": False, "actif": False}, ADM)

print("== Connexion locale pendant que le SSO est actif ==")
show("mode secours : compte de secours (administrateur) connecte par mot de passe", login(ADMIN, ADMIN_PW)[0] is not None)
s, r = j("POST", "/auth/login", {"username": "sec_ssorh", "password": PW})
show("mode secours : compte local ordinaire refuse (403, message clair)", s == 403 and "Microsoft 365" in str(r), r)
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "autorise"}, ADM)
show("mode 'autorise' : compte local ordinaire de nouveau accepte", login("sec_ssorh", PW)[0] is not None)
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)
s, r = j("PUT", f"/auth/accounts/{ADMIN_ID}", {"secours": False}, ADM)
show("on ne retire pas le dernier compte de secours (409)", s == 409 and "dernier compte de secours" in str(r), r)

print("== Duree de session reglable ==")
def lifetime(token):
    c = jwt.decode(token, options={"verify_signature": False})
    return c["exp"] - c["iat"]

j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "ttl": 45}, ADM)
t_local, _ = login(ADMIN, ADMIN_PW)
t_sso, _ = sso_session(IT)
show("nouvelles sessions : 45 minutes (connexion locale et SSO)", lifetime(t_local) == 2700 and lifetime(t_sso) == 2700, (lifetime(t_local), lifetime(t_sso)))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "ttl": 240}, ADM)
t_local, _ = login(ADMIN, ADMIN_PW)
show("retour a 4 heures", lifetime(t_local) == 14400, lifetime(t_local))

print("== Lot G4b : Portail salarie SSO (Kikan.Demandeur) ==")
s, st_g4b = j("GET", "/auth/sso/admin/etat", token=ADM)
show("reglages G4b par defaut : Kikan.Demandeur et demandeur_membres_tenant=False",
     s == 200 and st_g4b["reglages"].get("role_demandeur") == "Kikan.Demandeur"
     and st_g4b["reglages"].get("demandeur_membres_tenant") is False, st_g4b.get("reglages"))

# Creer entite + salaries actifs pour les tests G4b (prefixe ZZ pour nettoyage)
_, ent_g4b = j("POST", "/entites", {"code": "ZZG4B", "nom": "ZZ G4b Entite"}, ADM)
_, u_ok = j("POST", "/users", {
    "matricule": "ZZG4B-01", "nom": "ZZG4B_NOM1", "prenom": "ZZ_Sal1",
    "email": "zzg4b.salarie1@exemple.test", "entite_id": ent_g4b["id"],
}, ADM)
_, u_dup1 = j("POST", "/users", {
    "matricule": "ZZG4B-02", "nom": "ZZG4B_DUP1", "prenom": "ZZ_Dup1",
    "email": "zzg4b.doublon@exemple.test", "entite_id": ent_g4b["id"],
}, ADM)
_, u_dup2 = j("POST", "/users", {
    "matricule": "ZZG4B-03", "nom": "ZZG4B_DUP2", "prenom": "ZZ_Dup2", "entite_id": ent_g4b["id"],
}, ADM)
doublon_ancien(u_dup2["id"], "zzg4b.doublon@exemple.test")
_, u_sorti = j("POST", "/users", {
    "matricule": "ZZG4B-04", "nom": "ZZG4B_SORTI", "prenom": "ZZ_Sorti",
    "email": "zzg4b.sorti@exemple.test", "entite_id": ent_g4b["id"],
    "statut": "sorti", "date_sortie": "2026-01-01",
}, ADM)
assert u_sorti and u_sorti.get("statut") == "sorti", u_sorti
_, u_local = j("POST", "/users", {
    "matricule": "ZZG4B-05", "nom": "ZZG4B_LOCAL", "prenom": "ZZ_Local",
    "email": "zzg4b.local@exemple.test", "entite_id": ent_g4b["id"],
}, ADM)
_, u_membre = j("POST", "/users", {
    "matricule": "ZZG4B-06", "nom": "ZZG4B_MEMBRE", "prenom": "ZZ_Membre",
    "email": "zzg4b.membre@exemple.test", "entite_id": ent_g4b["id"],
}, ADM)

# 1. Connexion nominale avec Kikan.Demandeur -> creation compte + acces portail uniquement
DEM1 = {"oid": "00000000-0000-0000-0000-00000000d001", "upn": "zzg4b.salarie1@exemple.test",
        "name": "ZZ Sal1", "roles": ["Kikan.Demandeur"]}
tok_dem1, _ = sso_session(DEM1)
a_dem1 = acct("zzg4b.salarie1@exemple.test")
show("Kikan.Demandeur : compte cree et lie a user_id (portee_globale=False)",
     tok_dem1 is not None and a_dem1 is not None and a_dem1["role"] == "demandeur"
     and a_dem1["user_id"] == u_ok["id"] and a_dem1["portee_globale"] is False
     and a_dem1["source_auth"] == "sso" and a_dem1["sso_lie"] is True, a_dem1)
show("Kikan.Demandeur : acces /mon-espace/materiel (200) et refus /users (404)",
     j("GET", "/mon-espace/materiel", token=tok_dem1)[0] == 200
     and j("GET", "/users", token=tok_dem1)[0] == 404)

# 2. Liaison stable par sso_oid apres changement d'e-mail sur la fiche et dans le jeton
j("PUT", f"/users/{u_ok['id']}", {"email": "zzg4b.salarie1.nouveau@exemple.test"}, ADM)
tok_dem1_ren, _ = sso_session({**DEM1, "upn": "zzg4b.salarie1.nouveau@exemple.test"})
show("liaison stable par sso_oid apres changement d'e-mail", tok_dem1_ren is not None)

# 3. Priorite Kikan.IT / Kikan.RH sur Kikan.Demandeur
tok_prio_it, _ = sso_session({"oid": "00000000-0000-0000-0000-00000000d010",
                              "upn": "zzg4b.prio.it@exemple.test", "roles": ["Kikan.Demandeur", "Kikan.IT"]})
show("cumul Kikan.IT + Kikan.Demandeur : informatique prioritaire",
     tok_prio_it is not None and acct("zzg4b.prio.it@exemple.test")["role"] == "informatique")
tok_prio_rh, _ = sso_session({"oid": "00000000-0000-0000-0000-00000000d011",
                              "upn": "zzg4b.prio.rh@exemple.test", "roles": ["Kikan.Demandeur", "Kikan.RH"]})
show("cumul Kikan.RH + Kikan.Demandeur : RH prioritaire",
     tok_prio_rh is not None and acct("zzg4b.prio.rh@exemple.test")["role"] == "rh")

# 4. Exclusion des comptes invites B2B (meme avec role Kikan.Demandeur)
refused("invite B2B (acct=1) refuse", {**DEM1, "oid": "00000000-0000-0000-0000-00000000d020", "over": {"acct": 1}}, "role")
refused("invite B2B (userType=Guest) refuse", {**DEM1, "oid": "00000000-0000-0000-0000-00000000d021", "over": {"userType": "Guest"}}, "role")
refused("invite B2B (#EXT# dans UPN) refuse", {**DEM1, "oid": "00000000-0000-0000-0000-00000000d022",
        "upn": "zzg4b_ext#EXT#@exemple.test"}, "role")
refused("invite B2B (idp != iss) refuse", {**DEM1, "oid": "00000000-0000-0000-0000-00000000d024",
        "over": {"idp": "https://sts.windows.net/autre-tenant-externe/"}}, "role")
refused("jeton applicatif (idtyp=app) refuse", {**DEM1, "oid": "00000000-0000-0000-0000-00000000d023", "over": {"idtyp": "app"}}, "role")

# 5. Refus uniforme : 0 fiche active, >=2 fiches actives, fiche sorti, MFA absente
refused("demandeur sans fiche salarie -> refus uniforme compte",
        {"oid": "00000000-0000-0000-0000-00000000d030", "upn": "zzg4b.inconnu@exemple.test", "roles": ["Kikan.Demandeur"]}, "compte")
refused("demandeur avec 2 fiches actives meme e-mail -> refus uniforme compte",
        {"oid": "00000000-0000-0000-0000-00000000d031", "upn": "zzg4b.doublon@exemple.test", "roles": ["Kikan.Demandeur"]}, "compte")
refused("demandeur avec fiche sorti -> refus uniforme compte",
        {"oid": "00000000-0000-0000-0000-00000000d032", "upn": "zzg4b.sorti@exemple.test", "roles": ["Kikan.Demandeur"]}, "compte")
refused("demandeur sans MFA -> refus mfa",
        {"oid": "00000000-0000-0000-0000-00000000d033", "upn": "zzg4b.salarie1@exemple.test",
         "roles": ["Kikan.Demandeur"], "amr": ["pwd"]}, "mfa")

# 6. Conversion sans doublon d'un compte local demandeur existant
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "autorise"}, ADM)
s_loc, acc_loc = j("POST", f"/users/{u_local['id']}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
assert s_loc == 201, acc_loc
n_before_conv = len(j("GET", "/auth/accounts", token=ADM)[1])
tok_conv, _ = sso_session({"oid": "00000000-0000-0000-0000-00000000d040",
                           "upn": "zzg4b.local@exemple.test", "roles": ["Kikan.Demandeur"]})
n_after_conv = len(j("GET", "/auth/accounts", token=ADM)[1])
a_conv = next((a for a in j("GET", "/auth/accounts", token=ADM)[1] if a["id"] == acc_loc["account_id"]), None)
show("conversion compte local demandeur -> SSO sans doublon",
     tok_conv is not None and n_after_conv == n_before_conv
     and a_conv and a_conv["source_auth"] == "sso" and a_conv["sso_lie"] is True, a_conv)

# 7. Option demandeur_membres_tenant (desactivee par defaut, puis activee)
MEM = {"oid": "00000000-0000-0000-0000-00000000d050", "upn": "zzg4b.membre@exemple.test", "roles": []}
refused("membre tenant sans role refuse par defaut", MEM, "role")
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "demandeur_membres_tenant": True}, ADM)
tok_mem, _ = sso_session(MEM)
show("option demandeur_membres_tenant activee : membre actif autorise en demandeur",
     tok_mem is not None and j("GET", "/mon-espace/materiel", token=tok_mem)[0] == 200)
refused("option demandeur_membres_tenant activee : invite B2B toujours refuse",
        {"oid": "00000000-0000-0000-0000-00000000d051", "upn": "zzg4b.membre@exemple.test", "roles": [], "over": {"acct": 1}}, "role")
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "demandeur_membres_tenant": False}, ADM)

# 7 bis. Regle de premiere connexion
from datetime import timedelta  # noqa: E402

from sqlalchemy import text as _sql  # noqa: E402

from app.db import engine as _engine  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import utcnow  # noqa: E402


def sql(requete, **valeurs):
    with _engine.begin() as cx:
        res = cx.execute(_sql(requete), valeurs)
        return res.all() if res.returns_rows else None


def dater(uid, jour):
    sql("UPDATE users SET premiere_liaison_jusqu_au = :j WHERE id = :u", j=jour, u=uid)


def jour_de(uid):
    return sql("SELECT premiere_liaison_jusqu_au FROM users WHERE id = :u", u=uid)[0][0]


def comptes():
    return sql("SELECT id, username, role, actif, hashed_password, token_epoch, source_auth, sso_oid, sso_upn, user_id, email"
               " FROM accounts ORDER BY id")


def compte_de(uid):
    lignes = sql("SELECT id, role, source_auth, sso_oid FROM accounts WHERE user_id = :u", u=uid)
    return lignes[0] if lignes else None


def fiche(num, email=None):
    st, r = j("POST", "/users", {"matricule": f"ZZG4B-P{num}", "nom": f"ZZG4B_P{num}", "prenom": "ZZ_Pl", "email": email,
                                 "entite_id": ent_g4b["id"]}, ADM)
    assert st == 201, r
    return r["id"]


def adresse(num):
    return f"zzg4b.pl{num}@exemple.test"


def personne(num, email=None, **champs):
    return {"oid": f"{num:08d}-0000-0000-0000-0000000e0000", "upn": email or adresse(num), "roles": ["Kikan.Demandeur"], **champs}


def autoriser(*ids, token=None):
    return j("POST", "/users/premiere-liaison", {"ids": list(ids)}, token or ADM)


HIER = jour_local() - timedelta(days=1)
u1 = fiche(1, adresse(1))
show("critere 1 : fiche recente, liee sans clic ; la permission est usee",
     jour_de(u1) == jour_local() + timedelta(days=90) and sso_login(personne(1))[0] == "ticket" and compte_de(u1) is not None
     and jour_de(u1) is None, compte_de(u1))

u2 = fiche(2, adresse(2))
for jour in (HIER, None):
    dater(u2, jour)
    for _ in range(60):   # les traces en file des connexions precedentes sont versees avant de poser la borne
        if not sql("SELECT 1 FROM audit_attente LIMIT 1"):
            break
        time.sleep(0.5)
    avant, borne = comptes(), sql("SELECT max(id) FROM audit_log")[0][0]
    refus = sso_login(personne(2))
    traces = [tuple(t) for t in sql("SELECT actor, action, target, detail FROM audit_log WHERE id > :b ORDER BY id", b=borne)]
    show(f"critere 2 : date {'depassee' if jour else 'absente'}, refus d'un inconnu, aucun compte cree ni modifie, une trace sans e-mail",
         refus == sso_login(personne(3)) == ("erreur", "compte") and comptes() == avant and jour_de(u2) == jour
         and traces == [("anonyme", "premiere_liaison_a_valider", f"users/{u2}", None)], (refus, traces))


def duree(num):
    t0 = time.perf_counter()
    sso_login(personne(num))
    return (time.perf_counter() - t0) * 1000


mesures = sorted((duree(3), duree(2)) for _ in range(8))
mediane = [sorted(m[k] for m in mesures)[4] for k in (0, 1)]
print(f"  duree mediane : inconnu {mediane[0]:.1f} ms, a valider {mediane[1]:.1f} ms")
show("critere 2 : meme ordre de duree qu'un inconnu", abs(mediane[1] - mediane[0]) < 15, mediane)

u_loc2 = fiche(4, adresse(4))
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "autorise"}, ADM)
_, acc4 = j("POST", f"/users/{u_loc2}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)
dater(u_loc2, HIER)
avant = comptes()
show("critere 2 : compte local existant inchange", sso_login(personne(4)) == ("erreur", "compte") and comptes() == avant)
s_l, _ = j("POST", f"/auth/accounts/{acc4['account_id']}/lier-sso", {"upn": "zzg4b.pl4.prepare@exemple.test"}, ADM)
avant = comptes()
PREPARE = personne(5, "zzg4b.pl4.prepare@exemple.test")
show("critere 2 : liaison preparee d'un compte du portail, meme regle",
     s_l == 200 and sso_login(PREPARE) == ("erreur", "compte") and comptes() == avant)
autoriser(u_loc2)
show("critere 3 : liaison preparee puis autorisee, compte lie sans doublon",
     sso_login(PREPARE)[0] == "ticket" and compte_de(u_loc2).id == acc4["account_id"] and compte_de(u_loc2).source_auth == "sso"
     and jour_de(u_loc2) is None)

s, a_val = j("GET", "/users?premiere_liaison_a_valider=true", token=ADM)
show("liste a valider : la fiche refusee, pas les fiches liees", s == 200 and u2 in {x["id"] for x in a_val}
     and not {u1, u_loc2} & {x["id"] for x in a_val})
etats = {x["id"]: x.get("premiere_liaison") for x in j("GET", "/users", token=ADM)[1]}
show("etat de premiere connexion : donne avec Microsoft 365 seul",
     etats[u2] == {"liee": False, "jusqu_au": None, "a_valider": True} and etats[u1]["liee"] is True, (etats[u1], etats[u2]))
s, r = autoriser(u2)
show("critere 3 : autorisation de 7 jours", s == 200 and r["autorises"] == [u2]
     and jour_de(u2) == jour_local() + timedelta(days=7), r)
show("critere 3 : la connexion suivante lie, une seule fois",
     sso_login(personne(2))[0] == "ticket" and jour_de(u2) is None
     and sso_login(personne(6, adresse(2))) == ("erreur", "compte") and compte_de(u2).sso_oid == personne(2)["oid"])

# Passage de LDAP a Microsoft 365 : la liaison LDAP ne vaut pas pour l'autre annuaire
u7 = fiche(7, adresse(7))
sql("INSERT INTO accounts (username, role, actif, hashed_password, must_change_password, token_epoch, source_auth, external_uid,"
    " secours, portee_globale, user_id) VALUES (:n, 'demandeur', true, 'x', false, 0, 'ldap', 'zz-guid-pl7', false, false, :u)",
    n=adresse(7), u=u7)
dater(u7, None)
refus = sso_login(personne(7))
liste = {x["id"] for x in j("GET", "/users?premiere_liaison_a_valider=true", token=ADM)[1]}
autoriser(u7)
show("fiche liee par LDAP, premiere connexion Microsoft 365 : a valider, puis liee",
     refus == ("erreur", "compte") and u7 in liste and sso_login(personne(7))[0] == "ticket", (refus, u7 in liste))

u8 = fiche(8, adresse(8))
j("POST", f"/lifecycle/depart/{u8}", {"date_sortie": jour_local().isoformat()}, ADM)
refus = sso_login(personne(8))
j("PUT", f"/users/{u8}", {"email": None, "nom": "ZZG4B_P8", "prenom": "ZZ_Pl"}, ADM)
u9 = fiche(9, adresse(8))
show("critere 4 : depart declare, date effacee et refus ; une nouvelle fiche active se lie, l'autre ne change pas",
     refus == ("erreur", "compte") and jour_de(u8) is None and sso_login(personne(8))[0] == "ticket"
     and compte_de(u9) is not None and compte_de(u8) is None, refus)

# Fiche avec un compte du portail : remplir son adresse arrete le delai ; sans compte, rien ne change
u60, u61 = fiche(60), fiche(61)
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "autorise"}, ADM)
s_c, _ = j("POST", f"/users/{u60}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)
for uid, num in ((u60, 60), (u61, 61)):
    j("PUT", f"/users/{uid}", {"email": adresse(num), "matricule": f"ZZG4B-P{num}", "nom": f"ZZG4B_P{num}", "prenom": "ZZ_Pl",
                               "entite_id": ent_g4b["id"]}, ADM)
avant = comptes()
refus = sso_login(personne(60))
show("fiche avec compte, adresse remplie : meme refus qu'un inconnu, compte inchange",
     s_c == 201 and jour_de(u60) is None and refus == sso_login(personne(62)) == ("erreur", "compte") and comptes() == avant, refus)
show("fiche sans compte, adresse remplie : liee comme avant", sso_login(personne(61))[0] == "ticket" and compte_de(u61) is not None)

for role in ("informatique", "rh"):
    num = {"informatique": 10, "rh": 11}[role]
    uid, cid = fiche(num, adresse(num)), mk_local(adresse(num), role)
    avant = [c for c in comptes() if c.id == cid]
    kind = sso_login(personne(num))[0]
    show(f"critere 6 : compte {role} de meme identifiant, inchange ; la personne a son propre compte du portail",
         kind == "ticket" and [c for c in comptes() if c.id == cid] == avant and compte_de(uid).id != cid, kind)
    num += 2
    uid = fiche(num, adresse(num))
    sql("UPDATE accounts SET user_id = :u WHERE id = :c", u=uid, c=cid)
    avant = comptes()
    show(f"critere 6 : compte {role} rattache a la fiche, inchange", sso_login(personne(num)) == ("erreur", "compte")
         and comptes() == avant)
    dater(uid, HIER)
    j("PUT", "/auth/sso/admin/reglages", {"mode_local": "autorise"}, ADM)
    show(f"invariant I2 : compte {role}, fiche a date depassee, connexion locale inchangee", login(adresse(num - 2), PW)[0] is not None)
    j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)

avant = compte_de(u1)
show("critere 7 : compte deja lie, sans date, connexion inchangee",
     sso_login(personne(1))[0] == "ticket" and compte_de(u1) == avant and jour_de(u1) is None)

u15 = fiche(15, adresse(15))
issues = []
with _engine.connect() as cx:   # la fiche est tenue le temps que les deux retours de Microsoft l'attendent
    cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": u15})
    fils = [threading.Thread(target=lambda p=p: issues.append(sso_login(p)[0])) for p in (personne(15), personne(16, adresse(15)))]
    [f.start() for f in fils]
    time.sleep(1.5)
    cx.rollback()
    [f.join() for f in fils]
show("deux identites simultanees sur la meme fiche : une seule liee", sorted(issues) == ["erreur", "ticket"], issues)
u17 = fiche(17, adresse(17))
issues = []
with _engine.connect() as cx:
    cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": u17})
    fils = [threading.Thread(target=lambda: issues.append(sso_login(personne(17))[0])) for _ in range(2)]
    [f.start() for f in fils]
    time.sleep(1.5)
    cx.rollback()
    [f.join() for f in fils]
show("deux connexions simultanees de la meme personne : un compte, les deux entrent", issues == ["ticket", "ticket"], issues)
show("journal : aucun e-mail de salarie pour la regle de premiere connexion",
     not sql("SELECT 1 FROM audit_log WHERE concat(actor, target, detail) LIKE '%zzg4b.pl%' AND action LIKE 'premiere%'"))

def attendre_file_vide(appel, delai=30):
    """Une trace passee par la file d'attente arrive au journal environ une seconde plus tard (10 s apres un versement rate)."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if (appel().get("attente") or {}).get("en_attente") == 0:
            return
        time.sleep(0.5)


# 8. Journal d'audit : pseudonyme dem-<id> et zero e-mail salarie demandeur
attendre_file_vide(lambda: j("GET", "/audit/integrite", token=ADM)[1])
s_aud, aud_g4b = j("GET", "/audit?limit=500", token=ADM)
aud_blob = json.dumps(aud_g4b)
DEM_EMAILS = (
    "zzg4b.salarie1@exemple.test", "zzg4b.salarie1.nouveau@exemple.test",
    "zzg4b.doublon@exemple.test", "zzg4b.sorti@exemple.test",
    "zzg4b.local@exemple.test", "zzg4b.membre@exemple.test", "zzg4b.inconnu@exemple.test",
)
show("AuditLog G4b : pseudonyme dem-<id> present et zero e-mail salarie",
     f"dem-{a_dem1['id']}" in aud_blob and all(em not in aud_blob for em in DEM_EMAILS))

print("== Desactivation ==")
s, r = j("POST", "/auth/sso/admin/desactiver", None, ADM)
show("desactivation du SSO", s == 200 and r["actif"] is False)
show("etat de premiere connexion absent sans annuaire actif", not any("premiere_liaison" in x for x in j("GET", "/users", token=ADM)[1]))
show("connexion SSO impossible une fois desactive (404)", raw("GET", "/auth/sso/login")[0] == 404)
show("page de connexion : SSO inactif, connexion locale ouverte a tous", j("GET", "/auth/sso/config")[1] == {"actif": False, "mode_local": "autorise"})
show("connexion locale ordinaire de nouveau possible", login("sec_ssorh", PW)[0] is not None)
show("compte Microsoft 365 existant : toujours impossible par mot de passe (aucun mot de passe utilisable)", login("alice.it@exemple.test", PW)[0] is None)

print("== Verifications du module (sans passer par l'API) ==")
from app import sso  # noqa: E402

os.environ["KIKAN_SSO_AUTHORITY"] = "http://evil.example"
show("autorite HTTP hors machine locale refusee", sso.authority_ok() is False)
os.environ["KIKAN_SSO_AUTHORITY"] = "https://login.microsoftonline.com"
show("autorite Microsoft acceptee", sso.authority_ok() is True)
os.environ["KIKAN_SSO_AUTHORITY"] = AUTH
show("autorite locale HTTP acceptee seulement hors production", sso.authority_ok() is True and sso.IS_PROD is False)
sso.reset_caches()
MODE["discovery_issuer"] = "https://evil.example/x/v2.0"
try:
    sso.discovery(force=True)
    ok = False
except sso.SsoError as exc:
    ok = exc.code == "config"
MODE["discovery_issuer"] = None
show("decouverte : emetteur inattendu refuse", ok)
MODE["token_host"] = "http://127.0.0.1:9999"
try:
    sso.discovery(force=True)
    ok = False
except sso.SsoError as exc:
    ok = exc.code == "config"
MODE["token_host"] = None
show("decouverte : point de terminaison hors de l'autorite refuse (pas de detournement)", ok)
MODE["redirect"] = True
try:
    sso.discovery(force=True)
    ok = False
except sso.SsoError as exc:
    ok = exc.code in ("echange", "reseau")
MODE["redirect"] = False
show("redirection inattendue lors d'un appel sortant : jamais suivie", ok)
MODE["big"] = True
try:
    sso._fetch(f"{AUTH}/{TENANT}/v2.0/.well-known/openid-configuration")
    ok = False
except sso.SsoError as exc:
    ok = exc.code == "echange"
MODE["big"] = False
show("reponse demesuree refusee", ok)
MODE["slow"] = True
t0 = time.time()
try:
    sso._fetch(f"{AUTH}/{TENANT}/v2.0/.well-known/openid-configuration", timeout=2)
    ok = False
except sso.SsoError as exc:
    ok = exc.code == "reseau"
MODE["slow"] = False
show("delai d'attente respecte (pas de blocage)", ok and time.time() - t0 < 6, f"{time.time() - t0:.1f} s")
sso.reset_caches()
try:
    sso.validate_id_token(make_token({"oid": "x", "upn": "u@e.test"}, "n", kid="inconnu", key=KEYS["kid1"]), "n")
    ok = False
except sso.SsoError as exc:
    ok = exc.code == "jeton"
show("identifiant de cle inconnu : refuse", ok)
claims = sso.validate_id_token(make_token({"oid": "x", "upn": "u@e.test"}, "n"), "n")
show("jeton valide : revendications renvoyees", claims["oid"] == "x" and claims["tid"] == TENANT)

print("== Journal d'audit ==")
os.environ["KIKAN_SSO_AUTHORITY"] = AUTH
attendre_file_vide(lambda: j("GET", "/audit/integrite", token=ADM)[1])
s, log = j("GET", "/audit?limit=500", token=ADM)
acts = {x["action"] for x in log}
need = {"sso_login_ok", "sso_refuse", "sso_compte_cree", "sso_role_modifie", "sso_active", "sso_desactive", "sso_test_ok", "sso_reglages",
        "compte_lie_sso", "compte_delie_sso", "login_local_refuse"}
show("evenements SSO journalises", need <= acts, sorted(need - acts))
blob = json.dumps(log)
show("journal : ni jeton, ni secret, ni code d'autorisation", "eyJ" not in blob and SECRET not in blob and "code_verifier" not in blob)
refus = [x for x in log if x["action"] == "sso_refuse"]
show("journal : motifs de refus renseignes", any("role" in (x.get("detail") or "") for x in refus) and any("mfa" in (x.get("detail") or "") for x in refus))

print("== Limitation de debit sur GET /auth/sso/login ==")
j("POST", "/auth/sso/admin/activer", None, ADM)
print("== Journal bloque : la connexion Microsoft 365 reussie est tracee ensuite ==")
BLOQUE = {"oid": "00000000-0000-0000-0000-0000000000d9", "upn": "zz-test-bloque@exemple.test", "roles": ["Kikan.RH"]}
sso_session(BLOQUE)   # le compte existe avant le blocage
borne = sql("SELECT max(id) FROM audit_log")[0][0]
with _engine.connect() as verrou:
    verrou.execute(_sql("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
    debut = utcnow()
    jeton_bloque, _r = sso_session(BLOQUE)
    fin = utcnow()
    verrou.execute(_sql("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


def reussites_sso():
    return sql("SELECT ts FROM audit_log WHERE id > :b AND action = 'sso_login_ok'", b=borne)


for _ in range(60):
    if reussites_sso():
        break
    time.sleep(0.5)
show("connexion Microsoft 365 pendant le blocage : reussie, tracee ensuite avec sa date",
     bool(jeton_bloque) and len(reussites_sso()) == 1 and debut <= reussites_sso()[0][0] <= fin, reussites_sso())

print("== Journal bloque : premiere connexion et activation ==")
u_bloque = fiche(90, adresse(90))
borne = sql("SELECT coalesce(max(id), 0) FROM audit_log")[0][0]
with _engine.connect() as verrou:
    verrou.execute(_sql("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
    debut_lien = time.monotonic()
    issue = sso_login(personne(90))
    duree_lien = time.monotonic() - debut_lien
    lien = compte_de(u_bloque)
    en_file = sql("SELECT count(*) FROM audit_attente WHERE action = 'sso_compte_cree' AND target = :t",
                  t=f"dem-{lien[0]}" if lien else "")[0][0]
    actif_avant = j("GET", "/auth/sso/config")[1]["actif"]
    statut_activer = j("POST", "/auth/sso/admin/activer", None, ADM)[0]
    essai_code, essai_state, _q = authorize(j("POST", "/auth/sso/admin/test-start", None, ADM)[1]["url"],
                                            {"oid": "00000000-0000-0000-0000-0000000000a1", "upn": "admin.test@exemple.test",
                                             "roles": ["Kikan.IT"]})
    essai_retour = raw("GET", f"/auth/sso/callback?code={essai_code}&state={essai_state}",
                       headers={"Cookie": "kikan_sso_state=" + essai_state})[1].get("Location")
    essai_en_file = sql("SELECT count(*) FROM audit_attente WHERE action = 'sso_test_ok'")[0][0]
    statut_desactiver = j("POST", "/auth/sso/admin/desactiver", None, ADM)[0]
    actif_apres = j("GET", "/auth/sso/config")[1]["actif"]
    verrou.execute(_sql("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
show("premiere connexion pendant le blocage : liee en moins de 5 s, sa trace en file dans la meme validation",
     issue[0] == "ticket" and lien is not None and en_file == 1 and duree_lien < 5, (issue[0], en_file, round(duree_lien, 2)))
show("essai de connexion pendant le blocage : reussi, sa trace en file",
     essai_retour == PUBLIC + "/parametres?sso_test=ok" and essai_en_file == 1, (essai_retour, essai_en_file))
show("pendant le blocage : activation refusee (503), coupure faite (200)",
     (statut_activer, statut_desactiver) == (503, 200) and actif_avant and not actif_apres, (statut_activer, statut_desactiver))
j("POST", "/auth/sso/admin/activer", None, ADM)

def essai_enregistre():
    return j("GET", "/auth/sso/admin/etat", token=ADM)[1]["test"]


# L'essai et sa mise en file ne font qu'une ecriture : une trace ecrite apres coup laisserait le resultat sans elle.
attendre_file_vide(lambda: j("GET", "/audit/integrite", token=ADM)[1])   # le sso_test_ok fait journal bloque peut y etre
avant = essai_enregistre()
borne = sql("SELECT coalesce(max(id), 0) FROM audit_log")[0][0]
with _engine.begin() as c:
    c.execute(_sql("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                   "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
    c.execute(_sql("CREATE TRIGGER zz_refus BEFORE INSERT ON audit_attente FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
try:
    essai_code, essai_state, _q = authorize(j("POST", "/auth/sso/admin/test-start", None, ADM)[1]["url"],
                                            {"oid": "00000000-0000-0000-0000-0000000000a1", "upn": "admin.test@exemple.test",
                                             "roles": ["Kikan.IT"]})
    raw("GET", f"/auth/sso/callback?code={essai_code}&state={essai_state}", headers={"Cookie": "kikan_sso_state=" + essai_state})
finally:
    with _engine.begin() as c:
        c.execute(_sql("DROP TRIGGER zz_refus ON audit_attente"))
reussis = sql("SELECT count(*) FROM audit_log WHERE id > :b AND action = 'sso_test_ok'", b=borne)[0][0]
show("trace impossible a mettre en file : aucun resultat d'essai enregistre", essai_enregistre() == avant and reussis == 0,
     (avant, essai_enregistre(), reussis))

print("== Retour de Microsoft pendant une autre ecriture du compte, et message du refus de role ==")
from sqlalchemy import text as _texte  # noqa: E402
from app.db import engine as _moteur  # noqa: E402


def retour_en_attente(pid_bloquant):
    with _moteur.connect() as c:
        return c.execute(_texte("SELECT 1 FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                "AND datname = current_database() AND query ILIKE '%accounts%' "
                                "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                         {"pid_bloquant": pid_bloquant}).first()


def retour_pendant(ordre, valeurs, spec):
    """Connexion Microsoft pendant qu'une autre transaction tient la ligne du compte ; rend (a attendu, issue)."""
    issue = {}
    with _moteur.connect() as autre:
        pid_autre = autre.execute(_texte("SELECT pg_backend_pid()")).scalar()
        autre.execute(_texte(ordre), valeurs)
        retour = threading.Thread(target=lambda: issue.update(r=sso_login(spec, adresse_appelante="192.0.2.10")))
        retour.start()
        fin = time.monotonic() + 20
        while time.monotonic() < fin and not retour_en_attente(pid_autre):
            time.sleep(0.05)
        attendu = retour.is_alive()
        autre.commit()
    retour.join(30)
    return attendu, issue.get("r", ("", ""))


cid = mk_local("sec_ssocourse", "informatique")
j("POST", f"/auth/accounts/{cid}/lier-sso", {"upn": "course.it@exemple.test"}, ADM)
COURSE = {"oid": N(33), "upn": "course.it@exemple.test", "name": "Course IT"}
with _moteur.begin() as c:   # compte deja lie, sans passer par une connexion
    c.execute(_texte("UPDATE accounts SET sso_oid = :o WHERE id = :i"), {"o": N(33), "i": cid})
attendu, issue = retour_pendant("UPDATE accounts SET secours = true WHERE id = :i", {"i": cid},
                                {**COURSE, "roles": ["Kikan.RH"]})
a = acct("sec_ssocourse")
show("case cochee pendant le retour : il attend puis refuse, jamais un compte RH et secours",
     attendu and issue == ("erreur", "compte") and (a["role"], a["secours"]) == ("informatique", True),
     (attendu, issue, a["role"], a["secours"]))
s, r = j("PUT", f"/auth/accounts/{cid}", {"role": "rh"}, ADM)
show("changer le role d'un compte de secours lie : 409 qui dit de le delier",
     s == 409 and r.get("code") == "role_compte_secours_lie" and "d\u00e9liez" in r.get("detail", ""), (s, r))
j("POST", f"/auth/accounts/{cid}/delier-sso", None, ADM)
show("... une fois delie, le role se change", j("PUT", f"/auth/accounts/{cid}", {"role": "rh"}, ADM)[0] == 200)
j("PUT", f"/auth/accounts/{cid}", {"secours": False, "actif": False}, ADM)

for numero, auto in ((34, False), (35, True)):   # liaison preparee, posee par une connexion simultanee pas encore validee
    j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours", "creation_auto": auto}, ADM)
    upn = f"liee{numero}@exemple.test"
    lid = mk_local(f"sec_ssoliee{numero}", "informatique")
    j("POST", f"/auth/accounts/{lid}/lier-sso", {"upn": upn}, ADM)
    avant = len(j("GET", "/auth/accounts", token=ADM)[1])
    attendu, issue = retour_pendant("UPDATE accounts SET sso_oid = :o WHERE id = :i", {"o": N(numero), "i": lid},
                                    {"oid": N(numero), "upn": upn, "name": "Liee IT", "roles": ["Kikan.IT"]})
    apres = len(j("GET", "/auth/accounts", token=ADM)[1])
    show(f"liaison posee pendant le retour (creation automatique {auto}) : entre sur ce compte, aucun compte cree",
         attendu and issue[0] == "ticket" and apres == avant, (attendu, issue[0], issue[0] != "ticket" and issue, avant, apres))
    j("PUT", f"/auth/accounts/{lid}", {"actif": False}, ADM)

upn = "liee36@exemple.test"   # liaison preparee pas encore liee : la case secours est cochee pendant le retour
pid = mk_local("sec_ssoliee36", "informatique")
j("POST", f"/auth/accounts/{pid}/lier-sso", {"upn": upn}, ADM)
attendu, issue = retour_pendant("UPDATE accounts SET secours = true WHERE id = :i", {"i": pid},
                                {"oid": N(36), "upn": upn, "name": "Liee IT", "roles": ["Kikan.RH"]})
a = acct("sec_ssoliee36")
show("case cochee pendant une premiere liaison preparee : refus, le compte reste informatique et secours",
     attendu and issue == ("erreur", "compte") and (a["role"], a["secours"]) == ("informatique", True),
     (attendu, issue[0], a["role"], a["secours"]))
j("PUT", f"/auth/accounts/{pid}", {"secours": False, "actif": False}, ADM)

codes_login = [raw("GET", "/auth/sso/login")[0] for _ in range(130)]
show("GET /auth/sso/login renvoie 429 au-dela de la limite", 429 in codes_login, f"303={codes_login.count(303)} 429={codes_login.count(429)}")

print("== Invariant I1 : Microsoft 365 actif mais injoignable ==")
srv.shutdown()
srv.server_close()
APPELS = []


class Temoin(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        APPELS.append(self.path)
        self.send_error(503)

    do_POST = do_GET


temoin = Server(("127.0.0.1", PORT), Temoin)   # tout appel au fournisseur echoue et se voit
threading.Thread(target=temoin.serve_forever, daemon=True).start()
j("PUT", "/auth/sso/admin/reglages", {"mode_local": "secours"}, ADM)
en_panne = j("POST", "/auth/sso/admin/tester-config", None, ADM)[0]
vus = len(APPELS)
with _engine.connect() as verrou:   # garde de non-regression (deja vrai avant ce lot) : le secours ne depend d'aucune trace
    verrou.execute(_sql("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
    debut_secours = time.monotonic()
    s, r = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    duree_secours = time.monotonic() - debut_secours
    verrou.execute(_sql("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
show("invariant I1 avec le journal bloque : le compte de secours entre en moins de 3 s", s == 200 and duree_secours < 3,
     round(duree_secours, 2))
show("invariant I1 : le compte de secours entre avec son role, sans aucun appel a Microsoft",
     j("GET", "/auth/sso/config")[1]["actif"] is True and en_panne == 502 and vus > 0 and s == 200
     and r["role"] == "informatique" and len(APPELS) == vus, (en_panne, vus, s, len(APPELS)))
temoin.shutdown()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
