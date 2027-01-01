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

"""Tests de securite offensifs de Kikan (a lancer sur une instance de DEVELOPPEMENT).

Usage (depuis la racine du projet, pile demarree) :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/security_check.py

Le script cree des donnees marquees ZZTEST (a nettoyer ensuite, voir SECURITY.md) et
desactive ses comptes de test a la fin. Code de sortie 1 si au moins un test echoue.
Le test de force brute alimente le compteur de tentatives par adresse IP (limite de 30 par 15 minutes) :
au-dela de trois executions rapprochees, redemarrer l'API (docker compose restart api).
"""
import datetime
import json
import os
import secrets
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import jwt

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PROD = (os.environ.get("KIKAN_ENV") or "production").strip().lower() == "production"
TEST_PW = "Sec-Test-Passw0rd-2026"
fails = 0


def signature_b64():
    """Signature manuscrite de test (PNG 1000x400, trace fonce sur fond transparent)."""
    import base64
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIG = signature_b64()
SIGN = {"consent": True, "signature_image": SIG, "strokes": 4, "duration_ms": 1800}


def call(method, path, body=None, token=None, headers=None, raw=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    if headers:
        h.update(headers)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def login(u, p):
    s, b, _ = call("POST", "/auth/login", {"username": u, "password": p})
    return json.loads(b)["access_token"] if s == 200 else None


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + detail if detail else ""))


adm = login(ADMIN_USER, ADMIN_PW)
if not adm:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


def ensure_account(name, role):
    s, b, _ = call("POST", "/auth/accounts", {"username": name, "password": TEST_PW, "role": role}, adm)
    if s == 409:
        accounts = json.loads(call("GET", "/auth/accounts", token=adm)[1])
        acc = next(a for a in accounts if a["username"] == name)
        call("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": TEST_PW}, adm)
        return acc["id"]
    return json.loads(b)["id"]


_s, _b, _ = call("GET", "/audit?limit=1", token=adm)
AUDIT_ID0 = (json.loads(_b)[0]["id"] if _s == 200 and json.loads(_b) else 0)

id_rh = ensure_account("sec_rh", "rh")
id_lect = ensure_account("sec_lecture", "lecture")
rh = login("sec_rh", TEST_PW)
lect = login("sec_lecture", TEST_PW)

print("== 1. Acces sans jeton ==")
for p in ["/users", "/assets", "/entites", "/applications", "/assignments", "/accueil", "/accueil/compteurs", "/stats", "/audit",
          "/reports/holdings", "/rgpd/retention", "/rgpd/etat", "/rgpd/purge-audit/etat", "/rgpd/documents", "/parametres/postes/reglages", "/import/lots", "/revues", "/revues/anomalies", "/revues/acces", "/auth/accounts", "/auth/me", "/delegations", "/delegations/assistants", "/delegations/terminees", "/lifecycle/holdings/1", "/lifecycle/comptes-a-desactiver", "/policies/1/texte", "/webhooks/etat", "/vm", "/vm/sources", "/vm/1", "/v1/vm", "/v1/vm/sources", "/v1/vm/1", "/vm/reglages", "/v1/vm/reglages", "/edr/reglages", "/edr/sources", "/edr/api/etat", "/edr/changements", "/edr/changements/decisions", "/edr/materiel/1/vu-par-edr", "/v1/edr/reglages", "/v1/edr/sources", "/v1/edr/api/etat", "/v1/edr/changements"]:
    s, _, _ = call("GET", p)
    show(f"GET {p} sans jeton -> 401", s == 401, f"HTTP {s}")
s, _, _ = call("POST", "/webhooks/test")
show("POST /webhooks/test sans jeton -> 401", s == 401, f"HTTP {s}")
s, _, _ = call("POST", "/assets/1/duplication", {"exemplaires": [{"numero_serie": "ZZTEST-DUP"}]})
show("POST /assets/1/duplication sans jeton -> 401", s == 401, f"HTTP {s}")
for p in ["/edr/api/tester", "/edr/api/synchroniser", "/v1/edr/api/synchroniser"]:
    s, _, _ = call("POST", p, {})
    show(f"POST {p} sans jeton -> 401", s == 401, f"HTTP {s}")

print("== 2. Jetons falsifies ==")
now = datetime.datetime.now(datetime.timezone.utc)


def forge(secret, alg="HS256", sub=ADMIN_USER, exp_delta=3600):
    return jwt.encode({"sub": sub, "role": "informatique", "iat": now,
                       "exp": now + datetime.timedelta(seconds=exp_delta)}, secret, algorithm=alg)


s, _, _ = call("GET", "/auth/me", token=forge("mauvaise-cle"))
show("mauvaise cle refusee", s == 401, f"HTTP {s}")
s, _, _ = call("GET", "/auth/me", token=forge("dev-secret-change-me"))
show("cle par defaut 'dev-secret-change-me' inutilisable", s == 401, f"HTTP {s}")
s, _, _ = call("GET", "/auth/me", token=forge("x" * 40, exp_delta=-60))
show("jeton expire refuse", s == 401, f"HTTP {s}")
none_tok = jwt.encode({"sub": ADMIN_USER, "exp": now + datetime.timedelta(hours=1)}, None, algorithm="none")
s, _, _ = call("GET", "/auth/me", token=none_tok)
show("jeton alg=none refuse", s == 401, f"HTTP {s}")
s, _, _ = call("GET", "/auth/me", token="pas.un.jwt")
show("jeton mal forme refuse", s == 401, f"HTTP {s}")

print("== Veille CERT-FR : avis proposes, informatique seule ==")
for name, tok, attendu in (("anonyme", None, 401), ("lecture", lect, 404), ("rh", rh, 404)):
    for method, path, body in [("GET", "/edr/changements", None),
                               ("GET", "/edr/changements/decisions", None),
                               ("GET", "/edr/materiel/1/vu-par-edr", None),
                               ("POST", "/edr/changements/accepter", {"lignes": [{"source_id": 1, "id_edr": "DEMO-1", "genre": "nouvelle_machine", "empreinte": "0" * 64}]}),
                               ("POST", "/edr/changements/ignorer", {"lignes": [{"source_id": 1, "id_edr": "DEMO-1", "genre": "nouvelle_machine", "empreinte": "0" * 64}]}),
                               ("POST", "/edr/changements/plus-tard", {"lignes": [{"source_id": 1, "id_edr": "DEMO-1", "genre": "nouvelle_machine", "empreinte": "0" * 64}]}),
                               ("POST", "/edr/changements/decisions/retablir", {"ids": [1]}),
                               ("GET", "/correctifs/avis", None),
                               ("POST", "/correctifs/avis/compteurs-edr", {"references": ["CERTFR-2026-AVI-9999"]}),
                               ("POST", "/correctifs/avis/ecarter", {"references": ["CERTFR-2026-AVI-9999"]}),
                               ("POST", "/correctifs/avis/retablir", {"references": ["CERTFR-2026-AVI-9999"]}),
                               ("POST", "/correctifs/avis/CERTFR-2026-AVI-9999/ticket", None)]:
        s, _, _ = call(method, path, body, tok)
        show(f"{name}: {method} {path} -> {attendu}", s == attendu, f"HTTP {s}")

