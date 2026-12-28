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

"""Traces des comptes et des jetons dans la transaction de l'action, sur une vraie API et un vrai journal PostgreSQL.

Journal bloque : les actions d administration repondent 503 sans rien ecrire ; un retrait d acces, mot de passe oublie, changement de son mot de passe
et reinitialisation en console reussissent, leur trace en file d'attente. Journal libre : action et trace ensemble. Une erreur a la
validation n'en laisse aucune des deux.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_transaction_check.py

Donnees fictives zz-* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import contextlib
import hashlib
import io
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
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import audit_attente, reset_admin  # noqa: E402
from app.audit import JournalOccupe, audit_scelle  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, ApiToken, AuditAttente, AuditLog, LoginAttempt, PasswordResetToken, utcnow  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
NEUF = "Zz-" + secrets.token_urlsafe(16) + "-Bb2"
X = secrets.token_hex(3)
SCELLEES = ("compte_cree", "compte_modifie", "mot_de_passe_reinitialise", "compte_lie_sso", "compte_delie_sso",
            "mot_de_passe_reinitialise_par_lien", "jeton_api_cree", "jeton_api_revoque", "jeton_api_mode_modifie",
            "jeton_api_reseau_restreint", "jeton_api_usage_modifie", "portail_compte_cree")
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


def chrono(appel):
    debut = time.monotonic()
    resultat = appel()
    return resultat, round(time.monotonic() - debut, 2)


def compte(nom):
    with Session(engine) as s:
        return s.exec(select(Account).where(Account.username == nom)).first()


def etat_compte(nom):
    a = compte(nom)
    return (a.actif, a.role, a.hashed_password, a.token_epoch, a.sso_upn) if a else None


def jeton(nom):
    with Session(engine) as s:
        t = s.exec(select(ApiToken).where(ApiToken.nom == nom)).first()
    return (t.actif, t.mode_strict, t.hebergement, t.confirmation_requise) if t else None


def modifier(nom, **champs):
    with Session(engine) as s:
        a = s.exec(select(Account).where(Account.username == nom)).one()
        for champ, valeur in champs.items():
            setattr(a, champ, valeur)
        s.add(a)
        s.commit()


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def traces(modele, depuis, actions):
    with Session(engine) as s:
        return list(s.exec(select(modele).where(modele.id > depuis, col(modele.action).in_(actions)).order_by(col(modele.id))))


def file_vide():
    with Session(engine) as s:
        return s.exec(select(AuditAttente.id).where(col(AuditAttente.alteree).is_(False)).limit(1)).first() is None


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


def console(nom):
    sortie = io.StringIO()
    with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
        try:
            code = reset_admin.main([nom])
        except Exception as exc:  # noqa: BLE001
            code = type(exc).__name__
    return code, sortie.getvalue()


def remise_a_zero():
    with Session(engine) as s:
        s.exec(delete(LoginAttempt))
        s.commit()


def connexion(nom, mdp):
    statut, corps = j("POST", "/auth/login", {"username": nom, "password": mdp})
    return corps.get("access_token") if statut == 200 else None


remise_a_zero()
ADM = connexion(ADMIN, ADMIN_PW) or sys.exit("Connexion admin impossible")


def creer_compte(nom, role="rh", **extra):
    statut, corps = j("POST", "/auth/accounts", {"username": nom, "role": role, "password": PW, **extra}, ADM)
    return corps["id"] if statut == 201 else sys.exit(f"creation de {nom} : {statut} {corps}")


def creer_jeton(nom, **extra):
    statut, corps = j("POST", "/integrations/tokens",
                      {"nom": nom, "droits": ["assets_lecture"], "portee_globale": True, **extra}, ADM)
    return corps["id"] if statut == 201 else sys.exit(f"creation du jeton {nom} : {statut} {corps}")


def salarie(suffixe, email=None):
    statut, corps = j("POST", "/users", {"nom": "ZZ", "prenom": "Test", "matricule": f"ZZ-TEST-{suffixe}-{X}", "email": email,
                                         "statut": "actif"}, ADM)
    return corps["id"] if statut == 201 else sys.exit(f"salarie {suffixe} : {statut} {corps}")


def compte_portail(uid):
    statut, corps = j("POST", f"/users/{uid}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
    return corps["account_id"] if statut == 201 else sys.exit(f"compte portail : {statut} {corps}")


print("== Preparation ==")
noms = {r: f"zz-{r}-{X}" for r in ("modif", "mdp", "lier", "delier", "lecteur", "secours", "console")}
ids = {r: creer_compte(n, "lecture" if r == "lecteur" else "rh") for r, n in noms.items() if r != "secours"}
ids["secours"] = creer_compte(noms["secours"], "informatique")
j("PUT", f"/auth/accounts/{ids['secours']}", {"secours": True}, ADM)
modifier(noms["delier"], sso_upn=f"zz-delie-{X}@exemple.test")
modifier(noms["secours"], must_change_password=True)
JETONS = {r: creer_jeton(f"zz-{r}-{X}") for r in ("revoque", "mode", "reseau", "usage")}
FICHE = salarie("LIEN", f"zz-lien-{X}@exemple.test")
PORTAIL = compte_portail(FICHE)
with Session(engine) as s:
    nom_portail = s.get(Account, PORTAIL).username
modifier(nom_portail, must_change_password=False)
LIEN = secrets.token_urlsafe(32)
with Session(engine) as s:
    s.add(PasswordResetToken(account_id=PORTAIL, token_hash=hashlib.sha256(LIEN.encode()).hexdigest(),
                             expire_le=utcnow() + timedelta(minutes=30)))
    s.commit()
SEUL, LOT1, LOT2 = salarie("SEUL"), salarie("LOT1"), salarie("LOT2")
LECTEUR = connexion(noms["lecteur"], PW)
remise_a_zero()
show("jeu d'essai pret", bool(LECTEUR))


def lien_disponible():
    with Session(engine) as s:
        return s.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == PORTAIL)).first() is not None


def comptes_des(*fiches):
    with Session(engine) as s:
        return s.exec(select(func.count()).select_from(Account).where(col(Account.user_id).in_(fiches))).one()


# (action, methode, chemin, corps, etat a ne pas changer si la trace ne peut pas etre ecrite)
def routes():
    return [
        ("compte_cree", "POST", "/auth/accounts", {"username": f"zz-nouveau-{X}", "role": "rh"},
         lambda: etat_compte(f"zz-nouveau-{X}")),
        ("compte_modifie", "PUT", f"/auth/accounts/{ids['modif']}", {"actif": False, "nom_affiche": "ZZ Mixte"},
         lambda: etat_compte(noms["modif"])),
        ("mot_de_passe_reinitialise", "POST", f"/auth/accounts/{ids['mdp']}/reset-password", None, lambda: etat_compte(noms["mdp"])),
        ("compte_lie_sso", "POST", f"/auth/accounts/{ids['lier']}/lier-sso", {"upn": f"zz-lie-{X}@exemple.test"},
         lambda: etat_compte(noms["lier"])),
        ("compte_delie_sso", "POST", f"/auth/accounts/{ids['delier']}/delier-sso", None, lambda: etat_compte(noms["delier"])),
        ("jeton_api_cree", "POST", "/integrations/tokens",
         {"nom": f"zz-nouveau-{X}", "droits": ["assets_lecture"], "portee_globale": True}, lambda: jeton(f"zz-nouveau-{X}")),
        ("jeton_api_mode_modifie", "PUT", f"/integrations/tokens/{JETONS['mode']}/mode", {"mode_strict": False},
         lambda: jeton(f"zz-mode-{X}")),
        ("jeton_api_reseau_restreint", "PUT", f"/integrations/tokens/{JETONS['reseau']}/hebergement",
         {"hebergement": "local", "ips_autorisees": ["192.0.2.0/28"]}, lambda: jeton(f"zz-reseau-{X}")),
        ("jeton_api_usage_modifie", "PUT", f"/integrations/tokens/{JETONS['usage']}/usage",
         {"usage": "assistant", "roles_delegants": ["informatique"]}, lambda: jeton(f"zz-usage-{X}")),
        ("portail_compte_cree", "POST", f"/users/{SEUL}/compte-demandeur", {"mode": "mot_de_passe"}, lambda: comptes_des(SEUL)),
        ("portail_compte_cree", "POST", "/users/comptes-demandeurs-lot", {"ids": [LOT1, LOT2]}, lambda: comptes_des(LOT1, LOT2)),
        ("mot_de_passe_reinitialise_par_lien", "POST", "/auth/reset", {"token": LIEN, "new_password": NEUF},
         lambda: (etat_compte(nom_portail), lien_disponible())),
    ]


print("== 1. Journal bloque : 503 en moins de 5 s, rien d'ecrit ==")
depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
codes = []
with journal_bloque():
    for action, methode, chemin, corps, etat in routes():
        avant = etat()
        (statut, reponse), duree = chrono(lambda: j(methode, chemin, corps, ADM))
        codes.append(reponse.get("code"))
        show(f"{action} : 503 en moins de 5 s, rien d'ecrit",
             statut == 503 and duree < 5 and etat() == avant and not set(reponse) & {"jeton", "mot_de_passe_provisoire", "crees"},
             (statut, duree, etat() == avant))
    refus = [chrono(lambda m=m, c=c, b=b: j(m, c, b, LECTEUR)) for a, m, c, b, _ in routes() if not c.startswith("/auth/reset")]
    show("chaque refus porte le code journal_occupe", all(c == "journal_occupe" for c in codes), codes)
    show("sans droit : 403 comme d'habitude, sans attendre le journal",
         all(r[0][0] == 403 and r[1] < 2 for r in refus), [(r[0][0], r[1]) for r in refus])
    show("aucune trace propre : ni au journal ni en file",
         not traces(AuditLog, depart, SCELLEES) and not traces(AuditAttente, file_depart, SCELLEES),
         [t.action for t in traces(AuditAttente, file_depart, SCELLEES)])

print("== 1 bis. Le geste refuse garde ses lignes jusqu'apres la note du refus ==")


def ligne_libre(account_id):
    with engine.connect() as c:
        try:
            c.execute(text("SELECT 1 FROM accounts WHERE id = :i FOR UPDATE NOWAIT"), {"i": account_id})
        except DBAPIError:
            return False
    return True


releve, noter = [], audit_attente.noter_refus


def noter_et_relever(exc):
    releve.append("libre" if ligne_libre(ids["mdp"]) else "verrouillee")
    noter(exc)


with journal_bloque(), Session(engine) as s:
    s.exec(select(Account).where(Account.id == ids["mdp"]).with_for_update()).one()
    audit_attente.noter_refus = noter_et_relever
    try:
        audit_scelle(s, "zz-test", "zz_action")
    except JournalOccupe:
        releve.append("503")
    finally:
        audit_attente.noter_refus = noter
show("a la note du refus, les suivants attendent encore la ligne", releve == ["verrouillee", "503"], releve)

print("== 2. Journal libre : action et trace ensemble (le lien refuse avant reste utilisable) ==")
remise_a_zero()
for action, methode, chemin, corps, etat in routes():
    avant, depart, file_depart = etat(), dernier(AuditLog), dernier(AuditAttente)
    statut, reponse = j(methode, chemin, corps, ADM)
    ecrites = traces(AuditLog, depart, (action,))   # des la reponse, sans attendre un versement
    show(f"{action} : faite et tracee au journal des la reponse",
         statut in (200, 201) and etat() != avant and len(ecrites) == (2 if "lot" in chemin else 1)
         and not traces(AuditAttente, file_depart, (action,)), (statut, len(ecrites)))

print("== 3. Journal bloque : ces trois gestes reussissent, leur trace suit a sa date ==")
remise_a_zero()
attendre(lambda: not traces(AuditAttente, 0, ("reset_demande", "reset_demande_ignoree", "mot_de_passe_change")))
jeton_secours = None
depart = dernier(AuditLog)
with journal_bloque():
    debut = utcnow()
    jeton_secours, duree_connexion = chrono(lambda: connexion(noms["secours"], PW))
    (statut_mdp, corps_mdp), duree_mdp = chrono(
        lambda: j("POST", "/auth/change-password", {"old_password": PW, "new_password": NEUF}, jeton_secours))
    show("compte de secours a mot de passe provisoire : il entre", bool(jeton_secours) and duree_connexion < 3, duree_connexion)
    show("il change son mot de passe en moins de 1 s", statut_mdp == 200 and duree_mdp < 1, (statut_mdp, duree_mdp))
    show("et il travaille", j("GET", "/auth/accounts", token=(corps_mdp or {}).get("access_token"))[0] == 200)
    inconnu, duree_inconnu = chrono(lambda: j("POST", "/auth/forgot", {"identifiant": f"zz-personne-{X}"}))
    connu, duree_connu = chrono(lambda: j("POST", "/auth/forgot", {"identifiant": nom_portail}))
    show("mot de passe oublie : meme code et meme texte, en moins de 1 s",
         inconnu == connu and inconnu[0] == 202 and max(duree_inconnu, duree_connu) < 1, (inconnu[0], duree_inconnu, duree_connu))
    (code, sortie), duree_console = chrono(lambda: console(noms["console"]))
    show("reinitialisation en console en moins de 1 s", code == 0 and duree_console < 1, (code, duree_console))
    en_file = [t.action for t in traces(AuditAttente, 0, ("mot_de_passe_change", "reset_demande", "reset_demande_ignoree",
                                                          "mot_de_passe_reinitialise_console"))]
    show("une ligne en file pour chaque geste, compte existant ou non",
         sorted(en_file) == ["mot_de_passe_change", "mot_de_passe_reinitialise_console", "reset_demande_ignoree",
                             "reset_demande_ignoree"], en_file)
    fin = utcnow()
TROIS = ("mot_de_passe_change", "reset_demande_ignoree", "mot_de_passe_reinitialise_console")
attendre(lambda: len(traces(AuditLog, depart, TROIS)) >= 4)
versees = traces(AuditLog, depart, TROIS)
show("au journal ensuite, une fois chacune, a leur date", len(versees) == 4 and all(debut <= t.ts <= fin for t in versees),
     [t.action for t in versees])

print("== 3 bis. Journal bloque : retirer un acces aboutit toujours ; tout geste mixte ou qui redonne un acces est refuse ==")
remise_a_zero()
retire = creer_compte(f"zz-retire-{X}", "rh")
jeton_retire = creer_jeton(f"zz-retire-{X}")
attendre(lambda: not traces(AuditAttente, 0, ("compte_modifie", "jeton_api_revoque")))
depart = dernier(AuditLog)
with journal_bloque():
    debut = utcnow()
    (statut_jeton, _), duree_jeton = chrono(lambda: j("POST", f"/integrations/tokens/{jeton_retire}/revoquer", None, ADM))
    (statut_compte, _), duree_compte = chrono(lambda: j("PUT", f"/auth/accounts/{retire}", {"actif": False}, ADM))
    show("jeton revoque, journal bloque", statut_jeton == 200 and duree_jeton < 3 and not jeton(f"zz-retire-{X}")[0],
         (statut_jeton, duree_jeton))
    show("compte desactive (seule modification), journal bloque",
         statut_compte == 200 and duree_compte < 3 and not etat_compte(f"zz-retire-{X}")[0], (statut_compte, duree_compte))
    en_file = sorted(t.action for t in traces(AuditAttente, 0, ("compte_modifie", "jeton_api_revoque")))
    show("leurs deux traces sont en file", en_file == ["compte_modifie", "jeton_api_revoque"], en_file)
    fin = utcnow()
    reactive = j("PUT", f"/auth/accounts/{retire}", {"actif": True}, ADM)[0]
    show("reactivation refusee : 503, compte toujours desactive",
         reactive == 503 and not etat_compte(f"zz-retire-{X}")[0], reactive)
attendre(lambda: len(traces(AuditLog, depart, ("compte_modifie", "jeton_api_revoque"))) >= 2)
versees = traces(AuditLog, depart, ("compte_modifie", "jeton_api_revoque"))
show("au journal ensuite, une fois chacune, a leur date", len(versees) == 2 and all(debut <= t.ts <= fin for t in versees),
     [(t.action, t.detail) for t in versees])

print("== 3 ter. Douze gestes en meme temps, journal bloque : les comptes ne restent pas pris ==")
remise_a_zero()
# Apres le 503 de 3 bis, le passage direct reste ouvert 5 s : attendre sa fermeture et le vidage complet de la file avant la
# preparation evite que creer_compte tourne avec lock_timeout=100 ms pendant que audit_attente verse en arriere-plan.
time.sleep(6)   # passage direct referme
attendre(file_vide)
douze = [creer_compte(f"zz-douze-{i}-{X}", "rh") for i in range(12)]
with journal_bloque():
    with ThreadPoolExecutor(13) as fils:
        debut = time.monotonic()
        gestes = [fils.submit(chrono, lambda c=c: j("PUT", f"/auth/accounts/{c}", {"nom_affiche": "ZZ Douze"}, ADM)) for c in douze]
        time.sleep(0.3)
        entree = fils.submit(chrono, lambda: connexion(ADMIN, ADMIN_PW))
        reponses = [g.result() for g in gestes]
        duree_gestes = round(time.monotonic() - debut, 2)
        jeton_admin, duree_admin = entree.result()
show("12 refus, tous finis en 5 s au plus", {r[0][0] for r in reponses} == {503} and duree_gestes <= 5,
     (duree_gestes, sorted(r[1] for r in reponses)))
# 4 s et non 3 : mesuree entre 2,87 et 2,93 s, la connexion passait le seuil sur une machine chargee (faux rouge en CI).
# Une seconde attente de 2 s des gestes, sans le point de sauvegarde d'audit_scelle, la porterait au-dela de 4 s.
show("connexion d'admin pendant ces gestes en 4 s au plus", bool(jeton_admin) and duree_admin <= 4, duree_admin)

print("== 4. Erreur a la validation, apres l'ecriture en file : ni action ni trace ==")
remise_a_zero()
jeton_secours = connexion(noms["secours"], NEUF)
attendre(lambda: not traces(AuditAttente, 0, TROIS))
depart, file_depart = dernier(AuditLog), dernier(AuditAttente)
avant = (etat_compte(noms["secours"]), etat_compte(noms["console"]))
with validation_refusee("audit_attente"):
    statut_mdp = j("POST", "/auth/change-password", {"old_password": NEUF, "new_password": PW}, jeton_secours)[0]
    oublie = j("POST", "/auth/forgot", {"identifiant": f"zz-personne-{X}"})[0]
    code, sortie = console(noms["console"])
show("changement, mot de passe oublie et console : en erreur", statut_mdp == 500 and oublie == 500 and code != 0,
     (statut_mdp, oublie, code))
show("aucun mot de passe change ni affiche",
     (etat_compte(noms["secours"]), etat_compte(noms["console"])) == avant and "provisoire" not in sortie)
show("aucune trace : ni au journal ni en file",
     not traces(AuditLog, depart, TROIS) and not traces(AuditAttente, file_depart, TROIS))
retire = creer_compte(f"zz-garde-{X}", "rh")
jeton_garde = creer_jeton(f"zz-garde-{X}")
with validation_refusee("audit_attente"):
    statuts = (j("POST", f"/integrations/tokens/{jeton_garde}/revoquer", None, ADM)[0],
               j("PUT", f"/auth/accounts/{retire}", {"actif": False}, ADM)[0])
show("retraits refuses a la validation : jeton et compte inchanges",
     statuts == (500, 500) and jeton(f"zz-garde-{X}")[0] and etat_compte(f"zz-garde-{X}")[0], statuts)
avant = etat_compte(f"zz-apres-{X}")
with validation_refusee("audit_log"):
    statut = j("POST", "/auth/accounts", {"username": f"zz-apres-{X}", "role": "rh"}, ADM)[0]
show("trace scellee refusee a la validation : ni compte ni trace", statut == 500 and avant is None
     and etat_compte(f"zz-apres-{X}") is None, statut)

print("== 5. Ecritures en meme temps : aucun interblocage ==")
remise_a_zero()


def rangees_en_file():
    with Session(engine) as s:
        return s.exec(text("SELECT pg_sequence_last_value(pg_get_serial_sequence('audit_attente', 'id'))")).one()[0]


def passage_direct_referme():
    """Vu de l'exterieur : une ecriture ne range plus sa trace generale en file."""
    avant = rangees_en_file()
    j("PUT", f"/auth/accounts/{ids['mdp']}", {"nom_affiche": "ZZ sonde " + secrets.token_hex(2)}, ADM)
    return rangees_en_file() == avant


