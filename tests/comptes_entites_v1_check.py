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

"""Controle HTTP des routes /v1 des comptes, des jetons et des entites (lot 1e, partie 1), sur la pile de test isolee.

Matrice des droits (jetons outil et assistant, roles informatique, rh et lecture), portee limitee (ne voit que son
perimetre), 404 neutre, minimisation, preuve qu'aucun secret, prefixe ni empreinte de jeton ne sort, creation d'une entite
(simulation sans effet, carte puis clic, concurrence sans trace orpheline, rejeu), traces. Donnees fictives, nettoyees a la
fin.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app.comptes_entites_regles import CHAMPS_COMPTE, CHAMPS_ENTITE, CHAMPS_JETON, DROITS
from app.db import engine
from app.models import Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog, Entite, Role, User

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1E" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
DOMAINE = MARQUEUR.lower() + ".exemple.test"
LECTURES = ["/v1/comptes", "/v1/jetons", "/v1/entites"]
LECTURES_GLOBALES = ["/v1/comptes", "/v1/jetons"]
ROUTES_EXCLUES = [("POST", "/v1/comptes"), ("PUT", "/v1/comptes/1"), ("PUT", "/v1/entites/1"), ("DELETE", "/v1/entites/1"),
                  ("POST", "/v1/jetons"), ("PUT", "/v1/jetons/1")]
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel_detail(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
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
        entetes = {k.lower(): v for k, v in reponse.headers.items()}
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu, entetes


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
    statut, contenu, _ = appel_detail(methode, chemin, corps, cookie=cookie, jeton=jeton, delegation=delegation)
    return statut, contenu


def connexion(nom, mot_de_passe):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    return corps["access_token"]


def identifiants(admin, entite_id, nom, droits, *, globale=True, usage="assistant", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [entite_id]})
    statut, resultat = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut} {resultat.get('detail') if isinstance(resultat, dict) else ''})"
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


def traces(debut, *actions):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action.in_(actions))).all()


def entites_de_code(code):
    with Session(engine) as session:
        return session.exec(select(Entite).where(Entite.code == code)).all()


def donnees():
    with Session(engine) as session:
        entite_a = Entite(code=MARQUEUR + "A", nom=MARQUEUR + " A")
        entite_b = Entite(code=MARQUEUR + "B", nom=MARQUEUR + " B")
        session.add_all([entite_a, entite_b])
        session.flush()
        salarie = User(nom=MARQUEUR + "Dem", prenom="PrenomDem", matricule=MARQUEUR + "DM", entite_id=entite_a.id,
                       email="dem." + MARQUEUR.lower() + "@" + DOMAINE)
        session.add(salarie)
        session.flush()
        dem = Account(username="test_" + MARQUEUR.lower() + "_demandeur", hashed_password="x", role=Role.demandeur,
                      actif=True, nom_affiche="PrenomDem " + MARQUEUR + "Dem",
                      email="dem." + MARQUEUR.lower() + "@" + DOMAINE, portee_globale=False, user_id=salarie.id)
        session.add(dem)
        session.commit()
        return {"a": entite_a.id, "b": entite_b.id, "demandeur": dem.id}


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
            delete(User).where(User.matricule == MARQUEUR + "DM"),
        ):
            session.execute(requete)
        session.commit()
        enfants = session.exec(select(Entite).where(Entite.code.startswith(MARQUEUR), Entite.code_parent.is_not(None))).all()
        for entite in enfants:   # les enfants avant leur parente
            session.delete(entite)
        session.commit()
        session.execute(delete(Entite).where(Entite.code.startswith(MARQUEUR)))
        session.commit()


def verifier_matrice(ids, profils):
    corps = {"code": MARQUEUR + "M", "nom": MARQUEUR + " matrice"}
    for nom, auth in profils.items():
        for chemin in LECTURES + [f"/v1/entites/{ids['a']}"]:
            statut, _ = appel("GET", chemin, **auth)
            attendu = 200 if nom in ("informatique", "outil") else 403
            verifier(f"{nom} GET {chemin} -> {attendu} (recu {statut})", statut == attendu)
        statut, _ = appel("POST", "/v1/entites?dry_run=true", corps, **auth)
        attendu = 200 if nom == "informatique" else 403
        verifier(f"{nom} POST /v1/entites?dry_run=true -> {attendu} (recu {statut})", statut == attendu)
    statut, _ = appel("POST", "/v1/entites", corps, **profils["informatique"])
    verifier("assistant sans simulation : 403", statut == 403)
    statut, _ = appel("POST", "/v1/entites", corps, **profils["outil"])
    verifier("jeton outil sans simulation : 403", statut == 403)
    verifier("aucune entite creee par la matrice", not entites_de_code(MARQUEUR + "M"))


def verifier_portee_limitee(ids, profils_limites):
    for nom, auth in profils_limites.items():
        for chemin in LECTURES_GLOBALES:
            statut, _ = appel("GET", chemin, **auth)
            verifier(f"{nom} a portee limitee : GET {chemin} -> 403 (recu {statut})", statut == 403)
        statut, liste = appel("GET", "/v1/entites", **auth)
        codes = {e["code"] for e in liste} if statut == 200 else set()
        verifier(f"{nom} a portee limitee : ne voit que son perimetre", statut == 200 and MARQUEUR + "A" in codes
                 and MARQUEUR + "B" not in codes)
        statut_hors, hors = appel("GET", f"/v1/entites/{ids['b']}", **auth)
        statut_absente, absente = appel("GET", f"/v1/entites/{2_147_483_647}", **auth)
        verifier(f"{nom} a portee limitee : 404 identique hors perimetre et inexistante", statut_hors == 404
                 and statut_absente == 404 and hors == absente)
        statut, _ = appel("GET", f"/v1/entites/{ids['a']}", **auth)
        verifier(f"{nom} a portee limitee : son entite -> 200", statut == 200)
    statut, _ = appel("POST", "/v1/entites?dry_run=true", {"code": MARQUEUR + "L", "nom": "x"},
                      **profils_limites["assistant informatique"])
    verifier("assistant informatique a portee limitee : creation 403", statut == 403)


def verifier_minimisation(profil, secrets_jetons):
    _, comptes = appel("GET", "/v1/comptes", **profil)
    verifier("comptes : champs strictement minimises", bool(comptes) and all(set(c) == set(CHAMPS_COMPTE) for c in comptes))
    texte = json.dumps(comptes)
    verifier("comptes : ni identifiant de connexion, ni e-mail, ni hash", "test_" + MARQUEUR.lower() not in texte
             and DOMAINE not in texte and "$2" not in texte and "username" not in texte and "email" not in texte)
    _, jetons = appel("GET", "/v1/jetons", **profil)
    verifier("jetons : metadonnees seulement", bool(jetons) and all(set(j) == set(CHAMPS_JETON) for j in jetons))
    texte = json.dumps(jetons)
    with Session(engine) as session:
        rangs = session.exec(select(ApiToken).where(ApiToken.nom.startswith(MARQUEUR))).all()
        empreintes = [(t.prefixe, t.token_hash) for t in rangs]
    verifier("jetons : aucun secret, prefixe ni empreinte ne sort",
             not any(s in texte for s in secrets_jetons) and not any(p in texte or h in texte for p, h in empreintes)
             and "prefixe" not in texte and "token_hash" not in texte and "test_" + MARQUEUR.lower() not in texte)
    nos_jetons = [j for j in jetons if j["nom"].startswith(MARQUEUR)]
    verifier("jetons : usage, revoque et createur en identifiant technique", len(nos_jetons) == len(rangs)
             and {j["usage"] for j in nos_jetons} == {"outil", "assistant"} and not any(j["revoque"] for j in nos_jetons)
             and all(isinstance(j["cree_par_account_id"], int) for j in nos_jetons))
    _, entites = appel("GET", "/v1/entites", **profil)
    verifier("entites : champs minimises", all(set(e) == set(CHAMPS_ENTITE) for e in entites))


def verifier_creation(ids, cookie_it, profil_it):
    debut = dernier_audit()
    code = MARQUEUR + "C"
    statut, simulation = appel("POST", "/v1/entites?dry_run=true",
                               {"code": "  " + code + " ", "nom": MARQUEUR + "   cree", "code_parent": MARQUEUR + "A"},
                               **profil_it)
    verifier("simulation : 200, carte ouverte, contenu normalise", statut == 200
             and simulation["confirmation"]["statut"] == "en_attente" and simulation["apercu"]["code"] == code
             and simulation["apercu"]["nom"] == MARQUEUR + " cree")
    verifier("simulation sans effet : aucune entite, aucune trace de creation", not entites_de_code(code)
             and not traces(debut, "entite_creee", "api_entite_creation"))
    statut, recu, carte = valider(cookie_it, simulation["confirmation"]["id"])
    creees = entites_de_code(code)
    verifier("clic : entite creee comme a l'ecran, sous sa parente", statut == 200 and len(creees) == 1
             and creees[0].code_parent == MARQUEUR + "A" and creees[0].nom == MARQUEUR + " cree")
    metier = traces(debut, "entite_creee")
    verifier("trace de la creation au clic, avec la personne qui a valide", len(metier) == 1
             and metier[0].confirme_par == nom_compte("informatique") and metier[0].target == f"entites/{creees[0].id}")
    verifier("trace de la confirmation au clic", len(traces(debut, "api_entite_creation")) == 1)
    statut, _ = appel("POST", f"/confirmations/{simulation['confirmation']['id']}/valider",
                      {"empreinte": carte["empreinte"]}, cookie=cookie_it)
    verifier("rejeu du clic : 409, une seule entite", statut == 409 and len(entites_de_code(code)) == 1)


def verifier_concurrence(cookie_it, profil_it):
    code = MARQUEUR + "D"
    _, simulation = appel("POST", "/v1/entites?dry_run=true", {"code": code, "nom": MARQUEUR + " D"}, **profil_it)
    with Session(engine) as session:   # meme code cree a l'ecran entre la simulation et le clic
        session.add(Entite(code=code, nom=MARQUEUR + " ecran"))
        session.commit()
    avant = dernier_audit()
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    _, relu = appel("GET", "/v1/confirmations/" + simulation["confirmation"]["id"], **profil_it)
    verifier("concurrence (code pris entre simulation et clic) : 409 situation_modifiee, rien ecrit, aucune trace orpheline",
             statut == 409 and relu.get("motif") == "situation_modifiee" and len(entites_de_code(code)) == 1
             and entites_de_code(code)[0].nom == MARQUEUR + " ecran" and not traces(avant, "entite_creee",
                                                                                  "api_entite_creation"))
    code = MARQUEUR + "E"
    statut, _ = appel("POST", "/v1/entites?dry_run=true", {"code": code, "nom": "x", "code_parent": MARQUEUR + "P"},
                      **profil_it)
    verifier("parente pas encore creee : 422", statut == 422)
    with Session(engine) as session:
        session.add(Entite(code=MARQUEUR + "P", nom=MARQUEUR + " P"))
        session.commit()
    _, simulation = appel("POST", "/v1/entites?dry_run=true", {"code": code, "nom": "x", "code_parent": MARQUEUR + "P"},
                          **profil_it)
    with Session(engine) as session:   # parente supprimee puis recreee sous le meme code : ce n'est plus la meme
        session.delete(session.exec(select(Entite).where(Entite.code == MARQUEUR + "P")).one())
        session.commit()
        session.add(Entite(code=MARQUEUR + "P", nom=MARQUEUR + " P2"))
        session.commit()
    avant = dernier_audit()
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    verifier("parente remplacee entre simulation et clic : 409, rien ecrit, aucune trace", statut == 409
             and not entites_de_code(code) and not traces(avant, "entite_creee"))


def verifier_refus(profil_it):
    cas = [({"code": MARQUEUR + "A", "nom": "x"}, 409, "code deja utilise"),
           ({"code": MARQUEUR + "F", "nom": "x", "code_parent": MARQUEUR + "INCONNU"}, 422, "parente inconnue"),
           ({"code": MARQUEUR + "F", "nom": "x", "portee": "globale"}, 422, "champ inconnu"),
           ({"code": "", "nom": "x"}, 422, "code vide"),
           ({"code": MARQUEUR + "F" + chr(0x200B), "nom": "x"}, 422, "caractere invisible")]
    for corps, attendu, libelle in cas:
        statut, _ = appel("POST", "/v1/entites?dry_run=true", corps, **profil_it)
        verifier(f"creation refusee ({libelle}) : {attendu} (recu {statut})", statut == attendu)
    for methode, chemin in ROUTES_EXCLUES:
        statut, _ = appel(methode, chemin + "?dry_run=true", {}, **profil_it)
        verifier(f"route exclue non atteignable : {methode} {chemin} -> {statut}", statut in (404, 405))


def verifier_audit(debut):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    actions = {l.action for l in lignes}
    verifier("lectures, simulation et clic traces", {"api_comptes_lus", "api_jetons_lus", "api_entites_lues", "api_entite_lue",
                                                     "api_entite_creation_simulation", "entite_creee"} <= actions)
    lus = [l for l in lignes if l.action == "api_comptes_lus" and l.actor.endswith("assistant")]
    verifier("lecture d'un assistant tracee avec le compte delegant et la delegation",
             bool(lus) and all("delegation" in (l.detail or "") for l in lus))
    texte = json.dumps([(l.target, l.detail) for l in lignes])
    verifier("aucun e-mail ni secret dans les traces", DOMAINE not in texte and SECRET_TEST not in texte)


def verifier_ecran_jetons(cookies):
    """Ecran Integrations : la liste des jetons (qui donne en plus cree_par_account_id) reste reservee a l'informatique."""
    statut, jetons = appel("GET", "/integrations/tokens", cookie=cookies["informatique"])
    verifier("ecran Integrations, informatique : liste des jetons avec cree_par_account_id",
             statut == 200 and bool(jetons) and all("cree_par_account_id" in j for j in jetons))
    for role in ("rh", "lecture"):
        statut, _ = appel("GET", "/integrations/tokens", cookie=cookies[role])
        verifier(f"ecran Integrations, role {role} : liste des jetons refusee (recu {statut})", statut == 403)


