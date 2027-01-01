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

"""Lectures de donnees personnelles par /v1 (L1 salaries, L2 remises, besoins, postes et VM, L3 tickets,
L4 lectures deja tracees) : une entree par appel, adresse comprise, ecrite avant l'envoi ; journal occupe, elle
part en file ; ni journal ni file, 503 sans donnee. Sur un PostgreSQL reel, verrou de la chaine tenu 40 s.

Usage (dans le conteneur API de test) :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/lectures_tracees_check.py

Strict ASCII. Donnees fictives ZZ, nettoyees en fin d'essai.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from sqlalchemy import delete, func, text
from sqlmodel import Session, col, select

from app import appsettings, audit_chaine, confirmation_regles, edr_socle, lectures_regles
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AssetStatus, Assignment,
                        AssignmentAsset, AuditAttente, AuditLog, Besoin, Entite, ExternalLink, MachineVirtuelle,
                        PosteDemande, PreparationActif, PreparationMouvement, Ticket, TicketNature, User, VmSource, Attachment, ImportLot, Policy, Signature,
                        TicketCorrectif, TicketSecurityDetail, EdrMachine, EdrSource,
                        Application, UserApplication, utcnow)
from app.filestore import store_document

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZL1" + secrets.token_hex(3).upper()
SECRET_TEST = "Zz-" + secrets.token_urlsafe(18) + "-9a"
TERME = "Testeur"
ACTIONS = ("api_salaries_lus", "api_salarie_lu", "api_arrivee_lue", "api_materiel_detenu_lu", "api_parcours_depart_lu",
           "api_recherche_lue", "api_besoins_lus", "api_remises_lues", "api_remise_lue", "api_preparations_lecture",
           "api_preparation_lecture", "api_demande_poste_lue",
           "api_demandes_postes_lues", "api_vm_liste_lue", "api_vm_sources_lues", "api_vm_reglages_lus", "api_vm_lue",
           "api_tickets_lus", "api_ticket_lu", "api_ticket_pieces_lues", "api_edr_changements_lecture")
# L4 : (route, chemin, action, droit) ; les champs {..} viennent des donnees de l'essai
L4 = [("GET /v1/remises/{remise_id}/document", "/v1/remises/{remise}/document", "api_remise_document", "documents_lecture"),
      ("GET /v1/users/{id_externe}/applications", "/v1/users/{ext}/applications", "api_acces_lecture", "applications_lecture"),
      ("GET /v1/tickets/{reference}/pieces-jointes/{pj_id}", "/v1/tickets/{m}-T2/pieces-jointes/{pj}",
       "api_piece_jointe_ticket_lue", "pieces_jointes_tickets_lecture"),
      ("GET /v1/chartes/{policy_id}/fichier", "/v1/chartes/{charte}/fichier", "api_charte_lecture", "chartes_lecture"),
      ("GET /v1/chartes/{policy_id}/source", "/v1/chartes/{charte}/source", "api_charte_lecture", "chartes_lecture"),
      ("GET /v1/tickets/{reference}/securite", "/v1/tickets/{m}-T3/securite", "api_ticket_securite_lecture",
       "tickets_securite_lecture"),
      ("GET /v1/tickets/{reference}/correctif", "/v1/tickets/{m}-T1/correctif", "api_ticket_correctif_lecture",
       "correctifs_lecture"),
      ("GET /v1/tickets/{reference}/correctif/appareils", "/v1/tickets/{m}-T1/correctif/appareils",
       "api_ticket_correctif_appareils_lecture", "correctifs_lecture"),
      ("GET /v1/tickets/{reference}/correctif/propositions-edr", "/v1/tickets/{m}-T1/correctif/propositions-edr",
       "edr_propositions_lecture", "edr_propositions_lecture"),
      ("GET /v1/materiel/{asset_id}", "/v1/materiel/{materiel}", "api_fiche_materiel_lue", "fiche_materiel_lecture"),
      ("GET /v1/rapports/detentions", "/v1/rapports/detentions", "api_rapport_detentions_lu", "detentions_lecture"),
      ("GET /v1/audit", "/v1/audit?limit=2", "api_journal_audit_lu", "audit_lecture"),
      ("GET /v1/audit/integrite", "/v1/audit/integrite", "api_journal_audit_integrite_lue", "audit_lecture"),
      ("GET /v1/revues/acces", "/v1/revues/acces", "api_revue_acces_lu", "revues_acces_lecture"),
      ("GET /v1/revues/anomalies", "/v1/revues/anomalies", "api_revue_anomalies_lues", "revues_acces_lecture"),
      ("GET /v1/revues/retraits", "/v1/revues/retraits", "api_revue_retraits_lus", "revues_retraits_lecture"),
      ("POST /v1/revues/{revue_id}/lignes/recherche", "/v1/revues/{revue}/lignes/recherche", "api_revue_lignes_lues",
       "revues_lecture"),
      ("GET /v1/revues/{revue_id}/rapport", "/v1/revues/{revue}/rapport", "api_revue_rapport_lu", "revues_rapport_lecture"),
      ("GET /v1/rgpd/retention", "/v1/rgpd/retention", "api_rgpd_retention_lue", "rgpd_lecture"),
      ("GET /v1/rgpd/etat", "/v1/rgpd/etat", "api_rgpd_etat_lu", "rgpd_lecture"),
      ("GET /v1/rgpd/purge-audit/etat", "/v1/rgpd/purge-audit/etat", "api_rgpd_purge_audit_etat_lu", "rgpd_lecture"),
      ("GET /v1/rgpd/purge-preview", "/v1/rgpd/purge-preview", "api_rgpd_apercu_purge_lu", "rgpd_lecture"),
      ("GET /v1/rgpd/documents", "/v1/rgpd/documents", "api_rgpd_documents_lus", "rgpd_lecture"),
      ("GET /v1/parametres/etat", "/v1/parametres/etat", "api_etat_certificat_lu", "exploitation_lecture"),
      ("GET /v1/stockage/etat", "/v1/stockage/etat", "api_etat_stockage_lu", "exploitation_lecture"),
      ("GET /v1/sauvegardes/etat", "/v1/sauvegardes/etat", "api_etat_sauvegarde_lu", "exploitation_lecture"),
      ("GET /v1/emails/config", "/v1/emails/config", "api_config_emails_lue", "emails_lecture"),
      ("GET /v1/emails/apercu", "/v1/emails/apercu", "api_apercu_emails_lu", "emails_lecture"),
      ("GET /v1/apropos", "/v1/apropos", "api_apropos_lu", "exploitation_lecture"),
      ("GET /v1/apropos/mise-a-jour", "/v1/apropos/mise-a-jour", "api_mise_a_jour_lue", "exploitation_lecture"),
      ("GET /v1/import/lots/{lot_id}/annulation", "/v1/import/lots/{lot}/annulation", "api_import_annulation_simulee",
       "import_lecture"),
      ("GET /v1/comptes", "/v1/comptes", "api_comptes_lus", "comptes_lecture"),
      ("GET /v1/jetons", "/v1/jetons", "api_jetons_lus", "jetons_lecture"),
      ("GET /v1/entites", "/v1/entites", "api_entites_lues", "entites_lecture"),
      ("GET /v1/entites/{entite_id}", "/v1/entites/{entite}", "api_entite_lue", "entites_lecture")]
INTEGRITE = "GET /v1/audit/integrite"
# Exigent un GLPI joignable : couverts par connecteurs_actions_v1_check et par backend/tests/test_audit_lecture.py
NON_APPELEES = {"POST /v1/glpi/import/apercu", "POST /v1/glpi/export/apercu"}
ACTIONS += tuple(sorted({a for _, _, a, _ in L4}))
REGLAGES_EDR_AVANT: dict = {}
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:220] if detail and not ok else ""))


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        h["Authorization"] = "Bearer " + jeton
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    data = json.dumps(corps).encode("utf-8") if corps is not None else None
    req = urllib.request.Request(B + chemin, data=data, method=methode, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=90)
    except urllib.error.HTTPError as e:
        r = e
    except Exception as e:  # noqa: BLE001
        return 0, type(e).__name__, {}
    with r:
        contenu = r.read()
        try:
            contenu = json.loads(contenu or b"null")
        except ValueError:
            pass
        return r.status, contenu, r.headers


def connexion(nom, mot_de_passe):
    statut, corps, _ = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    if statut != 200:
        sys.exit(f"Connexion de test refusee ({statut})")
    return corps["access_token"]


def dernier_rang():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def traces(depuis, actor=None):
    with Session(engine) as s:
        q = select(AuditLog).where(col(AuditLog.id) > depuis, col(AuditLog.action).in_(ACTIONS)).order_by(col(AuditLog.id))
        if actor:
            q = q.where(AuditLog.actor == actor)
        return list(s.exec(q).all())


def en_attente():
    with Session(engine) as s:
        return s.exec(select(func.count()).select_from(AuditAttente)).one()


def attendre_file_vide(delai=30):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if not en_attente():
            return True
        time.sleep(1)
    return False


def tenir_le_journal():
    connexion_bd = engine.connect()
    connexion_bd.execute(text("SELECT pg_advisory_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    return connexion_bd


def liberer(connexion_bd):
    connexion_bd.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    connexion_bd.close()


def refuser_la_file(actif):
    """La file refuse les traces de lecture : avec le verrou tenu, ni le journal ni l'attente ne sont ecrivables."""
    with engine.begin() as c:
        c.execute(text("ALTER TABLE audit_attente DROP CONSTRAINT IF EXISTS zz_essai_refus"))
        if actif:
            c.execute(text(
                "ALTER TABLE audit_attente ADD CONSTRAINT zz_essai_refus "
                "CHECK (action NOT LIKE 'api%' AND action <> 'edr_propositions_lecture') NOT VALID"
            ))


