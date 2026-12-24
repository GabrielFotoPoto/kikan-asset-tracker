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

"""Reglages, entites et fiches salarie : la trace part avec l'action, sur une vraie API et un vrai journal PostgreSQL.

Journal bloque : un reglage, une entite, l'entite, l'e-mail, le matricule ou le statut d'une fiche, une autorisation de premiere
connexion repondent 503 sans rien changer ; couper Microsoft 365 ou l'annuaire, sans rien d'autre, aboutit. Journal libre : une seule entree, avec son acteur et sa cible. Ecriture metier refusee : aucune
trace.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_reglages_check.py

Donnees fictives zz-* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import contextlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import appsettings, ldap_auth, sso_policy  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AuditAttente, AuditLog, EmployeeStatus, LoginAttempt, Role, User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
X = secrets.token_hex(3)
EMAIL = f"zz-reg-{X}@exemple.test"
ACTIONS = ("sso_reglages", "sso_desactive", "ldap_reglages", "mail_reglages", "glpi_reglages", "tickets_parametres_maj",
           "ticket_nature_creation", "ticket_nature_maj", "rgpd_retention", "entite_creation", "modification", "entite_suppression",
           "premiere_liaison_autorisee", "premiere_liaison_annulee", "api_user_correction")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail != "" else ""), flush=True)


def j(method, path, body=None, token=None):
    entetes = {"Content-Type": "application/json"} | ({"Authorization": "Bearer " + token} if token else {})
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


def maintenant():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def chrono(appel):
    debut = time.monotonic()
    resultat = appel()
    return resultat, round(time.monotonic() - debut, 2)


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def traces(modele, depuis):
    with Session(engine) as s:
        return list(s.exec(select(modele).where(modele.id > depuis, col(modele.action).in_(ACTIONS)).order_by(col(modele.id))))


def attendre(condition, secondes=30):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.5)
    return False


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


@contextlib.contextmanager
def validation_refusee(table):
    """La base refuse au moment de valider l'ecriture metier (declencheur differe sur `table`)."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_refus AFTER INSERT OR UPDATE OR DELETE ON {table} "
                       "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER zz_refus ON {table}"))


def lire(chemin):
    statut, corps = j("GET", chemin, token=ADM)
    return corps if statut == 200 else sys.exit(f"lecture {chemin} : {statut} {corps}")


def fiche(uid):
    with Session(engine) as s:
        u = s.get(User, uid)
        return (u.nom, u.email, u.matricule, u.entite_id, u.premiere_liaison_jusqu_au, u.statut)


with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
statut, corps = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = corps["access_token"] if statut == 200 else sys.exit("Connexion admin impossible")


def creer(chemin, corps, token=None, attendu=201):
    statut, reponse = j("POST", chemin, corps, token or ADM)
    return reponse if statut == attendu else sys.exit(f"creation {chemin} : {statut} {reponse}")


def salarie(suffixe, **champs):
    corps = {"nom": "ZZ", "prenom": "Reglage", "matricule": f"ZZ-TEST-{suffixe}-{X}", "statut": "actif", **champs}
    return creer("/users", corps), corps


print("== Preparation ==")
creer("/auth/accounts", {"username": f"zz-lecteur-{X}", "role": "lecture", "password": PW})
LECTEUR = j("POST", "/auth/login", {"username": f"zz-lecteur-{X}", "password": PW})[1]["access_token"]
ENTITE = creer("/entites", {"code": f"ZZ-A-{X}", "nom": "ZZ A"})
VIDE = creer("/entites", {"code": f"ZZ-B-{X}", "nom": "ZZ B"})
NATURE = creer("/tickets/natures", {"code": f"zz_a_{X}", "libelle": "ZZ nature"})
(MODIF, CORPS_MODIF), (LIEN, _), (PERMIS, CORPS_PERMIS) = (
    salarie("MODIF", email=EMAIL), salarie("LIEN", email=f"zz-lien-{X}@exemple.test"),
    salarie("PERMIS", email=f"zz-permis-{X}@exemple.test"))
