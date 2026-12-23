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

"""Controle HTTP des ecritures /v1 des revues d'acces et du RGPD (lot 1f, partie 3), sur la pile de test isolee.

Types de jeton et roles, portee limitee, simulation sans ecriture, carte puis clic, changement concurrent (409 sans trace
orpheline), rejeu, minimisation, traces, et preuve qu'aucune route exclue (purges, quarantaine, GED, cloture, retraits,
decisions) n'est atteignable. Donnees fictives, nettoyees a la fin ; reglages remis a leur valeur.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app import appsettings, purge, reminders, revue_periode
from app.db import engine
from app.docname import jour_local
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, AuditLog, Entite,
                        RevueAcces, RevueLigne, User, UserApplication)
from app.revues_rgpd_actions_regles import DROITS

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1M" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
PRENOM = "Prenomfictif"
DOMAINE = MARQUEUR.lower() + ".exemple.test"
REGLAGES = (revue_periode.CLE_REGLAGE, revue_periode.CLE_ALLONGEMENT, revue_periode.CLE_ALLONGEMENT_APPLICATION,
            purge.RETENTION_KEY, purge.AUDIT_RETENTION_KEY)
EXCLUES = [("POST", "/v1/rgpd/purge"), ("POST", "/v1/rgpd/purge-audit"), ("POST", "/v1/rgpd/purge-tickets"),
           ("POST", "/v1/rgpd/purge-stats-tickets"), ("POST", "/v1/rgpd/quarantaine/supprimer"),
           ("POST", "/v1/rgpd/quarantaine/restaurer"), ("POST", "/v1/rgpd/ged/confirmer"),
           ("POST", "/v1/revues/retraits/confirmer")]
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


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


def identifiants(admin, entite_id, nom, droits, *, globale=True, usage="assistant", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [entite_id]})
    statut, resultat = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return resultat["id"], resultat["jeton"]


def compte(admin, role, entite_id, suffixe=""):
    nom = "test_" + MARQUEUR.lower() + "_" + role + suffixe
    corps = {"username": nom, "password": SECRET_TEST, "role": role}
    if role != "informatique":
        corps["entites"] = [entite_id]
    statut, _ = appel("POST", "/auth/accounts", corps, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    return connexion(nom, SECRET_TEST)


def deleguer(cookie, token_id):
    statut, corps = appel("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert statut == 201, f"Delegation refusee ({statut})"
    return corps["delegation"]


def valider(cookie, conf_id):
    statut, carte = appel("GET", "/confirmations/" + conf_id, cookie=cookie)
    if statut != 200:
        return statut, carte, None
    statut, recu = appel("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)
    return statut, recu, carte


def reglage(cle):
    with Session(engine) as session:
        return appsettings.get(session, cle)


def traces(debut, *actions):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action.in_(actions))).all()


def revues_de_test():
    with Session(engine) as session:
        return session.exec(select(RevueAcces).where(RevueAcces.cree_par.startswith("test_" + MARQUEUR.lower()))).all()


def donnees():
    with Session(engine) as session:
        entite = Entite(code=MARQUEUR + "A", nom=MARQUEUR + " A")
        session.add(entite)
        session.flush()
        salarie = User(nom=MARQUEUR, prenom=PRENOM, matricule=MARQUEUR + "M", entite_id=entite.id, email="s@" + DOMAINE)
        appli = Application(nom=MARQUEUR + " ERP")
        session.add_all([salarie, appli])
        session.flush()
        session.add(UserApplication(user_id=salarie.id, application_id=appli.id, note=MARQUEUR + " note libre"))
        session.commit()
        return {"entite": entite.id, "salarie": salarie.id, "application": appli.id}


def nettoyage(anciens):
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        revues = select(RevueAcces.id).where(RevueAcces.cree_par.startswith("test_" + MARQUEUR.lower()))
        salaries = select(User.id).where(User.nom == MARQUEUR)
        for requete in (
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
        for cle, valeur in anciens.items():
            appsettings.put(session, cle, valeur)
        session.commit()


def routes(ids, periode):
    return [
        ("POST", "/v1/revues", {"entite_ids": [ids["entite"]]}),
        ("PUT", "/v1/parametres/revue-acces", {"periode_mois": periode}),
        ("PUT", f"/v1/parametres/revue-acces/applications/{ids['application']}", {"periode_mois": 3}),
        ("PUT", "/v1/rgpd/retention", {"mois": purge.RETENTION_MAX}),
    ]


def verifier_matrice(ids, profils, periode):
    simulations = {}
    for nom, auth in profils.items():
        for methode, chemin, corps in routes(ids, periode):
            statut, reponse = appel(methode, chemin + "?dry_run=true", corps, **auth)
            attendu = 200 if nom == "informatique" else 403
            verifier(f"{nom} {methode} {chemin}?dry_run=true -> {attendu} (recu {statut})", statut == attendu)
            if statut == 200:
                simulations[chemin] = reponse
    statut, _ = appel("POST", "/v1/revues", {"entite_ids": [ids["entite"]]}, **profils["informatique"])
    verifier("assistant sans simulation : 403", statut == 403)
    return simulations


def verifier_simulations(simulations, debut, periode_avant, mois_avant):
    verifier("chaque simulation ouvre une confirmation",
             all(s["confirmation"]["statut"] == "en_attente" for s in simulations.values()))
    verifier("aucune ecriture pendant les simulations", not revues_de_test() and reglage(revue_periode.CLE_REGLAGE)
             == periode_avant and reglage(purge.RETENTION_KEY) == mois_avant
             and not traces(debut, "revue_lancee", "rgpd_retention", revue_periode.ACTION_AUDIT))
    texte = json.dumps(simulations)
    verifier("simulations et cartes sans nom, e-mail, matricule ni texte libre",
             PRENOM not in texte and DOMAINE not in texte and MARQUEUR + "M" not in texte and "note libre" not in texte)
    revue = simulations["/v1/revues"]["apercu"]
    verifier("carte de la revue : titre fixe, perimetre et comptes", revue["titre"].startswith("Revue des acc")
             and revue["acces"] == 1 and revue["entites"] == MARQUEUR + " A")


def verifier_clics(ids, cookie_it, profil_it, simulations, debut, periode):
    statut, recu, carte = valider(cookie_it, simulations["/v1/revues"]["confirmation"]["id"])
    revues = revues_de_test()
    verifier("revue lancee au clic, au nom de la personne, titre fixe", statut == 200 and len(revues) == 1
             and revues[0].titre.startswith("Revue des acc") and revues[0].cree_par == "test_" + MARQUEUR.lower() + "_informatique")
    lancee = traces(debut, "revue_lancee")
    verifier("trace du lancement avec la personne qui a valide", len(lancee) == 1 and lancee[0].confirme_par
             and PRENOM not in (lancee[0].detail or ""))
    statut, _ = appel("POST", f"/confirmations/{simulations['/v1/revues']['confirmation']['id']}/valider",
                      {"empreinte": carte["empreinte"]}, cookie=cookie_it)
    verifier("rejeu du clic : 409", statut == 409)

    conf = simulations["/v1/parametres/revue-acces"]["confirmation"]["id"]
    with Session(engine) as session:   # changement concurrent, a l'ecran, entre la simulation et le clic
        appsettings.put(session, revue_periode.CLE_REGLAGE, "1" if periode != 1 else "3")
        session.commit()
    avant_clic = session_max()
    statut, _, _ = valider(cookie_it, conf)
    _, relu = appel("GET", "/v1/confirmations/" + conf, **profil_it)
    verifier("changement concurrent : 409 situation_modifiee, reglage de l'ecran garde, aucune trace orpheline",
             statut == 409 and relu.get("motif") == "situation_modifiee" and reglage(revue_periode.CLE_REGLAGE) != str(periode)
             and not traces(avant_clic, revue_periode.ACTION_AUDIT))

    _, simulation = appel("PUT", "/v1/parametres/revue-acces?dry_run=true", {"periode_mois": periode}, **profil_it)
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    modif = traces(debut, revue_periode.ACTION_AUDIT)
    verifier("periode ecrite au clic, tracee comme a l'ecran (historique)", statut == 200
             and reglage(revue_periode.CLE_REGLAGE) == str(periode) and len(modif) == 1 and modif[0].confirme_par)

    statut, _, _ = valider(cookie_it, simulations[f"/v1/parametres/revue-acces/applications/{ids['application']}"]["confirmation"]["id"])
    with Session(engine) as session:
        appli = session.get(Application, ids["application"])
    verifier("periode de l'application ecrite au clic", statut == 200 and appli.revue_periode_mois == 3)

    verifier_signalement_allongement(ids, cookie_it, profil_it, periode)

    statut, _, _ = valider(cookie_it, simulations["/v1/rgpd/retention"]["confirmation"]["id"])
    verifier("duree de conservation allongee au clic et tracee", statut == 200
             and reglage(purge.RETENTION_KEY) == str(purge.RETENTION_MAX) and traces(debut, "rgpd_retention"))


def verifier_signalement_allongement(ids, cookie_it, profil_it, periode):
    """Allongement valide par /v1 : meme signalement qu'a l'ecran (#238), une ligne pour les AUTRES comptes informatique,
    l'auteur (la personne qui a clique) etant exclu par son adresse."""
    auteur = "test_" + MARQUEUR.lower() + "_informatique"
    adresse = "auteur-" + MARQUEUR.lower() + "@exemple.test"
    with Session(engine) as session:   # adresse fictive de l'auteur, pour verifier qu'il est exclu du signalement
        compte = session.exec(select(Account).where(Account.username == auteur)).one()
        compte.email = adresse
        session.add(compte)
        session.commit()
        allongement = revue_periode.lire_allongement(appsettings.get(session, revue_periode.CLE_ALLONGEMENT))
        ligne = reminders._allongement_recent(session, jour_local())
    verifier("allongement de la periode globale par /v1 : enregistre au nom de la personne qui a clique",
             allongement is not None and allongement["auteur"] == auteur and allongement["nouvelle"] == periode
             and allongement["ancienne"] < periode)
    verifier("allongement de la periode globale : signale aux autres comptes informatique, auteur exclu",
             ligne is not None and ligne["exclure"] == adresse and f"-> {periode} mois" in ligne["ligne"])
    _, simulation = appel("PUT", f"/v1/parametres/revue-acces/applications/{ids['application']}?dry_run=true",
                          {"periode_mois": 12}, **profil_it)
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    with Session(engine) as session:
        allongement = revue_periode.lire_allongement_application(
            appsettings.get(session, revue_periode.CLE_ALLONGEMENT_APPLICATION))
        ligne = reminders._allongement_application_recent(session, jour_local())
    verifier("allongement de la periode d'une application par /v1 : enregistre et signale, auteur exclu",
             statut == 200 and allongement is not None and allongement["auteur"] == auteur
             and allongement["application_id"] == ids["application"] and allongement["nouvelle"] == 12
             and ligne is not None and ligne["exclure"] == adresse and "-> 12 mois" in ligne["ligne"])


def session_max():
    with Session(engine) as session:
        return session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()


def verifier_concurrence_revue(ids, cookie_it, profil_it):
    """Un acces de plus entre la simulation et le clic : rien n'est lance, aucune trace."""
    with Session(engine) as session:
        for revue in session.exec(select(RevueAcces).where(RevueAcces.statut == "en_cours")).all():
            revue.statut = "cloturee"   # liberer la place d'une revue ouverte (donnee de test)
            session.add(revue)
        session.commit()
    _, simulation = appel("POST", "/v1/revues?dry_run=true", {"entite_ids": [ids["entite"]]}, **profil_it)
    with Session(engine) as session:
        autre = Application(nom=MARQUEUR + " CRM")
        session.add(autre)
        session.flush()
        session.add(UserApplication(user_id=ids["salarie"], application_id=autre.id))
        session.commit()
    avant = session_max()
    nombre = len(revues_de_test())
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    verifier("revue : nouvel acces entre simulation et clic, 409, rien lance, aucune trace",
             statut == 409 and len(revues_de_test()) == nombre and not traces(avant, "revue_lancee"))


def verifier_refus(ids, admin, profil_it):
    for corps in ({"periode_mois": 6, "reference": "texte libre"}, {"periode_mois": 7}):
        statut, _ = appel("PUT", "/v1/parametres/revue-acces?dry_run=true", corps, **profil_it)
        verifier(f"periode : reference libre ou valeur hors liste refusee (422) {list(corps)}", statut == 422)
    statut, _ = appel("POST", "/v1/revues?dry_run=true", {"titre": "texte libre"}, **profil_it)
    verifier("revue : aucun titre fourni par l'API (422)", statut == 422)
    statut, reponse = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"mois": 1}, **profil_it)
    verifier("baisse d'une duree de conservation refusee (422)", statut == 422)
    statut, _ = appel("PUT", f"/v1/parametres/revue-acces/applications/{2_147_483_647}?dry_run=true", {"periode_mois": 3},
                      **profil_it)
    verifier("application inconnue : 404", statut == 404)
    for methode, chemin in EXCLUES + [("POST", "/v1/revues/1/cloturer"), ("POST", "/v1/revues/1/decisions")]:
        statut, _ = appel(methode, chemin + "?dry_run=true", {}, **profil_it)
        verifier(f"route exclue non atteignable : {methode} {chemin} -> {statut}", statut in (404, 405))
    id_limite, limite = identifiants(admin, ids["entite"], "limite", DROITS, globale=False, roles=("informatique",))
    profil = {"jeton": limite, "delegation": deleguer(compte(admin, "informatique", ids["entite"], "_limite"), id_limite)}
    statut, _ = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"mois": purge.RETENTION_MAX}, **profil)
    verifier("assistant informatique a portee limitee : 403", statut == 403)