def donnees():
    with Session(engine) as s:
        dedans, dehors = Entite(code=MARQUEUR + "A", nom=MARQUEUR + "A"), Entite(code=MARQUEUR + "B", nom=MARQUEUR + "B")
        s.add_all([dedans, dehors])
        s.flush()
        salaries = [User(nom=TERME + "ZZ", prenom=f"Fictif{i}", matricule=f"ZZ-TEST-00{i}", service="ZZ Service",
                         email=f"zz-test-00{i}@exemple.test", entite_id=dedans.id) for i in (1, 2, 3)]
        hors = User(nom=TERME + "ZZ", prenom="Dehors", matricule="ZZ-TEST-009", entite_id=dehors.id)
        portable = Asset(identifiant_interne=MARQUEUR, type="Portable", marque=TERME, numero_serie=MARQUEUR,
                         entite_id=dedans.id, statut=AssetStatus.affecte)
        s.add_all([*salaries, hors, portable])
        s.flush()
        remise = Assignment(user_id=salaries[0].id)
        s.add(remise)
        s.flush()
        s.add(AssignmentAsset(assignment_id=remise.id, asset_id=portable.id))
        besoins = [Besoin(user_id=salaries[i].id, type="ZZ Besoin", commentaire="Fictif") for i in (0, 0, 1)]
        nature = s.exec(select(TicketNature.code).order_by(TicketNature.code)).first()

        def ticket(rang, entite, salarie, **champs):
            return Ticket(reference=f"{MARQUEUR}-T{rang}", entite_id=entite.id, user_id=salarie, nature_code=nature,
                          titre="Fictif", **champs)
        tickets = [ticket(1, dedans, salaries[1].id), ticket(2, dedans, None),
                   ticket(3, dedans, salaries[1].id, niveau_securite="incident"), ticket(4, dehors, hors.id)]
        source = VmSource(nom=MARQUEUR)
        s.add_all([*besoins, *tickets, source])
        s.flush()
        vm = MachineVirtuelle(source_id=source.id, id_externe=MARQUEUR, nom=MARQUEUR, note="Fictif")
        s.add(vm)
        # source EDR active avec une machine inconnue du parc : la lecture /v1 a un changement a rendre
        reglages_edr = {cle: appsettings.get(s, cle) for cle in (edr_socle.CLE_ACTIF, edr_socle.CLE_MODE)}
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "csv")
        source_edr = EdrSource(nom=MARQUEUR, mode="csv", derniere_lecture_le=utcnow(), dernier_statut="ok")
        s.add(source_edr)
        s.flush()
        s.add(EdrMachine(source_id=source_edr.id, id_edr=MARQUEUR, nom_hote=MARQUEUR + "-PC"))
        # piece sur le ticket d'incident : sans le masquage, la liste la rendrait. Demande deja traitee : comptee dans lignes.
        s.add(Attachment(entity_type="ticket", entity_id=tickets[2].id, storage_ref=MARQUEUR + "/incident", sha256="0" * 64,
                         mime_type="application/pdf", size_bytes=1, display_name="zz-incident.pdf"))
        s.add(PosteDemande(libelle_propose=MARQUEUR + " traitee", statut="refusee", traite_le=utcnow()))
        s.flush()
        pdf = b"%PDF-1.4 ZZ"
        empreinte = hashlib.sha256(pdf).hexdigest()
        ranger = lambda nom: store_document(f"{MARQUEUR}/{nom}.pdf", pdf)   # noqa: E731
        piece = Attachment(entity_type="ticket", entity_id=tickets[1].id, storage_ref=ranger("piece"), sha256=empreinte,
                           mime_type="application/pdf", size_bytes=len(pdf), display_name="zz.pdf")
        charte = Policy(version="ZZ-V1", titre=MARQUEUR, statut="archivee", entite_id=dedans.id, format_source="pdf",
                        fichier_ref=ranger("charte"), sha256=empreinte, source_ref=ranger("source"), source_sha256=empreinte,
                        source_nom="zz.pdf")
        lot = ImportLot(kind="users", cree_par=MARQUEUR, elements={"ids": {}})
        outil_metier = Application(nom=MARQUEUR, entite_id=dedans.id)
        s.add(outil_metier)
        s.flush()
        s.add_all([piece, charte, lot, UserApplication(user_id=salaries[0].id, application_id=outil_metier.id),
                   Signature(assignment_id=remise.id, ged_reference=ranger("remise"), empreinte_doc=empreinte,
                             audit_json={"type": "remise"}),
                   TicketCorrectif(ticket_id=tickets[0].id, delai_court_jours=1, delai_long_jours=2, alerte_avant_jours=1,
                                   echeance_le=date.today())])
        s.flush()
        prep = PreparationMouvement(
            type="restitution", statut="a_signer", user_id=salaries[0].id, entite_id=dedans.id,
            nouveaux_ids_json=[], anciens_json=[{"asset_id": portable.id, "destination": "rendu"}],
            besoin_ids_json=[], joindre_charte=False, empreinte_etat="0" * 64, cree_par=MARQUEUR,
            expire_le=utcnow() + timedelta(hours=72),
        )
        s.add(prep)
        s.flush()
        s.add(PreparationActif(preparation_id=prep.id, asset_id=portable.id, role="ancien", destination="rendu"))
        ids = {"entite": dedans.id, "salaries": [u.id for u in salaries], "hors": hors.id, "remise": remise.id,
               "tickets": [t.id for t in tickets], "vm": vm.id, "materiel": portable.id, "pj": piece.id,
               "charte": charte.id, "lot": lot.id, "nature": nature, "preparation": prep.id}
        s.commit()
    REGLAGES_EDR_AVANT.update(reglages_edr)
    return ids


