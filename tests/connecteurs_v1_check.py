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

"""Controle HTTP des lectures /v1 de l'import et des connecteurs (lot 1g, partie 1), sur la pile de test isolee.

Types de jeton et roles delegants, portee globale exigee, 404 neutre, minimisation (ni secret, ni adresse, ni compte, ni
texte d'erreur), simulation d'annulation sans effet, aucune action, traces. Reglages fictifs (exemple.test), restaures a la
fin. L'absence d'appel sortant est verifiee par les tests unitaires (backend/tests/test_connecteurs_regles.py) : ici, une
adresse GLPI qui ne se resout pas ne ralentit ni ne change la lecture.
"""
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app import appsettings, ldap_auth, sso_policy
from app.connecteurs_regles import DROITS
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, Assignment, AuditLog,
                        Entite, ImportLot, User, UserApplication,
                        IntegrationRun)

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1G" + secrets.token_hex(4).upper()
SECRET_TEST = secrets.token_urlsafe(24)
ABSENT = 2_147_483_647
DOMAINE = MARQUEUR.lower() + ".exemple.test"
COMPTE = "compte_" + MARQUEUR.lower()
REGLAGES_FICTIFS = {
    "glpi_url": "https://glpi." + DOMAINE,
    ldap_auth.KEY_GROUPE_DN: f"CN={MARQUEUR},OU=Groupes,DC=exemple,DC=test",
    sso_policy.KEYS["test"]: json.dumps({"par": COMPTE, "upn": "test@" + DOMAINE, "role": "informatique",
                                         "ts": time.time(), "mfa": True}),
}
ROUTES = {
    "/v1/import/lots": ("import_lecture", True),
    "/v1/sso/etat": ("connecteurs_lecture", True),
    "/v1/glpi/config": ("connecteurs_lecture", True),
    "/v1/glpi/historique": ("connecteurs_lecture", True),
    "/v1/ldap/etat": ("connecteurs_lecture", True),
    "/v1/webhooks/etat": ("connecteurs_lecture", True),
    "/v1/import/specs": ("import_lecture", False),
}
TRACES = {"api_imports_lus", "api_etat_sso_lu", "api_config_glpi_lue", "api_historique_glpi_lu", "api_etat_ldap_lu",
          "api_etat_webhooks_lu", "api_import_annulation_simulee"}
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


def identifiants(admin, entite_id, nom, droits, *, globale=False, usage="outil", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [entite_id]})
    statut, resultat = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return resultat["id"], resultat["jeton"]


