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

"""Controle HTTP des lectures /v1 du rapport de revue et du RGPD (lot 1f, partie 2), sur la pile de test isolee.

Roles et types de jeton, portee globale exigee, portee limitee, 404 indiscernables, integrite du rapport, minimisation,
previsualisation de purge sans effet, pagination, traces. Donnees fictives, nettoyees a la fin.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from datetime import date, datetime

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app import filestore
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog, EmployeeStatus, Entite,
                        PurgeDocument, RevueAcces, RevueLigne, User)

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1G" + secrets.token_hex(4).upper()
SECRET_TEST = secrets.token_urlsafe(24)
ABSENT = 2_147_483_647
DROITS = {"revues_rapport_lecture", "rgpd_lecture"}
PDF = b"%PDF-1.4 rapport fictif " + MARQUEUR.encode()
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


def inserer(session, *lignes):
    session.add_all(lignes)
    session.flush()


def donnees(session, stockage):
    dedans = Entite(code=MARQUEUR + "A", nom=MARQUEUR + "A")
    dehors = Entite(code=MARQUEUR + "B", nom=MARQUEUR + "B")
    inserer(session, dedans, dehors)
    interne = User(nom=MARQUEUR, prenom="Dedans", matricule=MARQUEUR + "MI", entite_id=dedans.id)
    externe = User(nom=MARQUEUR, prenom="Dehors", matricule=MARQUEUR + "MD", entite_id=dehors.id)
    sorti = User(nom=MARQUEUR, prenom="Ancien", matricule=MARQUEUR + "MS", entite_id=dedans.id,
                 statut=EmployeeStatus.sorti, date_sortie=date(2001, 1, 1))
    inserer(session, interne, externe, sorti)
    reference = filestore.store_document(f"tests/{MARQUEUR}_REVUE.pdf", PDF)
    stockage.append(reference)
    empreinte = filestore.sha256_hex(PDF)
    commun = {"statut": "cloturee", "cree_par": "compte_fictif", "cloture_par": "compte_fictif", "cloture_le": datetime.utcnow(),
              "perimetre": {"entites": [], "applications": []}, "rapport_ref": reference}
    cloturee = RevueAcces(titre=MARQUEUR + " cloturee", rapport_empreinte=empreinte, **commun)
    alteree = RevueAcces(titre=MARQUEUR + " alteree", rapport_empreinte="0" * 64, **commun)
    en_cours = RevueAcces(titre=MARQUEUR + " en cours", cree_par="compte_fictif", perimetre={"entites": [], "applications": []})
    hors = RevueAcces(titre=MARQUEUR + " hors", rapport_empreinte=empreinte, **commun)
    # Rapport scelle absent du stockage : panne simulee du moteur (503), sans toucher a la configuration de la pile.
    indisponible = RevueAcces(titre=MARQUEUR + " indisponible", rapport_empreinte=empreinte,
                              **{**commun, "rapport_ref": f"local:tests/{MARQUEUR}_ABSENT.pdf"})
    # Revue cloturee sans aucune ligne (choix (d) de #322) : un jeton global la voit, rien de plus que l'en-tete.
    vide = RevueAcces(titre=MARQUEUR + " vide", rapport_empreinte=empreinte, **commun)
    inserer(session, cloturee, alteree, en_cours, hors, indisponible, vide)
    for revue, salarie in ((cloturee, interne), (cloturee, externe), (alteree, interne), (en_cours, interne), (hors, externe),
                           (indisponible, interne)):
        inserer(session, RevueLigne(revue_id=revue.id, user_id=salarie.id, entite_id=salarie.entite_id,
                                    matricule=salarie.matricule, application=MARQUEUR + " ERP", note=MARQUEUR + " precision",
                                    decision="maintenu", commentaire=MARQUEUR + " commentaire", decide_par="compte_fictif",
                                    decide_le=datetime.utcnow()))
    inserer(session, *[PurgeDocument(reference=f"local:tests/2001_01_01_{MARQUEUR}_ANCIEN_ABC_00{i}.pdf", moteur="local",
                                     statut="quarantaine", empreinte=f"{i:064d}", echeance=date(2001, 1, i + 1))
                       for i in range(3)])
    ids = {"entite": dedans.id, "revue": cloturee.id, "alteree": alteree.id, "en_cours": en_cours.id, "hors": hors.id,
           "indisponible": indisponible.id, "vide": vide.id, "sorti": sorti.id}
    session.commit()
    return ids


def identifiants(admin, ids, nom, droits, *, globale=False, usage="outil", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [ids["entite"]]})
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


def nettoyage(stockage):
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        revues = select(RevueAcces.id).where(RevueAcces.titre.startswith(MARQUEUR))
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(RevueLigne).where(RevueLigne.revue_id.in_(revues)),
            delete(RevueAcces).where(RevueAcces.id.in_(revues)),
            delete(PurgeDocument).where(PurgeDocument.reference.contains(MARQUEUR)),
            delete(User).where(User.nom == MARQUEUR),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()
    for reference in stockage:
        filestore.delete_document(reference)


def routes(ids):
    """chemin -> (droit, portee globale exigee)."""
    return {
        f"/v1/revues/{ids['revue']}/rapport": ("revues_rapport_lecture", False),
        "/v1/rgpd/retention": ("rgpd_lecture", True),
        "/v1/rgpd/etat": ("rgpd_lecture", True),
        "/v1/rgpd/purge-preview": ("rgpd_lecture", True),
        "/v1/rgpd/documents": ("rgpd_lecture", True),
    }


def verifier_matrice(ids, profils):
    droits = {"outil": (DROITS, False), "global": (DROITS, True), "ancien": (set(), True),
              "informatique": (DROITS, True), "rh": (set(), False), "lecture": (set(), False)}
    resultats = {}
    for nom, authentification in profils.items():
        accordes, globale = droits[nom]
        for chemin, (droit, portee) in routes(ids).items():
            statut, corps = appel("GET", chemin, **authentification)
            attendu = 200 if droit in accordes and (globale or not portee) else 403
            verifier(f"{nom} GET {chemin} -> {attendu} (recu {statut})", statut == attendu)
            resultats[nom, chemin] = corps
        statut, corps = appel("GET", "/v1/rgpd/purge-audit/etat", **authentification)
        attendu = 200 if "rgpd_lecture" in accordes and globale else 404
        verifier(f"{nom} GET /v1/rgpd/purge-audit/etat -> {attendu} (recu {statut})", statut == attendu)
        resultats[nom, "/v1/rgpd/purge-audit/etat"] = corps
    return resultats


def verifier_contenus(ids, r):
    rapport = r["outil", f"/v1/revues/{ids['revue']}/rapport"]
    verifier("rapport verifie, lignes du seul perimetre par matricule, sans nom, commentaire ni compte",
             rapport["integrite"] == "verifiee" and rapport["total"] == 1
             and rapport["lignes"][0]["matricule"] == MARQUEUR + "MI"
             and not {"salarie", "commentaire", "decide_par", "note", "cree_par", "cloture_par"}
             & (rapport.keys() | rapport["lignes"][0].keys())
             and "compte_fictif" not in json.dumps(rapport) and "commentaire" not in json.dumps(rapport))
    verifier("rapport en portee globale : toutes les lignes", r["global", f"/v1/revues/{ids['revue']}/rapport"]["total"] == 2)
    etat = r["global", "/v1/rgpd/etat"]
    verifier("etat RGPD : comptes seulement", all(isinstance(v, int) for v in etat.values()) and etat["candidats"] >= 1
             and etat["quarantaine"] >= 3)
    apercu = r["global", "/v1/rgpd/purge-preview"]
    verifier("apercu de purge : comptes et categories, aucune liste ni donnee nominative",
             apercu["count"] >= 1 and not any(isinstance(v, (list, dict)) for v in apercu.values())
             and MARQUEUR not in json.dumps(apercu) and "candidats" not in apercu)
    verifier("conservation : durees", set(r["global", "/v1/rgpd/retention"]) >= {
        "mois", "retention_audit_mois", "retention_reprise_audit_appliquee_mois"})
    etat_purge = r["global", "/v1/rgpd/purge-audit/etat"]
    verifier("etat purge audit v1 : champs attendus, aucune donnee personnelle",
             set(etat_purge) == {"planification_active", "retention_audit_mois", "purge_audit_heure", "derniere_execution", "prochaine_execution"}
             and MARQUEUR not in json.dumps(etat_purge))
    documents = r["global", "/v1/rgpd/documents"]
    verifier("documents sans reference de stockage nominative", documents["total"] >= 3
             and all("reference" not in d for d in documents["documents"]) and MARQUEUR not in json.dumps(documents))


def verifier_refus_et_pagination(ids, outil, globale):
    def lire(chemin, profil=outil):
        return appel("GET", chemin, **profil)

    hors, absent = lire(f"/v1/revues/{ids['hors']}/rapport"), lire(f"/v1/revues/{ABSENT}/rapport")
    verifier("rapport d'une revue hors perimetre et inexistante indiscernables", hors[0] == 404 and hors == absent)
    verifier("rapport d'une revue en cours : meme 404 qu'une revue inexistante",
             lire(f"/v1/revues/{ids['en_cours']}/rapport") == absent)
    statut, corps = lire(f"/v1/revues/{ids['alteree']}/rapport")
    verifier("rapport altere : 409 sans contenu", statut == 409 and "lignes" not in corps)
    statut, corps = lire(f"/v1/revues/{ids['vide']}/rapport", globale)
    verifier("revue sans ligne, jeton global : 200, en-tete seulement, aucune ligne",
             statut == 200 and corps["total"] == 0 and corps["lignes"] == [] and corps["integrite"] == "verifiee"
             and set(corps) == {"id", "titre", "cloture_le", "empreinte", "integrite", "total", "lignes"})
    verifier("revue sans ligne, jeton a portee limitee : meme 404 qu'une revue inexistante",
             lire(f"/v1/revues/{ids['vide']}/rapport") == absent)
    statut, corps = lire(f"/v1/revues/{ids['indisponible']}/rapport")
    verifier("stockage du rapport indisponible : 503 neutre, sans detail du moteur ni contenu",
             statut == 503 and corps == {"detail": "Rapport momentan\u00e9ment indisponible"})
    verifier("identifiant invalide : 422", lire("/v1/revues/0/rapport")[0] == 422)
    verifier("limite hors bornes : 422", lire("/v1/rgpd/documents?limit=5000", globale)[0] == 422)
    tous = lire("/v1/rgpd/documents?limit=1000", globale)[1]["documents"]
    page = lire("/v1/rgpd/documents?limit=2&offset=1", globale)[1]
    verifier("documents pagines", [d["id"] for d in page["documents"]] == [d["id"] for d in tous[1:3]]
             and page["total"] == len(tous))
    statut, corps = lire(f"/v1/revues/{ids['revue']}/rapport?limit=1&offset=1", globale)
    verifier("lignes du rapport paginees", statut == 200 and corps["total"] == 2 and len(corps["lignes"]) == 1)
    for methode, chemin in (("POST", "/v1/rgpd/purge"), ("PUT", "/v1/rgpd/retention"), ("POST", "/v1/rgpd/purge-audit"),
                            ("POST", "/v1/rgpd/quarantaine/supprimer"), ("POST", "/v1/rgpd/ged/confirmer")):
        statut, _ = appel(methode, chemin, {}, **globale)
        # L'allongement des durees existe depuis le lot 1f partie 3 (droit rgpd_action, confirmation prouvee) : un jeton de
        # lecture est refuse (403) ; les purges, la quarantaine et la GED n'existent pas en /v1 (404 ou 405).
        verifier(f"les droits de lecture ne permettent aucune ecriture RGPD : {methode} {chemin} -> {statut}",
                 statut == 403 if chemin == "/v1/rgpd/retention" else statut in (404, 405))


def verifier_apercu_sans_effet(ids, globale):
    with Session(engine) as session:
        avant = (session.exec(select(func.count()).select_from(User).where(User.nom == MARQUEUR)).one(),
                 session.exec(select(func.count()).select_from(PurgeDocument)).one())
        debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
    statut, _ = appel("GET", "/v1/rgpd/purge-preview", **globale)
    with Session(engine) as session:
        apres = (session.exec(select(func.count()).select_from(User).where(User.nom == MARQUEUR)).one(),
                 session.exec(select(func.count()).select_from(PurgeDocument)).one())
        sorti = session.get(User, ids["sorti"])
        nouvelles = session.exec(select(AuditLog.action).where(AuditLog.id > debut,
                                                               AuditLog.actor == f"api:{MARQUEUR} global")).all()
    verifier("previsualisation de purge sans effet : rien purge, seule la trace de lecture est ecrite",
             statut == 200 and avant == apres and sorti is not None and sorti.nom == MARQUEUR
             and nouvelles == ["api_rgpd_apercu_purge_lu"])


def verifier_portee_limitee(ids, admin):
    id_limite, limite = identifiants(admin, ids, "limite", DROITS, usage="assistant", roles=("informatique",))
    profil = {"jeton": limite, "delegation": delegation("informatique", id_limite, admin, ids["entite"], "_limite")}
    for chemin in ("/v1/rgpd/retention", "/v1/rgpd/etat", "/v1/rgpd/purge-preview", "/v1/rgpd/documents"):
        statut, _ = appel("GET", chemin, **profil)
        verifier(f"assistant informatique a portee limitee : GET {chemin} -> 403 (recu {statut})", statut == 403)
    statut, _ = appel("GET", "/v1/rgpd/purge-audit/etat", **profil)
    verifier(f"assistant informatique a portee limitee : GET /v1/rgpd/purge-audit/etat -> 404 (recu {statut})", statut == 404)
    statut, corps = appel("GET", f"/v1/revues/{ids['revue']}/rapport", **profil)
    verifier("assistant informatique a portee limitee : rapport du seul perimetre", statut == 200 and corps["total"] == 1)
    hors = appel("GET", f"/v1/revues/{ids['hors']}/rapport", **profil)
    verifier("assistant informatique a portee limitee : rapport hors perimetre et inexistant indiscernables",
             hors[0] == 404 and hors == appel("GET", f"/v1/revues/{ABSENT}/rapport", **profil))


def verifier_audit(ids, debut):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    traces = {(ligne.actor, ligne.action, ligne.target) for ligne in lignes}
    globale, outil = f"api:{MARQUEUR} global", f"api:{MARQUEUR} outil"
    verifier("lectures RGPD et rapport traces avec des identifiants techniques", {
        (outil, "api_revue_rapport_lu", f"revues/{ids['revue']}"),
        (globale, "api_rgpd_retention_lue", None), (globale, "api_rgpd_etat_lu", None),
        (globale, "api_rgpd_purge_audit_etat_lu", None),
        (globale, "api_rgpd_apercu_purge_lu", None), (globale, "api_rgpd_documents_lus", None),
    } <= traces)
    lectures = [ligne for ligne in lignes if ligne.action.startswith(("api_rgpd", "api_revue_rapport"))]
    refusees = {f"revues/{ids[cle]}" for cle in ("alteree", "indisponible", "en_cours", "hors")}
    verifier("rapport refuse (404, 409, 503) jamais trace comme lu",
             not any(ligne.action == "api_revue_rapport_lu" and ligne.target in refusees for ligne in lignes))
    verifier("aucun nom, matricule ni texte libre dans les traces", lectures and all(
        MARQUEUR not in (ligne.detail or "") + (ligne.target or "") and "compte_fictif" not in (ligne.detail or "")
        for ligne in lectures))
    verifier("trace d'un assistant avec le compte delegant et la delegation", any(
        (ligne.detail or "").partition(", ")[2].startswith("pour test_" + MARQUEUR.lower() + "_informatique, delegation ")
        for ligne in lectures))
    verifier("aucune lecture refusee n'est tracee comme lue (rh, lecture)", not any(
        (ligne.detail or "").partition(", ")[2].startswith(f"pour test_{MARQUEUR.lower()}_{role},") for ligne in lectures for role in ("rh", "lecture")))


def main():
    stockage = []
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
            ids = donnees(session, stockage)
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        _, outil = identifiants(admin, ids, "outil", DROITS)
        _, globale = identifiants(admin, ids, "global", DROITS, globale=True)
        _, ancien = identifiants(admin, ids, "ancien", {"revues_lecture", "audit_lecture"}, globale=True)
        roles = ("informatique", "rh", "lecture")
        # Le role lecture exige un droit de lecture qu'il peut deleguer : revues_lecture, sans effet sur ces routes.
        id_assistant, assistant = identifiants(admin, ids, "assistant", DROITS | {"revues_lecture"}, globale=True,
                                               usage="assistant", roles=roles)
        profils = {"outil": {"jeton": outil}, "global": {"jeton": globale}, "ancien": {"jeton": ancien}}
        for role in roles:
            profils[role] = {"jeton": assistant, "delegation": delegation(role, id_assistant, admin, ids["entite"])}
        resultats = verifier_matrice(ids, profils)
        if not echecs:
            verifier_contenus(ids, resultats)
        verifier_refus_et_pagination(ids, profils["outil"], profils["global"])
        verifier_apercu_sans_effet(ids, profils["global"])
        verifier_portee_limitee(ids, admin)
        verifier_audit(ids, debut)
    finally:
        nettoyage(stockage)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