def lier(systeme, ids):
    with Session(engine) as s:
        for rang, kikan_id in enumerate([*ids["salaries"], ids["hors"]], 1):
            s.add(ExternalLink(systeme=systeme, objet="user", externe_id=f"{MARQUEUR}-{rang}", kikan_id=kikan_id))
        s.commit()


def jeton(admin, ids, nom, droits, usage="outil", roles=(), globale=False):
    corps = {"nom": f"{MARQUEUR} {nom}", "droits": droits, "entites": [] if globale else [ids["entite"]], "portee_globale": globale, "usage": usage,
             "roles_delegants": list(roles), "jours": 1}
    statut, rendu, _ = appel("POST", "/integrations/tokens", corps, cookie=admin)
    if statut != 201:
        sys.exit(f"Creation du jeton de test refusee ({statut})")
    return rendu["id"], rendu["jeton"]


def routes(ext):
    """(route declaree, methode, chemin reel, corps, action attendue, qui appelle)"""
    u = f"/v1/users/{ext}"
    t = f"/v1/tickets/{MARQUEUR}-T1"
    return [("GET /v1/users", "GET", "/v1/users", None, "api_salaries_lus", "outil"),
            ("GET /v1/users/{id_externe}", "GET", u, None, "api_salarie_lu", "outil"),
            ("GET /v1/users/{id_externe}/arrivee", "GET", u + "/arrivee", None, "api_arrivee_lue", "outil"),
            ("GET /v1/users/{id_externe}/materiel-detenu", "GET", u + "/materiel-detenu", None, "api_materiel_detenu_lu",
             "outil"),
            ("GET /v1/users/{id_externe}/parcours-depart", "GET", u + "/parcours-depart", None, "api_parcours_depart_lu",
             "outil"),
            ("POST /v1/recherche", "POST", "/v1/recherche", {"q": TERME}, "api_recherche_lue", "outil"),
            ("GET /v1/besoins", "GET", "/v1/besoins", None, "api_besoins_lus", "outil"),
            ("GET /v1/remises", "GET", "/v1/remises", None, "api_remises_lues", "outil"),
            ("GET /v1/remises/{remise_id}", "GET", "/v1/remises/{remise}", None, "api_remise_lue", "outil"),
            ("GET /v1/preparations-signature", "GET", "/v1/preparations-signature", None, "api_preparations_lecture", "outil"),
            ("GET /v1/preparations-signature/{preparation_id}", "GET", "/v1/preparations-signature/{preparation}", None,
             "api_preparation_lecture", "outil"),
            ("GET /v1/referentiels/postes/demandes/{demande_id}", "GET", "/v1/referentiels/postes/demandes/{demande}", None,
             "api_demande_poste_lue", "outil"),
            ("GET /v1/parametres/postes/demandes", "GET", "/v1/parametres/postes/demandes", None, "api_demandes_postes_lues",
             "informatique"),
            ("GET /v1/vm", "GET", "/v1/vm", None, "api_vm_liste_lue", "parc"),
            ("GET /v1/vm/sources", "GET", "/v1/vm/sources", None, "api_vm_sources_lues", "parc"),
            ("GET /v1/vm/reglages", "GET", "/v1/vm/reglages", None, "api_vm_reglages_lus", "parc"),
            ("GET /v1/vm/{vm_id}", "GET", "/v1/vm/{vm}", None, "api_vm_lue", "parc"),
            ("GET /v1/tickets", "GET", "/v1/tickets", None, "api_tickets_lus", "outil"),
            ("GET /v1/tickets/{reference}", "GET", t, None, "api_ticket_lu", "outil"),
            ("GET /v1/tickets/{reference}/pieces-jointes", "GET", t + "/pieces-jointes", None, "api_ticket_pieces_lues",
             "outil"),
            ("GET /v1/edr/changements", "GET", "/v1/edr/changements?limit=500", None, "api_edr_changements_lecture",
             "edr")] + [(n, "POST" if n.startswith("POST") else "GET", c.replace("{ext}", ext).replace("{m}", MARQUEUR),
                          {"q": ""} if n.startswith("POST") else None, a, "complet") for n, c, a, _ in L4
                         if n not in NON_APPELEES]


def sans_donnee_personnelle(lignes):
    ecrit = " ".join(f"{e.target} {e.detail}" for e in lignes)
    return not any(v in ecrit for v in (TERME, "Fictif", "ZZ-TEST-", "exemple.test", MARQUEUR))