print("== Veille fuites fournisseurs : informatique seule (404 uniforme) ==")
for name, tok, attendu in (("anonyme", None, 401), ("lecture", lect, 404), ("rh", rh, 404)):
    for method, path, body in [("GET", "/fuites-fournisseurs/propositions", None),
                               ("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [1]}),
                               ("POST", "/fuites-fournisseurs/propositions/retablir", {"ids": [1]}),
                               ("POST", "/fuites-fournisseurs/propositions/1/ticket", {"titre": "ZZ-TEST-SEC", "entite_id": None, "criticite": "moyenne"}),
                               ("GET", "/fuites-fournisseurs/tickets/1/actions", None),
                               ("PUT", "/fuites-fournisseurs/tickets/1/actions/1", {"fait": True}),
                               ("GET", "/fuites-fournisseurs/fournisseurs", None),
                               ("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "ZZ-TEST-SEC", "alias": []}),
                               ("PUT", "/fuites-fournisseurs/fournisseurs/1", {"nom": "ZZ-TEST-SEC", "alias": []}),
                               ("DELETE", "/fuites-fournisseurs/fournisseurs/1", None),
                               ("GET", "/fuites-fournisseurs/suggestions", None),
                               ("GET", "/fuites-fournisseurs/reglages", None),
                               ("PUT", "/fuites-fournisseurs/reglages", {"active": True})]:
        s, _, _ = call(method, path, body, tok)
        show(f"{name}: {method} {path} -> {attendu}", s == attendu, f"HTTP {s}")

print("== Import CERT-FR : creation et essai d'adresse, informatique seule ==")
# Aucune de ces requetes ne doit sortir sur Internet : toutes sont refusees avant l'appel.
_certfr_ecritures = [("POST", "/correctifs/apercu", {"reference": "CERTFR-2026-AVI-0001"}),
                     ("POST", "/correctifs", {"reference": "CERTFR-2026-AVI-0001"}),
                     ("POST", "/correctifs/certfr/tester", {"hote": "certfr.zz-test.invalid"}),
                     ("POST", "/tickets/1/correctif/actualisation", {"appliquer": False})]
for name, tok, attendu in (("anonyme", None, 401), ("lecture", lect, 404), ("rh", rh, 404)):
    for method, path, body in _certfr_ecritures:
        s, _, _ = call(method, path, body, tok)
        show(f"{name}: {method} {path} -> {attendu}", s == attendu, f"HTTP {s}")
for hote in ("127.0.0.1", "localhost", "https://cert.cyber.gouv.fr", "cert.cyber.gouv.fr:8443"):
    s, _, _ = call("PUT", "/parametres/tickets", {"correctif_certfr_hote": hote}, adm)
    show(f"adresse du CERT-FR refusee : {hote} -> 422", s == 422, f"HTTP {s}")
s, _, _ = call("POST", "/correctifs/apercu", {"reference": "https://evil.exemple.test/avis/CERTFR-2026-AVI-0001/"}, adm)
show("lien d'un autre hote -> 422, aucun appel", s == 422, f"HTTP {s}")
try:
    _certfr_adresses = sorted({info[4][0] for info in socket.getaddrinfo("cert.cyber.gouv.fr", 443)})
except OSError as _exc:
    _certfr_adresses = [str(_exc)]
_certfr_hors_ligne = _certfr_adresses == ["127.0.0.1"]
show("pile de test : le CERT-FR pointe vers la boucle locale", _certfr_hors_ligne, str(_certfr_adresses))
if _certfr_hors_ligne:  # sinon l'essai appellerait vraiment le CERT-FR
    s, b, _ = call("POST", "/correctifs/certfr/tester", {"hote": "cert.cyber.gouv.fr"}, adm)
    show("pile de test : essai de l'adresse par defaut refuse sans appel",
         s == 422 and json.loads(b).get("code") == "certfr_essai_adresse_refusee", f"HTTP {s} {b[:120]}")

print("== 3. Contournement des roles ==")
for name, tok in (("lecture", lect), ("rh", rh)):
    for method, path, body in [
        ("POST", "/entites", {"code": "T", "nom": "T"}),
        ("POST", "/assets", {"marque": "T", "statut": "stock"}),
        ("POST", "/applications", {"nom": "T"}),
        ("POST", "/assignments", {"user_id": 1, "asset_ids": [1]}),
        ("POST", "/rgpd/purge", {}),
        ("POST", "/rgpd/purge-audit", {}),
        ("PUT", "/rgpd/retention", {"mois": 0}),
        ("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 5}),
        ("POST", "/rgpd/quarantaine/supprimer", {}),
        ("POST", "/rgpd/quarantaine/restaurer", {"ids": [1]}),
        ("POST", "/rgpd/ged/confirmer", {"ids": [1]}),
        ("GET", "/rgpd/documents", None),
        ("GET", "/import/lots", None),
        ("POST", "/import/lots/1/annuler", {}),
        ("POST", "/revues", {"titre": "x"}),
        ("POST", "/revues/1/cloturer", {}),
        ("POST", "/revues/anomalies/retirer", {"ids": [1]}),
        ("GET", "/revues/retraits", None),
        ("POST", "/revues/retraits/confirmer", {"ids": [1]}),
        ("GET", "/revues/1/rapport", None),
        ("POST", "/auth/accounts", {"username": "x", "password": TEST_PW, "role": "informatique"}),
        ("PUT", f"/auth/accounts/{id_rh}", {"role": "informatique"}),
    ]:
        s, _, _ = call(method, path, body, tok)
        show(f"{name}: {method} {path} -> 403", s == 403, f"HTTP {s}")
    s, _, _ = call("GET", "/audit", token=tok)
    show(f"{name}: GET /audit -> 403", s == 403, f"HTTP {s}")
    s, _, _ = call("GET", "/auth/accounts", token=tok)
    show(f"{name}: GET /auth/accounts -> 403", s == 403, f"HTTP {s}")
    for method, body in (("GET", None), ("PUT", {"reset_mdp_min": 15})):
        s, _, _ = call(method, "/parametres/durees-connexion", body, tok)
        show(f"{name}: {method} /parametres/durees-connexion -> 403", s == 403, f"HTTP {s}")
    for method, body in (("GET", None), ("PUT", {"confirmation_validite_min": 10})):
        s, _, _ = call(method, "/parametres/durees-jetons-assistant", body, tok)
        show(f"{name}: {method} /parametres/durees-jetons-assistant -> 403", s == 403, f"HTTP {s}")
    # Reglage de la revue d'acces : hors role informatique, la route ne revele pas son existence (404, comme une route inconnue).
    for method, body in (("GET", None), ("PUT", {"periode_mois": 1, "periode_actuelle": 12})):
        s, _, _ = call(method, "/parametres/revue-acces", body, tok)
        show(f"{name}: {method} /parametres/revue-acces -> 404", s == 404, f"HTTP {s}")
    # Duplication de materiel (#554) : hors role informatique, la route ne revele pas son existence (404, meme pour un id inconnu).
    for _id_dup in (1, 999999999):
        s, _, _ = call("POST", f"/assets/{_id_dup}/duplication", {"exemplaires": [{"numero_serie": "ZZTEST-DUP"}]}, tok)
        show(f"{name}: POST /assets/{_id_dup}/duplication -> 404", s == 404, f"HTTP {s}")
    # Evenements sortants (webhooks) : meme regle, hors role informatique les routes ne revelent pas leur existence.
    for method, path in (("GET", "/webhooks/etat"), ("POST", "/webhooks/test")):
        s, _, _ = call(method, path, None, tok)
        show(f"{name}: {method} {path} -> 404", s == 404, f"HTTP {s}")
    s, _, _ = call("GET", "/rgpd/purge-audit/etat", None, tok)
    show(f"{name}: GET /rgpd/purge-audit/etat -> 404", s == 404, f"HTTP {s}")
for _nom, _tok, _attendu in (("sans jeton", None, 401), ("rh", rh, 403), ("lecture", lect, 403)):
    _codes = [call("POST", "/users/premiere-liaison", {"ids": [1]}, _tok)[0],
              call("GET", "/users?premiere_liaison_a_valider=true", token=_tok)[0]]
    show(f"{_nom}: autorisation et liste des premieres connexions -> {_attendu}", _codes == [_attendu] * 2, f"HTTP {_codes}")
s, _, _ = call("POST", "/users", {"nom": "T", "prenom": "T"}, lect)
show("lecture: POST /users -> 403", s == 403, f"HTTP {s}")
s, _, _ = call("POST", "/lifecycle/restituer", {"user_id": 1, "consent": True}, lect)
show("lecture: POST /lifecycle/restituer -> 403", s == 403, f"HTTP {s}")
# Compteurs accueil : informatique recoit besoins, retard, arrivees et departs ; lecture recoit besoins seul ; rh recoit arrivees et departs.
for _label, _tok, _cles in (
    ("informatique", adm, {"besoins", "retard", "arrivees", "departs"}),
    ("lecture", lect, {"besoins"}),
    ("rh", rh, {"arrivees", "departs"}),
):
    _s_ac, _b_ac, _ = call("GET", "/accueil/compteurs", token=_tok)
    _j_ac = json.loads(_b_ac) if _s_ac == 200 else {}
    show(f"{_label}: GET /accueil/compteurs -> 200 cles {sorted(_cles)}",
         _s_ac == 200 and set(_j_ac.keys()) == _cles and all(isinstance(v, int) and v >= 0 for v in _j_ac.values()),
         f"HTTP {_s_ac} {_j_ac}")
# Tableau de bord agrege : cles compteurs et departs minimisees par role (absentes si non autorisees).
for _label, _tok, _cles_c, _avec_sortis in (
    ("informatique", adm, {"besoins", "retard", "arrivees", "departs", "anomalies"}, True),
    ("lecture", lect, {"besoins", "anomalies"}, False),
    ("rh", rh, {"arrivees", "departs", "anomalies"}, True),
):
    _s_tb, _b_tb, _ = call("GET", "/accueil", token=_tok)
    _j_tb = json.loads(_b_tb) if _s_tb == 200 else {}
    _dep = _j_tb.get("departs") or {}
    _cles_dep = {"limite", "en_depart", "en_depart_total", "sortis_recents", "sortis_recents_total", "jours_sortis_recents"} if _avec_sortis else {"limite", "en_depart", "en_depart_total"}
    _ok_champs = all("date_sortie" not in u for u in _dep.get("en_depart", [])) if not _avec_sortis else True
    show(f"{_label}: GET /accueil -> 200 minimisation cles {sorted(_cles_c)}",
         _s_tb == 200
         and set(_j_tb.keys()) == {"utilisateurs", "actifs", "compteurs", "departs"}
         and set(_j_tb["compteurs"].keys()) == _cles_c
         and set(_dep.keys()) == _cles_dep
         and _ok_champs,
         f"HTTP {_s_tb} {_j_tb}")
# Portail salarie (role demandeur) : 404 (comme une route inconnue) hors ALLOWED_FOR_DEMANDEUR, tentative journalisee.
_dem_uid = None
_dem_acc_id = None
try:
    _suf = secrets.token_hex(3).upper()
    _s_du, _b_du, _ = call("POST", "/users", {
        "matricule": f"ZZSECD-{_suf}", "nom": f"ZZSEC_Dem_{_suf}", "prenom": "Test",
        "email": f"zzsec.dem.{_suf.lower()}@example.invalid",
    }, adm)
    _du = json.loads(_b_du) if _s_du == 201 else {}
    _dem_uid = _du.get("id")
    if _dem_uid is not None:
        _s_dp, _b_dp, _ = call("POST", f"/users/{_dem_uid}/compte-demandeur", {"mode": "mot_de_passe"}, adm)
        _dp = json.loads(_b_dp) if _s_dp == 201 else {}
        _dem_acc_id = _dp.get("account_id")
        _tok_tmp = login(_dp["username"], _dp["mot_de_passe_provisoire"]) if _s_dp == 201 else None
        if _tok_tmp:
            _s_ch, _b_ch, _ = call("POST", "/auth/change-password", {
                "old_password": _dp["mot_de_passe_provisoire"], "new_password": TEST_PW,
            }, _tok_tmp)
            _tok_dem = json.loads(_b_ch).get("access_token") if _s_ch == 200 else None
        else:
            _tok_dem = None
        _s_da, _, _ = call("GET", "/accueil", token=_tok_dem) if _tok_dem else (0, b"", {})
        _s_dc, _, _ = call("GET", "/accueil/compteurs", token=_tok_dem) if _tok_dem else (0, b"", {})
        show("demandeur: GET /accueil et /accueil/compteurs -> 404",
             _s_da == 404 and _s_dc == 404, f"HTTP {_s_da}/{_s_dc}")
        _s_dt1, _b_dt1, _ = call("GET", "/tickets/compteurs", token=_tok_dem) if _tok_dem else (0, b"", {})
        _s_dt2, _, _ = call("DELETE", "/tickets/1/securite/suspicion", token=_tok_dem) if _tok_dem else (0, b"", {})
        _s_dinc, _b_dinc, _ = call("GET", "/zz-route-inconnue", token=_tok_dem) if _tok_dem else (0, b"", {})
        show("demandeur: GET /tickets/compteurs et DELETE /tickets/{id}/securite/suspicion -> 404, corps identique a une route inconnue",
             _s_dt1 == 404 and _s_dt2 == 404 and _s_dinc == 404 and _b_dt1 == _b_dinc,
             f"HTTP {_s_dt1}/{_s_dt2}/{_s_dinc}")
        _s_dan, _, _ = call("GET", "/tickets/compteurs")
        show("anonyme: GET /tickets/compteurs -> 401 (inchange)", _s_dan == 401, f"HTTP {_s_dan}")
        _fiche = [call(_m, "/tickets/1/correctif", _c, _tok_dem) for _m, _c in (("GET", None), ("PUT", {"titre": "ZZ"}))]
        _fiche_an = [call(_m, "/tickets/1/correctif", _c)[0] for _m, _c in (("GET", None), ("PUT", {"titre": "ZZ"}))]
        show("fiche du correctif : demandeur -> 404 identique a une route inconnue, anonyme -> 401 (GET et PUT)",
             all(_r[0] == 404 and _r[1] == _b_dinc for _r in _fiche) and _fiche_an == [401, 401],
             f"HTTP {[_r[0] for _r in _fiche]}/{_fiche_an}")
        _app = [("GET", "/tickets/1/correctif/appareils", None), ("POST", "/tickets/1/correctif/appareils", {"libelle": "ZZ"}),
                ("PUT", "/tickets/1/correctif/appareils/1", {"pilote": True}), ("DELETE", "/tickets/1/correctif/appareils/1", None),
                ("POST", "/tickets/1/correctif/deploiement", {"date_deploiement": "2026-01-01", "outil": "ZZ", "corriges_attendus": 0})]
        _app_dem = [call(_m, _p, _c, _tok_dem) for _m, _p, _c in _app]
        _app_an = [call(_m, _p, _c)[0] for _m, _p, _c in _app]
        _prop = [("POST", "/tickets/1/proposition/appliquer", {"version": 1, "champs": {"criticite": "haute"}}),
                 ("POST", "/tickets/1/proposition/ecarter", {"version": 1}),
                 ("POST", "/tickets/1/proposition/retablir-titre", {"version": 1})]
        show("proposition de l'IA : demandeur -> 404, anonyme -> 401",
             all(call(m, p, c, _tok_dem)[0] == 404 for m, p, c in _prop) and all(call(m, p, c)[0] == 401 for m, p, c in _prop))
        show("appareils de correctif : demandeur -> 404 identique a une route inconnue, anonyme -> 401",
             all(_r[0] == 404 and _r[1] == _b_dinc for _r in _app_dem) and _app_an == [401] * 5,
             f"HTTP {[_r[0] for _r in _app_dem]}/{_app_an}")
        show("demandeur: POST /users/premiere-liaison -> 404 (regle generale du portail)",
             call("POST", "/users/premiere-liaison", {"ids": [1]}, _tok_dem)[0] == 404)
        _s_du_list, _b_du_list, _ = call("GET", "/users", token=_tok_dem) if _tok_dem else (0, b"", {})
        _s_dm, _b_dm, _ = call("GET", "/mon-espace/materiel", token=_tok_dem) if _tok_dem else (0, b"", {})
        show("demandeur : /users refuse et activite absente du portail",
             _s_du_list == 404 and _s_dm == 200 and b'"derniere_activite"' not in _b_du_list + _b_dm)
        _s_de, _, _ = call("GET", "/webhooks/etat", token=_tok_dem) if _tok_dem else (0, b"", {})
        _s_dt, _, _ = call("POST", "/webhooks/test", None, _tok_dem) if _tok_dem else (0, b"", {})
        # Le role demandeur est arrete avant la garde de la route, par la regle generale du portail (404 pour toute route
        # hors ALLOWED_FOR_DEMANDEUR, comme /parametres/revue-acces).
        show("demandeur: GET /webhooks/etat et POST /webhooks/test -> 404 (regle generale du portail)",
             _s_de == 404 and _s_dt == 404, f"HTTP {_s_de}/{_s_dt}")
        _s_dl, _b_dl, _ = call("PUT", "/parametres/langue", {"langue": "en"}, _tok_dem) if _tok_dem else (0, b"", {})
        _s_dli, _b_dli, _ = call("PUT", "/zz-route-inconnue", {"langue": "en"}, _tok_dem) if _tok_dem else (0, b"", {})
        _s_bl, _b_bl, _ = call("GET", "/branding")
        show("demandeur: PUT /parametres/langue -> 404 au corps identique a une route inconnue, langue inchangee",
             _s_dl == 404 and _s_dli == 404 and _b_dl == _b_dli and b'"langue":"fr"' in _b_bl.replace(b" ", b""),
             f"HTTP {_s_dl}/{_s_dli}")
        # Delegation de conversation (#486) : le demandeur ne la voit pas et ne l'ouvre pas, comme une route inconnue.
        _rep_dd = [call(m, p, {"token_id": 1} if m == "POST" else None, token=_tok_dem) if _tok_dem else (0, b"", {})
                   for m, p in (("GET", "/delegations/assistants"), ("GET", "/delegations"), ("GET", "/delegations/terminees"),
                                ("POST", "/delegations"))]
        show("demandeur: GET /delegations/assistants, /delegations, /delegations/terminees et POST /delegations -> 404, corps identique a une route inconnue",
             all(r[0] == 404 and r[1] == _b_dinc for r in _rep_dd), f"HTTP {[r[0] for r in _rep_dd]}")
finally:
    if _dem_acc_id is not None:
        call("PUT", f"/auth/accounts/{_dem_acc_id}", {"actif": False}, adm)
    if _dem_uid is not None:
        call("DELETE", f"/users/{_dem_uid}", token=adm)

print("== 3 bis. Evenements sortants (webhooks) : role informatique ==")
_s_we, _b_we, _ = call("GET", "/webhooks/etat", token=adm)
_j_we = json.loads(_b_we) if _s_we == 200 else {}
show("informatique: GET /webhooks/etat -> 200, envoi desactive par defaut, cles fermees",
     _s_we == 200 and _j_we.get("etat") == "desactive" and set(_j_we) == {
         "actif", "etat", "motif_desactivation", "hote", "evenements", "envoyes", "echecs_definitifs",
         "abandonnes", "file", "file_max", "dernier_succes", "dernier_echec", "derniere_erreur",
         "tentatives_max", "delai_sec", "secret_defini", "depuis"},
     f"HTTP {_s_we} {_j_we}")
_sans_cle = _b_we.replace(b'"secret_defini"', b"")
show("l'etat ne contient ni URL ni secret", b"http" not in _sans_cle and b"secret" not in _sans_cle)
_s_wt, _, _ = call("POST", "/webhooks/test", None, adm)
show("informatique: POST /webhooks/test -> 409 (envoi desactive par defaut)", _s_wt == 409, f"HTTP {_s_wt}")

print("== 4. Comptes et mots de passe ==")
s, _, _ = call("POST", "/auth/accounts", {"username": "sec_court", "password": "court", "role": "lecture"}, adm)
show("mot de passe trop court refuse", s == 400, f"HTTP {s}")
s, _, _ = call("POST", "/auth/accounts", {"username": "sec_long", "password": "a" * 80, "role": "lecture"}, adm)
show("mot de passe > 72 octets refuse", s == 400, f"HTTP {s}")
accounts = json.loads(call("GET", "/auth/accounts", token=adm)[1])
actifs_it = [a for a in accounts if a["role"] == "informatique" and a["actif"]]
if len(actifs_it) == 1:
    s, _, _ = call("PUT", f"/auth/accounts/{actifs_it[0]['id']}", {"actif": False}, adm)
    show("le dernier compte informatique ne peut pas etre desactive", s == 409, f"HTTP {s}")
    s, _, _ = call("PUT", f"/auth/accounts/{actifs_it[0]['id']}", {"role": "lecture"}, adm)
    show("le dernier compte informatique ne peut pas etre retrograde", s == 409, f"HTTP {s}")
else:
    print("SKIP dernier administrateur (plusieurs comptes informatique actifs)")
s, _, _ = call("POST", "/auth/change-password", {"old_password": "faux-faux-faux", "new_password": TEST_PW + "x"}, rh)
show("changement de mot de passe avec un mauvais ancien refuse", s == 400, f"HTTP {s}")
s, _, _ = call("POST", "/auth/change-password", {"old_password": TEST_PW, "new_password": "court"}, rh)
show("nouveau mot de passe faible refuse", s == 400, f"HTTP {s}")
s, b, _ = call("GET", "/auth/accounts", token=adm)
show("aucun hash de mot de passe dans /auth/accounts", b"hashed_password" not in b and b"$2b$" not in b)

print("== 5. Injections ==")
s, b, _ = call("GET", "/users?q=" + urllib.parse.quote("' OR '1'='1"), token=adm)
show("terme de recherche dans l'adresse de /users refuse (400, RGPD : jamais dans les journaux d'acces)", s == 400, f"HTTP {s}")
s, _, _ = call("GET", "/assets?statut=" + urllib.parse.quote("stock' OR '1'='1"), token=adm)
show("injection SQL dans statut rejetee", s == 422, f"HTTP {s}")

print("== 6. Injection de formules dans les exports CSV ==")
s, b, _ = call("POST", "/users", {"nom": "=HYPERLINK(\"http://evil\",\"x\")", "prenom": "+cmd", "service": "@SUM(1)",
                                   "statut": "actif", "matricule": "ZZTEST"}, adm)
uid = json.loads(b)["id"] if s == 201 else None
s, b, _ = call("POST", "/assets", {"marque": "-2+3", "modele": "=1+1", "type": "PC", "numero_serie": "ZZTEST-SN",
                                    "statut": "stock"}, adm)
aid = json.loads(b)["id"] if s == 201 else None
show("preparation CSV : creation du salarie et de l'actif de test", bool(uid and aid), f"user={uid} asset={aid}")
if uid and aid:
    call("POST", "/assignments", {"user_id": uid, "asset_ids": [aid]}, adm)
    s, b, _ = call("GET", "/reports/holdings?format=csv", token=adm)
    lignes = [ln for ln in b.decode("utf-8-sig").splitlines() if "ZZTEST" in ln]
    cells = lignes[0].replace('"', "").split(";") if lignes else []
    dang = [c for c in cells if c[:1] in ("=", "+", "-", "@")]
    show("export CSV neutralise les formules", bool(lignes) and not dang, (lignes[0][:100] if lignes else "pas de ligne"))

print("== 7. Texte hostile dans les PDF ==")
s, b, _ = call("POST", "/users", {"nom": "<b>gras", "prenom": "<font size=-5>x", "statut": "actif",
                                   "matricule": "ZZPDF"}, adm)
uid2 = json.loads(b)["id"] if s == 201 else None
s, b, _ = call("POST", "/assets", {"type": "ZZPDF type", "marque": "<img src='/etc/passwd' width='5' height='5'/>",
                                    "modele": "<a href='http://evil'>x</a>", "numero_serie": "ZZPDF-SN",
                                    "statut": "stock"}, adm)
aid2 = json.loads(b)["id"] if s == 201 else None
show("preparation PDF : creation du salarie et de l'actif de test", bool(uid2 and aid2), f"user={uid2} asset={aid2}")
if uid2 and aid2:
    s, b, _ = call("POST", "/assignments", {"user_id": uid2, "asset_ids": [aid2]}, adm)
    asg2 = json.loads(b)["id"]
    s, b, _ = call("POST", f"/assignments/{asg2}/sign", SIGN, adm)
    show("signature avec balises HTML sans erreur 500", s == 201, f"HTTP {s}")

print("== 8. Fichiers d'import hostiles ==")


def upload(kind, content):
    boundary = "----kikanTEST"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"x.csv\"\r\n"
            f"Content-Type: text/csv\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return call("POST", f"/import/{kind}", token=adm, raw=body,
                headers={"Content-Type": "multipart/form-data; boundary=" + boundary})


s, _, _ = upload("utilisateurs", b"\xff\xfe\x00binaire\x00\x00")
show("fichier binaire gere sans 500", s in (200, 400), f"HTTP {s}")
many = b"code;nom;code_parent;actif\n" + b"".join(b"ZZX%d;Nom;;oui\n" % i for i in range(25000))
s, _, _ = upload("entites", many)
show("trop de lignes refuse (413)", s == 413, f"HTTP {s}")
huge = b"code;nom;code_parent;actif\n" + b"A" * (6 * 1024 * 1024)
s, _, _ = upload("entites", huge)
show("fichier trop volumineux refuse (413)", s == 413, f"HTTP {s}")
s, _, _ = upload("../../etc/passwd", b"x")
show("type d'import invalide rejete", s in (400, 404), f"HTTP {s}")

print("== 9. Force brute ==")
import uuid  # noqa: E402
TARGET = "cible-bruteforce-" + uuid.uuid4().hex[:6]  # nom unique : le verrouillage dure 15 min
codes = [call("POST", "/auth/login", {"username": TARGET, "password": "mauvais%d" % i})[0]
         for i in range(7)]
show("verrouillage (429) apres des echecs repetes", 429 in codes, f"codes: {codes}")
s, _, h = call("POST", "/auth/login", {"username": TARGET, "password": "x"})
show("en-tete Retry-After present", s == 429 and any(k.lower() == "retry-after" for k in h), f"HTTP {s}")
show("un autre compte reste utilisable (pas de blocage global)", login(ADMIN_USER, ADMIN_PW) is not None)

print("== 10. CORS ==")
s, _, h = call("OPTIONS", "/users", headers={"Origin": "http://evil.example",
                                              "Access-Control-Request-Method": "GET",
                                              "Access-Control-Request-Headers": "authorization"})
origin = h.get("access-control-allow-origin") or h.get("Access-Control-Allow-Origin")
show("origine hostile refusee par CORS", origin not in ("*", "http://evil.example"), f"allow-origin={origin}")

print("== 11. En-tetes et divulgation ==")


def _hdr(headers, name):
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return ""


s, _, h = call("GET", "/health")
show("Cache-Control: no-store", "no-store" in _hdr(h, "Cache-Control"))
show("X-Content-Type-Options: nosniff", _hdr(h, "X-Content-Type-Options") == "nosniff")
show("Referrer-Policy: no-referrer", _hdr(h, "Referrer-Policy") == "no-referrer")
show("en-tete Server non divulgue", "uvicorn" not in _hdr(h, "Server").lower())
for _label, _path, _tok in (
    ("/auth/reset/config", "/auth/reset/config", None),
    ("/auth/me", "/auth/me", adm),
    ("/v1/entites", "/v1/entites", None),
):
    _, _, _hh = call("GET", _path, token=_tok)
    show(f"{_label} : X-Content-Type-Options, Referrer-Policy et Cache-Control: no-store",
         _hdr(_hh, "X-Content-Type-Options") == "nosniff"
         and _hdr(_hh, "Referrer-Policy") == "no-referrer"
         and "no-store" in _hdr(_hh, "Cache-Control"),
         f"cto={_hdr(_hh, 'X-Content-Type-Options')} rp={_hdr(_hh, 'Referrer-Policy')} cc={_hdr(_hh, 'Cache-Control')}")
s, _, _ = call("GET", "/docs")
if PROD:
    show("/docs desactive en production", s == 404, f"HTTP {s}")
else:
    print(f"INFO /docs expose (HTTP {s}) : normal en developpement, masque avec KIKAN_ENV=production")

print("== 11a. Erreurs 422 sans champ input ni url ==")
for _label, _path, _payload, _secrets in (
    ("POST /auth/login (champ manquant)", "/auth/login",
     {"password": "ZZ-SECRET-LOGIN-MANQUANT"}, ("ZZ-SECRET-LOGIN-MANQUANT",)),
    ("POST /auth/login (types invalides)", "/auth/login",
     {"username": ["ZZ-USER-TYPE-422"], "password": ["ZZ-SECRET-LOGIN-TYPE"]}, ("ZZ-USER-TYPE-422", "ZZ-SECRET-LOGIN-TYPE")),
    ("POST /auth/reset (champ manquant)", "/auth/reset",
     {"token": "ZZ-RESET-TOKEN-MANQUANT"}, ("ZZ-RESET-TOKEN-MANQUANT",)),
    ("POST /auth/reset (types invalides)", "/auth/reset",
     {"token": ["ZZ-RESET-TOKEN-TYPE"], "new_password": ["ZZ-RESET-PW-TYPE"]}, ("ZZ-RESET-TOKEN-TYPE", "ZZ-RESET-PW-TYPE")),
):
    _s422, _b422, _h422 = call("POST", _path, _payload)
    _txt422 = _b422.decode("utf-8", errors="replace")
    _err_list = json.loads(_txt422).get("detail", []) if _s422 == 422 else []
    _no_keys = isinstance(_err_list, list) and len(_err_list) > 0 and all(
        isinstance(item, dict) and "input" not in item and "url" not in item for item in _err_list
    )
    _no_leak = all(sec not in _txt422 for sec in _secrets)
    show(f"422 {_label} sans input ni url ni valeur saisie",
         _s422 == 422 and _no_keys and _no_leak, f"HTTP {_s422} body={_txt422[:160]}")
    show(f"422 {_label} conserve les en-tetes de securite",
         _hdr(_h422, "X-Content-Type-Options") == "nosniff"
         and _hdr(_h422, "Referrer-Policy") == "no-referrer"
         and "no-store" in _hdr(_h422, "Cache-Control"))

print("== 11b. Une rafale anonyme n'aveugle pas le journal des refus d'un compte ==")
_s, _b, _ = call("GET", "/audit?limit=1", token=adm)
_id_avant = json.loads(_b)[0]["id"] if _s == 200 and json.loads(_b) else 0
for _ in range(80):
    call("GET", "/users")  # 401 anonymes : depassent largement le plafond d'une minute
s, _, _ = call("GET", "/audit", token=rh)
show("refus 403 du compte rh apres la rafale", s == 403, f"HTTP {s}")
_s, _b, _ = call("GET", "/audit?limit=500", token=adm)
_apres = [x for x in (json.loads(_b) if _s == 200 else []) if x["id"] > _id_avant]
show("ce refus 403 est journalise malgre la rafale anonyme",
     any(x["actor"] == "sec_rh" and x["status"] == 403 for x in _apres))
show("la rafale anonyme est plafonnee dans le journal",
     sum(1 for x in _apres if x["actor"] == "anonyme" and x["status"] == 401) <= 60,
     f"{sum(1 for x in _apres if x['actor'] == 'anonyme' and x['status'] == 401)} entree(s) pour 80 requetes")

SAISIE_INCONNUE = "Zz.Saisie.Inconnue@exemple.test"
call("POST", "/auth/login", {"username": SAISIE_INCONNUE, "password": "mauvais-zz"})
call("POST", "/auth/forgot", {"identifiant": SAISIE_INCONNUE})
print("== 12. Journal d'audit ==")
adm = login(ADMIN_USER, ADMIN_PW)
for _ in range(20):   # la demande de reinitialisation passe par la file d'attente : versee environ 1 s apres
    s, b, _ = call("GET", "/audit?limit=500", token=adm)
    logs = [x for x in (json.loads(b) if s == 200 else []) if x["id"] > AUDIT_ID0]
    if any(x["action"] == "reset_demande_ignoree" for x in logs):
        break
    time.sleep(0.5)
show("le journal est consultable et recoit de nouvelles entrees", s == 200 and len(logs) > 0,
     f"{len(logs)} nouvelle(s) entree(s)")
show("connexions echouees journalisees", any(x["action"] == "login_echec" for x in logs))
show("verrouillage journalise", any(x["action"] == "login_bloque" for x in logs))
show("ecritures journalisees avec l'auteur",
     any(x["action"].startswith("POST /") and x["actor"] == ADMIN_USER for x in logs))
show("refus d'acces journalises", any(x["status"] == 403 for x in logs))
show("refus du portail salarie (404) journalises sous un acteur pseudonyme dem-<id>",
     any(x["status"] == 404 and x["actor"].startswith("dem-") and x["action"].startswith("GET /") for x in logs))
blob = json.dumps(logs)
show("aucun mot de passe dans le journal", TEST_PW not in blob and ADMIN_PW not in blob)
show("saisie d'un compte inconnu absente du journal (ni en clair ni en minuscules)",
     SAISIE_INCONNUE.lower() not in blob.lower() and "zz.saisie" not in blob.lower())
show("echec sur compte inconnu journalise sous une empreinte",
     any(x["action"] == "login_echec" and x["actor"].startswith("inconnu:") for x in logs))
show("demande de reinitialisation ignoree journalisee sous une empreinte",
     any(x["action"] == "reset_demande_ignoree" and x["actor"].startswith("inconnu:") for x in logs))
_emp_login = {x["actor"] for x in logs if x["action"] == "login_echec" and x["actor"].startswith("inconnu:")}
_emp_reset = {x["actor"] for x in logs if x["action"] == "reset_demande_ignoree" and x["actor"].startswith("inconnu:")}
show("la meme saisie donne la meme empreinte (tentatives correlables)", bool(_emp_login & _emp_reset),
     f"{len(_emp_login)} / {len(_emp_reset)} empreinte(s)")


print("== 13. Mode par defaut ==")
import subprocess  # noqa: E402
import sys as _sys  # noqa: E402


def demarrage(env_extra, retirer=("KIKAN_ENV",)):
    env = {k: v for k, v in os.environ.items() if k not in retirer}
    env.update(env_extra)
    return subprocess.run([_sys.executable, "-c", "import app.auth as a; print('PROD' if a.IS_PROD else 'DEV')"],
                          env=env, capture_output=True, text=True, cwd="/app" if os.path.isdir("/app") else None)


r = demarrage({"KIKAN_SECRET_KEY": "faible"})
show("sans KIKAN_ENV, une cle faible empeche de demarrer (mode production par defaut)",
     r.returncode != 0 and "KIKAN_SECRET_KEY" in (r.stderr or ""), (r.stderr or r.stdout)[-120:])
r = demarrage({"KIKAN_SECRET_KEY": "x" * 48})
show("sans KIKAN_ENV, avec une cle solide : mode production", r.stdout.strip() == "PROD", (r.stderr or r.stdout)[-120:])
r = demarrage({"KIKAN_SECRET_KEY": "x" * 48, "KIKAN_ENV": ""})
show("KIKAN_ENV vide : mode production", r.stdout.strip() == "PROD", (r.stderr or r.stdout)[-120:])
r = demarrage({"KIKAN_SECRET_KEY": "faible", "KIKAN_ENV": "development"})
show("KIKAN_ENV=development explicite : mode developpement accepte", r.stdout.strip() == "DEV", (r.stderr or r.stdout)[-120:])

print("== 14. Garde des adresses de serveurs sortants (GLPI, SMTP) ==")
import socket as _socket  # noqa: E402
from app import netguard  # noqa: E402

for adresse in ("169.254.169.254", "169.254.1.1", "0.0.0.0", "224.0.0.1", "fe80::1", "::ffff:169.254.169.254",
                "168.63.129.16", "100.100.100.200", "fd00:ec2::254", "[fe80::1]"):
    show(f"adresse refusee : {adresse}", netguard.probleme_hote(adresse) is not None)
for adresse in ("127.0.0.1", "10.0.0.5", "192.168.1.20", "172.16.3.4", "8.8.8.8", "::1", "glpi.exemple.invalid"):
    show(f"adresse permise : {adresse}", netguard.probleme_hote(adresse) is None, netguard.probleme_hote(adresse))
_vrai = _socket.getaddrinfo
try:
    _socket.getaddrinfo = lambda h, *a, **k: [(2, 1, 6, "", ("169.254.169.254", 0))]
    show("un nom qui pointe vers une adresse de metadonnees est refuse", netguard.probleme_hote("glpi.exemple.test") is not None)
    _socket.getaddrinfo = lambda h, *a, **k: [(2, 1, 6, "", ("10.0.0.5", 0)), (2, 1, 6, "", ("169.254.169.254", 0))]
    show("un nom dont UNE des adresses est refusee est refuse", netguard.probleme_hote("glpi.exemple.test") is not None)
    _socket.getaddrinfo = lambda h, *a, **k: [(2, 1, 6, "", ("10.0.0.5", 0))]
    show("un nom qui pointe vers un reseau prive est permis", netguard.probleme_hote("glpi.exemple.test") is None)
    _socket.getaddrinfo = lambda h, *a, **k: (_ for _ in ()).throw(_socket.gaierror("introuvable"))
    show("un nom introuvable n'est pas un refus de politique", netguard.probleme_hote("glpi.exemple.test") is None)
finally:
    _socket.getaddrinfo = _vrai
for hote in ("169.254.169.254", "224.0.0.1", "0.0.0.0"):
    s, _, _ = call("PUT", "/mail/config", {"actif": False, "hote": hote, "port": 25, "securite": "aucune", "utilisateur": "",
                                           "expediteur": "", "liste": ""}, adm)
    show(f"SMTP : serveur {hote} refuse (400)", s == 400, f"HTTP {s}")
for url in ("http://[fe80::1]/", "http://224.0.0.1", "http://168.63.129.16"):
    s, _, _ = call("PUT", "/glpi/config", {"actif": False, "url": url, "verifier_cert": True, "types_computer": [], "types_phone": [],
                                           "entites": {}, "entite_kikan": None, "entite_glpi": 0, "profil": ""}, adm)
    show(f"GLPI : adresse {url} refusee (400)", s == 400, f"HTTP {s}")

print("== 15. client_ip et KIKAN_TRUSTED_PROXIES ==")
from types import SimpleNamespace  # noqa: E402
from app import auth as _auth_mod  # noqa: E402

from app import proxies_confiance as _pc_mod  # noqa: E402
import ipaddress as _ipaddr  # noqa: E402

_prev_tp_val = _auth_mod._TRUSTED_PROXIES
_web = lambda nom: frozenset({_ipaddr.ip_address("172.18.0.5")}) if nom == "web" else frozenset()  # noqa: E731
try:
    _auth_mod._TRUSTED_PROXIES = _pc_mod.analyser("", resolveur=_web)
    req_priv = SimpleNamespace(client=SimpleNamespace(host="172.18.0.5"), headers={"x-real-ip": "203.0.113.10"})
    req_bad = SimpleNamespace(client=SimpleNamespace(host="172.18.0.5"), headers={"x-real-ip": "evil\nlog"})
    req_loop = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={"x-real-ip": "1.2.3.4"})
    req_pub = SimpleNamespace(client=SimpleNamespace(host="198.51.100.2"), headers={"x-real-ip": "1.2.3.4"})
    req_gw = SimpleNamespace(client=SimpleNamespace(host="172.18.0.1"), headers={"x-real-ip": "10.0.0.12"})
    req_voisin = SimpleNamespace(client=SimpleNamespace(host="172.18.0.9"), headers={"x-real-ip": "10.0.0.12"})
    show("client_ip defaut : conteneur web accepte X-Real-IP valide", _auth_mod.client_ip(req_priv) == "203.0.113.10")
    show("client_ip defaut : X-Real-IP invalide rejete", _auth_mod.client_ip(req_bad) == "172.18.0.5")
    show("client_ip defaut : loopback ignore X-Real-IP", _auth_mod.client_ip(req_loop) == "127.0.0.1")
    show("client_ip defaut : pair non prive ignore X-Real-IP", _auth_mod.client_ip(req_pub) == "198.51.100.2")
    show("client_ip defaut : passerelle Docker (hote) ignore X-Real-IP", _auth_mod.client_ip(req_gw) == "172.18.0.1")
    show("client_ip defaut : autre conteneur ignore X-Real-IP", _auth_mod.client_ip(req_voisin) == "172.18.0.9")
    _auth_mod._TRUSTED_PROXIES = _pc_mod.analyser("", resolveur=lambda nom: frozenset())
    show("client_ip defaut : web introuvable = personne de confiance", _auth_mod.client_ip(req_priv) == "172.18.0.5")

    _auth_mod._TRUSTED_PROXIES = _pc_mod.analyser("none")
    show("client_ip none : pair prive ignore X-Real-IP", _auth_mod.client_ip(req_priv) == "172.18.0.5")

    _auth_mod._TRUSTED_PROXIES = _pc_mod.analyser("10.20.0.0/24, 192.168.50.10")
    req_cidr_ok = SimpleNamespace(client=SimpleNamespace(host="10.20.0.7"), headers={"x-real-ip": "203.0.113.20"})
    show("client_ip CIDR : pair dans la liste accepte X-Real-IP", _auth_mod.client_ip(req_cidr_ok) == "203.0.113.20")
    show("client_ip CIDR : pair hors liste ignore X-Real-IP", _auth_mod.client_ip(req_priv) == "172.18.0.5")

    _auth_mod._TRUSTED_PROXIES = _pc_mod.analyser("reseaux-prives")
    show("client_ip reseaux-prives : ancien defaut disponible", _auth_mod.client_ip(req_gw) == "10.0.0.12")
finally:
    _auth_mod._TRUSTED_PROXIES = _prev_tp_val

print("== 16. Gardes SSRF SharePoint et DocuWare ==")
from app import storage_sharepoint as _sp_mod  # noqa: E402
from app.filestore import StorageError as _StorageError  # noqa: E402
from app.storage_docuware import DocuWareBackend as _DocuWareBackend  # noqa: E402

_dw = object.__new__(_DocuWareBackend)
_dw.url = "https://dw.exemple.test/DocuWare/Platform"
for _label, _bad_url, _expect_msg in (
    ("169.254.169.254", "https://169.254.169.254/ids", "service d'identit\u00e9 non autoris\u00e9e"),
    ("identifiants dans l'adresse", "https://u:p@dw.exemple.test/ids", "service d'identit\u00e9 invalide"),
    ("passage en http depuis https", "http://dw.exemple.test/ids", "service d'identit\u00e9 invalide"),
):
    _dw._identity = None
    _dw._raw = lambda m, u, data=None, headers=None, b=_bad_url: (200, {}, json.dumps({"IdentityServiceUrl": b}).encode())
    _dw_msg = ""
    try:
        _dw._identity_url()
        _dw_ok = False
    except _StorageError as _exc:
        _dw_msg = str(_exc)
        _dw_ok = _expect_msg in _dw_msg
    show(f"DocuWare IdentityServiceUrl refuse ({_label})", _dw_ok, _dw_msg)

_dw.url = "http://dw.exemple.test/DocuWare/Platform"
for _ok_url in ("https://id.exemple.test/ids", "http://id.exemple.test/ids"):
    _dw._identity = None
    _dw._raw = lambda m, u, data=None, headers=None, b=_ok_url: (200, {}, json.dumps({"IdentityServiceUrl": b}).encode())
    show(f"DocuWare base http accepte {_ok_url.split('://')[0]}", _dw._identity_url() == _ok_url)

_sp = object.__new__(_sp_mod.SharePointBackend)
_sp.graph = "https://graph.microsoft.com/v1.0"
_sp._item = lambda k: "/drives/d/root:/x:"
_prev_small = _sp_mod.SMALL_MAX
try:
    _sp_mod.SMALL_MAX = 0
    for _label, _bad_url in (
        ("169.254.169.254", "https://169.254.169.254/up"),
        ("identifiants dans l'adresse", "https://u:p@sp.exemple.test/up"),
        ("changement de schema http", "http://sp.exemple.test/up"),
    ):
        _sp._graph = lambda m, p, data=None, headers=None, ok=(200,), b=_bad_url: (200, {}, json.dumps({"uploadUrl": b}).encode())
        _sp_msg = ""
        try:
            _sp.write("k", b"data")
            _sp_ok = False
        except _StorageError as _exc:
            _sp_msg = str(_exc)
            _sp_ok = "adresse de t\u00e9l\u00e9versement inattendue" in _sp_msg
        show(f"SharePoint uploadUrl refuse ({_label})", _sp_ok, _sp_msg)
finally:
    _sp_mod.SMALL_MAX = _prev_small

for _label, _bad_url in (
    ("169.254.169.254", "https://169.254.169.254/dl"),
    ("identifiants dans l'adresse", "https://u:p@sp.exemple.test/dl"),
    ("changement de schema http", "http://sp.exemple.test/dl"),
):
    _sp._graph = lambda m, p, data=None, headers=None, ok=(200,), b=_bad_url: (302, {"Location": b}, b"")
    _sp_msg = ""
    try:
        _sp.read("k")
        _sp_ok = False
    except _StorageError as _exc:
        _sp_msg = str(_exc)
        _sp_ok = "adresse de t\u00e9l\u00e9chargement invalide" in _sp_msg
    show(f"SharePoint Location 302 refuse ({_label})", _sp_ok, _sp_msg)

print("== 17. Masquage des erreurs inattendues du stockage (CodeQL stack-trace-exposure) ==")
from app import filestore as _fs_mod  # noqa: E402
from app.routers import storage_admin as _storage_admin  # noqa: E402

_GENERIC_MSG = "Erreur inattendue du stockage : consultez le journal du serveur"
_SECRET_ERR = "ZZ_CHEMIN_INTERNE_SECRET"


class _FakeExecResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeSyncSession:
    def __init__(self, sigs):
        self._sigs = sigs
        self._calls = 0

    def exec(self, _stmt):
        self._calls += 1
        return _FakeExecResult(self._sigs if self._calls == 1 else [])

    def commit(self):
        pass

    def rollback(self):
        pass


class _FailingBackend:
    def __init__(self, exc):
        self._exc = exc

    def write(self, *a, **k):
        raise self._exc

    def read(self, *a, **k):
        raise self._exc


_prev_get_backend = _fs_mod.get_backend
_prev_active = _fs_mod.ACTIVE
_prev_en_attente = _storage_admin._en_attente_documents
_prev_scelle = _storage_admin.audit_scelle
_prev_en_file = _storage_admin.audit_en_file
_fake_admin = SimpleNamespace(username="zz_sec")
try:
    _fs_mod.ACTIVE = "webdav"
    _fs_mod.get_backend = lambda *a, **k: _FailingBackend(RuntimeError(_SECRET_ERR))
    _storage_admin._en_attente_documents = lambda _s: 1
    _storage_admin.audit_scelle = lambda *_a, **_k: None
    _storage_admin.audit_en_file = lambda *_a, **_k: None
    _r_test = _storage_admin.test_connection()
    _r_pj = _storage_admin.test_attachments_connection()
    _fake_sig = SimpleNamespace(id=999999, ged_reference="local:2026/zz_test_err.pdf", empreinte_doc=None)
    _r_sync = _storage_admin.sync(_FakeSyncSession([_fake_sig]), admin=_fake_admin)
    show("storage/test masque une erreur inattendue (RuntimeError)",
         _r_test["ok"] is False and _r_test["detail"] == _GENERIC_MSG and _SECRET_ERR not in json.dumps(_r_test), str(_r_test))
    show("storage/pieces-jointes/test masque une erreur inattendue (RuntimeError)",
         _r_pj["ok"] is False and _r_pj["detail"] == _GENERIC_MSG and _SECRET_ERR not in json.dumps(_r_pj), str(_r_pj))
    show("storage/sync masque une erreur inattendue (RuntimeError)",
         _r_sync["failed"] == 1 and _r_sync["errors"][0]["detail"] == _GENERIC_MSG and _SECRET_ERR not in json.dumps(_r_sync), str(_r_sync))

    _fs_mod.get_backend = lambda *a, **k: _FailingBackend(_StorageError("Message metier lisible"))
    _r_test_ok = _storage_admin.test_connection()
    _r_pj_ok = _storage_admin.test_attachments_connection()
    _r_sync_ok = _storage_admin.sync(_FakeSyncSession([_fake_sig]), admin=_fake_admin)
    show("storage/test conserve le message lisible d'une StorageError",
         _r_test_ok["ok"] is False and _r_test_ok["detail"] == "Message metier lisible", str(_r_test_ok))
    show("storage/pieces-jointes/test conserve le message lisible d'une StorageError",
         _r_pj_ok["ok"] is False and _r_pj_ok["detail"] == "Message metier lisible", str(_r_pj_ok))
    show("storage/sync conserve le message lisible d'une StorageError",
         _r_sync_ok["failed"] == 1 and _r_sync_ok["errors"][0]["detail"] == "Message metier lisible", str(_r_sync_ok))
finally:
    _fs_mod.get_backend = _prev_get_backend
    _fs_mod.ACTIVE = _prev_active
    _storage_admin._en_attente_documents = _prev_en_attente
    _storage_admin.audit_scelle = _prev_scelle
    _storage_admin.audit_en_file = _prev_en_file

print("== 18. Defauts faibles d'audit : plafond offset (F1) et jokers LIKE (F2) ==")
_BIG_OFFSET = 2_147_483_648
_HUGE_OFFSET = 99_999_999_999_999_999_999

for _path in (
    f"/audit?offset={_HUGE_OFFSET}",
    f"/audit?offset={_BIG_OFFSET}",
    f"/tickets?offset={_BIG_OFFSET}",
):
    _s, _, _ = call("GET", _path, token=adm)
    show(f"F1 GET {_path} renvoie 422 (pas 500)", _s == 422, f"HTTP {_s}")

_s, _, _ = call("POST", "/tickets/recherche", {"offset": _BIG_OFFSET}, adm)
show("F1 POST /tickets/recherche offset hors bornes renvoie 422", _s == 422, f"HTTP {_s}")

# Creation d'une revue et d'une application avec/sans '%' pour F1 et F2
_s_app1, _b_app1, _ = call("POST", "/applications", {"nom": "ZZTEST App 50%"}, adm)
_s_app2, _b_app2, _ = call("POST", "/applications", {"nom": "ZZTEST App 500"}, adm)
_app1_id = json.loads(_b_app1)["id"] if _s_app1 in (200, 201) else None
_app2_id = json.loads(_b_app2)["id"] if _s_app2 in (200, 201) else None
_s_u_f2, _b_u_f2, _ = call("POST", "/users", {"nom": "ZZTESTF2", "prenom": "Alice", "matricule": "ZZTEST-F2", "statut": "actif"}, adm)
_u_f2_id = json.loads(_b_u_f2)["id"] if _s_u_f2 in (200, 201) else None
if _app1_id and _app2_id and _u_f2_id:
    call("POST", f"/users/{_u_f2_id}/applications", {"application_id": _app1_id, "statut": "oui"}, adm)
    call("POST", f"/users/{_u_f2_id}/applications", {"application_id": _app2_id, "statut": "oui"}, adm)
_s_rev, _b_rev, _ = call("POST", "/revues", {
    "titre": "ZZTEST Revue F1 F2",
    "application_ids": [i for i in (_app1_id, _app2_id) if i],
}, adm)
_rev_id = json.loads(_b_rev)["id"] if _s_rev in (200, 201) else None
show("F1/F2 revue de test creee", _rev_id is not None, f"HTTP {_s_rev}")

if _rev_id is not None:
    _s, _, _ = call("POST", f"/revues/{_rev_id}/lignes/recherche", {"offset": _BIG_OFFSET}, adm)
    show("F1 POST /revues/{id}/lignes/recherche offset hors bornes renvoie 422", _s == 422, f"HTTP {_s}")

    _s_pct, _b_pct, _ = call("POST", f"/revues/{_rev_id}/lignes/recherche", {"q": "50%"}, adm)
    _lignes_pct = json.loads(_b_pct).get("lignes", []) if _s_pct == 200 else []
    show("F2 recherche revue q='50%' ne trouve que '50%' (pas '500')",
         _s_pct == 200 and len(_lignes_pct) == 1 and _lignes_pct[0].get("application") == "ZZTEST App 50%",
         f"HTTP {_s_pct}, lignes={[x.get('application') for x in _lignes_pct]}")

    _s_only, _b_only, _ = call("POST", f"/revues/{_rev_id}/lignes/recherche", {"q": "_"}, adm)
    _lignes_us = json.loads(_b_only).get("lignes", []) if _s_only == 200 else []
    show("F2 recherche revue q='_' traite '_' litteralement (0 resultat)",
         _s_only == 200 and len(_lignes_us) == 0, f"HTTP {_s_only}, total={len(_lignes_us)}")

# F2 filtre d'action du journal d'audit : '%' et '_' ne doivent pas agir comme jokers
_s_aud_pct, _b_aud_pct, _ = call("GET", "/audit?action=%25", token=adm)
_aud_pct = json.loads(_b_aud_pct) if _s_aud_pct == 200 else None
show("F2 GET /audit?action=% renvoie 0 ligne (pas tout le journal)",
     _s_aud_pct == 200 and _aud_pct == [], f"HTTP {_s_aud_pct}, count={len(_aud_pct) if isinstance(_aud_pct, list) else _aud_pct}")

_s_aud_us, _b_aud_us, _ = call("GET", "/audit?action=_", token=adm)
_aud_us = json.loads(_b_aud_us) if _s_aud_us == 200 else None
show("F2 GET /audit?action=_ renvoie 0 ligne (pas toutes les actions)",
     _s_aud_us == 200 and _aud_us == [], f"HTTP {_s_aud_us}, count={len(_aud_us) if isinstance(_aud_us, list) else _aud_us}")

# F1 sur les routes /v1 (jeton API temporaire revoque ensuite)
_exp = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
_s_tok, _b_tok, _ = call("POST", "/integrations/tokens", {
    "nom": "ZZTEST-F1",
    "droits": ["assets_lecture", "users_lecture", "besoins_lecture", "remises_lecture",
               "applications_lecture", "tickets_lecture", "revues_lecture", "audit_lecture"],
    "portee_globale": True,
    "expire_le": _exp,
}, adm)
_v1_raw = json.loads(_b_tok).get("jeton") if _s_tok in (200, 201) else None
_v1_id = json.loads(_b_tok).get("id") if _s_tok in (200, 201) else None
show("F1 jeton /v1 de test cree", bool(_v1_raw), f"HTTP {_s_tok}")
if _v1_raw:
    try:
        for _v1_path in (
            f"/v1/assets?offset={_BIG_OFFSET}",
            f"/v1/users?offset={_BIG_OFFSET}",
            f"/v1/besoins?offset={_BIG_OFFSET}",
            f"/v1/remises?offset={_BIG_OFFSET}",
            f"/v1/applications?offset={_BIG_OFFSET}",
            f"/v1/tickets?offset={_BIG_OFFSET}",
        ):
            _s, _, _ = call("GET", _v1_path, token=_v1_raw)
            show(f"F1 GET {_v1_path} renvoie 422", _s == 422, f"HTTP {_s}")
        if _rev_id is not None:
            _s, _, _ = call("POST", f"/v1/revues/{_rev_id}/lignes/recherche", {"offset": _BIG_OFFSET}, _v1_raw)
            show("F1 POST /v1/revues/{id}/lignes/recherche offset hors bornes renvoie 422", _s == 422, f"HTTP {_s}")
        _s_v1_aud, _b_v1_aud, _ = call("GET", "/v1/audit?action=%25", token=_v1_raw)
        _v1_aud = json.loads(_b_v1_aud) if _s_v1_aud == 200 else {}
        show("F2 GET /v1/audit?action=% renvoie 0 ligne",
             _s_v1_aud == 200 and _v1_aud.get("total") == 0, f"HTTP {_s_v1_aud}, total={_v1_aud.get('total')}")
        _s_v1_acc, _, _ = call("GET", "/accueil/compteurs", token=_v1_raw)
        show("jeton /v1 refuse sur GET /accueil/compteurs (session navigateur uniquement) -> 401",
             _s_v1_acc == 401, f"HTTP {_s_v1_acc}")
        # Delegation de conversation (#486) : lecture reservee a la session du navigateur (cookie), jamais a un jeton.
        for _p_dl in ("/delegations/assistants", "/delegations", "/delegations/terminees"):
            _s_dl_api, _, _ = call("GET", _p_dl, token=_v1_raw)
            _s_dl_ses, _, _ = call("GET", _p_dl, token=adm)
            show(f"GET {_p_dl} : jeton d'API ou session en Authorization -> 401 (cookie du navigateur seulement)",
                 _s_dl_api == 401 and _s_dl_ses == 401, f"HTTP {_s_dl_api}/{_s_dl_ses}")
        _s_dl_post, _, _ = call("POST", "/delegations", {"token_id": 1}, token=_v1_raw)
        show("POST /delegations avec un jeton d'API -> 401", _s_dl_post == 401, f"HTTP {_s_dl_post}")
        _s_v1_tb, _, _ = call("GET", "/accueil", token=_v1_raw)
        show("jeton /v1 refuse sur GET /accueil (session navigateur uniquement) -> 401",
             _s_v1_tb == 401, f"HTTP {_s_v1_tb}")
        _s_v1_users, _b_v1_users, _ = call("GET", "/v1/users?recherche=ZZTEST-F2", token=_v1_raw)
        _v1_users = json.loads(_b_v1_users) if _s_v1_users == 200 else []
        show("activite absente des salaries de /v1, meme avec des acces applicatifs",
             any(u["id"] == _u_f2_id for u in _v1_users) and b'"derniere_activite"' not in _b_v1_users)
        _s_v1_interne, _, _ = call("GET", "/users", token=_v1_raw)
        show("jeton /v1 refuse sur la liste interne /users -> 401", _s_v1_interne == 401)
    finally:
        if _v1_id is not None:
            call("POST", f"/integrations/tokens/{_v1_id}/revoquer", token=adm)

print("== 19. Plafond de taille de corps cote backend (F5) et option reseau prive (F9) ==")
_req_f5 = urllib.request.Request(
    B + "/parametres/pdf/logo",
    data=b"A" * (1200 * 1024),
    method="POST",
    headers={"Content-Type": "application/json", "Authorization": "Bearer " + adm},
)
try:
    with urllib.request.urlopen(_req_f5, timeout=30) as _r5:  # nosec B310
        _s5, _b5 = _r5.status, _r5.read()
except urllib.error.HTTPError as _e5:
    _s5, _b5 = _e5.code, _e5.read()
_j5 = json.loads(_b5) if _b5 else {}
show("F5 POST /parametres/pdf/logo au-dessus du plafond backend -> 413 neutre",
     _s5 == 413 and _j5.get("detail") == "Fichier trop volumineux", f"HTTP {_s5} {_j5}")

_prev_rp = os.environ.get("KIKAN_CONNECTEURS_RESEAU_PRIVE")
try:
    os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = "refuser"
    for _ip_priv in ("127.0.0.1", "10.0.0.5", "192.168.1.20", "172.16.3.4", "::1", "169.254.169.254"):
        show(f"F9 KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser rejette {_ip_priv}",
             netguard.probleme_hote(_ip_priv) is not None)
    show("F9 KIKAN_CONNECTEURS_RESEAU_PRIVE=refuser autorise une IP publique",
         netguard.probleme_hote("93.184.216.34") is None)
finally:
    if _prev_rp is None:
        os.environ.pop("KIKAN_CONNECTEURS_RESEAU_PRIVE", None)
    else:
        os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = _prev_rp

print("== 20. Deconnexion uniforme sans enumeration (#374) ==")
_s_lo, _b_lo, _ = call("POST", "/auth/login", {"username": ADMIN_USER, "password": ADMIN_PW})
_tok_lo = json.loads(_b_lo).get("access_token", "") if _s_lo == 200 else ""


def _logout_sig(cookie_val):
    h = {"X-Kikan-Request": "1"}
    if cookie_val is not None:
        h["Cookie"] = "kikan_session=" + cookie_val
    st, body, hdrs = call("POST", "/auth/logout", headers=h)
    sc = next((v for k, v in hdrs.items() if k.lower() == "set-cookie" and v.startswith("kikan_session=")), "")
    parts = tuple(p.strip().lower() for p in sc.split(";") if not p.strip().lower().startswith("expires="))
    return st, body, parts


_sig_val = _logout_sig(_tok_lo)
_sig_rev = _logout_sig(_tok_lo)
_sig_inv = _logout_sig("jeton-inconnu-test")
_sig_abs = _logout_sig(None)
show("POST /auth/logout repond 204 et efface le cookie a l'identique (valide/revoque/inconnu/absent)",
     all(st == 204 and b == b"" and "max-age=0" in p for st, b, p in (_sig_val, _sig_rev, _sig_inv, _sig_abs))
     and len({_sig_val, _sig_rev, _sig_inv, _sig_abs}) == 1,
     str((_sig_val, _sig_rev, _sig_inv, _sig_abs)))

print("== 21. Jetons outil : refus des droits reserves assistant (lot S1) ==")
from datetime import date as _date, datetime as _dt, timedelta as _td  # noqa: E402
from sqlmodel import Session as _Session  # noqa: E402
from app.apitoken import digest as _tok_digest, new_token as _new_tok  # noqa: E402
from app.confirmation_regles import DROITS_RESERVES_ASSISTANT as _DROITS_ASS  # noqa: E402
from app.db import engine as _engine  # noqa: E402
from app.models import ApiToken as _ApiToken  # noqa: E402

_DROITS_S1_9 = (
    "applications_ecriture", "remises_ecriture", "chartes_ecriture",
    "tickets_securite_ecriture", "postes_validation", "postes_code_ecriture",
    "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
)
# 1) Creation d'un jeton outil avec chacun des 24 droits reserves assistant -> 422 clair
_refus_creation_ok = True
_refus_creation_err = ""
for _d in sorted(_DROITS_ASS):
    _sc, _bc, _ = call("POST", "/integrations/tokens", {
        "nom": f"ZZS1 Outil {_d[:20]}", "source": "zzs1", "droits": ["assets_lecture", _d],
        "portee_globale": True, "jours": 1, "usage": "outil",
    }, adm)
    if _sc != 422 or _d not in (_bc.decode("utf-8", errors="ignore")):
        _refus_creation_ok = False
        _refus_creation_err = f"{_d}: HTTP {_sc} {_bc[:120]}"
        break
show("lot S1 : creation jeton outil refusee (422) pour chacun des 24 droits reserves assistant",
     _refus_creation_ok, _refus_creation_err)

# 2) Creation d'un jeton assistant avec ces memes droits -> 201 inchange
_s_as, _b_as, _ = call("POST", "/integrations/tokens", {
    "nom": "ZZS1 Assistant complet", "source": "zzs1_ass",
    "droits": ["assets_lecture", "jetons_lecture", *_DROITS_S1_9],
    "portee_globale": True, "jours": 1, "usage": "assistant", "roles_delegants": ["informatique"],
}, adm)
_as_data = json.loads(_b_as) if _s_as == 201 else {}
_as_id, _as_raw = _as_data.get("id"), _as_data.get("jeton")
show("lot S1 : creation jeton assistant avec les 9 droits reste 201", _s_as == 201 and bool(_as_raw), f"HTTP {_s_as}")

# 3) Jeton outil EXISTANT (pre-migration) en base detenant des droits lectures + les 9 droits + droits action
_legacy_raw = _new_tok()
_legacy_droits = [
    "assets_lecture", "users_lecture", "remises_lecture", "applications_lecture",
    "parametrage_lecture", "chartes_lecture", "tickets_securite_lecture",
    *_DROITS_S1_9, "exploitation_action", "salaries_suppression",
]
_legacy_id = None
_del_raw = None
try:
    with _Session(_engine) as _s:
        _t = _ApiToken(
            nom="ZZS1 Outil Legacy", token_hash=_tok_digest(_legacy_raw), prefixe=_legacy_raw[:8],
            source="zzs1_legacy", droits=",".join(sorted(set(_legacy_droits))),
            portee_globale=True, mode_strict=True, expire_le=_date.today() + _td(days=1),
            cree_le=_dt.utcnow(), cree_par=ADMIN_USER, confirmation_requise=False,
        )
        _s.add(_t)
        _s.commit()
        _s.refresh(_t)
        _legacy_id = _t.id

    # 3a) Lecture/liste sans 500 (ecran + /v1/jetons)
    _s_lst, _b_lst, _ = call("GET", "/integrations/tokens", token=adm)
    _lst = json.loads(_b_lst) if _s_lst == 200 else []
    _vu = next((x for x in _lst if x.get("id") == _legacy_id), None)
    show("lot S1 migration : GET /integrations/tokens lit le jeton outil legacy sans 500",
         _s_lst == 200 and _vu is not None and _vu.get("usage") == "outil" and "remises_ecriture" in _vu.get("droits", []),
         f"HTTP {_s_lst}")

    if _as_id is not None:
        _s_dl, _b_dl, _ = call("POST", "/delegations", {"token_id": _as_id},
                               headers={"Cookie": "kikan_session=" + adm, "X-Kikan-Request": "1"})
        _del_raw = json.loads(_b_dl).get("delegation") if _s_dl == 201 else None
    if _as_raw and _del_raw:
        _s_vj, _b_vj, _ = call("GET", "/v1/jetons?limit=200", headers={
            "Authorization": "Bearer " + _as_raw, "X-Kikan-Delegation": _del_raw,
        })
        _vj = json.loads(_b_vj) if _s_vj == 200 else []
        show("lot S1 migration : GET /v1/jetons lit le jeton outil legacy sans 500",
             _s_vj == 200 and any(x.get("id") == _legacy_id for x in _vj), f"HTTP {_s_vj}")

    # 3b) GET /v1/me ne renvoie que les droits effectifs (aucun des 24 droits reserves assistant)
    _s_me, _b_me, _ = call("GET", "/v1/me", token=_legacy_raw)
    _me_droits = set(json.loads(_b_me).get("droits", [])) if _s_me == 200 else set()
    show("lot S1 migration : GET /v1/me masque les droits reserves assistant et garde les lectures",
         _s_me == 200 and _me_droits.isdisjoint(_DROITS_ASS)
         and {"assets_lecture", "remises_lecture", "applications_lecture", "parametrage_lecture", "chartes_lecture"} <= _me_droits,
         f"HTTP {_s_me} droits={sorted(_me_droits)}")

    # 3c) Non-regression des jetons outil existants en lecture
    _lectures_ok = True
    _lectures_err = ""
    for _chemin_l in ("/v1/assets", "/v1/remises", "/v1/applications", "/v1/chartes", "/v1/parametres/tickets"):
        _sl, _, _ = call("GET", _chemin_l, token=_legacy_raw)
        if _sl != 200:
            _lectures_ok = False
            _lectures_err = f"{_chemin_l}: HTTP {_sl}"
            break
    show("lot S1 non-regression : lectures /v1 toujours 200 sur jeton outil legacy", _lectures_ok, _lectures_err)

    # 3d) Un test par droit (les 9 droits) : jeton outil legacy refuse en 403 uniforme (direct et dry_run=true)
    _routes_9 = (
        ("applications_ecriture", "POST", "/v1/users/zzs1-inexistant/applications", {"application_id": 1, "acces": True}),
        ("remises_ecriture", "POST", "/v1/remises", {"id_externe": "zzs1-r1", "salarie_id_externe": "zzs1", "materiel_ids": [1]}),
        ("chartes_ecriture", "POST", "/v1/chartes/1/archiver", None),
        ("tickets_securite_ecriture", "POST", "/v1/tickets/ZZS1-0001/securite/niveau", {"niveau_securite": "signale"}),
        ("tickets_securite_ecriture", "DELETE", "/v1/tickets/ZZS1-0001/securite/suspicion", None),
        ("postes_validation", "GET", "/v1/parametres/postes/demandes", None),
        ("postes_code_ecriture", "PUT", "/v1/parametres/postes/1/code", {"code": "ZZS1"}),
        ("parametrage_ecriture", "POST", "/v1/applications", {"nom": "ZZS1 App"}),
        ("parametrage_suppression", "DELETE", "/v1/applications/1", None),
        ("parametrage_fusion", "POST", "/v1/parametres/marques/fusion", {"sources": ["A"], "cible": "B"}),
    )
    for _droit, _m, _p, _corps in _routes_9:
        _sd1, _bd1, _ = call(_m, _p, _corps, token=_legacy_raw)
        _p_dr = _p + ("&dry_run=true" if "?" in _p else "?dry_run=true")
        _sd2, _bd2, _ = call(_m, _p_dr, _corps, token=_legacy_raw)
        _det1 = json.loads(_bd1).get("detail") if _bd1 else ""
        _det2 = json.loads(_bd2).get("detail") if _bd2 else ""
        show(f"lot S1 : outil legacy refuse (403 uniforme) sur {_droit}",
             _sd1 == 403 and _sd2 == 403 and _det1 == _det2 == "Droit insuffisant pour ce jeton",
             f"{_m} {_p} -> ({_sd1} {_det1!r}, {_sd2} {_det2!r})")

    # 3e) Assistant avec delegation inchange sur les memes droits (ex: simulation parametres/postes/demandes + POST /v1/applications?dry_run=true)
    if _as_raw and _del_raw:
        _sa_p, _, _ = call("GET", "/v1/parametres/postes/demandes", headers={
            "Authorization": "Bearer " + _as_raw, "X-Kikan-Delegation": _del_raw,
        })
        _sa_app, _ba_app, _ = call("POST", "/v1/applications?dry_run=true", {"nom": "ZZS1 App Ass"}, headers={
            "Authorization": "Bearer " + _as_raw, "X-Kikan-Delegation": _del_raw,
        })
        _ja_app = json.loads(_ba_app) if _sa_app == 200 else {}
        show("lot S1 : assistant avec delegation reste operationnel (postes_validation + parametrage_ecriture simule)",
             _sa_p == 200 and _sa_app == 200 and bool(_ja_app.get("confirmation", {}).get("id")),
             f"postes={_sa_p} app={_sa_app}")

    # 3f) Passage outil legacy -> assistant (sens unique) fonctionne et reactive les droits sous confirmation
    _s_up, _b_up, _ = call("PUT", f"/integrations/tokens/{_legacy_id}/usage",
                           {"usage": "assistant", "roles_delegants": ["informatique"]}, adm)
    show("lot S1 migration : passage outil legacy -> assistant reussit (200)",
         _s_up == 200 and json.loads(_b_up).get("usage") == "assistant", f"HTTP {_s_up}")
finally:
    for _tid in (_as_id, _legacy_id):
        if _tid is not None:
            call("POST", f"/integrations/tokens/{_tid}/revoquer", token=adm)

print("== 22. Prolongation de session : plafond de 12 h, revocation, rejeu, debit (lot P5-e) ==")
import threading as _thr  # noqa: E402
import time as _time  # noqa: E402
from app.auth import ALGO as _ALGO, SECRET as _SECRET_S  # noqa: E402
from app.db import engine as _eng_s  # noqa: E402
from app.models import Account as _Acc_s  # noqa: E402
from sqlmodel import Session as _Ses_s, select as _sel_s  # noqa: E402

_PLAFOND_S = 12 * 3600


def _epoch_de(nom):
    with _Ses_s(_eng_s) as _ses:
        return _ses.exec(_sel_s(_Acc_s).where(_Acc_s.username == nom)).first().token_epoch


def _jeton_session(nom, role, age_s=3600, origine_age_s=None, avec_oiat=True, epoch=None, secret=None, exp=None):
    """Jeton de session signe comme le serveur, emis il y a `age_s` secondes (une prolongation immediate ne gagne rien)."""
    maintenant = int(_time.time())
    iat = maintenant - age_s
    oiat = maintenant - (age_s if origine_age_s is None else origine_age_s)
    charge = {"sub": nom, "act": nom, "role": role, "te": _epoch_de(nom) if epoch is None else epoch,
              "jti": "zz-p5e-" + secrets.token_urlsafe(8), "iat": iat, "exp": exp or min(iat + 4 * 3600, oiat + _PLAFOND_S)}
    if avec_oiat:
        charge["oiat"] = oiat
    return jwt.encode(charge, secret or _SECRET_S, algorithm=_ALGO)


def _cookie_session(jeton):
    return {"Cookie": "kikan_session=" + jeton, "X-Kikan-Request": "1"}


def _jeton_du_set_cookie(hdrs):
    sc = next((v for k, v in hdrs.items() if k.lower() == "set-cookie" and v.startswith("kikan_session=")), "")
    return sc.split("kikan_session=", 1)[1].split(";", 1)[0] if sc else ""


def _prolonge(jeton, par_cookie=True):
    if par_cookie:
        return call("POST", "/auth/session/prolonger", headers=_cookie_session(jeton))
    return call("POST", "/auth/session/prolonger", token=jeton)


_P = "/auth/session/prolonger"
show("prolongation sans jeton -> 401", call("POST", _P)[0] == 401)
show("lecture du temps restant sans jeton -> 401", call("GET", "/auth/session")[0] == 401)
show("prolongation avec un jeton d'integration (kik_) -> 401", call("POST", _P, token="kik_zz-p5e-faux")[0] == 401)
_t = _jeton_session("sec_lecture", "lecture")
show("prolongation par cookie sans en-tete anti-CSRF -> 403",
     call("POST", _P, headers={"Cookie": "kikan_session=" + _t})[0] == 403)
show("prolongation avec un jeton signe d'une mauvaise cle -> 401", _prolonge(_jeton_session("sec_lecture", "lecture", secret="x" * 40))[0] == 401)
show("prolongation avec un jeton expire -> 401",
     _prolonge(_jeton_session("sec_lecture", "lecture", exp=int(_time.time()) - 600))[0] == 401)
show("prolongation avec une version de session perimee (token_epoch) -> 401",
     _prolonge(_jeton_session("sec_lecture", "lecture", epoch=_epoch_de("sec_lecture") - 1))[0] == 401)
_t = _jeton_session("sec_lecture", "lecture")
call("POST", "/auth/logout", headers=_cookie_session(_t))
show("prolongation avec un jeton revoque (deconnexion) -> 401", _prolonge(_t)[0] == 401)

_t = _jeton_session("sec_lecture", "lecture")
_s1, _b1, _h1 = call("GET", "/auth/session", headers=_cookie_session(_t))
_s2, _, _h2 = call("GET", "/auth/session", headers=_cookie_session(_t))
_info1 = json.loads(_b1) if _s1 == 200 else {}
show("lecture du temps restant : 200, aucun cookie emis, rien n'est prolonge par la lecture",
     _s1 == 200 and _s2 == 200 and not _jeton_du_set_cookie(_h1) and not _jeton_du_set_cookie(_h2)
     and 0 < _info1.get("restant_s", 0) <= 3 * 3600 + 5 and call("GET", "/auth/me", headers=_cookie_session(_t))[0] == 200, str(_info1))
show("lecture du temps restant : le plafond est le meme avant et apres une lecture ordinaire (/auth/me)",
     json.loads(call("GET", "/auth/session", headers=_cookie_session(_t))[1]).get("plafond_restant_s", 0) <= _PLAFOND_S - 3600 + 5)

_sp, _bp, _hp = _prolonge(_t)
_neuf = _jeton_du_set_cookie(_hp)
_a, _n = (jwt.decode(x, _SECRET_S, algorithms=[_ALGO], leeway=10) for x in (_t, _neuf)) if _neuf else ({}, {})
show("prolongation : 200, cookie neuf (nouveau jti, meme origine, echeance reculee)",
     _sp == 200 and bool(_neuf) and _n["jti"] != _a["jti"] and _n["oiat"] == _a["oiat"] and _n["exp"] > _a["exp"], f"HTTP {_sp}")
show("prolongation : l'ancien jeton est refuse (401), le nouveau est accepte (200)",
     call("GET", "/auth/me", headers=_cookie_session(_t))[0] == 401 and call("GET", "/auth/me", headers=_cookie_session(_neuf))[0] == 200)
show("prolongation : rejeu de l'ancien jeton -> 401", _prolonge(_t)[0] == 401)
show("prolongation : le successeur garde la version de session du jeton remplace (une revocation globale reste effective)",
     bool(_n) and _n.get("te") == _a.get("te"))
_t = _jeton_session(ADMIN_USER, "informatique", age_s=_PLAFOND_S + 5, exp=int(_time.time()) - 5)
show("plafond de 12 h : aucune tolerance d'horloge au-dela (jeton echu depuis 5 s apres 12 h -> 401)",
     call("GET", "/auth/me", headers=_cookie_session(_t))[0] == 401 and _prolonge(_t)[0] == 401)

_t = _jeton_session("sec_lecture", "lecture", age_s=3 * 3600 + 50 * 60, origine_age_s=10 * 3600)
_sp, _, _hp = _prolonge(_t)
_dernier = _jeton_du_set_cookie(_hp)
_d = jwt.decode(_dernier, _SECRET_S, algorithms=[_ALGO], leeway=10) if _dernier else {}
show("plafond : le dernier jeton est tronque a origine + 12 h", _sp == 200 and _d.get("exp") == _d.get("oiat", 0) + _PLAFOND_S, f"HTTP {_sp}")
_sr, _br, _hr = _prolonge(_dernier)
show("plafond atteint : refus 409 sans nouveau jeton, le jeton courant reste valable",
     _sr == 409 and not _jeton_du_set_cookie(_hr) and call("GET", "/auth/me", headers=_cookie_session(_dernier))[0] == 200, f"HTTP {_sr}")
_ancien_fmt = _jeton_session("sec_lecture", "lecture", age_s=13 * 3600, avec_oiat=False, exp=int(_time.time()) + 600)
_sa, _, _ha = _prolonge(_ancien_fmt)
show("plafond : un jeton emis il y a plus de 12 h est refuse par la garde (401), sans nouveau jeton",
     _sa == 401 and not _jeton_du_set_cookie(_ha), f"HTTP {_sa}")

_t = _jeton_session(ADMIN_USER, "informatique", avec_oiat=False)
_sp, _, _hp = _prolonge(_t)
_n = jwt.decode(_jeton_du_set_cookie(_hp), _SECRET_S, algorithms=[_ALGO], leeway=10) if _sp == 200 else {}
show("jeton emis avant le claim d'origine : son iat sert d'origine (documente)",
     _sp == 200 and _n.get("oiat") == jwt.decode(_t, _SECRET_S, algorithms=[_ALGO], leeway=10)["iat"], f"HTTP {_sp}")

_t = _jeton_session(ADMIN_USER, "informatique")
_codes = []
_ths = [_thr.Thread(target=lambda: _codes.append(_prolonge(_t)[0])) for _ in range(2)]
[x.start() for x in _ths]
[x.join() for x in _ths]
show("prolongations simultanees du meme jeton : un seul successeur (200 + 401)", sorted(_codes) == [200, 401], str(_codes))

_rep_rh = [_prolonge(_jeton_session("sec_rh", "rh", age_s=3600 + i)) for i in range(9)]
_codes_rh = [r[0] for r in _rep_rh]
show("limitation de debit : 429 apres quelques demandes rapprochees, avec Retry-After",
     429 in _codes_rh and set(_codes_rh) <= {200, 429}
     and all(any(k.lower() == "retry-after" and v.isdigit() for k, v in r[2].items()) for r in _rep_rh if r[0] == 429), str(_codes_rh))
_j = json.loads(call("GET", "/audit?limit=200", token=adm)[1])
_prol = [e for e in _j if e.get("action") in ("session_prolongee", "session_prolongation_refusee")]
show("journal : prolongations tracees sans jeton, sans identifiant de jeton, sans adresse",
     bool(_prol) and all(not e.get("ip") and "zz-p5e" not in json.dumps(e) and "kikan_session" not in json.dumps(e) for e in _prol),
     str(len(_prol)))

# Preparations d'echange et de restitution (#745) : 401/403/404 sur toutes les nouvelles routes
for _m, _p, _payload in (
    ("GET", "/assignments/preparations", None),
    ("GET", "/assignments/preparations/999999", None),
    ("POST", "/assignments/preparations/999999/annuler", None),
    ("POST", "/assignments/preparations/999999/signer", {"consent": True}),
):
    _sa, _, _ = call(_m, _p, _payload)
    _sr, _, _ = call(_m, _p, _payload, rh)
    _sl, _, _ = call(_m, _p, _payload, lect)
    show(f"preparations {_m} {_p} : anonyme 401, rh/lecture 403",
         _sa == 401 and _sr == 403 and _sl == 403, f"HTTP {_sa}/{_sr}/{_sl}")

for _m, _p, _payload in (
    ("GET", "/assignments/preparations/999999", None),
    ("POST", "/assignments/preparations/999999/annuler", None),
    ("POST", "/assignments/preparations/999999/signer", {"consent": True}),
):
    _s404, _, _ = call(_m, _p, _payload, adm)
    show(f"preparations {_m} {_p} : inexistant -> 404", _s404 == 404, f"HTTP {_s404}")

_s_t745, _b_t745, _ = call("POST", "/integrations/tokens", {
    "nom": "ZZTEST-745-SANS-DROIT",
    "droits": ["assets_lecture"],
    "portee_globale": True,
    "expire_le": (datetime.date.today() + datetime.timedelta(days=2)).isoformat(),
}, adm)
if _s_t745 in (200, 201):
    _j745 = json.loads(_b_t745)
    _h745 = {"Authorization": f"Bearer {_j745['jeton']}"}
    try:
        for _m, _p, _payload in (
            ("GET", "/v1/preparations-signature", None),
            ("GET", "/v1/preparations-signature/999999", None),
            ("POST", "/v1/echanges/preparations", {"id_externe": "ZZ-1", "salarie_id_externe": "ZZ-U", "nouveaux_ids": [1], "anciens": [{"asset_id": 1, "destination": "rendu"}]}),
            ("POST", "/v1/restitutions/preparations", {"id_externe": "ZZ-2", "salarie_id_externe": "ZZ-U"}),
        ):
            _san, _, _ = call(_m, _p, _payload)
            _s403, _, _ = call(_m, _p, _payload, headers=_h745)
            show(f"/v1 {_m} {_p} : anonyme 401, sans droit 403", _san == 401 and _s403 == 403, f"HTTP {_san}/{_s403}")
    finally:
        call("POST", f"/integrations/tokens/{_j745['id']}/revoquer", token=adm)

# Nettoyage : comptes de test desactives
for acc_id in (id_rh, id_lect):
    call("PUT", f"/auth/accounts/{acc_id}", {"actif": False}, adm)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
