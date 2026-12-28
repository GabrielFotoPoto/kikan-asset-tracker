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

"""Traces des delegations et des confirmations, sur une vraie API et un vrai journal PostgreSQL.

Journal bloque : un clic repond 503 sans rien ecrire et la carte reste a valider ; ouvrir une delegation repond 503 ; proposer,
refuser, signaler, terminer, se deconnecter, purger et essayer un service externe aboutissent, leur trace en file d'attente.
Journal libre : action et traces dans la meme transaction.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_confirmation_check.py

Donnees fictives ZZCF* et sec_ac_* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import base64
import contextlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import confirmations, exploitation_actions, reminders  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.filestore import get_backend  # noqa: E402
from app.models import (ApiDelegation, AuditAttente, AuditLog, Confirmation, Entite, LoginAttempt, utcnow)  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
X = secrets.token_hex(3).upper()
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail != "" else ""), flush=True)


def call(method, path, body=None, bearer=None, cookie=None, delegation=None):
    entetes = {"Content-Type": "application/json"}
    if bearer:
        entetes["Authorization"] = "Bearer " + bearer
    if cookie:
        entetes |= {"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"}
    if delegation:
        entetes["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            statut, brut = r.status, r.read()
    except urllib.error.HTTPError as e:
        statut, brut = e.code, e.read()
    try:
        return statut, json.loads(brut) if brut else None
    except ValueError:
        return statut, brut


def chrono(appel):
    debut = time.monotonic()
    resultat = appel()
    return resultat, round(time.monotonic() - debut, 2)


def connexion(nom, mdp):
    statut, corps = call("POST", "/auth/login", {"username": nom, "password": mdp})
    return corps["access_token"] if statut == 200 else sys.exit(f"connexion de {nom} : {statut}")


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def actions(modele, depuis, cible=None):
    with Session(engine) as s:
        lignes = s.exec(select(modele).where(modele.id > depuis).order_by(col(modele.id))).all()
    return [l.action for l in lignes if cible is None or l.target == cible]


def rang_file():
    with Session(engine) as s:
        return s.exec(text("SELECT coalesce(pg_sequence_last_value(pg_get_serial_sequence('audit_attente','id')), 0)")).one()[0]


def attendre(condition, secondes=30):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.3)
    return False


def file_vide():
    with Session(engine) as s:
        return s.exec(select(func.count(AuditAttente.id))).one() == 0


def tracees(depuis, cible, voulues):
    """Traces au journal apres versement de la file."""
    return attendre(lambda: all(a in actions(AuditLog, depuis, cible) for a in voulues))


@contextlib.contextmanager
def verrou_tenu(cle):
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": cle})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": cle})


def journal_bloque():
    return verrou_tenu(VERROU_CHAINE)


@contextlib.contextmanager
def planificateur_en_pause():
    """Tient le verrou consultatif de `reminders.single_runner` pour empecher la boucle de fond de l'API d'intervenir."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        try:
            yield verrou
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})