def essais(admin, ids):
    token_id, outil = jeton(admin, ids, "sync-demo", ["users_lecture", "assets_lecture", "recherche_lecture",
                                                      "besoins_lecture", "remises_lecture", "tickets_lecture",
                                                      "postes_demande"])
    it_id, it = jeton(admin, ids, "informatique", ["postes_validation"], "assistant", ["informatique"], globale=True)
    parc_id, parc = jeton(admin, ids, "parc", ["vm_lecture"], globale=True)
    statut, rendu, _ = appel("POST", "/delegations", {"token_id": it_id}, cookie=admin)
    if statut != 201:
        sys.exit(f"Delegation informatique refusee ({statut})")
    edr_id, edr = jeton(admin, ids, "edr", ["edr_changements_lecture"], globale=True)
    qui = {"edr": {"jeton": edr}, "outil": {"jeton": outil}, "parc": {"jeton": parc}, "informatique": {"jeton": it, "delegation": rendu["delegation"]}}
    numeros = {"outil": token_id, "parc": parc_id, "informatique": it_id, "edr": edr_id}
    complet_id, complet = jeton(admin, ids, "complet", sorted({d for *_, d in L4}), "assistant", ["informatique"],
                                globale=True)
    statut, rendu, _ = appel("POST", "/delegations", {"token_id": complet_id}, cookie=admin)
    if statut != 201:
        sys.exit(f"Delegation complete refusee ({statut})")
    qui["complet"] = {"jeton": complet, "delegation": rendu["delegation"]}
    numeros["complet"] = complet_id
    with Session(engine) as s:
        admin_id = s.exec(select(Account.id).where(Account.username == os.environ.get("TEST_ADMIN_USER", "admin"))).one()
        lier(confirmation_regles.espace_liens(s.get(ApiToken, complet_id).source, admin_id), ids)
    statut, rendu, _ = appel("POST", "/revues", {"titre": MARQUEUR, "entite_ids": [ids["entite"]]}, cookie=admin)
    if statut not in (200, 201):
        sys.exit(f"Revue refusee ({statut} {rendu})")
    revue = rendu["id"]
    lignes = appel("POST", f"/v1/revues/{revue}/lignes/recherche", {"q": ""}, jeton=complet,
                   delegation=qui["complet"]["delegation"])[1]["lignes"]
    appel("POST", f"/revues/{revue}/decisions", {"ids": [ligne["id"] for ligne in lignes], "decision": "maintenu"}, cookie=admin)
    statut, rendu, _ = appel("POST", f"/revues/{revue}/cloturer", cookie=admin)
    if statut != 200:
        sys.exit(f"Cloture refusee ({statut} {rendu})")
    champs = {"{revue}": revue, "{lot}": ids["lot"], "{entite}": ids["entite"], "{materiel}": ids["materiel"],
              "{pj}": ids["pj"], "{charte}": ids["charte"]}
    statut, rendu, _ = appel("POST", "/v1/referentiels/postes/demandes", {"libelle": MARQUEUR + " poste"}, jeton=outil)
    if statut != 202:
        sys.exit(f"Demande de poste refusee ({statut})")
    demande = rendu["id"]
    actor = f"api:{MARQUEUR} sync-demo"
    with Session(engine) as s:
        lier(s.get(ApiToken, token_id).source, ids)
    ext, trois = f"{MARQUEUR}-1", ",".join(map(str, sorted(ids["salaries"])))
    cible = f"users/{ids['salaries'][0]}"
    s1, s2 = sorted(ids["salaries"])[:2]
    t1 = f"tickets/{ids['tickets'][0]}"

    def lectures():
        return [(n, m, c.replace("{remise}", str(ids["remise"])).replace("{demande}", str(demande)).replace("{vm}", str(ids["vm"])).replace("{preparation}", str(ids["preparation"])),
                 corps, a, q) for n, m, c, corps, a, q in resolus()]

    def resolus():
        for n, m, c, corps, a, q in routes(ext):
            for cle, valeur in champs.items():
                c = c.replace(cle, str(valeur))
            yield n, m, c, corps, a, q

    def lire(route, **kwargs):
        return appel(route[1], route[2], route[3], **qui[route[5]], **kwargs)
    # (cible, detail apres le jeton, sans le compte delegant) ; None : detail controle a part
    attendu = {
        "GET /v1/besoins": (None, f"lignes=3 filtre=non ids={s1},{s2}"),
        "GET /v1/remises": (None, f"lignes=1 filtre=non ids={s1}"),
        "GET /v1/remises/{remise_id}": (f"remises/{ids['remise']}", f"lignes=1 filtre=non ids={s1}"),
        "GET /v1/preparations-signature": (None, f"lignes=1 filtre=non ids={s1}"),
        "GET /v1/preparations-signature/{preparation_id}": (f"preparations-signature/{ids['preparation']}", f"lignes=1 filtre=non ids={s1}"),
        "GET /v1/referentiels/postes/demandes/{demande_id}": (f"poste_demandes/{demande}", "lignes=1 filtre=non ids=aucun"),
        "GET /v1/parametres/postes/demandes": (None, None),
        "GET /v1/vm": (None, None),
        "GET /v1/vm/sources": (None, None),
        "GET /v1/vm/reglages": (None, None),
        "GET /v1/vm/{vm_id}": (f"vm/{ids['vm']}", "lignes=1 filtre=non ids=aucun"),
        "GET /v1/tickets": (None, f"lignes=3 filtre=non ids={s2}"),
        "GET /v1/tickets/{reference}": (t1, f"lignes=1 filtre=non ids={s2}"),
        "GET /v1/tickets/{reference}/pieces-jointes": (t1, f"lignes=0 filtre=non ids={s2}"),
        "GET /v1/edr/changements": ("edr/changements", None),
    }
    complements = {"GET /v1/remises/{remise_id}/document": "document remise",
                   "GET /v1/users/{id_externe}/applications": "1 acces",
                   "GET /v1/chartes/{policy_id}/fichier": "fichier pdf version=ZZ-V1",
                   "GET /v1/chartes/{policy_id}/source": "source pdf version=ZZ-V1",
                   "GET /v1/tickets/{reference}/securite": "niveau=incident"}
    show("declaration : les routes essayees et les deux apercus GLPI sont exactement les lectures tracees",
         {r[0] for r in routes(ext)} | NON_APPELEES == set(lectures_regles.LECTURES_TRACEES))
    show("aucune lecture en attente d'un lot", not lectures_regles.LECTURES_A_TRACER, len(lectures_regles.LECTURES_A_TRACER))

    # Criteres 1 et 3 : une entree par appel, sur chaque route
    for route in lectures():
        nom, action, appelant = route[0], route[4], route[5]
        attendre_file_vide()
        debut = dernier_rang()
        statut, _, _ = lire(route)
        with Session(engine) as s:
            ecrites = list(s.exec(select(AuditLog.action).where(col(AuditLog.id) > debut)).all())
        show(f"{nom} : une seule entree au journal, toutes actions", ecrites == [action], (statut, ecrites))
        lignes = traces(debut, actor if appelant == "outil" else f"api:{MARQUEUR} " + ("sync-demo" if appelant == "outil" else appelant))
        show(f"{nom} : 200 et une seule entree {action}", statut == 200 and [e.action for e in lignes] == [action],
             (statut, [e.action for e in lignes]))
        if len(lignes) != 1:
            continue
        e = lignes[0]
        if appelant == "complet":
            show(f"{nom} : statut, adresse et jeton", e.status == 200 and bool(e.ip)
                 and (e.detail or "").startswith(f"jeton={complet_id}") and ", pour " in e.detail, (e.status, e.ip, e.detail))
            if nom in complements:
                recu = (e.detail or "").split(", pour ")[0]
                show(f"{nom} : {complements[nom]}", recu == f"jeton={complet_id} {complements[nom]}", e.detail)
            # la cible d'un ticket de securite ou de correctif reste sa reference, comme avant ce lot
            show(f"{nom} : aucune donnee nominative", sans_donnee_personnelle_brute([e.target and e.target.replace(MARQUEUR, ""),
                                                                                     e.detail]), (e.target, e.detail))
            continue
        if nom in attendu:
            vise, detail = attendu[nom]
            numero = numeros[appelant]
            fin = ", pour " if appelant == "informatique" else ""
            show(f"{nom} : statut, adresse, jeton et cible", e.status == 200 and bool(e.ip) and e.target == vise
                 and (e.detail or "").startswith(f"jeton={numero} "), (e.status, e.ip, e.target, e.detail))
            if detail is not None:
                recu = (e.detail or "").split(", pour ")[0]
                show(f"{nom} : {detail}", recu == f"jeton={numero} {detail}" and fin in e.detail, e.detail)
            show(f"{nom} : identifiants internes seulement", sans_donnee_personnelle(lignes), e.detail)
            continue
        unitaire = "{id_externe}" in nom
        show(f"{nom} : statut, adresse, jeton et cible", e.status == 200 and bool(e.ip)
             and (e.detail or "").startswith(f"jeton={token_id} ") and e.target == (cible if unitaire else None),
             (e.status, e.ip, e.target, e.detail))
        show(f"{nom} : identifiants internes seulement", sans_donnee_personnelle(lignes), e.detail)
        if nom == "GET /v1/users":
            show("liste : lignes=3, filtre=non, les trois identifiants", e.detail == f"jeton={token_id} lignes=3 filtre=non ids={trois}",
                 e.detail)
        if nom == "POST /v1/recherche":
            show("recherche : lignes compte le materiel et les salaries, ids les seuls salaries",
                 e.detail == f"jeton={token_id} lignes=4 filtre=oui ids={trois}", e.detail)

    statut, rendu, _ = appel("GET", "/v1/edr/changements?limit=500", **qui["edr"])
    show("changements EDR : 200 avec la machine de l'essai",
         statut == 200 and MARQUEUR + "-PC" in [p["nom_hote"] for p in rendu["propositions"]], statut)

    # Critere 2 : le terme n'est ecrit nulle part
    debut = dernier_rang()
    statut, _, _ = appel("GET", "/v1/users?recherche=" + urllib.parse.quote(TERME), jeton=outil)
    lignes = traces(debut, actor)
    show("recherche par l'adresse : filtre=oui", statut == 200 and len(lignes) == 1 and " filtre=oui " in (lignes[0].detail or ""))
    with Session(engine) as s:
        tout = list(s.exec(select(AuditLog).where(col(AuditLog.id) > debut)).all()) + list(s.exec(select(AuditAttente)).all())
    show("le terme cherche n'est nulle part au journal", TERME not in " ".join(f"{e.target} {e.detail}" for e in tout))
    debut = dernier_rang()
    statut, _, _ = appel("GET", "/v1/users?recherche=" + MARQUEUR + "rien", jeton=outil)
    lignes = traces(debut, actor)
    show("liste vide tracee : lignes=0", statut == 200 and [e.detail for e in lignes]
         == [f"jeton={token_id} lignes=0 filtre=oui ids=aucun"], [e.detail for e in lignes])

    # Critere 4 : refus sans entree de lecture
    _, sans_droit = jeton(admin, ids, "sans-droit", ["assets_lecture"])
    debut = dernier_rang()
    statut, _, _ = appel("GET", "/v1/users", jeton=sans_droit)
    show("sans users_lecture : 403, aucune entree de lecture", statut == 403 and not traces(debut), statut)
    for chemin in ("", "/arrivee", "/materiel-detenu", "/parcours-depart"):
        statut, _, _ = appel("GET", f"/v1/users/{MARQUEUR}-4{chemin}", jeton=outil)
        show(f"hors perimetre{chemin} : 404, aucune entree de lecture", statut == 404 and not traces(debut), statut)

    # Liste paginee : une entree par page demandee ; reponse vide et filtre traces comme en L1
    debut = dernier_rang()
    statuts = [appel("GET", f"/v1/besoins?limit=2&offset={o}", jeton=outil)[0] for o in (0, 2)]
    details = [e.detail for e in traces(debut, actor)]
    show("deux pages : deux entrees, les seuls salaries de chaque page", statuts == [200, 200] and details
         == [f"jeton={token_id} lignes=2 filtre=non ids={s1}", f"jeton={token_id} lignes=1 filtre=non ids={s2}"], details)
    for chemin in ("/v1/tickets?modifie_depuis=2999-01-01T00:00:00", "/v1/remises?statut=restitue",
                   "/v1/besoins?statut=annule"):
        debut = dernier_rang()
        statut, rendu, _ = appel("GET", chemin, jeton=outil)
        details = [e.detail for e in traces(debut, actor)]
        show(f"vide {chemin} : tracee, filtre=oui", statut == 200 and rendu == []
             and details == [f"jeton={token_id} lignes=0 filtre=oui ids=aucun"], (statut, details))

    # Chaque critere de filtre compte a lui seul
    for chemin in (f"/v1/remises?salarie_id_externe={ext}", f"/v1/remises?materiel_id={ids['materiel']}",
                   "/v1/remises?statut=en_cours", f"/v1/besoins?salarie_id_externe={ext}", "/v1/besoins?statut=demande",
                   "/v1/tickets?statut=nouveau", f"/v1/tickets?nature={ids['nature']}", "/v1/tickets?criticite=moyenne",
                   "/v1/tickets?modifie_depuis=2000-01-01T00:00:00"):
        debut = dernier_rang()
        statut, _, _ = appel("GET", chemin, jeton=outil)
        details = [e.detail or "" for e in traces(debut, actor)]
        show(f"un seul critere {chemin.replace(MARQUEUR, 'ZZ')} : filtre=oui",
             statut == 200 and len(details) == 1 and " filtre=oui " in details[0], (statut, details))

    # lignes compte les demandes en attente ET les demandes traitees
    debut = dernier_rang()
    statut, rendu, _ = appel("GET", "/v1/parametres/postes/demandes", **qui["informatique"])
    details = [e.detail or "" for e in traces(debut)]
    nombres = [len(rendu.get(cle, [])) for cle in ("en_attente", "traitees")] if statut == 200 else [0, 0]
    show("demandes de postes : lignes compte les demandes en attente et traitees",
         min(nombres) >= 1 and len(details) == 1 and f" lignes={sum(nombres)} " in details[0], (statut, nombres, details))

    # Sans droit : reponse inchangee (403), aucune entree ; hors perimetre ou inconnu : 404, aucune entree
    _, aucun = jeton(admin, ids, "aucun-droit", ["assets_lecture"])
    for route in lectures()[6:]:
        refus = (404,) if "purge-audit" in route[0] else (403,)   # reponses d'avant ce lot
        debut = dernier_rang()
        statut, rendu, _ = appel(route[1], route[2], route[3], jeton=aucun)
        show(f"sans droit, {route[0]} : refus inchange sans entree", statut in refus and "detail" in rendu and not traces(debut),
             (statut, rendu))
    for chemin in (f"/v1/tickets/{MARQUEUR}-T4", f"/v1/tickets/{MARQUEUR}-T4/pieces-jointes", "/v1/remises/2147483647"):
        debut = dernier_rang()
        statut, _, _ = appel("GET", chemin, jeton=outil)
        show(f"hors perimetre {chemin} : 404, aucune entree", statut == 404 and not traces(debut), statut)
    debut = dernier_rang()
    statut, rendu, _ = appel("GET", f"/v1/tickets/{MARQUEUR}-T3/pieces-jointes", jeton=outil)
    show("pieces d'un incident : liste vide tracee", statut == 200 and rendu == [] and [e.detail for e in traces(debut, actor)]
         == [f"jeton={token_id} lignes=0 filtre=non ids={s2}"], statut)

    # Critere 3 : assistant delegue par une personne des RH
    assistant_id, assistant = jeton(admin, ids, "assistant", ["users_lecture"], "assistant", ["rh"])
    compte = "zz_" + MARQUEUR.lower() + "_rh"
    statut, rendu, _ = appel("POST", "/auth/accounts", {"username": compte, "password": SECRET_TEST, "role": "rh",
                                                         "entites": [ids["entite"]]}, cookie=admin)
    if statut != 201:
        sys.exit(f"Compte RH refuse ({statut})")
    rh = connexion(compte, SECRET_TEST)
    statut, rendu, _ = appel("POST", "/delegations", {"token_id": assistant_id}, cookie=rh)
    if statut != 201:
        sys.exit(f"Delegation refusee ({statut})")
    delegation = rendu["delegation"]
    with Session(engine) as s:
        compte_id = s.exec(select(Account.id).where(Account.username == compte)).one()
        lier(confirmation_regles.espace_liens(s.get(ApiToken, assistant_id).source, compte_id), ids)
    debut = dernier_rang()
    statut, _, _ = appel("GET", f"/v1/users/{ext}/parcours-depart", jeton=assistant, delegation=delegation)
    lignes = traces(debut)
    show("assistant : cible, compte delegant et delegation", statut == 200 and len(lignes) == 1 and lignes[0].target == cible
         and f", pour {compte}, delegation " in (lignes[0].detail or ""), (statut, [e.detail for e in lignes]))

    # Critere 5 : ni journal ni file
    perdues = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    verrou = tenir_le_journal()
    try:
        refuser_la_file(True)
        for route in lectures():
            nom = route[0]
            statut, rendu, entetes = lire(route)
            if nom == INTEGRITE:   # seule exception : le rapport est rendu, l'entree est comptee perdue
                show(f"ni journal ni file, {nom} : 200 avec le rapport", statut == 200 and "statut" in rendu, (statut, rendu))
                continue
            show(f"ni journal ni file, {nom} : 503, Retry-After, aucune donnee",
                 statut == 503 and bool(entetes.get("Retry-After")) and set(rendu) == {"detail"} and "pas \u00e9t\u00e9 rendue" in rendu["detail"]
                 and sans_donnee_personnelle_brute(rendu), (statut, rendu))
    finally:
        refuser_la_file(False)
        liberer(verrou)
    apres = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    show("lectures refusees non comptees ; verification d'integrite comptee perdue", apres == perdues + 1, (perdues, apres))

    # Critere 6 : journal tenu 40 s, 8 lectures
    attendre_file_vide()
    time.sleep(6)   # fin du passage direct laisse par l'essai precedent : les 8 lectures attendent bien le verrou
    debut = dernier_rang()
    verrou = tenir_le_journal()
    depart = time.monotonic()
    try:
        def chrono(route):
            t0 = time.monotonic()
            statut, _, _ = lire(route)
            return statut, time.monotonic() - t0
        huit = [r for r in lectures() if r[5] == "outil"][-8:]
        with ThreadPoolExecutor(max_workers=8) as pool:
            reponses = list(pool.map(chrono, huit))
        integrite = next(r for r in lectures() if r[0] == INTEGRITE)
        statut, duree = chrono(integrite)
        show("journal tenu, file libre : integrite en 200 en moins de 3 s", statut == 200 and duree < 3, (statut, round(duree, 2)))
        pire = max(d for _, d in reponses)
        show("journal tenu : 8 lectures en 200", all(s == 200 for s, _ in reponses), [s for s, _ in reponses])
        show("journal tenu : chacune en moins de 3 s", pire < 3, f"max {pire:.2f} s")
        print(f"INFO journal tenu : lecture la plus lente {pire:.2f} s")
        time.sleep(max(0, 40 - (time.monotonic() - depart)))
    finally:
        liberer(verrou)
    show("journal libere : file versee", attendre_file_vide())
    show("8 entrees apres versement", len(traces(debut, actor)) == 8, len(traces(debut, actor)))
    verifications = [e for e in traces(debut) if e.action == "api_journal_audit_integrite_lue"]
    show("integrite : une entree apres versement", len(verifications) == 1, len(verifications))
    show("chaine ok", appel("GET", "/audit/integrite", cookie=admin)[1].get("statut") == "ok")

    integrite = next(r for r in lectures() if r[0] == INTEGRITE)
    file_verrouillee(admin, [r for r in lectures() if r[5] == "outil"], outil, actor,
                     lambda: appel(integrite[1], integrite[2], **qui[integrite[5]]))

    # Critere 7 : 301 lectures en une minute
    _, masse = jeton(admin, ids, "masse", ["users_lecture"])
    debut = dernier_rang()
    t0 = time.monotonic()
    statuts = [appel("GET", "/v1/users?limit=1", jeton=masse)[0] for _ in range(301)]
    duree = time.monotonic() - t0
    attendre_file_vide()
    nombre = len(traces(debut, f"api:{MARQUEUR} masse"))
    show("301e lecture en une minute : 429, et exactement 300 entrees", duree < 60 and statuts[:300] == [200] * 300
         and statuts[300] == 429 and nombre == 300, (round(duree), statuts.count(200), statuts[300], nombre))

    verifier_s6_lectures_restantes(admin, ids)