# Un champ d'acces par fiche : chaque geste n'en change qu'un.
FICHES_A_CHAMP = {champ: salarie(champ.upper(), email=f"zz-{champ}-{X}@exemple.test",
                                 statut="prevu" if champ == "statut" else "actif")
                  for champ in ("entite", "matricule", "statut")}


def compte_portail(uid):
    with Session(engine) as s:
        s.add(Account(username=f"zz-portail-{uid}-{X}", role=Role.demandeur, hashed_password="!", user_id=uid))
        s.commit()


compte_portail(FICHES_A_CHAMP["statut"][0]["id"])
with Session(engine) as s:   # sans permission de premiere connexion ; LIEN : permission a redonner
    for uid in (MODIF["id"], LIEN["id"], *(u["id"] for u, _c in FICHES_A_CHAMP.values())):
        u = s.get(User, uid)
        u.premiere_liaison_jusqu_au = None
        s.add(u)
    s.commit()
JETON = creer("/integrations/tokens", {"nom": f"zz-outil-{X}", "droits": ["users_ecriture", "users_correction"],
                                       "portee_globale": True, "source": f"zz-{X}"})["jeton"]
statut, corps = j("PUT", f"/v1/users/zz-ext-{X}", {"nom": "ZZ", "prenom": "Outil", "email": f"zz-ext-{X}@exemple.test"}, JETON)
EXT = corps["id"] if statut == 200 and corps.get("id") else sys.exit(f"fiche /v1 : {statut} {corps}")
statut, corps = j("PUT", f"/v1/users/zz-prevu-{X}", {"nom": "ZZ", "prenom": "Prevu", "email": f"zz-prevu-{X}@exemple.test"}, JETON)
PREVU = corps["id"] if statut == 200 and corps.get("id") else sys.exit(f"fiche /v1 prevue : {statut} {corps}")
with Session(engine) as s:   # /v1 ne cree pas de fiche prevue
    u = s.get(User, PREVU)
    u.statut = EmployeeStatus.prevu
    s.add(u)
    s.commit()
compte_portail(PREVU)

LDAP = lire("/admin/ldap")["reglages"]
MAIL = lire("/mail/config")["config"]
GLPI = lire("/glpi/config")["config"]
SSO = {k: v for k, v in lire("/auth/sso/admin/etat")["reglages"].items() if k != "actif"}
CLOTURE = lire("/parametres/tickets")["cloture_auto_jours"]
RETENTION = lire("/rgpd/retention")["mois"]


def natures():
    return sorted((n["code"], n["libelle"]) for n in lire("/tickets/natures") if n["code"].startswith("zz_"))


def entites():
    return sorted((e["id"], e["nom"]) for e in lire("/entites") if e["code"].startswith("ZZ-"))


