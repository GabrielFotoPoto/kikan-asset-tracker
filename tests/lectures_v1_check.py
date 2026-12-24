# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Controle HTTP des lectures /v1 sur la pile de test isolee."""
import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from datetime import timedelta

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app import filestore
from app.db import engine
from app.docname import jour_local
from app.lectures_regles import DROITS_COMMUNS, DROITS_LECTURES
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AssetStatus, Assignment,
                        AssignmentAsset, Attachment, AuditLog, Entite, Ticket, TicketNature, User, utcnow)

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1D" + secrets.token_hex(4).upper()
AUJOURDHUI = jour_local()
PJ = b"Contenu fictif du lot 1d"
SECRET_TEST = secrets.token_urlsafe(24)
ABSENT = 2_147_483_647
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
        return reponse.status, contenu, reponse.headers


def connexion(nom, mot_de_passe):
    statut, corps, _ = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    return corps["access_token"]


def inserer(session, *lignes):
    session.add_all(lignes)
    session.flush()


def donnees(session, stockage):
    dedans = Entite(code=MARQUEUR + "A", nom=MARQUEUR + "A")
    dehors = Entite(code=MARQUEUR + "B", nom=MARQUEUR + "B")
    inserer(session, dedans, dehors)
    interne = User(nom=MARQUEUR, prenom="Dedans", matricule=MARQUEUR + "MI", entite_id=dedans.id,
                   service=MARQUEUR + " Service", date_arrivee=AUJOURDHUI)
    externe = User(nom=MARQUEUR, prenom="Dehors", entite_id=dehors.id)
    actif = Asset(identifiant_interne=MARQUEUR + "A", type="Portable", entite_id=dedans.id,
                  statut=AssetStatus.affecte, date_achat=AUJOURDHUI, notes=MARQUEUR + " Note",
                  echeance_renouvellement=AUJOURDHUI + timedelta(days=5))
    stock = Asset(identifiant_interne=MARQUEUR + "S", entite_id=dedans.id)
    hors = Asset(identifiant_interne=MARQUEUR + "B", entite_id=dehors.id, statut=AssetStatus.affecte)
    inserer(session, interne, externe, actif, stock, hors)
    remise = Assignment(user_id=interne.id)
    ancienne = Assignment(user_id=externe.id)
    inserer(session, remise, ancienne)
    inserer(session, AssignmentAsset(assignment_id=remise.id, asset_id=actif.id),
            AssignmentAsset(assignment_id=remise.id, asset_id=hors.id),
            AssignmentAsset(assignment_id=ancienne.id, asset_id=actif.id, date_retour=utcnow()),
            AssignmentAsset(assignment_id=remise.id, asset_id=stock.id, date_retour=utcnow()))
    nature = session.exec(select(TicketNature).order_by(TicketNature.code)).first()
    assert nature is not None, "Referentiel ticket vide"
    tickets = [Ticket(reference=MARQUEUR + suffixe, titre=MARQUEUR + " " + suffixe, nature_code=nature.code,
                      entite_id=entite.id, niveau_securite=niveau)
               for suffixe, entite, niveau in (("NOR", dedans, "aucun"), ("HORS", dehors, "aucun"),
                                               ("SEC", dedans, "signale"))]
    inserer(session, *tickets)
    reference = filestore.store_attachment("tests/" + MARQUEUR + ".txt", PJ)
    stockage.append(reference)
    pieces = [Attachment(entity_type="ticket", entity_id=ticket.id, storage_ref=reference,
                         sha256=hashlib.sha256(PJ).hexdigest(), mime_type="text/plain", size_bytes=len(PJ),
                         display_name=MARQUEUR + "-Dedans.txt") for ticket in tickets]
    inserer(session, *pieces)
    ids = {"entite": dedans.id, "entite_hors": dehors.id, "actif": actif.id, "stock": stock.id, "hors": hors.id,
           "ticket": tickets[0].reference, "ticket_hors": tickets[1].reference, "ticket_sec": tickets[2].reference,
           "ticket_id": tickets[0].id, "pj": pieces[0].id, "pj_hors": pieces[1].id, "pj_sec": pieces[2].id}
    session.commit()
    return ids