def verifier_s6_lectures_restantes(admin, ids):
    """Sprint S6 : dossier de securite a l'ecran (503 si ni journal ni file) et _lecture_connecteur (200 + perte)."""
    t_sans = ids["tickets"][0]
    t_avec = ids["tickets"][2]
    ref_avec = f"{MARQUEUR}-T3"
    with Session(engine) as s:
        if not s.get(TicketSecurityDetail, t_avec):
            s.add(TicketSecurityDetail(
                ticket_id=t_avec,
                signale_par="informatique",
                sous_categorie="phishing",
                cause_racine="ZZ-S6-CAUSE-SECRETE",
                actions_correctives="ZZ-S6-ACTION-SECRETE",
            ))
            s.commit()

    _, jeton_conn = jeton(admin, ids, "s6-conn", ["connecteurs_lecture"], globale=True)
    actor_conn = f"api:{MARQUEUR} s6-conn"
    compte_rh = "zz_" + MARQUEUR.lower() + "_s6_rh"
    statut_c, _, _ = appel("POST", "/auth/accounts",
                           {"username": compte_rh, "password": SECRET_TEST, "role": "rh"}, cookie=admin)
    show("S6 creation compte rh", statut_c in (200, 201), statut_c)
    cookie_rh = connexion(compte_rh, SECRET_TEST)

    def chrono(*args, **kwargs):
        t0 = time.monotonic()
        statut, rendu, entetes = appel(*args, **kwargs)
        return statut, rendu, entetes, time.monotonic() - t0

    # Criteres 1 et 4 : journal ET file verrouilles
    attendre_file_vide()
    time.sleep(6)
    perdues_avant = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    debut = dernier_rang()
    verrou = tenir_le_journal()
    table = engine.connect()
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        table.execute(text("LOCK TABLE audit_attente IN ACCESS EXCLUSIVE MODE"))
        depart = time.monotonic()
        fut_sec = pool.submit(chrono, "GET", f"/tickets/{t_avec}/securite", cookie=admin)
        fut_sso = pool.submit(chrono, "GET", "/v1/sso/etat", jeton=jeton_conn)
        time.sleep(max(0, 6 - (time.monotonic() - depart)))
        sec_rapide = fut_sec.done()
        sso_rapide = fut_sso.done()
    finally:
        table.rollback()
        table.close()
        liberer(verrou)
    st_sec, r_sec, h_sec, d_sec = fut_sec.result()
    st_sso, r_sso, _, d_sso = fut_sso.result()
    pool.shutdown()
    attendre_file_vide()
    perdues_apres = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    with Session(engine) as s:
        traces_sec_refus = list(s.exec(select(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "ticket_securite_lecture",
            AuditLog.target == ref_avec)).all())
    show("S6 C1 dossier securite journal+file verrouilles : 503 sans champ",
         sec_rapide and st_sec == 503 and bool(h_sec.get("Retry-After"))
         and isinstance(r_sec, dict) and set(r_sec) == {"detail", "code"}
         and r_sec.get("code") == "lecture_non_tracee"
         and "ZZ-S6-CAUSE-SECRETE" not in json.dumps(r_sec) and not traces_sec_refus,
         (sec_rapide, st_sec, round(d_sec, 2), r_sec, len(traces_sec_refus)))
    show("S6 C4 /v1/sso/etat journal+file verrouilles : 200 en < 5 s et 1 perte comptee",
         sso_rapide and st_sso == 200 and d_sso < 5 and isinstance(r_sso, dict) and "configure" in r_sso
         and perdues_apres == perdues_avant + 1,
         (sso_rapide, st_sso, round(d_sso, 2), perdues_avant, perdues_apres))

    # Critere 2 : journal seul bloque -> 200 puis trace versee une fois
    attendre_file_vide()
    time.sleep(6)
    debut = dernier_rang()
    verrou = tenir_le_journal()
    try:
        st_sec2, r_sec2, _ = appel("GET", f"/tickets/{t_avec}/securite", cookie=admin)
    finally:
        liberer(verrou)
    file_ok = attendre_file_vide()
    with Session(engine) as s:
        traces_sec2 = list(s.exec(select(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "ticket_securite_lecture",
            AuditLog.target == ref_avec)).all())
    show("S6 C2 dossier securite journal seul bloque : 200 et 1 trace versee",
         st_sec2 == 200 and isinstance(r_sec2, dict) and r_sec2.get("cause_racine") == "ZZ-S6-CAUSE-SECRETE"
         and file_ok and len(traces_sec2) == 1,
         (st_sec2, file_ok, len(traces_sec2)))

    # Critere 3 : ticket sans dossier -> reponse actuelle sans trace
    debut = dernier_rang()
    st_sans, r_sans, _ = appel("GET", f"/tickets/{t_sans}/securite", cookie=admin)
    attendre_file_vide()
    with Session(engine) as s:
        traces_sans = list(s.exec(select(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "ticket_securite_lecture")).all())
    show("S6 C3 ticket sans dossier : reponse dossier=None sans trace",
         st_sans == 200 and r_sans == {"ticket_id": t_sans, "niveau_securite": "aucun", "dossier": None}
         and not traces_sans, (st_sans, r_sans, len(traces_sans)))

    # Critere 5 : journal libre -> /v1/sso/etat trace api_etat_sso_lu au detail identique (None pour outil)
    debut = dernier_rang()
    st_sso_ok, _, _ = appel("GET", "/v1/sso/etat", jeton=jeton_conn)
    attendre_file_vide()
    with Session(engine) as s:
        traces_sso = list(s.exec(select(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "api_etat_sso_lu",
            AuditLog.actor == actor_conn)).all())
    show("S6 C5 /v1/sso/etat journal libre : 1 trace api_etat_sso_lu detail=None",
         st_sso_ok == 200 and len(traces_sso) == 1 and traces_sso[0].detail is None
         and traces_sso[0].status == 200,
         (st_sso_ok, len(traces_sso), traces_sso[0].detail if traces_sso else None))

    # Critere 6 : droits -> compte rh recoit 403, aucune trace ticket_securite_lecture
    debut = dernier_rang()
    st_rh, _, _ = appel("GET", f"/tickets/{t_avec}/securite", cookie=cookie_rh)
    attendre_file_vide()
    with Session(engine) as s:
        traces_rh = list(s.exec(select(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "ticket_securite_lecture")).all())
    show("S6 C6 compte rh sur dossier securite : 403 sans trace ticket_securite_lecture",
         st_rh == 403 and not traces_rh, (st_rh, len(traces_rh)))