def verifier_audit(debut):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    actions = {l.action for l in lignes}
    verifier("simulations et clics traces", {"api_revue_creation_simulation", "api_revue_creation", "api_rgpd_conservation",
                                             "revue_lancee", "rgpd_retention", revue_periode.ACTION_AUDIT} <= actions)
    texte = json.dumps([(l.target, l.detail) for l in lignes])
    verifier("aucun nom, e-mail, matricule ni texte libre dans les traces", PRENOM not in texte and DOMAINE not in texte
             and MARQUEUR + "M" not in texte and "note libre" not in texte)


def verifier_retention_audit_bornee(admin, cookie_it, profil_it):
    """Decision DPO (#331) : /v1 refuse toujours 0/illimite (422) et accepte les durees bornees ; l'ecran reste inchange."""
    avant_refus = session_max()
    statut_ui, _ = appel("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 0}, cookie=admin)
    verifier("ecran RGPD : retention_audit_mois=0 toujours acceptee (200)",
             statut_ui == 200 and reglage(purge.AUDIT_RETENTION_KEY) == "0")
    statut_0a, rep_0a = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"retention_audit_mois": 0}, **profil_it)
    verifier("API /v1 : retention_audit_mois=0 refusee (422) meme quand actuelle=0",
             statut_0a == 422 and "illimit" in json.dumps(rep_0a, ensure_ascii=False))
    statut_ui12, _ = appel("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 12}, cookie=admin)
    verifier("ecran RGPD : retention_audit_mois=12 enregistree (200)",
             statut_ui12 == 200 and reglage(purge.AUDIT_RETENTION_KEY) == "12")
    statut_0b, rep_0b = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"retention_audit_mois": 0}, **profil_it)
    verifier("API /v1 : retention_audit_mois=0 refusee (422) quand actuelle=12",
             statut_0b == 422 and "illimit" in json.dumps(rep_0b, ensure_ascii=False)
             and reglage(purge.AUDIT_RETENTION_KEY) == "12")
    for invalide in (5, 121):
        statut_inv, _ = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"retention_audit_mois": invalide}, **profil_it)
        verifier(f"API /v1 : retention_audit_mois={invalide} hors bornes refusee (422)", statut_inv == 422)
    statut_baisse, _ = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"mois": 1}, **profil_it)
    verifier("API /v1 : baisse de retention refusee (422)", statut_baisse == 422)
    refus_traces = traces(avant_refus, "api_rgpd_conservation_refusee")
    details_refus = [ligne.detail or "" for ligne in refus_traces]
    verifier("API /v1 : tentatives refusees 422 tracees en audit avec acteur, cible et statut",
             len(refus_traces) >= 5
             and all(l.status == 422 and l.target == "revues_rgpd/rgpd_conservation"
                     and l.actor == f"api:{MARQUEUR} assistant" for l in refus_traces))
    verifier("API /v1 : motifs techniques des refus 422 traces sans donnee personnelle",
             any(d.startswith("audit_illimite") for d in details_refus)
             and any(d.startswith("audit_hors_bornes") for d in details_refus)
             and any(d.startswith("baisse_interdite") for d in details_refus)
             and all(PRENOM not in d and DOMAINE not in d and MARQUEUR + "M" not in d for d in details_refus))
    statut_sim, sim = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"retention_audit_mois": 24}, **profil_it)
    verifier("API /v1 : duree bornee valide (12 -> 24) acceptee en simulation",
             statut_sim == 200 and sim.get("confirmation", {}).get("statut") == "en_attente")
    statut_clic, _, _ = valider(cookie_it, sim["confirmation"]["id"])
    verifier("API /v1 : duree bornee valide (24) ecrite au clic",
             statut_clic == 200 and reglage(purge.AUDIT_RETENTION_KEY) == "24")
    statut_84, sim_84 = appel("PUT", "/v1/rgpd/retention?dry_run=true", {"retention_audit_mois": 84}, **profil_it)
    verifier("API /v1 : l'apercu donne la duree appliquee a la trace d'une reprise (journal 84 mois, trace 60)",
             statut_84 == 200 and sim_84["apercu"]["retention_reprise_audit_mois"] == 60
             and sim_84["apercu"]["retention_reprise_audit_appliquee_mois"] == 84)
    statut_ui0, _ = appel("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 0}, cookie=admin)
    verifier("ecran RGPD non affecte : retour a 0 (illimitee) accepte (200)",
             statut_ui0 == 200 and reglage(purge.AUDIT_RETENTION_KEY) == "0")


def main():
    anciens = {}
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
            anciens = {cle: appsettings.get(session, cle) for cle in REGLAGES}
        ids = donnees()
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        periode_avant, mois_avant = reglage(revue_periode.CLE_REGLAGE), reglage(purge.RETENTION_KEY)
        periode = 6 if periode_avant != "6" else 3
        _, outil = identifiants(admin, ids["entite"], "outil", {"revues_lecture", "rgpd_lecture"}, usage="outil")
        id_assistant, assistant = identifiants(admin, ids["entite"], "assistant", DROITS | {"revues_lecture"},
                                               roles=("informatique", "rh", "lecture"))
        cookies = {role: compte(admin, role, ids["entite"]) for role in ("informatique", "rh", "lecture")}
        profils = {"outil": {"jeton": outil}}
        for role, cookie in cookies.items():
            profils[role] = {"jeton": assistant, "delegation": deleguer(cookie, id_assistant)}
        simulations = verifier_matrice(ids, profils, periode)
        if not echecs:
            verifier_simulations(simulations, debut, periode_avant, mois_avant)
            verifier_clics(ids, cookies["informatique"], profils["informatique"], simulations, debut, periode)
            verifier_concurrence_revue(ids, cookies["informatique"], profils["informatique"])
        verifier_refus(ids, admin, profils["informatique"])
        verifier_retention_audit_bornee(admin, cookies["informatique"], profils["informatique"])
        verifier_audit(debut)
    finally:
        nettoyage(anciens)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
