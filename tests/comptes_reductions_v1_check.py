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

"""Controle HTTP des actions /v1 du lot 1e, partie 2, qui retirent un acces ou n'en changent aucun : revoquer un jeton,
desactiver un compte, renommer ou (de)activer une entite. Pile de test isolee, donnees fictives nettoyees a la fin.

Matrice des droits, portee limitee, simulation sans effet, carte puis clic, concurrence sans trace orpheline, rejeu,
autorevocation et autodesactivation refusees, dernier compte informatique protege, jeton revoque inutilisable aussitot,
etat d'une entite sans effet sur la visibilite, routes exclues inatteignables, confirmations en attente d'un jeton
revoque annulees, course ecran contre API sur le dernier compte informatique.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app.comptes_entites_regles import DROITS
from app.db import engine
from app.models import Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditAttente, AuditLog, Entite, Role
from app.routers import auth as comptes_ui

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ2E" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
DOMAINE = MARQUEUR.lower() + ".exemple.test"
EXCLUES = [("POST", "/v1/comptes"), ("PUT", "/v1/comptes/1"), ("PATCH", "/v1/comptes/1"), ("POST", "/v1/comptes/1/activer"),
           ("POST", "/v1/comptes/1/reactiver"), ("PUT", "/v1/comptes/1/role"), ("POST", "/v1/comptes/1/reset-password"),
           ("POST", "/v1/comptes/1/lier-sso"), ("POST", "/v1/comptes/1/delier-sso"), ("POST", "/v1/jetons"),
           ("PUT", "/v1/jetons/1"), ("PATCH", "/v1/jetons/1"), ("PUT", "/v1/jetons/1/mode"), ("PUT", "/v1/jetons/1/usage"),
           ("POST", "/v1/jetons/1/droits"), ("PUT", "/v1/entites/1"), ("DELETE", "/v1/entites/1"),
           ("POST", "/v1/users/comptes-demandeurs-lot"), ("POST", "/v1/users/1/compte-demandeur")]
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


def nom_compte(role, suffixe=""):
    return "test_" + MARQUEUR.lower() + "_" + role + suffixe


def compte(admin, role, entite_id, suffixe=""):
    nom = nom_compte(role, suffixe)
    corps = {"username": nom, "password": SECRET_TEST, "role": role, "email": f"{role}{suffixe}@{DOMAINE}"}
    if role != "informatique":
        corps["entites"] = [entite_id]
    statut, _ = appel("POST", "/auth/accounts", corps, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    return connexion(nom, SECRET_TEST)


def id_compte(nom):
    with Session(engine) as session:
        return session.exec(select(Account).where(Account.username == nom)).one().id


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


def dernier_audit():
    with Session(engine) as session:
        return session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()


def traces_api(debut, action):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == action,
                                                   AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()


def jeton_actif(token_id):
    with Session(engine) as session:
        return session.get(ApiToken, token_id).actif


def compte_actif(account_id):
    with Session(engine) as session:
        return session.get(Account, account_id).actif


def entite(entite_id):
    with Session(engine) as session:
        return session.get(Entite, entite_id)


def donnees():
    with Session(engine) as session:
        a = Entite(code=MARQUEUR + "A", nom=MARQUEUR + " A")
        b = Entite(code=MARQUEUR + "B", nom=MARQUEUR + " B")
        session.add_all([a, b])
        session.commit()
        return {"a": a.id, "b": b.id}


def nettoyage():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()


def routes(cibles):
    return [("POST", f"/v1/jetons/{cibles['victime_matrice']}/revoquer", None),
            ("POST", f"/v1/comptes/{cibles['rh']}/desactiver", None),
            ("PATCH", f"/v1/entites/{cibles['a']}", {"nom": MARQUEUR + " A renommee"})]


def verifier_matrice(cibles, profils, limites):
    for nom, auth in {**profils, **limites}.items():
        for methode, chemin, corps in routes(cibles):
            statut, _ = appel(methode, chemin + "?dry_run=true", corps, **auth)
            attendu = 200 if nom == "informatique" else 403
            verifier(f"{nom} {methode} {chemin}?dry_run=true -> {attendu} (recu {statut})", statut == attendu)
    for methode, chemin, corps in routes(cibles):
        for nom in ("informatique", "outil"):
            statut, _ = appel(methode, chemin, corps, **profils[nom])
            verifier(f"{nom} {methode} {chemin} sans simulation -> 403 (recu {statut})", statut == 403)
    verifier("matrice sans effet : jeton actif, compte actif, entite inchangee", jeton_actif(cibles["victime_matrice"])
             and compte_actif(cibles["rh"]) and entite(cibles["a"]).nom == MARQUEUR + " A")


def verifier_revocation(cibles, secrets_jetons, cookie_it, profil_it, admin):
    debut = dernier_audit()
    statut, simulation = appel("POST", f"/v1/jetons/{cibles['victime']}/revoquer?dry_run=true", **profil_it)
    apercu = simulation.get("apercu", {}) if statut == 200 else {}
    verifier("revocation : carte avec le numero et le nom du jeton, sans secret ni prefixe", statut == 200
             and apercu.get("token_id") == cibles["victime"] and apercu.get("nom") == MARQUEUR + " victime"
             and secrets_jetons["victime"] not in json.dumps(simulation) and "prefixe" not in json.dumps(simulation))
    statut_me, _ = appel("GET", "/v1/me", jeton=secrets_jetons["victime"])
    verifier("revocation : simulation sans effet (jeton toujours utilisable, aucune trace)", jeton_actif(cibles["victime"])
             and statut_me == 200 and not traces_api(debut, "jeton_api_revoque"))
    statut, _, carte = valider(cookie_it, simulation["confirmation"]["id"])
    statut_me, _ = appel("GET", "/v1/me", jeton=secrets_jetons["victime"])
    verifier("revocation au clic : jeton revoque et inutilisable juste apres (401)", statut == 200
             and not jeton_actif(cibles["victime"]) and statut_me == 401)
    trace = traces_api(debut, "jeton_api_revoque")
    verifier("revocation : trace avec la personne qui a valide", len(trace) == 1
             and trace[0].confirme_par == nom_compte("informatique") and trace[0].target == str(cibles["victime"]))
    statut, _ = appel("POST", f"/confirmations/{simulation['confirmation']['id']}/valider", {"empreinte": carte["empreinte"]},
                      cookie=cookie_it)
    verifier("revocation : rejeu du clic -> 409", statut == 409)
    statut, _ = appel("POST", f"/v1/jetons/{cibles['victime']}/revoquer?dry_run=true", **profil_it)
    verifier("revocation : jeton deja revoque -> 409", statut == 409)

    _, simulation = appel("POST", f"/v1/jetons/{cibles['victime2']}/revoquer?dry_run=true", **profil_it)
    statut, _ = appel("POST", f"/integrations/tokens/{cibles['victime2']}/revoquer", {}, cookie=admin)
    avant = dernier_audit()
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    _, relu = appel("GET", "/v1/confirmations/" + simulation["confirmation"]["id"], **profil_it)
    verifier("revocation concurrente a l'ecran : 409 situation_modifiee, aucune trace orpheline", statut == 409
             and relu.get("motif") == "situation_modifiee" and not traces_api(avant, "jeton_api_revoque"))

    statut, reponse = appel("POST", f"/v1/jetons/{cibles['assistant']}/revoquer?dry_run=true", **profil_it)
    statut_me, _ = appel("GET", "/v1/me", **profil_it)
    verifier("autorevocation refusee (409), le jeton appelant et sa delegation restent utilisables", statut == 409
             and "lui-m" in json.dumps(reponse, ensure_ascii=False) and jeton_actif(cibles["assistant"]) and statut_me == 200)
    statut, _ = appel("POST", f"/v1/jetons/{2_147_483_647}/revoquer?dry_run=true", **profil_it)
    verifier("revocation : jeton inconnu -> 404", statut == 404)


def verifier_desactivation(cibles, cookies, profil_it, admin):
    debut = dernier_audit()
    statut, simulation = appel("POST", f"/v1/comptes/{cibles['rh']}/desactiver?dry_run=true", **profil_it)
    texte = json.dumps(simulation)
    verifier("desactivation : carte avec identifiant technique et role, sans nom ni e-mail", statut == 200
             and simulation["apercu"]["account_id"] == cibles["rh"] and simulation["apercu"]["role"] == "rh"
             and nom_compte("rh") not in texte and DOMAINE not in texte)
    statut_me, _ = appel("GET", "/auth/me", cookie=cookies["rh"])
    verifier("desactivation : simulation sans effet", compte_actif(cibles["rh"]) and statut_me == 200
             and not traces_api(debut, "compte_modifie"))
    statut, _, carte = valider(cookies["informatique"], simulation["confirmation"]["id"])
    statut_me, _ = appel("GET", "/auth/me", cookie=cookies["rh"])
    verifier("desactivation au clic : compte inactif, sa session revoquee", statut == 200 and not compte_actif(cibles["rh"])
             and statut_me == 401)
    trace = traces_api(debut, "compte_modifie")
    verifier("desactivation : trace par identifiant technique, avec la personne qui a valide", len(trace) == 1
             and trace[0].target == f"comptes/{cibles['rh']}" and trace[0].confirme_par == nom_compte("informatique"))
    statut, _ = appel("POST", f"/confirmations/{simulation['confirmation']['id']}/valider", {"empreinte": carte["empreinte"]},
                      cookie=cookies["informatique"])
    verifier("desactivation : rejeu du clic -> 409", statut == 409)

    # Compte informatique cible avec une delegation en cours : terminee par la desactivation.
    delegation_cible = deleguer(cookies["cible"], cibles["assistant"])
    _, simulation = appel("POST", f"/v1/comptes/{cibles['cible']}/desactiver?dry_run=true", **profil_it)
    verifier("desactivation : la carte annonce la delegation en cours terminee", simulation["apercu"]["delegations"] == 1)
    statut, _ = appel("PUT", f"/auth/accounts/{cibles['cible']}", {"role": "rh", "entites": [cibles["a"]]}, cookie=admin)
    avant = dernier_audit()
    statut, _, _ = valider(cookies["informatique"], simulation["confirmation"]["id"])
    _, relu = appel("GET", "/v1/confirmations/" + simulation["confirmation"]["id"], **profil_it)
    verifier("desactivation : role change a l'ecran entre simulation et clic -> 409 situation_modifiee, rien ecrit, aucune trace",
             statut == 409 and relu.get("motif") == "situation_modifiee" and compte_actif(cibles["cible"])
             and not traces_api(avant, "compte_modifie"))
    appel("PUT", f"/auth/accounts/{cibles['cible']}", {"role": "informatique"}, cookie=admin)
    cookies["cible"] = connexion(nom_compte("informatique", "_cible"), SECRET_TEST)
    delegation_cible = deleguer(cookies["cible"], cibles["assistant"])
    _, simulation = appel("POST", f"/v1/comptes/{cibles['cible']}/desactiver?dry_run=true", **profil_it)
    statut, _, _ = valider(cookies["informatique"], simulation["confirmation"]["id"])
    statut_delegation, _ = appel("GET", "/v1/me", jeton=cibles["secret_assistant"], delegation=delegation_cible)
    verifier("desactivation d'un compte informatique : sa delegation ne sert plus (401)", statut == 200
             and not compte_actif(cibles["cible"]) and statut_delegation == 401)

    statut, reponse = appel("POST", f"/v1/comptes/{cibles['informatique']}/desactiver?dry_run=true", **profil_it)
    verifier("autodesactivation refusee (409)", statut == 409 and compte_actif(cibles["informatique"]))
    statut, _ = appel("POST", f"/v1/comptes/{cibles['rh']}/desactiver?dry_run=true", **profil_it)
    verifier("compte deja desactive -> 409 (aucune reactivation par l'API)", statut == 409)
    statut_inc, corps_inc = appel("POST", f"/v1/comptes/{2_147_483_647}/desactiver?dry_run=true", **profil_it)
    verifier("compte inconnu -> 404", statut_inc == 404)
    statut_dem, corps_dem = appel("POST", f"/v1/comptes/{cibles['demandeur']}/desactiver?dry_run=true", **profil_it)
    verifier("compte demandeur -> 404 neutre identique a un identifiant inconnu",
             statut_dem == 404 and corps_dem == corps_inc and compte_actif(cibles["demandeur"]))
    verifier_dernier_informatique(cibles)


def verifier_dernier_informatique(cibles):
    """Le dernier compte informatique actif n'est jamais desactivable : meme fonction que l'ecran et /v1, rejouee sur la vraie
    base dans une transaction annulee (avec un delegant informatique actif, la cible n'est structurellement jamais la
    derniere : le refus d'autodesactivation passe avant)."""
    with Session(engine) as session:
        seul = session.get(Account, cibles["informatique"])
        for autre in session.exec(select(Account).where(Account.role == Role.informatique, Account.actif.is_(True),
                                                        Account.id != seul.id)).all():
            autre.actif = False
            session.add(autre)
        session.flush()
        refus = comptes_ui.refus_desactivation(session, seul, None)
        refus_soi = comptes_ui.refus_desactivation(session, seul, seul.id)
        session.rollback()
    verifier("dernier compte informatique actif : desactivation refusee (409)", refus is not None and refus[0] == 409
             and "dernier compte informatique" in refus[1])
    verifier("son propre compte : refuse avant tout (409)", refus_soi is not None and "propre compte" in refus_soi[1])


def en_fond(methode, chemin, corps=None, **auth):
    """Requete lancee dans un fil a part : son resultat se lit apres join()."""
    resultat = {}

    def lancer():
        resultat["statut"], resultat["corps"] = appel(methode, chemin, corps, **auth)

    fil = threading.Thread(target=lancer, daemon=True)
    fil.start()
    return fil, resultat


def verifier_confirmations_du_jeton_revoque(cibles, cookies, profil_it, profil_second):
    """Revoquer un jeton annule ses confirmations en attente : elles ne sont plus validables."""
    statut, attente = appel("PATCH", f"/v1/entites/{cibles['b']}?dry_run=true", {"nom": MARQUEUR + " B attente"},
                            **profil_second)
    verifier("jeton revoque : une confirmation de ce jeton est en attente", statut == 200 and "confirmation" in attente)
    _, simulation = appel("POST", f"/v1/jetons/{cibles['second']}/revoquer?dry_run=true", **profil_it)
    statut, _, _ = valider(cookies["informatique"], simulation["confirmation"]["id"])
    conf_id = attente["confirmation"]["id"]
    statut_carte, carte = appel("GET", "/confirmations/" + conf_id, cookie=cookies["second"])
    verifier("jeton revoque : sa confirmation en attente est annulee (delegation terminee)", statut == 200
             and statut_carte == 200 and carte.get("statut") == "annulee" and carte.get("motif") == "delegation_terminee")
    statut_clic, _ = appel("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte.get("empreinte") or "0" * 64},
                           cookie=cookies["second"])
    verifier(f"jeton revoque : sa confirmation annulee n'est plus validable (recu {statut_clic})", statut_clic != 200
             and entite(cibles["b"]).nom != MARQUEUR + " B attente")


def verifier_clic_attend_le_verrou(cibles, cookies, profil_it):
    """Le clic /v1 prend le meme verrou que l'ecran : tant qu'une autre transaction le tient, la desactivation attend."""
    _, simulation = appel("POST", f"/v1/comptes/{cibles['course_api']}/desactiver?dry_run=true", **profil_it)
    conf_id = simulation["confirmation"]["id"]
    _, carte = appel("GET", "/confirmations/" + conf_id, cookie=cookies["informatique"])
    with Session(engine) as ecran:
        comptes_ui.compte_verrouille(ecran, cibles["course_api"])
        fil, resultat = en_fond("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]},
                                cookie=cookies["informatique"])
        fil.join(3)
        en_attente = fil.is_alive()
        ecran.rollback()
    fil.join(60)
    verifier("clic /v1 : la desactivation attend le verrou des comptes informatique actifs", en_attente)
    verifier(f"clic /v1 : verrou rendu, desactivation faite (recu {resultat.get('statut')})",
             resultat.get("statut") == 200 and not compte_actif(cibles["course_api"]))


def verifier_course_dernier_informatique(cibles, admin):
    """Course signalee par l'auteur du lot : une transaction tient le verrou des comptes informatique actifs (celui du clic
    /v1) et retire tous les autres comptes informatique ; pendant ce temps, l'ecran demande la desactivation de la cible.
    L'ecran doit attendre le verrou, relire la situation et refuser le dernier compte (409). Sans ce verrou, il validait
    son controle avant l'attente et laissait Kikan sans aucun compte informatique actif. Les comptes retires sont remis
    en etat a la fin, meme en cas d'echec."""
    course = cibles["course"]
    retires = []
    try:
        with Session(engine) as autre_chemin:
            comptes_ui.compte_verrouille(autre_chemin, course)
            fil, resultat = en_fond("PUT", f"/auth/accounts/{course}", {"actif": False}, cookie=admin)
            fil.join(3)
            en_attente = fil.is_alive()
            for compte_it in autre_chemin.exec(select(Account).where(
                    Account.role == Role.informatique, Account.actif.is_(True), Account.id != course)).all():
                retires.append(compte_it.id)
                compte_it.actif = False
                autre_chemin.add(compte_it)
            autre_chemin.commit()
        fil.join(60)
        verifier("course ecran contre API : l'ecran attend le verrou des comptes informatique actifs", en_attente)
        verifier(f"course ecran contre API : apres l'attente, dernier compte informatique refuse (409, recu "
                 f"{resultat.get('statut')})", resultat.get("statut") == 409 and compte_actif(course))
    finally:
        with Session(engine) as session:
            for account_id in retires:
                compte_it = session.get(Account, account_id)
                compte_it.actif = True
                session.add(compte_it)
            session.commit()


def verifier_entite(cibles, cookie_it, profil_it, limite_outil, admin):
    debut = dernier_audit()
    statut, simulation = appel("PATCH", f"/v1/entites/{cibles['a']}?dry_run=true",
                               {"nom": "  " + MARQUEUR + "   A2 ", "actif": False}, **profil_it)
    verifier("entite : carte avant et apres, nom normalise", statut == 200 and simulation["apercu"]["nom"] == MARQUEUR + " A2"
             and simulation["apercu"]["nom_actuel"] == MARQUEUR + " A" and simulation["apercu"]["actif"] is False)
    verifier("entite : simulation sans effet", entite(cibles["a"]).nom == MARQUEUR + " A" and entite(cibles["a"]).actif
             and not traces_api(debut, "modification"))
    statut, _, carte = valider(cookie_it, simulation["confirmation"]["id"])
    obj = entite(cibles["a"])
    verifier("entite au clic : renommee et desactivee, code et parente inchanges", statut == 200
             and obj.nom == MARQUEUR + " A2" and obj.actif is False and obj.code == MARQUEUR + "A" and obj.code_parent is None)
    trace = traces_api(debut, "modification")
    verifier("entite : trace des champs changes avec la personne qui a valide", len(trace) == 1
             and trace[0].target == f"entites/{cibles['a']}" and "nom" in trace[0].detail and "actif" in trace[0].detail
             and trace[0].confirme_par == nom_compte("informatique"))
    statut, _ = appel("POST", f"/confirmations/{simulation['confirmation']['id']}/valider", {"empreinte": carte["empreinte"]},
                      cookie=cookie_it)
    verifier("entite : rejeu du clic -> 409", statut == 409)
    statut, liste = appel("GET", "/v1/entites", jeton=limite_outil)
    statut_lu, _ = appel("GET", f"/v1/entites/{cibles['a']}", jeton=limite_outil)
    verifier("entite desactivee : le jeton limite a cette entite la voit toujours (visibilite inchangee)",
             statut == 200 and any(e["id"] == cibles["a"] for e in liste) and statut_lu == 200)

    _, simulation = appel("PATCH", f"/v1/entites/{cibles['b']}?dry_run=true", {"nom": MARQUEUR + " B2"}, **profil_it)
    appel("PUT", f"/entites/{cibles['b']}", {"code": MARQUEUR + "B", "nom": MARQUEUR + " ecran", "code_parent": None,
                                              "actif": True}, cookie=admin)
    avant = dernier_audit()
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    verifier("entite renommee a l'ecran entre simulation et clic : 409, nom de l'ecran garde, aucune trace", statut == 409
             and entite(cibles["b"]).nom == MARQUEUR + " ecran" and not traces_api(avant, "modification"))
    statut, reponse = appel("PATCH", f"/v1/entites/{cibles['b']}?dry_run=true", {"nom": MARQUEUR + " ecran"}, **profil_it)
    verifier("entite inchangee : aucune confirmation", statut == 200 and reponse["resultat"] == "inchange"
             and "confirmation" not in reponse)
    for corps, libelle in (({"code": "X"}, "code"), ({"code_parent": MARQUEUR + "A"}, "parente"), ({"nom": ""}, "nom vide"),
                           ({"nom": "x" + chr(0x200B)}, "caractere invisible")):
        statut, _ = appel("PATCH", f"/v1/entites/{cibles['b']}?dry_run=true", corps, **profil_it)
        verifier(f"entite : {libelle} refuse (422, recu {statut})", statut == 422)
    statut, _ = appel("PATCH", f"/v1/entites/{2_147_483_647}?dry_run=true", {"nom": "x"}, **profil_it)
    verifier("entite inconnue -> 404", statut == 404)


def verifier_exclues(profil_it):
    for methode, chemin in EXCLUES:
        statut, _ = appel(methode, chemin + "?dry_run=true", {}, **profil_it)
        verifier(f"route exclue non atteignable : {methode} {chemin} -> {statut}", statut in (404, 405))


def attendre_audit_attente(delai_sec=15.0):
    """Attend le versement de la file audit_attente avant de lire AuditLog (borne a delai_sec)."""
    limite = time.monotonic() + delai_sec
    while time.monotonic() < limite:
        with Session(engine) as session:
            restant = session.exec(select(func.count(AuditAttente.id)).where(AuditAttente.alteree.is_(False))).one()
        if restant == 0:
            return
        time.sleep(0.2)


def verifier_audit(debut):
    attendre_audit_attente()
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    actions = {l.action for l in lignes}
    verifier("simulations et clics traces", {"api_jeton_revocation_simulation", "api_compte_desactivation_simulation",
                                             "api_entite_modification_simulation", "api_jeton_revocation",
                                             "api_compte_desactivation", "api_entite_modification"} <= actions)
    texte = json.dumps([(l.target, l.detail) for l in lignes])
    verifier("ni e-mail ni identifiant de connexion d'une cible dans les traces", DOMAINE not in texte
             and nom_compte("rh") not in texte and nom_compte("informatique", "_cible") not in texte)


def main():
    try:
        debut = dernier_audit()
        ids = donnees()
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        _, outil = identifiants(admin, ids["a"], "outil", {"comptes_lecture", "jetons_lecture", "entites_lecture"}, usage="outil")
        id_assistant, assistant = identifiants(admin, ids["a"], "assistant", DROITS | {"revues_lecture"},
                                               roles=("informatique", "rh", "lecture"))
        id_limite, limite = identifiants(admin, ids["a"], "limite", DROITS, globale=False, roles=("informatique",))
        _, limite_outil = identifiants(admin, ids["a"], "outil limite", {"entites_lecture"}, globale=False, usage="outil")
        victimes = {nom: identifiants(admin, ids["a"], nom, {"assets_lecture"}, usage="outil")
                    for nom in ("victime", "victime2", "victime_matrice")}
        cookies = {role: compte(admin, role, ids["a"]) for role in ("informatique", "rh", "lecture")}
        cookies["cible"] = compte(admin, "informatique", ids["a"], "_cible")
        id_second, second = identifiants(admin, ids["a"], "second", DROITS, roles=("informatique",))
        cookies["second"] = compte(admin, "informatique", ids["a"], "_second")
        profil_second = {"jeton": second, "delegation": deleguer(cookies["second"], id_second)}
        for suffixe in ("_course", "_course_api"):
            compte(admin, "informatique", ids["a"], suffixe)
        with Session(engine) as session:
            dem = Account(username=nom_compte("demandeur"), hashed_password="x", role=Role.demandeur, actif=True,
                          email=f"demandeur@{DOMAINE}", portee_globale=False)
            session.add(dem)
            session.commit()
            demandeur_id = dem.id
        profils = {"outil": {"jeton": outil}}
        for role in ("informatique", "rh", "lecture"):
            profils[role] = {"jeton": assistant, "delegation": deleguer(cookies[role], id_assistant)}
        limites = {"assistant limite": {"jeton": limite, "delegation": deleguer(
            compte(admin, "informatique", ids["a"], "_limite"), id_limite)}}
        cibles = {**ids, "assistant": id_assistant, "secret_assistant": assistant, "rh": id_compte(nom_compte("rh")),
                  "informatique": id_compte(nom_compte("informatique")),
                  "cible": id_compte(nom_compte("informatique", "_cible")), "second": id_second,
                  "course": id_compte(nom_compte("informatique", "_course")),
                  "course_api": id_compte(nom_compte("informatique", "_course_api")),
                  "demandeur": demandeur_id,
                  **{nom: v[0] for nom, v in victimes.items()}}
        verifier_matrice(cibles, profils, limites)
        verifier_revocation(cibles, {nom: v[1] for nom, v in victimes.items()}, cookies["informatique"],
                            profils["informatique"], admin)
        verifier_confirmations_du_jeton_revoque(cibles, cookies, profils["informatique"], profil_second)
        verifier_desactivation(cibles, cookies, profils["informatique"], admin)
        verifier_entite(cibles, cookies["informatique"], profils["informatique"], limite_outil, admin)
        verifier_exclues(profils["informatique"])
        verifier_audit(debut)
        verifier_clic_attend_le_verrou(cibles, cookies, profils["informatique"])
        verifier_course_dernier_informatique(cibles, admin)
    finally:
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
