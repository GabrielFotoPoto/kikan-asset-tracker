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

"""Un seul lancement de revue des acces a la fois (ecran et clic /v1), sur la pile de test isolee (PostgreSQL).

1. Entre processus : verrou tenu par ce script -> l'ecran (POST /revues) et le clic /v1 (POST /confirmations/{id}/valider)
   repondent 409 sans attendre, sans creer de revue ni laisser de trace orpheline. Une fois le verrou rendu, l'ecran cree
   une revue (201) puis un second appel recoit le 409 metier ("revue deja en cours").
2. Concurrence reelle entre fils / processus :
   - deux lancements ecran simultanes (Barrier) : une seule revue, le second recoit 409 sans attendre ;
   - ecran et clic /v1 simultanes (dans les deux ordres) : une seule revue, le perdant recoit 409 sans attendre et sans trace
     orpheline si /v1 perd.
3. Echec en cours de lancement : exception dans acces_a_revoir -> verrou rendu, 0 verrou consultatif restant dans pg_locks,
   lancement suivant possible.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

from fastapi import HTTPException
from sqlalchemy import delete, func, text
from sqlmodel import Session, select

from app import confirmations, depot_verrou, revue_acces
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, AuditLog, Confirmation,
                        Entite, RevueAcces, RevueLigne, User, UserApplication)
from app.revues_rgpd_actions_regles import DROIT_REVUES

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZRLU" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
DOMAINE = MARQUEUR.lower() + ".exemple.test"
NOM_COMPTE = "test_" + MARQUEUR.lower() + "_informatique"
echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {detail}" if detail and not condition else ""))


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    data = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=60)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        contenu = reponse.read()
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu


def connexion(nom, mot_de_passe):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    return corps["access_token"]


def max_audit():
    with Session(engine) as session:
        return session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()


def traces_depuis(debut, *actions):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action.in_(actions))).all()


def revues_du_test():
    with Session(engine) as session:
        return session.exec(select(RevueAcces).where(RevueAcces.cree_par == NOM_COMPTE)).all()


def purger_revues_du_test():
    with Session(engine) as session:
        revues = select(RevueAcces.id).where(RevueAcces.cree_par == NOM_COMPTE)
        session.execute(delete(RevueLigne).where(RevueLigne.revue_id.in_(revues)))
        session.execute(delete(RevueAcces).where(RevueAcces.id.in_(revues)))
        session.commit()


def setup_donnees(admin):
    with Session(engine) as session:
        entite = Entite(code=MARQUEUR + "E", nom=MARQUEUR + " Entite")
        session.add(entite)
        session.flush()
        salarie = User(nom=MARQUEUR, prenom="Prenomfictif", matricule=MARQUEUR + "M", entite_id=entite.id, email="u@" + DOMAINE)
        appli = Application(nom=MARQUEUR + " App")
        session.add_all([salarie, appli])
        session.flush()
        session.add(UserApplication(user_id=salarie.id, application_id=appli.id))
        session.commit()
        ids = {"entite": entite.id, "salarie": salarie.id, "application": appli.id}

    statut, _ = appel("POST", "/auth/accounts", {"username": NOM_COMPTE, "password": SECRET_TEST, "role": "informatique"},
                      cookie=admin)
    assert statut == 201, f"Creation compte refusee ({statut})"
    cookie_it = connexion(NOM_COMPTE, SECRET_TEST)
    statut, tok = appel("POST", "/integrations/tokens",
                        {"nom": MARQUEUR + " Assistant", "droits": [DROIT_REVUES], "usage": "assistant",
                         "roles_delegants": ["informatique"], "portee_globale": True, "jours": 1},
                        cookie=admin)
    assert statut == 201, f"Creation jeton refusee ({statut})"
    statut, dele = appel("POST", "/delegations", {"token_id": tok["id"]}, cookie=cookie_it)
    assert statut == 201, f"Creation delegation refusee ({statut})"
    return ids, cookie_it, {"jeton": tok["jeton"], "delegation": dele["delegation"]}


def nettoyage():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username == NOM_COMPTE)
        revues = select(RevueAcces.id).where(RevueAcces.cree_par == NOM_COMPTE)
        salaries = select(User.id).where(User.nom == MARQUEUR)
        for requete in (
            delete(Confirmation).where(Confirmation.account_id.in_(comptes)),
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(RevueLigne).where(RevueLigne.revue_id.in_(revues)),
            delete(RevueAcces).where(RevueAcces.id.in_(revues)),
            delete(UserApplication).where(UserApplication.user_id.in_(salaries)),
            delete(User).where(User.id.in_(salaries)),
            delete(Application).where(Application.nom.startswith(MARQUEUR)),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()


def simuler_revue(ids, auth_v1):
    statut, sim = appel("POST", "/v1/revues?dry_run=true", {"entite_ids": [ids["entite"]]}, **auth_v1)
    assert statut == 200, f"Simulation /v1/revues refusee ({statut}: {sim})"
    return sim["confirmation"]["id"]


def verifier_entre_processus(ids, cookie_it, auth_v1):
    debut = max_audit()
    with depot_verrou.revue_lancement_unique() as seul:
        verifier("ce script obtient le verrou de lancement de revue", seul)
        conf_id = simuler_revue(ids, auth_v1)
        statut_carte, carte = appel("GET", "/confirmations/" + conf_id, cookie=cookie_it)
        verifier("simulation /v1 possible pendant un lancement (seul le clic verrouille)", statut_carte == 200)

        t0 = time.monotonic()
        statut_ui, corps_ui = appel("POST", "/revues",
                                    {"titre": MARQUEUR + " Ecran verrou", "entite_ids": [ids["entite"]]},
                                    cookie=cookie_it)
        dt_ui = time.monotonic() - t0
        verifier("ecran pendant verrou autre processus -> 409 neutre sans attendre",
                 statut_ui == 409 and corps_ui.get("detail") == depot_verrou.REVUE_LANCEMENT_EN_COURS and dt_ui < 5,
                 f"statut={statut_ui} dt={dt_ui:.2f} corps={corps_ui}")

        t0 = time.monotonic()
        statut_v1, corps_v1 = appel("POST", f"/confirmations/{conf_id}/valider",
                                    {"empreinte": carte["empreinte"]}, cookie=cookie_it)
        dt_v1 = time.monotonic() - t0
        _, relu = appel("GET", "/v1/confirmations/" + conf_id, **auth_v1)
        verifier("clic /v1 pendant verrou autre processus -> 409 situation_modifiee sans attendre",
                 statut_v1 == 409 and relu.get("statut") == "annulee" and relu.get("motif") == "situation_modifiee" and dt_v1 < 5,
                 f"statut={statut_v1} dt={dt_v1:.2f} relu={relu}")
        verifier("aucune revue creee ni trace orpheline pendant le verrou",
                 len(revues_du_test()) == 0
                 and not traces_depuis(debut, "revue_lancee", "api_revue_creation", "confirmation_validee"))

    statut_ok, corps_ok = appel("POST", "/revues", {"titre": MARQUEUR + " Libre", "entite_ids": [ids["entite"]]},
                                cookie=cookie_it)
    verifier("verrou rendu -> l'ecran lance la revue (201)", statut_ok == 201 and len(revues_du_test()) == 1,
             f"statut={statut_ok} corps={corps_ok}")

    statut_bis, corps_bis = appel("POST", "/revues", {"titre": MARQUEUR + " Bis", "entite_ids": [ids["entite"]]},
                                  cookie=cookie_it)
    verifier("regle metier conservee -> seconde revue refusee (409 revue deja en cours)",
             statut_bis == 409 and "Une revue est d\u00e9j\u00e0 en cours" in (corps_bis.get("detail") or ""),
             f"statut={statut_bis} corps={corps_bis}")
    purger_revues_du_test()


def verifier_concurrence_reelle(ids, cookie_it, auth_v1):
    origine = revue_acces.acces_a_revoir
    with Session(engine) as s:
        account = s.exec(select(Account).where(Account.username == NOM_COMPTE)).one()

    # Cas A : deux lancements ecran simultanes
    depart = threading.Barrier(2)
    resultats = []

    def acces_lent_ecran(session, entite_ids, application_ids):
        time.sleep(0.35)
        return origine(session, entite_ids, application_ids)

    def lancer_ecran(indice):
        depart.wait()
        t0 = time.monotonic()
        with Session(engine) as s:
            try:
                rev = revue_acces.creer(s, account, f"{MARQUEUR} Ecran {indice}", None, [ids["entite"]], [])
                resultats.append(("ok", rev.id, time.monotonic() - t0))
            except HTTPException as exc:
                resultats.append(("http", exc.status_code, exc.detail, time.monotonic() - t0))

    debut = max_audit()
    try:
        revue_acces.acces_a_revoir = acces_lent_ecran
        fils = [threading.Thread(target=lancer_ecran, args=(i,)) for i in (1, 2)]
        for f in fils:
            f.start()
        for f in fils:
            f.join(timeout=15)
    finally:
        revue_acces.acces_a_revoir = origine

    ok_ecran = [r for r in resultats if r[0] == "ok"]
    refus_ecran = [r for r in resultats if r[0] == "http"]
    verifier("deux lancements ecran simultanes : exactement une revue creee",
             len(ok_ecran) == 1 and len(refus_ecran) == 1 and len(revues_du_test()) == 1,
             f"resultats={resultats}")
    verifier("le second lancement ecran recoit 409 sans attendre la fin du premier",
             len(refus_ecran) == 1 and refus_ecran[0][1] == 409
             and refus_ecran[0][2] == depot_verrou.REVUE_LANCEMENT_EN_COURS and refus_ecran[0][3] < 0.25,
             f"refus={refus_ecran}")
    verifier("une seule trace revue_lancee apres course ecran+ecran", len(traces_depuis(debut, "revue_lancee")) == 1)
    purger_revues_du_test()

    # Cas B1 : clic /v1 en cours (sous verrou jusqu'au commit) + requete ecran HTTP concurrente
    conf_id = simuler_revue(ids, auth_v1)
    with Session(engine) as s:
        conf = s.get(Confirmation, conf_id)
        jti_conf, emp_conf = conf.jti, conf.empreinte
    dedans = threading.Event()
    res_v1 = {}

    def acces_lent_v1(session, entite_ids, application_ids):
        dedans.set()
        time.sleep(0.4)
        return origine(session, entite_ids, application_ids)

    def valider_v1_fil():
        with Session(engine) as s:
            acc = s.exec(select(Account).where(Account.username == NOM_COMPTE)).one()
            clic = confirmations.Clic(account=acc, jti=jti_conf, empreinte=emp_conf, ip="127.0.0.1")
            res_v1["rep"] = confirmations.valider(s, conf_id, clic)

    debut = max_audit()
    try:
        revue_acces.acces_a_revoir = acces_lent_v1
        t_v1 = threading.Thread(target=valider_v1_fil)
        t_v1.start()
        verifier("clic /v1 prend le verrou avant ecriture", dedans.wait(timeout=10))
        t0 = time.monotonic()
        st_ui, corps_ui = appel("POST", "/revues", {"titre": MARQUEUR + " Course B1", "entite_ids": [ids["entite"]]},
                                cookie=cookie_it)
        dt_ui = time.monotonic() - t0
        t_v1.join(timeout=15)
    finally:
        revue_acces.acces_a_revoir = origine

    verifier("course /v1 + ecran : /v1 cree la revue, ecran recoit 409 sans attendre avant commit /v1",
             res_v1.get("rep", {}).get("statut") == "validee" and st_ui == 409
             and corps_ui.get("detail") == depot_verrou.REVUE_LANCEMENT_EN_COURS and dt_ui < 0.3
             and len(revues_du_test()) == 1,
             f"v1={res_v1} st_ui={st_ui} dt={dt_ui:.2f} corps={corps_ui}")
    verifier("course /v1 + ecran : traces coherentes (une revue_lancee, une confirmation_validee)",
             len(traces_depuis(debut, "revue_lancee")) == 1
             and len(traces_depuis(debut, "confirmation_validee")) == 1)
    purger_revues_du_test()

    # Cas B2 : lancement ecran en cours + clic /v1 HTTP concurrent
    conf_id2 = simuler_revue(ids, auth_v1)
    _, carte2 = appel("GET", "/confirmations/" + conf_id2, cookie=cookie_it)
    dedans2 = threading.Event()
    res_ecran2 = {}

    def acces_lent_ecran2(session, entite_ids, application_ids):
        dedans2.set()
        time.sleep(0.4)
        return origine(session, entite_ids, application_ids)

    def creer_ecran_fil():
        with Session(engine) as s:
            acc = s.exec(select(Account).where(Account.username == NOM_COMPTE)).one()
            rev = revue_acces.creer(s, acc, MARQUEUR + " Course B2", None, [ids["entite"]], [])
            res_ecran2["id"] = rev.id

    debut = max_audit()
    try:
        revue_acces.acces_a_revoir = acces_lent_ecran2
        t_ec = threading.Thread(target=creer_ecran_fil)
        t_ec.start()
        verifier("ecran prend le verrou avant commit", dedans2.wait(timeout=10))
        t0 = time.monotonic()
        st_v1_bis, _ = appel("POST", f"/confirmations/{conf_id2}/valider",
                             {"empreinte": carte2["empreinte"]}, cookie=cookie_it)
        dt_v1_bis = time.monotonic() - t0
        t_ec.join(timeout=15)
    finally:
        revue_acces.acces_a_revoir = origine

    _, relu2 = appel("GET", "/v1/confirmations/" + conf_id2, **auth_v1)
    verifier("course ecran + /v1 : ecran cree la revue, clic /v1 recoit 409 situation_modifiee sans attendre",
             "id" in res_ecran2 and st_v1_bis == 409 and relu2.get("statut") == "annulee"
             and relu2.get("motif") == "situation_modifiee" and dt_v1_bis < 0.3 and len(revues_du_test()) == 1,
             f"ecran={res_ecran2} st_v1={st_v1_bis} dt={dt_v1_bis:.2f} relu={relu2}")
    verifier("course ecran + /v1 : aucune trace orpheline cote /v1",
             len(traces_depuis(debut, "revue_lancee")) == 1
             and not traces_depuis(debut, "api_revue_creation", "confirmation_validee"))
    purger_revues_du_test()


def verifier_rendu_sur_erreur(ids):
    origine = revue_acces.acces_a_revoir
    with Session(engine) as s:
        account = s.exec(select(Account).where(Account.username == NOM_COMPTE)).one()

    def acces_en_panne(*_a, **_k):
        raise RuntimeError("panne fictive lancement revue")

    try:
        revue_acces.acces_a_revoir = acces_en_panne
        exception_levee = False
        try:
            with Session(engine) as s:
                revue_acces.creer(s, account, MARQUEUR + " Panne", None, [ids["entite"]], [])
        except RuntimeError:
            exception_levee = True
    finally:
        revue_acces.acces_a_revoir = origine

    verifier("exception pendant le lancement propagee", exception_levee)
    with depot_verrou.revue_lancement_unique() as seul:
        verifier("verrou rendu apres exception", seul)
    with depot_verrou._engine_verrou.connect() as conn:
        restants = conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = :cle"),
                                {"cle": depot_verrou.VERROU_LANCEMENT_REVUE}).scalar()
    verifier("aucune session PostgreSQL ne garde le verrou de lancement", restants == 0)

    with Session(engine) as s:
        rev = revue_acces.creer(s, account, MARQUEUR + " Apres panne", None, [ids["entite"]], [])
        verifier("lancement suivant reussit apres erreur", rev.id is not None and len(revues_du_test()) == 1)
    purger_revues_du_test()


def main():
    try:
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        ids, cookie_it, auth_v1 = setup_donnees(admin)
        verifier_entre_processus(ids, cookie_it, auth_v1)
        verifier_concurrence_reelle(ids, cookie_it, auth_v1)
        verifier_rendu_sur_erreur(ids)
    finally:
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