show("aucun refus recent : l'API ecrit de nouveau au journal", attendre(passage_direct_referme))
cibles = [(creer_compte(f"zz-croise-{i}-{X}", "rh"), creer_jeton(f"zz-croise-{i}-{X}"), salarie(f"CR{i}")) for i in range(12)]


def croiser(i):
    cid, tid, uid = cibles[i]
    return [j("PUT", f"/auth/accounts/{cid}", {"actif": False}, ADM)[0],
            j("POST", f"/auth/accounts/{cid}/reset-password", None, ADM)[0],
            j("POST", f"/integrations/tokens/{tid}/revoquer", None, ADM)[0],
            j("POST", f"/users/{uid}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)[0],
            j("POST", "/auth/forgot", {"identifiant": f"zz-croise-{i}-{X}"})[0]]


depart = dernier(AuditLog)
with ThreadPoolExecutor(12) as fils:
    statuts = [s for liste in fils.map(croiser, range(12)) for s in liste]
show("12 fils de 5 ecritures : toutes reussies (429 admis pour l'oubli, plafonne par adresse)",
     set(statuts) <= {200, 201, 202, 429}, sorted(set(statuts)))
show("chaine du journal intacte", j("GET", "/audit/integrite", token=ADM)[1].get("statut") == "ok")
with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