def verifier_exclusion_demandeurs(ids, admin, profil):
    """Decision DPO (#339) : aucun compte demandeur dans GET /v1/comptes ni dans X-Total-Count ; ecran Comptes inchange."""
    with Session(engine) as session:
        nb_hors_dem = int(session.exec(select(func.count(Account.id)).where(Account.role != Role.demandeur)).one())
    statut, comptes, entetes = appel_detail("GET", "/v1/comptes?limit=1000", **profil)
    texte = json.dumps(comptes)
    verifier("comptes /v1 : aucun compte demandeur dans la liste ni dans X-Total-Count",
             statut == 200 and entetes.get("x-total-count") == str(nb_hors_dem)
             and all(c["id"] != ids["demandeur"] and c["role"] != "demandeur" for c in comptes)
             and "PrenomDem" not in texte and "dem." + MARQUEUR.lower() not in texte)
    for filtre in (f"?q={MARQUEUR}Dem", "?role=demandeur", f"?q=test_{MARQUEUR.lower()}_demandeur"):
        st_f, liste_f, ent_f = appel_detail("GET", "/v1/comptes" + filtre, **profil)
        verifier(f"comptes /v1{filtre} : demandeur toujours absent et total inchange",
                 st_f == 200 and ent_f.get("x-total-count") == str(nb_hors_dem)
                 and all(c["id"] != ids["demandeur"] and c["role"] != "demandeur" for c in liste_f))
    statut_ui, comptes_ui = appel("GET", "/auth/accounts", cookie=admin)
    verifier("ecran Comptes non affecte : compte demandeur toujours visible",
             statut_ui == 200 and any(c["id"] == ids["demandeur"] and c["role"] == "demandeur" for c in comptes_ui))