@contextlib.contextmanager
def validation_refusee(table):
    """La base refuse au moment de valider, apres l'ecriture de la ligne de `table` (declencheur differe)."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       "$$ BEGIN RAISE EXCEPTION 'zz_refus'; END $$"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_refus AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED "
                       "FOR EACH ROW EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER zz_refus ON {table}"))


def calme():
    """Plus de refus recent ni de file : les mesures suivantes ne profitent pas du passage direct."""
    attendre(file_vide)

    def direct_referme():
        avant = rang_file()
        call("PUT", f"/auth/accounts/{COMPTE['rh']}", {"nom_affiche": "ZZ " + secrets.token_hex(2)}, bearer=ADM)
        return rang_file() == avant
    attendre(direct_referme)


with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
ADM = connexion(ADMIN, ADMIN_PW)
JWT, COMPTE = {}, {}
for cle, role, portee in (("rh", "rh", {"portee_globale": True}), ("rh2", "rh", {"portee_globale": True}),
                          ("info", "informatique", {})):
    nom = f"sec_ac_{cle}_{X.lower()}"
    statut, corps = call("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role,
                                                    "email": f"{nom}@exemple.test", **portee}, bearer=ADM)
    COMPTE[cle] = corps["id"] if statut == 201 else sys.exit(f"creation de {nom} : {statut} {corps}")
    JWT[cle] = connexion(nom, PW)

JETON, TID = {}, {}
for cle, role, droits in (("rh", "rh", ["users_lecture", "users_ecriture"]),
                          ("info", "informatique", ["parametrage_lecture", "parametrage_ecriture", "exploitation_lecture",
                                                    "exploitation_action", "import_ecriture", "entites_lecture",
                                                    "entites_ecriture"])):
    from app import exploitation_actions_regles, connecteurs_actions_regles, comptes_entites_regles  # noqa: E402
    if cle == "info":
        droits = sorted(exploitation_actions_regles.DROITS | connecteurs_actions_regles.DROITS | comptes_entites_regles.DROITS)
    statut, corps = call("POST", "/integrations/tokens", {"nom": f"ZZCF {cle} {X}", "source": "zzcf", "droits": list(droits),
                                                          "portee_globale": True, "jours": 1, "usage": "assistant",
                                                          "roles_delegants": [role]}, bearer=ADM)
    if statut != 201:
        sys.exit(f"jeton {cle} : {statut} {corps}")
    JETON[cle], TID[cle] = corps["jeton"], corps["id"]


def deleguer(cle):
    statut, corps = call("POST", "/delegations", {"token_id": TID[cle]}, cookie=JWT[cle])
    return (corps["delegation"], corps["id"]) if statut == 201 else sys.exit(f"delegation {cle} : {statut} {corps}")


DEL, DEL_ID = {}, {}
for cle in ("rh", "info"):
    DEL[cle], DEL_ID[cle] = deleguer(cle)


def proposer(cle, methode, chemin, corps=None):
    statut, rep = call(methode, chemin + "?dry_run=true", corps, bearer=JETON[cle], delegation=DEL[cle])
    if statut != 200 or not rep.get("confirmation"):
        sys.exit(f"simulation {chemin} : {statut} {rep}")
    return rep["confirmation"]["id"], rep["confirmation"]["empreinte"]


def salarie(suffixe):
    return proposer("rh", "PUT", f"/v1/users/zzcf-{suffixe}-{X}",
                    {"nom": "FICTIF", "prenom": f"ZZCF {suffixe}", "matricule": f"ZZCF-{suffixe}-{X}"})


def valider(cle, carte):
    cid, empreinte = carte
    return call("POST", f"/confirmations/{cid}/valider", {"empreinte": empreinte}, cookie=JWT[cle])


def statut_carte(carte):
    with Session(engine) as s:
        return s.get(Confirmation, carte[0]).statut


def nombre(requete, **valeurs):
    with engine.connect() as c:
        return c.execute(text(requete), valeurs).scalar()


def salaries(suffixe):
    return nombre("SELECT count(*) FROM users WHERE matricule = :m", m=f"ZZCF-{suffixe}-{X}")


def csv_entite(code):
    return base64.b64encode(f"code;nom;code_parent;actif\n{code};{code} fictive;;oui\n".encode()).decode()


def entites(code):
    return nombre("SELECT count(*) FROM entite WHERE code = :c", c=code)


def traces_de(depuis, carte):
    return actions(AuditLog, depuis, f"confirmations/{carte[0]}"), actions(AuditAttente, depuis_file, f"confirmations/{carte[0]}")


print("== 1. Journal libre : action et traces ensemble, les traces en dernier ==")
calme()
carte = salarie("libre")
debut = dernier(AuditLog)
statut, recu = valider("rh", carte)
apres = actions(AuditLog, debut)
show("clic : 200, traces de l'ecriture puis confirmation_validee, au journal des la reponse",
     statut == 200 and "confirmation_validee" in apres and apres.index("confirmation_validee") >= 1, (statut, apres))
carte = salarie("refus")
debut, depuis_file = dernier(AuditLog), rang_file()
with validation_refusee("users"):
    statut, _ = valider("rh", carte)
time.sleep(2)
show("erreur a la validation : ni salarie ni confirmation_validee", statut >= 400 and not salaries("refus")
     and "confirmation_validee" not in actions(AuditLog, debut), (statut, actions(AuditLog, debut)))
with validation_refusee("audit_attente"):
    cid = carte[0]
    statut, _ = call("POST", f"/confirmations/{cid}/refuser", {"signaler": False}, cookie=JWT["rh"])
show("erreur apres la mise en file : ni refus ni trace", statut >= 400 and statut_carte(carte) == "en_attente",
     (statut, statut_carte(carte)))

print("== 2. Journal bloque : le clic repond 503 et ne laisse rien ==")
calme()
carte = salarie("bloque")
entite_code = f"ZZCF{X}E"
carte_entite = proposer("info", "POST", "/v1/entites", {"code": entite_code, "nom": "ZZCF entite fictive"})
debut, depuis_file = dernier(AuditLog), rang_file()
with journal_bloque():
    (statut, corps), duree = chrono(lambda: valider("rh", carte))
    show("salarie : 503 journal_occupe en moins de 5 s", statut == 503 and corps.get("code") == "journal_occupe" and duree < 5,
         (statut, duree, corps))
    show("rien d'ecrit, la carte reste a valider", not salaries("bloque") and statut_carte(carte) == "en_attente")
    (statut, _), duree = chrono(lambda: valider("info", carte_entite))
    show("entite (trace ecrite au milieu du clic) : 503 en moins de 5 s", statut == 503 and duree < 5, (statut, duree))
    show("rien d'ecrit pour l'entite", not entites(entite_code) and statut_carte(carte_entite) == "en_attente")
time.sleep(3)
show("aucune trace de ces deux clics, ni au journal ni en file apres versement",
     not [a for a in traces_de(debut, carte)[0] + traces_de(debut, carte_entite)[0] if a == "confirmation_validee"]
     and not [a for a in actions(AuditLog, debut) if a.startswith(("api_entite", "api_users"))], actions(AuditLog, debut))

print("== 3. Apres un 503, la meme carte se valide ; rien n'etait sorti au premier essai ==")
statut, _ = valider("rh", carte)
show("salarie : 200 au second essai, un seul salarie", statut == 200 and salaries("bloque") == 1, statut)
statut, _ = valider("info", carte_entite)
show("entite : 200 au second essai, une seule entite", statut == 200 and entites(entite_code) == 1, statut)
for cible, carte_ in (("salarie", carte), ("entite", carte_entite)):
    show(f"{cible} : une seule confirmation_validee",
         actions(AuditLog, debut, f"confirmations/{carte_[0]}").count("confirmation_validee") == 1)

print("== 4. Import : attente de 10 s ==")
calme()
code_import = f"ZZCF{X}I"
carte = proposer("info", "POST", "/v1/import/entites", {"fichier": csv_entite(code_import), "strict": False})
with journal_bloque():
    (statut, _), duree = chrono(lambda: valider("info", carte))
show("import : 503 apres environ 10 s", statut == 503 and 9 <= duree < 13, (statut, duree))
show("rien d'importe, la carte reste a valider", not entites(code_import) and statut_carte(carte) == "en_attente")
calme()
with ThreadPoolExecutor(max_workers=1) as fil:
    with journal_bloque():
        futur = fil.submit(chrono, lambda: valider("info", carte))
        time.sleep(4)
    (statut, _), duree = futur.result()
show("import : journal libere apres 4 s, le clic aboutit", statut == 200 and entites(code_import) == 1, (statut, duree))

print("== 5. Carte d'un autre compte : meme 404, sans attendre ==")
calme()
carte = salarie("autre")
inconnu = (secrets.token_hex(16), carte[1])
libre = valider("rh2", carte)
with journal_bloque():
    (bloque, duree) = chrono(lambda: valider("rh2", carte))
    autre_inconnu = valider("rh2", inconnu)
show("404 identique, journal bloque ou non, en moins de 3 s", libre == bloque == autre_inconnu and bloque[0] == 404
     and duree < 3, (libre, bloque, duree))

print("== 6. Deux clics simultanes : une seule fois ==")
calme()
entite_code = f"ZZCF{X}D"
carte = proposer("info", "POST", "/v1/entites", {"code": entite_code, "nom": "ZZCF entite double"})
debut = dernier(AuditLog)
with ThreadPoolExecutor(max_workers=2) as fil:
    with journal_bloque():
        futurs = [fil.submit(valider, "info", carte) for _ in range(2)]
        time.sleep(0.7)
    statuts = sorted(f.result()[0] for f in futurs)
show("journal bloque puis libere : un 200, un 409, une entite", statuts == [200, 409] and entites(entite_code) == 1, statuts)
show("une seule confirmation_validee",
     actions(AuditLog, debut, f"confirmations/{carte[0]}").count("confirmation_validee") == 1)
calme()
carte = proposer("info", "POST", "/v1/stockage/test")
debut = dernier(AuditLog)
with ThreadPoolExecutor(max_workers=2) as fil:
    with verrou_tenu(exploitation_actions.VERROU):
        futurs = [fil.submit(valider, "info", carte) for _ in range(2)]
        time.sleep(1)
    statuts = sorted(f.result()[0] for f in futurs)
show("essai externe (seule la ligne de la carte protege) : un 200, un 409", statuts == [200, 409], statuts)
attendre(file_vide)
show("essai : une seule confirmation_validee",
     actions(AuditLog, debut, f"confirmations/{carte[0]}").count("confirmation_validee") == 1)

print("== 7. Journal bloque : ce qui aboutit quand meme, trace en file ==")
calme()
carte_essai = proposer("info", "POST", "/v1/stockage/test")
carte_refus, carte_signal = salarie("non"), proposer("info", "POST", "/v1/entites",
                                                     {"code": f"ZZCF{X}S", "nom": "ZZCF signalee"})
debut, depuis_file = dernier(AuditLog), rang_file()
with journal_bloque():
    (statut, _), duree = chrono(lambda: valider("info", carte_essai))
    show("essai a effet externe : 200, jamais 503", statut == 200 and duree < 3, (statut, duree))
    (statut, _), duree = chrono(lambda: call("POST", f"/confirmations/{carte_refus[0]}/refuser", {"signaler": False},
                                             cookie=JWT["rh"]))
    show("refuser : 200", statut == 200 and duree < 3 and statut_carte(carte_refus) == "refusee", (statut, duree))
    (statut, _), duree = chrono(lambda: call("POST", f"/confirmations/{carte_signal[0]}/refuser", {"signaler": True},
                                             cookie=JWT["info"]))
    show("signaler : 200", statut == 200 and duree < 3, (statut, duree))
    (cid, _), duree = chrono(lambda: salarie("propose"))
    show("proposition de l'assistant : carte creee", duree < 3, duree)
    (statut, corps), duree = chrono(lambda: call("POST", "/delegations", {"token_id": TID["rh"]}, cookie=JWT["rh2"]))
    show("ouvrir une delegation : 503, aucun secret rendu", statut == 503 and duree < 5 and "kdg_" not in str(corps),
         (statut, duree, corps))
    show("aucune delegation creee",
         not nombre("SELECT count(*) FROM api_delegations WHERE account_id = :a", a=COMPTE["rh2"]))
    (statut, _), duree = chrono(lambda: call("POST", f"/delegations/{DEL_ID['rh']}/terminer", cookie=JWT["rh"]))
    show("terminer une delegation : 204", statut == 204 and duree < 3, (statut, duree))
    (statut, _), duree = chrono(lambda: call("POST", "/auth/logout", cookie=JWT["info"]))
    show("deconnexion qui termine une delegation : 204", statut == 204 and duree < 3, (statut, duree))
show("essai : ses traces au journal apres coup", tracees(debut, f"confirmations/{carte_essai[0]}", ["confirmation_validee"]))
show("refus et signalement : traces apres coup",
     tracees(debut, f"confirmations/{carte_refus[0]}", ["confirmation_refusee"])
     and tracees(debut, f"confirmations/{carte_signal[0]}", ["confirmation_signalee"]))
show("proposition : confirmation_creee apres coup", tracees(debut, f"confirmations/{cid}", ["confirmation_creee"]))
show("fins de delegation : traces apres coup, une par delegation",
     attendre(lambda: all(actions(AuditLog, debut, f"delegations/{DEL_ID[c]}") == ["delegation_terminee"] for c in DEL_ID)),
     {c: actions(AuditLog, debut, f"delegations/{DEL_ID[c]}") for c in DEL_ID})

print("== 8. Delegation journal libre, et purge periodique journal bloque ==")
JWT["info"] = connexion(f"sec_ac_info_{X.lower()}", PW)
calme()
debut = dernier(AuditLog)
for cle in ("rh", "info"):
    DEL[cle], DEL_ID[cle] = deleguer(cle)
show("delegation_creee vise la delegation, au journal des la reponse",
     all(actions(AuditLog, debut, f"delegations/{DEL_ID[c]}") == ["delegation_creee"] for c in DEL_ID),
     actions(AuditLog, debut))
with planificateur_en_pause():
    carte = salarie("echue")
    with Session(engine) as s:
        conf = s.get(Confirmation, carte[0])
        conf.expire_le = utcnow() - timedelta(minutes=1)
        s.add(conf)
        s.commit()
    debut = dernier(AuditLog)
    with journal_bloque():
        with Session(engine) as s:
            _, duree = chrono(lambda: confirmations.purger(s))
show("purge : passe sans attendre", duree < 1, duree)
show("confirmation_expiree au journal apres coup", tracees(debut, f"confirmations/{carte[0]}", ["confirmation_expiree"]))

print("== 9. Protections restantes : proposition et fin de delegation, fichiers de charte, import d'acces ==")
JWT["rh"] = connexion(f"sec_ac_rh_{X.lower()}", PW)
JWT["info"] = connexion(f"sec_ac_info_{X.lower()}", PW)
for cle in ("rh", "info"):
    DEL[cle], DEL_ID[cle] = deleguer(cle)


def cartes():
    return nombre("SELECT count(*) FROM confirmations WHERE token_id = :t", t=TID["rh"])


calme()
avant = cartes()
with validation_refusee("audit_attente"):
    statut, _ = call("PUT", f"/v1/users/zzcf-sanstrace-{X}?dry_run=true",
                     {"nom": "FICTIF", "prenom": "ZZCF", "matricule": f"ZZCF-sanstrace-{X}"}, bearer=JETON["rh"],
                     delegation=DEL["rh"])
show("proposition : sans sa trace, aucune carte creee", statut >= 500 and cartes() == avant, (statut, cartes() - avant))


def fin_de_delegation():
    return nombre("SELECT terminee_le FROM api_delegations WHERE id = :i", i=DEL_ID["rh"])


calme()
with validation_refusee("audit_attente"):
    statut, _ = call("POST", f"/delegations/{DEL_ID['rh']}/terminer", cookie=JWT["rh"])
show("fin de delegation demandee : sans sa trace, elle court toujours", statut >= 500 and fin_de_delegation() is None,
     (statut, fin_de_delegation()))

RACINE_CHARTES = os.path.join(get_backend("local").root, "chartes")


def fichiers_de_charte():
    return sorted(os.path.join(d, f) for d, _sous, noms in os.walk(RACINE_CHARTES) for f in noms)


statut, corps = call("POST", "/integrations/tokens",
                     {"nom": f"ZZCF charte {X}", "source": "zzcf", "droits": ["chartes_lecture", "chartes_ecriture"],
                      "portee_globale": True, "jours": 1, "usage": "assistant", "roles_delegants": ["informatique"]},
                     bearer=ADM)
JETON["charte"], TID["charte"] = (corps["jeton"], corps["id"]) if statut == 201 else sys.exit(f"jeton charte : {statut} {corps}")
JWT["charte"] = JWT["info"]
DEL["charte"], DEL_ID["charte"] = deleguer("charte")
calme()
carte = proposer("charte", "POST", "/v1/chartes",
                 {"titre": f"ZZCF Charte {X}", "nom_fichier": "charte.md",
                  "contenu_base64": base64.b64encode(b"# ZZCF charte\n\nTexte fictif.\n").decode()})
avant = fichiers_de_charte()
with journal_bloque():
    statut, _ = valider("charte", carte)
show("depot de charte : 503, aucun fichier laisse au stockage", statut == 503 and fichiers_de_charte() == avant,
     (statut, len(fichiers_de_charte()) - len(avant)))
calme()
statut, _ = valider("charte", carte)
show("depot de charte : journal libre, la charte et ses deux fichiers", statut == 200
     and len(fichiers_de_charte()) == len(avant) + 2, (statut, len(fichiers_de_charte()) - len(avant)))

DEL["info"], DEL_ID["info"] = deleguer("info")   # un compte n'a qu'une delegation a la fois
appli = f"ZZCF Appli {X}"
statut, corps = call("POST", "/applications", {"nom": appli}, bearer=ADM)
statut2, corps2 = call("POST", "/users", {"nom": "FICTIF", "prenom": "ZZCF acces", "matricule": f"ZZCF-acces-{X}",
                                          "statut": "actif"}, bearer=ADM)
show("jeu d'acces pret", (statut, statut2) == (201, 201), (corps, corps2))


def acces():
    return nombre("SELECT count(*) FROM user_applications WHERE user_id = :u", u=corps2["id"])


calme()
carte = proposer("info", "POST", "/v1/import/acces_applicatifs", {"fichier": base64.b64encode(
    f"matricule_utilisateur;application;acces;note\nZZCF-acces-{X};{appli};oui;\n".encode()).decode(), "strict": False})
with ThreadPoolExecutor(max_workers=1) as fil:
    with journal_bloque():
        futur = fil.submit(chrono, lambda: valider("info", carte))
        time.sleep(15)
        repondu = futur.done()
    (statut, _), duree = futur.result()
show("import d'acces : attente bornee, 503, rien d'importe", repondu and statut == 503 and not acces(), (statut, duree, acces()))

print(("OK" if not fails else "KO") + f" : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