# (nom, action, cible, methode, chemin, corps, etat a ne pas changer si la trace ne peut pas etre ecrite)
def gestes():
    return [
        ("reglages SSO", "sso_reglages", "parametres/sso", "PUT", "/auth/sso/admin/reglages",
         {**SSO, "ttl": 200 if SSO["ttl"] != 200 else 210}, lambda: lire("/auth/sso/admin/etat")["reglages"]),
        ("desactivation SSO", "sso_desactive", "parametres/sso", "POST", "/auth/sso/admin/desactiver", None,
         lambda: lire("/auth/sso/admin/etat")["actif"]),
        ("annuaire", "ldap_reglages", "parametres/annuaire", "PUT", "/admin/ldap",
         {**LDAP, "groupe_dn": f"cn=zz-{X},dc=exemple,dc=test"}, lambda: lire("/admin/ldap")["reglages"]),
        ("messagerie", "mail_reglages", "parametres/messagerie", "PUT", "/mail/config",
         {**MAIL, "heure": (MAIL["heure"] + 1) % 24}, lambda: lire("/mail/config")["config"]),
        ("GLPI", "glpi_reglages", "parametres/glpi", "PUT", "/glpi/config", {**GLPI, "profil": f"zz-{X}"},
         lambda: lire("/glpi/config")["config"]),
        ("parametres des tickets", "tickets_parametres_maj", "parametres/tickets", "PUT", "/parametres/tickets",
         {"cloture_auto_jours": (CLOTURE + 1) % 30}, lambda: lire("/parametres/tickets")["cloture_auto_jours"]),
        ("nature creee", "ticket_nature_creation", f"zz_b_{X}", "POST", "/tickets/natures",
         {"code": f"zz_b_{X}", "libelle": "ZZ nouvelle"}, natures),
        ("nature modifiee", "ticket_nature_maj", f"zz_a_{X}", "PUT", f"/tickets/natures/{NATURE['id']}",
         {"libelle": "ZZ autre"}, natures),
        ("retention", "rgpd_retention", "parametres/retention", "PUT", "/rgpd/retention",
         {"mois": RETENTION + 1}, lambda: lire("/rgpd/retention")["mois"]),
        ("entite creee", "entite_creation", None, "POST", "/entites", {"code": f"ZZ-C-{X}", "nom": "ZZ C"}, entites),
        ("entite modifiee", "modification", f"entites/{ENTITE['id']}", "PUT", f"/entites/{ENTITE['id']}",
         {"code": ENTITE["code"], "nom": "ZZ A bis"}, entites),
        ("entite supprimee", "entite_suppression", f"entites/{VIDE['id']}", "DELETE", f"/entites/{VIDE['id']}", None, entites),
        ("e-mail d'une fiche", "modification", f"users/{MODIF['id']}", "PUT", f"/users/{MODIF['id']}",
         {**CORPS_MODIF, "email": f"zz-neuf-{X}@exemple.test"}, lambda: fiche(MODIF["id"])),
        *[(f"{libelle} d'une fiche", "modification", f"users/{u['id']}", "PUT", f"/users/{u['id']}",
           {**c, champ: valeur}, lambda u=u: fiche(u["id"]))
          for libelle, champ, valeur, (u, c) in (
              ("entite", "entite_id", ENTITE["id"], FICHES_A_CHAMP["entite"]),
              ("matricule", "matricule", f"ZZ-TEST-NEUF-{X}", FICHES_A_CHAMP["matricule"]),
              ("statut", "statut", "actif", FICHES_A_CHAMP["statut"]))],
        ("premiere connexion autorisee", "premiere_liaison_autorisee", f"users/{LIEN['id']}", "POST",
         "/users/premiere-liaison", {"ids": [LIEN["id"]]}, lambda: fiche(LIEN["id"])),
    ]


print("== 1. Sans droit : meme refus, sans attendre, journal bloque ou non ==")
libre = {nom: j(m, c, b, LECTEUR)[0] for nom, _a, _t, m, c, b, _e in gestes()}
with journal_bloque():
    bloque = {nom: chrono(lambda: j(m, c, b, LECTEUR)[0]) for nom, _a, _t, m, c, b, _e in gestes()}
show("compte en lecture : 403 partout, comme journal libre", set(libre.values()) == {403}
     and {n: s for n, (s, _d) in bloque.items()} == libre, {"libre": libre, "bloque": bloque})
show("sans attendre", max(d for _s, d in bloque.values()) < 1.5, max(d for _s, d in bloque.values()))