def file_verrouillee(admin, lectures_outil, outil, actor, verifier_integrite):
    """Journal ET file verrouilles 40 s : les lectures refusent vite sans figer le reste ; audit() attend toujours."""
    attendre_file_vide()
    time.sleep(6)   # fin du passage direct
    perdues = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    debut = dernier_rang()
    nom = f"{MARQUEUR}-attente"

    def chrono(*args, **kwargs):
        t0 = time.monotonic()
        statut, rendu, entetes = appel(*args, **kwargs)
        return statut, rendu, entetes, time.monotonic() - t0

    verrou = tenir_le_journal()
    table = engine.connect()
    pool = ThreadPoolExecutor(max_workers=24)
    try:
        table.execute(text("LOCK TABLE audit_attente IN ACCESS EXCLUSIVE MODE"))
        depart = time.monotonic()
        vingt = (lectures_outil * 2)[:20]
        lectures = [pool.submit(chrono, r[1], r[2], r[3], jeton=outil) for r in vingt]
        time.sleep(0.5)
        moi = pool.submit(chrono, "GET", "/auth/me", cookie=admin)
        reponses = [f.result() for f in lectures]
        s_moi, _, _, d_moi = moi.result()
        pire = max(d for *_, d in reponses)
        print(f"INFO journal et file tenus : lecture la plus lente {pire:.2f} s, /auth/me {d_moi:.2f} s")
        show("journal et file tenus : 20 lectures en 503 avec Retry-After",
             all(s == 503 and e.get("Retry-After") for s, _, e, _ in reponses), [s for s, *_ in reponses])
        show("journal et file tenus : aucune donnee", all(set(r) == {"detail"} and sans_donnee_personnelle_brute(r)
                                                          for _, r, _, _ in reponses))
        show("journal et file tenus : chaque lecture en moins de 12 s", pire < 12, f"max {pire:.2f} s")
        show("journal et file tenus : /auth/me en moins de 5 s", s_moi == 200 and d_moi < 5, (s_moi, round(d_moi, 2)))
        t0 = time.monotonic()
        statut, rendu, entetes = verifier_integrite()
        d_integrite = time.monotonic() - t0
        show("file illisible : integrite en 503 avec Retry-After, sans rapport, en moins de 12 s",
             statut == 503 and bool(entetes.get("Retry-After")) and set(rendu) == {"detail"} and d_integrite < 12,
             (statut, round(d_integrite, 2), rendu))
        ecriture = pool.submit(chrono, "POST", "/applications", {"nom": nom}, cookie=admin)
        time.sleep(max(0, 40 - (time.monotonic() - depart)))
        show("journal et file tenus : l'ecriture tracee par audit() attend toujours", not ecriture.done())
    finally:
        table.rollback()
        table.close()
        liberer(verrou)
    statut, rendu, _, duree = ecriture.result()
    pool.shutdown()
    attendre_file_vide()
    with Session(engine) as s:
        ecrites = s.exec(select(func.count()).select_from(AuditLog).where(
            col(AuditLog.id) > debut, AuditLog.action == "POST /applications")).one()
    show("verrous leves : l'ecriture aboutit et sa trace est au journal", statut in (200, 201) and ecrites == 1,
         (statut, round(duree), ecrites))
    show("aucune entree comptee perdue", appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"] == perdues)
    show("lectures refusees : aucune entree", not traces(debut, actor), len(traces(debut, actor)))
    if statut in (200, 201):
        appel("DELETE", f"/applications/{rendu['id']}", cookie=admin)


def sans_donnee_personnelle_brute(rendu):
    return not any(v in json.dumps(rendu) for v in (TERME, "Fictif", "ZZ-TEST-", "exemple.test"))


def nettoyage():
    refuser_la_file(False)
    with Session(engine) as s:
        for cle, valeur in REGLAGES_EDR_AVANT.items():
            appsettings.put(s, cle, valeur)
        sources_edr = select(EdrSource.id).where(col(EdrSource.nom) == MARQUEUR)
        s.execute(delete(EdrMachine).where(col(EdrMachine.source_id).in_(sources_edr)))
        s.execute(delete(EdrSource).where(col(EdrSource.nom) == MARQUEUR))
        tokens = select(ApiToken.id).where(col(ApiToken.nom).startswith(MARQUEUR))
        comptes = select(Account.id).where(col(Account.username).startswith("zz_" + MARQUEUR.lower()))
        salaries = select(User.id).join(Entite, User.entite_id == Entite.id).where(col(Entite.code).startswith(MARQUEUR))
        remises = select(Assignment.id).where(col(Assignment.user_id).in_(salaries))
        tickets = select(Ticket.id).where(col(Ticket.reference).startswith(MARQUEUR))
        sources = select(VmSource.id).where(col(VmSource.nom) == MARQUEUR)
        for requete in (
            delete(Attachment).where(Attachment.entity_type == "ticket", col(Attachment.entity_id).in_(tickets)),
            delete(TicketSecurityDetail).where(col(TicketSecurityDetail.ticket_id).in_(tickets)),
            delete(Signature).where(col(Signature.assignment_id).in_(remises)),
            delete(Policy).where(col(Policy.titre) == MARQUEUR),
            delete(ImportLot).where(col(ImportLot.cree_par) == MARQUEUR),
            delete(UserApplication).where(col(UserApplication.user_id).in_(salaries)),
            delete(Application).where(col(Application.nom) == MARQUEUR),
            delete(PosteDemande).where(col(PosteDemande.libelle_propose).startswith(MARQUEUR)),
            delete(Ticket).where(col(Ticket.reference).startswith(MARQUEUR)),
            delete(Besoin).where(col(Besoin.user_id).in_(salaries)),
            delete(MachineVirtuelle).where(col(MachineVirtuelle.source_id).in_(sources)),
            delete(VmSource).where(col(VmSource.nom) == MARQUEUR),
            delete(ApiDelegation).where(col(ApiDelegation.token_id).in_(tokens)),
            delete(ApiTokenScope).where(col(ApiTokenScope.token_id).in_(tokens)),
            delete(ApiToken).where(col(ApiToken.id).in_(tokens)),
            delete(AccountScope).where(col(AccountScope.account_id).in_(comptes)),
            delete(Account).where(col(Account.id).in_(comptes)),
            delete(ExternalLink).where(col(ExternalLink.externe_id).startswith(MARQUEUR)),
            delete(AssignmentAsset).where(col(AssignmentAsset.assignment_id).in_(remises)),
            delete(Assignment).where(col(Assignment.id).in_(remises)),
            delete(PreparationActif).where(col(PreparationActif.preparation_id).in_(select(PreparationMouvement.id).where(col(PreparationMouvement.user_id).in_(salaries)))),
            delete(PreparationMouvement).where(col(PreparationMouvement.user_id).in_(salaries)),
            delete(Asset).where(col(Asset.identifiant_interne) == MARQUEUR),
            delete(User).where(col(User.id).in_(salaries)),
            delete(Entite).where(col(Entite.code).startswith(MARQUEUR)),
        ):
            s.execute(requete)
        s.commit()


admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ.get("TEST_ADMIN_PASSWORD", ""))
try:
    essais(admin, donnees())
finally:
    nettoyage()
print(f"ECHECS: {fails}")
sys.exit(1 if fails else 0)