def main():
    try:
        debut = dernier_audit()
        ids = donnees()
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        droits_outil = {"comptes_lecture", "jetons_lecture", "entites_lecture"}
        _, outil = identifiants(admin, ids["a"], "outil", droits_outil, usage="outil")
        _, sans_droit = identifiants(admin, ids["a"], "sans droit", {"assets_lecture"}, usage="outil")
        id_assistant, assistant = identifiants(admin, ids["a"], "assistant", DROITS | {"revues_lecture"},
                                               roles=("informatique", "rh", "lecture"))
        _, outil_limite = identifiants(admin, ids["a"], "outil limite", droits_outil, globale=False, usage="outil")
        id_limite, limite = identifiants(admin, ids["a"], "limite", DROITS, globale=False, roles=("informatique",))
        cookies = {role: compte(admin, role, ids["a"]) for role in ("informatique", "rh", "lecture")}
        profils = {"outil": {"jeton": outil}, "outil sans droit": {"jeton": sans_droit}}
        for role, cookie in cookies.items():
            profils[role] = {"jeton": assistant, "delegation": deleguer(cookie, id_assistant)}
        profils_limites = {
            "outil": {"jeton": outil_limite},
            "assistant informatique": {"jeton": limite, "delegation": deleguer(
                compte(admin, "informatique", ids["a"], "_limite"), id_limite)},
        }
        verifier_matrice(ids, profils)
        verifier_portee_limitee(ids, profils_limites)
        verifier_minimisation(profils["informatique"], [outil, sans_droit, assistant, outil_limite, limite])
        verifier_exclusion_demandeurs(ids, admin, profils["informatique"])
        verifier_creation(ids, cookies["informatique"], profils["informatique"])
        verifier_concurrence(cookies["informatique"], profils["informatique"])
        verifier_refus(profils["informatique"])
        verifier_ecran_jetons(cookies)
        verifier_audit(debut)
    finally:
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