print("== 2. Journal bloque : 503 en moins de 5 s, rien de change ==")
depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
with journal_bloque():
    for nom, _action, _cible, methode, chemin, corps, etat in gestes():
        if nom == "desactivation SSO":   # elle retire un acces : section 2 bis
            continue
        avant = etat()
        (statut, reponse), duree = chrono(lambda: j(methode, chemin, corps, ADM))
        show(f"{nom} : 503 journal_occupe, rien de change", statut == 503 and duree < 5 and etat() == avant
             and reponse.get("code") == "journal_occupe", (statut, duree))
    for champ, valeur, ext, uid in (("email", f"zz-ext2-{X}@exemple.test", "ext", EXT),
                                    ("matricule", f"ZZ-TEST-V1-{X}", "ext", EXT),
                                    ("entite_code", ENTITE["code"], "ext", EXT),
                                    ("statut", "actif", "prevu", PREVU)):
        avant = fiche(uid)
        (statut, _r), duree = chrono(lambda: j("PATCH", f"/v1/users/zz-{ext}-{X}", {champ: valeur}, JETON))
        show(f"correction /v1, champ {champ} : 503, rien de change", statut == 503 and duree < 5 and fiche(uid) == avant,
             (statut, duree))
    statut, _r = j("PATCH", f"/v1/users/zz-ext-{X}", {"nom": "ZZ Bloque"}, JETON)
    show("correction /v1 du nom : aboutit", statut == 200 and fiche(EXT)[0] == "ZZ Bloque", statut)
    statut, _r = j("PUT", f"/users/{PERMIS['id']}", {**CORPS_PERMIS, "nom": "ZZ Autre"}, ADM)
    show("nom d'une fiche : aboutit, la trace attend", statut == 200 and fiche(PERMIS["id"])[0] == "ZZ Autre", statut)
show("aucune entree des gestes refuses, ni au journal ni en file", attendre(lambda: len(traces(AuditLog, depart)) == 2)
     and not [t for t in traces(AuditAttente, file_depart) if t.action not in ("modification", "api_user_correction")],
     [(t.action, t.target) for t in traces(AuditLog, depart)])

print("== 2 bis. Journal bloque : couper Microsoft 365 ou l'annuaire aboutit, rien d'autre ==")


def mettre(cle, valeur):
    with Session(engine) as s:
        appsettings.put(s, cle, valeur)
        s.commit()


def actifs():
    return lire("/auth/sso/admin/etat")["actif"], lire("/admin/ldap")["reglages"]["actif"]


time.sleep(6)   # passage direct referme
mettre(sso_policy.KEYS["actif"], "1")
mettre(ldap_auth.KEY_ACTIF, "1")
ANNUAIRE = lire("/admin/ldap")["reglages"]
depart = dernier(AuditLog)
debut = maintenant()
with journal_bloque():
    statut, reponse = j("PUT", "/admin/ldap", {**ANNUAIRE, "actif": False, "groupe_dn": f"cn=zz-mixte-{X},dc=test"}, ADM)
    show("annuaire coupe et groupe change : 503, rien de change",
         statut == 503 and lire("/admin/ldap")["reglages"] == ANNUAIRE, statut)
    for nom, methode, chemin, corps in (
            ("Microsoft 365", "POST", "/auth/sso/admin/desactiver", None),
            ("annuaire", "PUT", "/admin/ldap", {**ANNUAIRE, "actif": False})):
        (statut, _r), duree = chrono(lambda: j(methode, chemin, corps, ADM))
        show(f"couper {nom} : 200 pendant le blocage", statut == 200 and duree < 5, (statut, duree))
    show("les deux connexions sont coupees", actifs() == (False, False), actifs())
    fin = maintenant()


def coupures():
    return [t for t in traces(AuditLog, depart) if t.action in ("sso_desactive", "ldap_reglages")]


show("les deux coupures rejoignent le journal, a leur date", attendre(lambda: len(coupures()) == 2)
     and sorted(t.action for t in coupures()) == ["ldap_reglages", "sso_desactive"]
     and all(debut <= t.ts <= fin for t in coupures()), [(t.action, t.ts) for t in coupures()])

def preparer(nom):
    """Microsoft 365 n'est allume que pour l'essai de sa coupure : actif, il conditionne ses autres reglages."""
    mettre(sso_policy.KEYS["actif"], "1" if nom == "desactivation SSO" else "0")