def identifiants(admin, ids, usage, droits, roles=()):
    corps = {"nom": MARQUEUR + " " + usage, "droits": sorted(droits), "entites": [ids["entite"]],
             "usage": usage, "roles_delegants": list(roles), "jours": 1}
    statut, resultat, _ = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return resultat["id"], resultat["jeton"]


def delegation(role, token_id, admin, entite_id):
    nom = "test_" + MARQUEUR.lower() + "_" + role
    compte = {"username": nom, "password": SECRET_TEST, "role": role}
    if role != "informatique":
        compte["entites"] = [entite_id]
    statut, _, _ = appel("POST", "/auth/accounts", compte, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    cookie = connexion(nom, SECRET_TEST)
    statut, corps, _ = appel("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert statut == 201, f"Delegation {role} refusee ({statut})"
    return corps["delegation"]


def nettoyage(stockage):
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        tickets = select(Ticket.id).where(Ticket.reference.startswith(MARQUEUR))
        salaries = select(User.id).where(User.nom == MARQUEUR)
        remises = select(Assignment.id).where(Assignment.user_id.in_(salaries))
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(Attachment).where(Attachment.entity_type == "ticket", Attachment.entity_id.in_(tickets)),
            delete(Ticket).where(Ticket.id.in_(tickets)),
            delete(AssignmentAsset).where(AssignmentAsset.assignment_id.in_(remises)),
            delete(Assignment).where(Assignment.id.in_(remises)),
            delete(Asset).where(Asset.identifiant_interne.startswith(MARQUEUR)),
            delete(User).where(User.id.in_(salaries)),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()
    for reference in stockage:
        filestore.delete_attachment(reference)


def verifier_routes(ids, profils):
    pj = f"/v1/tickets/{ids['ticket']}/pieces-jointes/{ids['pj']}"
    fiche = f"/v1/materiel/{ids['actif']}"
    routes = {
        ("GET", fiche): "fiche_materiel_lecture",
        ("GET", "/v1/materiel/retours-stock"): "retours_stock_lecture",
        ("GET", "/v1/renouvellements"): "renouvellements_lecture",
        ("GET", pj): "pieces_jointes_tickets_lecture",
        ("GET", "/v1/tickets/compteurs"): "compteurs_tickets_lecture",
        ("GET", "/v1/stats"): "stats_parc_lecture",
        ("GET", "/v1/stats/tickets"): "stats_tickets_lecture",
        ("GET", "/v1/previsions"): "previsions_lecture",
        ("GET", "/v1/rapports/detentions"): "detentions_lecture",
        ("POST", "/v1/recherche"): "recherche_lecture",
    }
    resultats = {}
    for nom, authentification in profils.items():
        droits = {"ancien": set(), "rh": DROITS_COMMUNS, "lecture": DROITS_COMMUNS}.get(nom, DROITS_LECTURES)
        for (methode, chemin), droit in routes.items():
            statut, corps, en_tetes = appel(methode, chemin, {"q": MARQUEUR} if methode == "POST" else None,
                                            **authentification)
            attendu = 200 if droit in droits else 403
            verifier(f"{nom} {methode} {chemin} -> {attendu} (recu {statut})", statut == attendu)
            if statut == 200:
                resultats[nom, droit] = (corps, en_tetes)

    if echecs:
        return
    for role in ("outil", "lecture"):
        corps, _ = resultats[role, "fiche_materiel_lecture"]
        verifier(f"fiche materiel minimisee ({role})", corps["id"] == ids["actif"] and not
                 {"notes", "date_achat", "fin_garantie", "echeance_renouvellement", "cree_le", "maj_le"} & corps.keys())
        corps, _ = resultats[role, "retours_stock_lecture"]
        verifier(f"stock sans date individuelle ({role})", corps == [{"asset_id": ids["stock"]}])
        corps, _ = resultats[role, "stats_parc_lecture"]
        verifier(f"ventilation service absente ({role})", "par_service" not in corps)
    for role in ("informatique", "rh"):
        corps, _ = resultats[role, "fiche_materiel_lecture"]
        verifier(f"dates du materiel visibles ({role})", corps["date_achat"] == AUJOURDHUI.isoformat()
                 and "notes" not in corps)
        stock, _ = resultats[role, "retours_stock_lecture"]
        verifier(f"dernier retour visible ({role})", len(stock) == 1 and bool(stock[0]["retour_le"]))

    for role in ("informatique", "rh", "lecture", "outil"):
        corps, _ = resultats[role, "detentions_lecture"]
        verifier(f"detention actuelle et minimisee ({role})",
                 corps["count"] == 1 and corps["rows"][0]["prenom"] == "Dedans"
                 and not {"date_remise", "matricule", "service", "code_poste"} & corps["rows"][0].keys()
                 and corps["rows"][0]["identifiant_interne"] == MARQUEUR + "A")
        parc, _ = resultats[role, "stats_parc_lecture"]
        budget, _ = resultats[role, "previsions_lecture"]
        verifier(f"parc et previsions agreges ({role})", parc["actifs_total"] == 2
                 and parc["renouvellements"]["count"] == 1 and "items" not in parc["renouvellements_12m"]
                 and "items" not in parc["renouvellements"] and budget["total"]["nombre"] == 1
                 and "items" not in budget)
        recherche, _ = resultats[role, "recherche_lecture"]
        verifier(f"recherche perimetree et minimisee ({role})", recherche["total_utilisateurs"] == 1
                 and recherche["total_materiel"] == 2
                 and not {"service", "code_poste", "date_arrivee", "matricule"} & recherche["utilisateurs"][0].keys()
                 and ([t["reference"] for t in recherche.get("tickets", [])] == [ids["ticket"]]
                      if role in ("informatique", "outil") else "tickets" not in recherche))

    corps, _ = resultats["outil", "compteurs_tickets_lecture"]
    stats, _ = resultats["outil", "stats_tickets_lecture"]
    verifier("compteurs et statistiques limites aux deux tickets de l'entite",
             corps["ouverts"] == 2 and stats["activite"]["crees"] == 2)
    renouv, _ = resultats["informatique", "renouvellements_lecture"]
    verifier("renouvellements sans detenteur ni historique", len(renouv["items"]) == 1
             and not {"detenteur", "dernier_report"} & renouv["items"][0].keys())
    fichier, headers = resultats["outil", "pieces_jointes_tickets_lecture"]
    verifier("piece jointe forcee au telechargement avec nom neutre",
             fichier == PJ and "attachment" in headers["Content-Disposition"]
             and "piece-jointe" in headers["Content-Disposition"] and MARQUEUR not in headers["Content-Disposition"]
             and headers.get_content_type() == "application/octet-stream"
             and headers["X-Content-Type-Options"] == "nosniff" and headers["Cache-Control"] == "no-store")


def verifier_refus(ids, outil):
    def get(chemin):
        return appel("GET", chemin, **outil)[:2]

    for chemin in ("/v1/stats", "/v1/previsions", "/v1/stats/tickets", "/v1/renouvellements", "/v1/rapports/detentions"):
        hors = get(f"{chemin}?entite_id={ids['entite_hors']}")
        verifier(f"{chemin} entite hors perimetre et inconnue indiscernables",
                 hors[0] == 404 and hors == get(f"{chemin}?entite_id={ABSENT}"))
    hors = get(f"/v1/materiel/{ids['hors']}")
    verifier("materiel hors perimetre et inconnu indiscernables", hors[0] == 404 and hors == get(f"/v1/materiel/{ABSENT}"))
    ticket_hors = get(f"/v1/tickets/{ids['ticket_hors']}/pieces-jointes/{ids['pj_hors']}")
    verifier("ticket hors perimetre et inconnu indiscernables", ticket_hors[0] == 404
             and ticket_hors == get(f"/v1/tickets/INCONNU/pieces-jointes/{ids['pj_hors']}"))
    piece_hors = get(f"/v1/tickets/{ids['ticket']}/pieces-jointes/{ids['pj_hors']}")
    verifier("un identifiant de piece jointe d'un autre ticket ne donne aucun acces",
             piece_hors[0] == 404 and piece_hors == get(f"/v1/tickets/{ids['ticket']}/pieces-jointes/{ABSENT}"))
    sensible = get(f"/v1/tickets/{ids['ticket_sec']}/pieces-jointes/{ids['pj_sec']}")
    verifier("ticket sensible sans telechargement, reponse identique a une piece jointe inexistante",
             sensible[0] == 404 and sensible == get(f"/v1/tickets/{ids['ticket_sec']}/pieces-jointes/{ABSENT}"))
    verifier("identifiant materiel invalide", get("/v1/materiel/0")[0] == 422)
    verifier("entite invalide", get("/v1/stats?entite_id=0")[0] == 422)
    verifier("periode inversee", get("/v1/stats?du=2030-01-02&au=2030-01-01")[0] == 422)
    terme = MARQUEUR + " Recherche Invalide"
    statut, corps, _ = appel("POST", "/v1/recherche", {"q": terme, "limit": 999}, **outil)
    verifier("recherche invalide sans reflexion du terme", statut == 422 and terme not in json.dumps(corps))
    statut, _, _ = appel("PUT", "/v1/assets/fiche-test", {"type": "Portable"}, **outil)
    verifier("les droits de lecture du jeton outil ne permettent aucune ecriture", statut == 403)
    # Sans jeton, la recherche est refusee avant meme de lire le corps : l'authentification passe avant la validation.
    statut, corps, _ = appel("POST", "/v1/recherche", {"q": MARQUEUR})
    verifier("recherche sans jeton refusee", statut == 401)
    # L'assertion porte sur la reponse de l'appel qui portait MARQUEUR.
    verifier("le refus ne dit rien du champ a corriger", MARQUEUR not in json.dumps(corps))
    statut, corps, _ = appel("POST", "/v1/recherche", {"q": "", "limit": 999})
    verifier("recherche sans jeton refusee meme avec un corps invalide", statut == 401)
    verifier("le refus ne dit rien du champ a corriger", MARQUEUR not in json.dumps(corps))


def verifier_audit(ids, debut):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor == f"api:{MARQUEUR} outil")).all()
        traces = {(ligne.action, ligne.target) for ligne in lignes}
        verifier("fiche materiel, rapport et piece jointe traces avec des identifiants techniques", {
            ("api_fiche_materiel_lue", f"assets/{ids['actif']}"),
            ("api_rapport_detentions_lu", None),
            ("api_piece_jointe_ticket_lue", f"tickets/{ids['ticket_id']}/pieces-jointes/{ids['pj']}"),
        } <= traces and all((ligne.detail or "").startswith("jeton=") for ligne in lignes
                              if ligne.action.startswith("api_")))
        assistant = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor == f"api:{MARQUEUR} assistant",
                                                        AuditLog.action == "api_rapport_detentions_lu")).all()
        comptes = {role: "pour test_" + MARQUEUR.lower() + "_" + role for role in ("informatique", "rh", "lecture")}
        verifier("lecture d'un assistant tracee avec le compte delegant et la delegation",
                 all(any((ligne.detail or "").partition(", ")[2].startswith(compte + ", delegation ") for ligne in assistant)
                     for compte in comptes.values()))
        recherches = session.exec(select(AuditLog).where(AuditLog.id > debut,
                                                         AuditLog.action == "POST /v1/recherche")).all()
        verifier("aucun terme de recherche dans l'audit", not recherches or all(
            ligne.status in (401, 403) and not ligne.detail for ligne in recherches))


def main():
    stockage = []
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
            ids = donnees(session, stockage)
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        droits = DROITS_LECTURES | {"tickets_lecture"}
        _, outil = identifiants(admin, ids, "outil", droits)
        _, ancien = identifiants(admin, ids, "outil", {"assets_lecture", "tickets_lecture"})
        roles = ("informatique", "rh", "lecture")
        id_assistant, assistant = identifiants(admin, ids, "assistant", droits, roles)
        profils = {"outil": {"jeton": outil}, "ancien": {"jeton": ancien}}
        for role in roles:
            profils[role] = {"jeton": assistant, "delegation": delegation(role, id_assistant, admin, ids["entite"])}
        verifier_routes(ids, profils)
        verifier_refus(ids, profils["outil"])
        verifier_audit(ids, debut)
    finally:
        nettoyage(stockage)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