def delegation(role, token_id, admin, entite_id, suffixe=""):
    nom = "test_" + MARQUEUR.lower() + "_" + role + suffixe
    compte = {"username": nom, "password": SECRET_TEST, "role": role}
    if role != "informatique":
        compte["entites"] = [entite_id]
    statut, _ = appel("POST", "/auth/accounts", compte, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    statut, corps = appel("POST", "/delegations", {"token_id": token_id}, cookie=connexion(nom, SECRET_TEST))
    assert statut == 201, f"Delegation {role} refusee ({statut})"
    return corps["delegation"]


def donnees(session):
    entite = Entite(code=MARQUEUR + "A", nom=MARQUEUR + "A")
    lot = ImportLot(kind="applications", cree_par=COMPTE, nb_creees=0, elements={"ids": {}}, statut="actif")
    passage = IntegrationRun(systeme="glpi", sens="import", lance_par=COMPTE, resume=json.dumps({"actif_cree": 2}),
                             erreurs="echec fictif pour test@" + DOMAINE)
    session.add_all([entite, lot, passage])
    session.commit()
    return {"entite": entite.id, "lot": lot.id, "passage": passage.id, **import_non_vide(session, entite.id)}


def import_non_vide(session, entite_id):
    """Import fictif qui a cree deux salaries et un acces : l'un des salaries a recu depuis une affectation (bloquant),
    et un actif de l'import a deja disparu. La simulation doit tout compter sans rien ecrire ni nommer personne."""
    application = Application(nom=MARQUEUR + " ERP", entite_id=entite_id)
    affecte = User(nom=MARQUEUR, prenom="Affecte", matricule=MARQUEUR + "M1", entite_id=entite_id)
    libre = User(nom=MARQUEUR, prenom="Libre", matricule=MARQUEUR + "M2", entite_id=entite_id)
    session.add_all([application, affecte, libre])
    session.flush()
    acces = UserApplication(user_id=libre.id, application_id=application.id, note=MARQUEUR + " precision")
    affectation = Assignment(user_id=affecte.id, cree_par=COMPTE)
    session.add_all([acces, affectation])
    session.flush()
    lot = ImportLot(kind="salaries", cree_par=COMPTE, nb_creees=4, statut="actif",
                    elements={"ids": {"salarie": [affecte.id, libre.id], "acces": [acces.id], "actif": [ABSENT]}})
    session.add(lot)
    session.commit()
    return {"lot_plein": lot.id, "salaries": [affecte.id, libre.id], "acces": acces.id, "affectation": affectation.id}


def nettoyage(anciens):
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(ImportLot).where(ImportLot.cree_par == COMPTE),
            delete(UserApplication).where(UserApplication.note == MARQUEUR + " precision"),
            delete(Assignment).where(Assignment.cree_par == COMPTE),
            delete(User).where(User.nom == MARQUEUR),
            delete(Application).where(Application.nom == MARQUEUR + " ERP"),
            delete(IntegrationRun).where(IntegrationRun.lance_par == COMPTE),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        for cle, valeur in anciens.items():
            appsettings.put(session, cle, valeur)
        session.commit()


def secrets_de_l_environnement():
    """Valeurs des variables sensibles du conteneur, jamais affichees : seulement comparees aux reponses."""
    noms = [n for n in os.environ if any(m in n for m in ("PASSWORD", "SECRET", "TOKEN", "KEY", "TENANT", "CLIENT_ID"))]
    return [os.environ[n] for n in noms if len(os.environ[n]) >= 8]


def verifier_matrice(ids, profils):
    routes = {**ROUTES, f"/v1/import/lots/{ids['lot']}/annulation": ("import_lecture", True)}
    accordes = {"global": True, "informatique": True}
    resultats = {}
    for nom, authentification in profils.items():
        for chemin, (_, globale) in routes.items():
            statut, corps = appel("GET", chemin, **authentification)
            autorise = nom in accordes or (nom == "outil" and not globale)
            attendu = 200 if autorise else 403
            verifier(f"{nom} GET {chemin} -> {attendu} (recu {statut})", statut == attendu)
            resultats[nom, chemin] = corps
    return resultats


def verifier_minimisation(ids, r):
    reponses = {chemin: r["global", chemin] for chemin in ROUTES}
    reponses["annulation"] = r["global", f"/v1/import/lots/{ids['lot']}/annulation"]
    texte = json.dumps(reponses)
    verifier("aucune adresse, aucun compte ni DN fictifs dans les reponses",
             DOMAINE not in texte and COMPTE not in texte and MARQUEUR not in texte)
    secrets_env = secrets_de_l_environnement()
    verifier(f"aucune valeur secrete de l'environnement dans les reponses ({len(secrets_env)} comparees)",
             not any(valeur in texte for valeur in secrets_env))
    lot = next(x for x in reponses["/v1/import/lots"] if x["id"] == ids["lot"])
    verifier("import sans compte importateur ni annulateur", not {"cree_par", "annule_par"} & lot.keys())
    passage = next(x for x in reponses["/v1/glpi/historique"] if x["id"] == ids["passage"])
    verifier("synchronisation GLPI : erreur signalee sans texte ni compte", passage["erreur"] is True
             and passage["resume"] == {"actif_cree": 2} and not {"lance_par", "erreurs"} & passage.keys())
    glpi = reponses["/v1/glpi/config"]
    verifier("GLPI sans adresse du serveur ni verification de l'adresse", "url" not in glpi["config"]
             and "probleme_url" not in glpi and isinstance(glpi["configure"], bool))
    ldap = reponses["/v1/ldap/etat"]
    verifier("LDAP sans serveurs, base, DN ni chemin ; groupe seulement signale", ldap["reglages"]["groupe_defini"] is True
             and not {"hosts", "base_dn", "bind_dn", "ca_bundle", "groupe_dn"} & (ldap.keys() | ldap["reglages"].keys()))
    sso = reponses["/v1/sso/etat"]
    verifier("Microsoft 365 sans tenant, client ni adresses ; dernier test sans compte",
             not {"tenant", "client_id", "public_url", "redirect_uri", "autorite", "blocages"} & sso.keys()
             and sso["dernier_test"]["recent"] is True and not {"par", "upn"} & sso["dernier_test"].keys())
    webhooks = reponses["/v1/webhooks/etat"]
    verifier("webhooks : cles fermees, envoi desactive par defaut, ni hote, ni URL ni secret",
             set(webhooks) == {"actif", "etat", "motif_desactivation", "hote_defini", "evenements", "envoyes",
                              "echecs_definitifs", "abandonnes", "file", "file_max", "dernier_succes", "dernier_echec",
                              "derniere_erreur", "tentatives_max", "delai_sec", "secret_defini", "depuis"}
             and webhooks["etat"] == "desactive" and webhooks["hote_defini"] is False
             and webhooks["secret_defini"] is False and "http" not in json.dumps(webhooks))
    specs = reponses["/v1/import/specs"]
    verifier("description des imports avec colonnes et exemples", len(specs) >= 5 and all(s["colonnes"] for s in specs))
    plan = reponses["annulation"]
    verifier("simulation d'annulation : comptes et motifs", plan["statut"] == "actif" and isinstance(plan["bloquants"], list))


def verifier_refus_et_absence_d_effet(ids, globale):
    hors = appel("GET", f"/v1/import/lots/{ABSENT}/annulation", **globale)
    verifier("import inconnu : 404", hors[0] == 404)
    verifier("identifiant d'import invalide : 422", appel("GET", "/v1/import/lots/0/annulation", **globale)[0] == 422)
    verifier("limite hors bornes : 422", appel("GET", "/v1/import/lots?limit=500", **globale)[0] == 422)
    with Session(engine) as session:
        lot = session.get(ImportLot, ids["lot"])
        verifier("la simulation d'annulation ne change rien", lot is not None and lot.statut == "actif" and lot.annule_le is None)
    debut = time.monotonic()
    statut, _ = appel("GET", "/v1/glpi/config", **globale)
    verifier("lecture GLPI immediate malgre une adresse qui ne se resout pas (aucune resolution)",
             statut == 200 and time.monotonic() - debut < 3)
    # Les actions existent depuis le lot 1g partie 2, sous confirmation prouvee : un jeton qui n'a que les droits de lecture
    # est refuse (403, jamais 2xx), corps valide compris ; les chemins sans action restent inexistants (404 ou 405).
    for methode, chemin, corps in (("PUT", "/v1/glpi/config", {}), ("POST", "/v1/glpi/tester", {}),
                                   ("POST", "/v1/glpi/import/apercu", {}), ("POST", "/v1/ldap/test", {}),
                                   ("POST", "/v1/import/applications", {"fichier": "eA=="}),
                                   ("POST", f"/v1/import/lots/{ids['lot']}/annuler", {})):
        statut, _ = appel(methode, chemin, corps, **globale)
        verifier(f"les droits de lecture ne permettent aucune action : {methode} {chemin} -> 403 (recu {statut})", statut == 403)
    for methode, chemin in (("PUT", "/v1/ldap/etat"), ("POST", "/v1/sso/activer")):
        statut, _ = appel(methode, chemin, {}, **globale)
        verifier(f"aucune action LDAP ni SSO par l'API : {methode} {chemin} -> {statut}", statut in (404, 405))
    with Session(engine) as session:
        lot = session.get(ImportLot, ids["lot"])
        verifier("refus des actions : l'import reste actif", lot is not None and lot.statut == "actif")


def verifier_simulation_import_non_vide(ids, globale):
    statut, plan = appel("GET", f"/v1/import/lots/{ids['lot_plein']}/annulation", **globale)
    verifier("import non vide : comptes de ce qui serait supprime, element deja absent compte",
             statut == 200 and plan["a_supprimer"] == {"acces": 1, "salarie": 2}
             and plan["deja_absents"] == 1 and plan["statut"] == "actif")
    verifier("import non vide : bloquant en nombre, annulation refusee",
             plan["annulable"] is False and len(plan["bloquants"]) == 1 and plan["bloquants"][0].startswith("1 ")
             and "affectation" in plan["bloquants"][0])
    verifier("import non vide : ni nom, ni matricule, ni identifiant de salarie dans la reponse",
             MARQUEUR not in json.dumps(plan) and set(plan) == {"annulable", "statut", "a_supprimer", "deja_absents", "bloquants"})
    with Session(engine) as session:
        lot = session.get(ImportLot, ids["lot_plein"])
        intacts = (all(session.get(User, i) is not None for i in ids["salaries"])
                   and session.get(UserApplication, ids["acces"]) is not None
                   and session.get(Assignment, ids["affectation"]) is not None)
        verifier("import non vide : la simulation ne supprime ni salarie, ni acces, ni affectation, et l'import reste actif",
                 intacts and lot.statut == "actif" and lot.annule_le is None and lot.annule_par is None)


def verifier_portee_limitee(admin, ids):
    id_limite, limite = identifiants(admin, ids["entite"], "limite", DROITS, usage="assistant", roles=("informatique",))
    profil = {"jeton": limite, "delegation": delegation("informatique", id_limite, admin, ids["entite"], "_limite")}
    for chemin, (_, globale) in ROUTES.items():
        statut, _ = appel("GET", chemin, **profil)
        attendu = 403 if globale else 200
        verifier(f"assistant informatique a portee limitee : GET {chemin} -> {attendu} (recu {statut})", statut == attendu)


def verifier_audit(debut, ids):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    globale = [ligne for ligne in lignes if ligne.actor == f"api:{MARQUEUR} global"]
    verifier("chaque lecture tracee avec des identifiants techniques", TRACES <= {ligne.action for ligne in globale}
             and all(not ligne.detail or (ligne.action == "api_import_annulation_simulee" and ligne.detail.removeprefix("jeton=").isdigit())
                     for ligne in globale if ligne.action in TRACES)
             and any(ligne.target == f"lot/{ids['lot']}" for ligne in globale if ligne.action == "api_import_annulation_simulee"))
    lectures = [ligne for ligne in lignes if ligne.action in TRACES]
    verifier("aucune adresse ni compte fictif dans les traces", lectures and all(
        DOMAINE not in (ligne.detail or "") + (ligne.target or "") and COMPTE not in (ligne.detail or "") for ligne in lectures))
    verifier("trace d'un assistant avec le compte delegant et la delegation", any(
        (ligne.detail or "").startswith("pour test_" + MARQUEUR.lower() + "_informatique, delegation ") for ligne in lectures))
    verifier("aucune lecture refusee tracee comme lue", not any(
        (ligne.detail or "").startswith(f"pour test_{MARQUEUR.lower()}_{role},") for ligne in lectures for role in ("rh", "lecture")))


def appel_brut(methode, chemin, *, jeton=None, delegation=None):
    headers = {}
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    requete = urllib.request.Request(BASE + chemin, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=60)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        return reponse.status, reponse.read(), {k.lower(): v for k, v in reponse.headers.items()}


def verifier_modeles_import(ids, profils, admin):
    import io
    import openpyxl

    _, specs = appel("GET", "/v1/import/specs", **profils["global"])
    specs_par_kind = {s["kind"]: s for s in specs}
    specs_texte = json.dumps(specs, ensure_ascii=False)
    for nom_profil in ("global", "outil", "informatique"):
        s_csv, b_csv, h_csv = appel_brut("GET", "/v1/import/modeles/utilisateurs?format=csv", **profils[nom_profil])
        texte_csv = b_csv.decode("utf-8-sig", errors="replace")
        cols = [c["nom"] for c in specs_par_kind["utilisateurs"]["colonnes"]]
        verifier(f"modele CSV ({nom_profil}) : 200 et memes colonnes que /v1/import/specs",
                 s_csv == 200 and "text/csv" in h_csv.get("content-type", "")
                 and all(col in texte_csv.splitlines()[0] for col in cols))

    for kind in ("entites", "applications", "utilisateurs", "materiel", "acces_applicatifs"):
        s_x, b_x, _ = appel_brut("GET", f"/v1/import/modeles/{kind}?format=xlsx", **profils["global"])
        wb = openpyxl.load_workbook(io.BytesIO(b_x))
        ws = wb.active
        validations = {dv.formula1.strip('"') for dv in ws.data_validations.dataValidation if dv.formula1}
        verifier(f"modele XLSX {kind} : 200, listes sans donnee reelle ({MARQUEUR})",
                 s_x == 200 and MARQUEUR not in str(validations))
        if kind in ("entites", "applications", "acces_applicatifs"):
            verifier(f"modele XLSX {kind} : liste oui/non deja decrite dans /v1/import/specs",
                     "oui,non" in validations and "oui ou non" in specs_texte)

    _, tok_lim = identifiants(admin, ids["entite"], "limitee_import", ["import_lecture"])
    s_lim_specs, specs_lim = appel("GET", "/v1/import/specs", jeton=tok_lim)
    s_lim_csv, b_lim_csv, _ = appel_brut("GET", "/v1/import/modeles/utilisateurs?format=csv", jeton=tok_lim)
    s_lim_xlsx, _, _ = appel_brut("GET", "/v1/import/modeles/utilisateurs?format=xlsx", jeton=tok_lim)
    s_lim_404, _, _ = appel_brut("GET", "/v1/import/modeles/inconnu", jeton=tok_lim)
    verifier("modele import (jeton limite a une entite avec import_lecture) : meme resultat que /v1/import/specs",
             s_lim_specs == 200 and isinstance(specs_lim, list)
             and s_lim_csv == 200 and b"matricule" in b_lim_csv.splitlines()[0]
             and s_lim_xlsx == 200 and s_lim_404 == 404)

    verifier("modele inconnu (autorise) : 404", appel_brut("GET", "/v1/import/modeles/inconnu", **profils["global"])[0] == 404)
    for nom_profil in ("ancien", "rh", "lecture"):
        verifier(f"modele sans import_lecture ({nom_profil}) : 403",
                 appel_brut("GET", "/v1/import/modeles/utilisateurs", **profils[nom_profil])[0] == 403)
        verifier(f"modele inconnu sans import_lecture ({nom_profil}) : 403 avant 404",
                 appel_brut("GET", "/v1/import/modeles/inconnu", **profils[nom_profil])[0] == 403)


def main():
    anciens = {}
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
            anciens = {cle: appsettings.get(session, cle) for cle in REGLAGES_FICTIFS}
            for cle, valeur in REGLAGES_FICTIFS.items():
                appsettings.put(session, cle, valeur)
            session.commit()
            ids = donnees(session)
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        _, outil = identifiants(admin, ids["entite"], "outil", DROITS)
        _, globale = identifiants(admin, ids["entite"], "global", DROITS, globale=True)
        _, ancien = identifiants(admin, ids["entite"], "ancien", {"referentiels_lecture", "audit_lecture"}, globale=True)
        roles = ("informatique", "rh", "lecture")
        # Le role lecture exige un droit qu'il peut deleguer : revues_lecture, sans effet sur ces routes.
        id_assistant, assistant = identifiants(admin, ids["entite"], "assistant", DROITS | {"revues_lecture"}, globale=True,
                                               usage="assistant", roles=roles)
        profils = {"outil": {"jeton": outil}, "global": {"jeton": globale}, "ancien": {"jeton": ancien}}
        for role in roles:
            profils[role] = {"jeton": assistant, "delegation": delegation(role, id_assistant, admin, ids["entite"])}
        resultats = verifier_matrice(ids, profils)
        if not echecs:
            verifier_minimisation(ids, resultats)
        verifier_refus_et_absence_d_effet(ids, profils["global"])
        verifier_simulation_import_non_vide(ids, profils["global"])
        verifier_portee_limitee(admin, ids)
        verifier_modeles_import(ids, profils, admin)
        verifier_audit(debut, ids)
    finally:
        nettoyage(anciens)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