print("== 3. Ecriture metier refusee a la validation : aucune trace de reussite ==")
time.sleep(6)   # passage direct referme
TABLES = {"reglages SSO": "settings", "desactivation SSO": "settings", "annuaire": "settings", "messagerie": "settings",
          "GLPI": "settings", "parametres des tickets": "settings", "retention": "settings", "nature creee": "ticket_natures",
          "nature modifiee": "ticket_natures", "entite creee": "entite", "entite modifiee": "entite", "entite supprimee": "entite"}
for nom, _action, _cible, methode, chemin, corps, etat in gestes():
    preparer(nom)
    avant, depart, file_depart = etat(), dernier(AuditLog), dernier(AuditAttente)
    with validation_refusee(TABLES.get(nom, "users")):
        statut, _r = j(methode, chemin, corps, ADM)
    show(f"{nom} : refusee, ni action ni trace", statut >= 500 and etat() == avant
         and not traces(AuditLog, depart) and not traces(AuditAttente, file_depart), statut)

print("== 4. Journal libre : une seule entree, avec acteur et cible, sans secret ==")
for nom, action, cible, methode, chemin, corps, etat in gestes():
    preparer(nom)
    avant, depart = etat(), dernier(AuditLog)
    statut, reponse = j(methode, chemin, corps, ADM)
    cible = cible or f"entites/{reponse['id']}"
    attendre(lambda: traces(AuditLog, depart))   # la coupure de Microsoft 365 passe par la file
    ecrites = traces(AuditLog, depart)
    texte = " ".join(str(t.detail) for t in ecrites)
    show(f"{nom} : faite et tracee une fois", statut in (200, 201, 204) and etat() != avant
         and [(t.action, t.actor, t.target) for t in ecrites] == [(action, ADMIN, cible)]
         and ADMIN_PW not in texte and PW not in texte and "@exemple.test" not in texte,
         (statut, [(t.action, t.actor, t.target) for t in ecrites]))
depart = dernier(AuditLog)
statut, _r = j("PATCH", f"/v1/users/zz-ext-{X}", {"email": f"zz-ext3-{X}@exemple.test"}, JETON)
ecrites = sorted((t.action, t.actor, t.target) for t in traces(AuditLog, depart))
# Le changement d'e-mail retire aussi l'autorisation de premiere connexion : sa trace suit dans la meme transaction.
show("correction /v1 de l'e-mail : une entree, et le retrait de l'autorisation", statut == 200
     and ecrites == [("api_user_correction", f"api:zz-outil-{X}", f"users/{EXT}"),
                     ("premiere_liaison_annulee", "systeme", f"users/{EXT}")], (statut, ecrites))

print("== 5. E-mail change avec une permission en cours : annulee, tracee ==")
depart = dernier(AuditLog)
statut, _r = j("PUT", f"/users/{PERMIS['id']}", {**CORPS_PERMIS, "nom": "ZZ Autre", "email": f"zz-permis2-{X}@exemple.test"}, ADM)


def paire():
    return sorted((t.action, t.target) for t in traces(AuditLog, depart) if t.target == f"users/{PERMIS['id']}")


show("permission annulee : deux entrees", statut == 200 and fiche(PERMIS["id"])[4] is None and attendre(
    lambda: paire() == [("modification", f"users/{PERMIS['id']}"), ("premiere_liaison_annulee", f"users/{PERMIS['id']}")]), paire())

print("== Remise en etat ==")
for methode, chemin, corps in (("PUT", "/auth/sso/admin/reglages", SSO), ("PUT", "/admin/ldap", LDAP), ("PUT", "/mail/config", MAIL),
                               ("PUT", "/glpi/config", GLPI), ("PUT", "/parametres/tickets", {"cloture_auto_jours": CLOTURE}),
                               ("PUT", "/rgpd/retention", {"mois": RETENTION})):
    statut, reponse = j(methode, chemin, corps, ADM)
    show(f"reglage remis : {chemin}", statut == 200, (statut, reponse) if statut != 200 else "")
show("chaine du journal intacte", j("GET", "/audit/integrite", token=ADM)[1].get("statut") == "ok")

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
