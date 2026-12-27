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

"""Appareils d'un ticket de correctif (etapes 4 et 5 du lot T2), de bout en bout : droits a l'ecran et sur /v1, ajout, pilote,
deploiement general, traitement cas par cas, cloture, ecritures simultanees, suppression d'un materiel, anonymisation. Donnees fictives ZZCA* uniquement,
nettoyees en fin d'execution. ASCII strict.
"""
import json
import os
import pathlib
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from app import filestore, import_undo, tickets as svc  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, Assignment, AssignmentAsset, Attachment,  # noqa: E402
                        AuditAttente, AuditLog,
                        Confirmation, Entite, ExternalLink, ImportLot, Ticket, TicketComment, TicketCorrectif, TicketCorrectifAppareil, TicketNature,  # noqa: E402
                        TicketPropositionIA, TicketSecurityDetail, User, Poste, PosteDemande)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
fails = 0
tickets_crees = []


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail and not ok else ""))


def call(method, path, payload=None, cookie=None, bearer=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def joindre(ticket, cookie=None, bearer=None):
    """Piece jointe (multipart) sur un ticket, a l'ecran (identifiant) ou sur /v1 (reference) : rend le statut."""
    bord = "zzcaBord"
    corps = (f'--{bord}\r\nContent-Disposition: form-data; name="file"; filename="zzca.txt"\r\n'
             f'Content-Type: text/plain\r\n\r\nZZCA\r\n--{bord}--\r\n').encode()
    entetes = {"Content-Type": "multipart/form-data; boundary=" + bord}
    if bearer:
        entetes["Authorization"] = "Bearer " + bearer
    else:
        entetes.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    url = f"{B}/v1/tickets/{ticket}" if bearer else f"{B}/tickets/{ticket}"
    req = urllib.request.Request(url + "/pieces-jointes", data=corps, method="POST", headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    assert s == 200, (user, s)
    return b["access_token"]


def jeton(adm, nom, droits, *, assistant=False, entites=None):
    corps = {"nom": nom, "source": nom.lower().replace("_", "-"), "droits": droits, "duree_jours": 30, "mode_strict": True,
             "usage": "assistant" if assistant else "outil", "portee_globale": entites is None}
    if assistant:
        corps["roles_delegants"] = ["informatique"]
    if entites is not None:
        corps["entites"] = entites
    s, b = call("POST", "/integrations/tokens", corps, cookie=adm)
    assert s == 201, (nom, s, b)
    return b["id"], b["jeton"]


def attendre_file():
    """Les traces du correctif passent par la file d'attente : au journal environ une seconde plus tard."""
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        with Session(engine) as s:
            if s.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.3)


def audits(reference, depuis):
    attendre_file()
    with Session(engine) as s:
        return [(a.action, a.detail or "") for a in s.exec(
            select(AuditLog).where(AuditLog.target == reference, AuditLog.id > depuis).order_by(AuditLog.id)).all()]


def dernier_audit():
    attendre_file()
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def lignes(ticket_id):
    with Session(engine) as s:
        return [x.model_dump() for x in s.exec(select(TicketCorrectifAppareil).where(
            TicketCorrectifAppareil.ticket_id == ticket_id).order_by(TicketCorrectifAppareil.id)).all()]


def etats(ticket_id):
    return [x["etat"] for x in lignes(ticket_id)]


def cleanup():
    with Session(engine) as s:
        toks = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZCA%"))).all()]
        for modele in (Confirmation, ApiDelegation, ApiTokenScope):
            for x in s.exec(select(modele).where(modele.token_id.in_(toks))).all():
                s.delete(x)
        s.flush()
        for t in s.exec(select(ApiToken).where(ApiToken.id.in_(toks))).all():
            s.delete(t)
        for x in s.exec(select(ExternalLink).where(ExternalLink.systeme.like("zzca%"))).all():
            s.delete(x)
        ids_tickets = set(s.exec(select(Ticket.id).where(Ticket.titre.like("ZZCA%"))).all()) | set(tickets_crees)
        for tid in ids_tickets:
            for modele in (TicketComment, TicketCorrectifAppareil, TicketCorrectif, TicketSecurityDetail, TicketPropositionIA):
                for x in s.exec(select(modele).where(modele.ticket_id == tid)).all():
                    s.delete(x)
            for x in s.exec(select(Attachment).where(Attachment.entity_type == "ticket", Attachment.entity_id == tid)).all():
                s.delete(x)
            s.flush()
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        for modele, colonne in ((PosteDemande, PosteDemande.libelle_propose), (Poste, Poste.libelle)):
            for x in s.exec(select(modele).where(colonne.like("ZZCA%"))).all():
                s.delete(x)
            s.flush()
        for x in s.exec(select(ImportLot).where(ImportLot.cree_par == "zzca")).all():
            s.delete(x)
        s.flush()
        salaries = select(User.id).where(User.matricule.like("ZZ-TEST-CA%"))
        remises = s.exec(select(Assignment).where(Assignment.user_id.in_(salaries))).all()
        for r in remises:
            for x in s.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == r.id)).all():
                s.delete(x)
        s.flush()
        for r in remises:
            s.delete(r)
        s.flush()
        for x in s.exec(select(Asset).where(Asset.identifiant_interne.like("ZZCA-%"))).all():
            s.delete(x)
        for a in s.exec(select(Account).where(Account.username.like("zzca_%"))).all():
            for x in s.exec(select(AccountScope).where(AccountScope.account_id == a.id)).all():
                s.delete(x)
            s.flush()
            s.delete(a)
        s.flush()
        for u in s.exec(select(User).where(User.matricule.like("ZZ-TEST-CA%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZCA%"))).all():
            s.delete(e)
        s.commit()


def en_parallele(*appels):
    sorties = [None] * len(appels)

    def lancer(i):
        sorties[i] = appels[i]()

    fils = [threading.Thread(target=lancer, args=(i,)) for i in range(len(appels))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return sorties


def attendre_blocages(nombre, pid_bloquant):
    """Attend que `nombre` requetes soient arretees sur un verrou."""
    requete = text(
        "WITH RECURSIVE attentes AS ("
        " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
        "), bloques(pid, bloquant) AS ("
        " SELECT pid, unnest(bloquants) FROM attentes"
        " UNION"
        " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
        " JOIN attentes a ON a.pid = b.bloquant)"
        " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
    )
    for _ in range(100):
        with engine.connect() as c:
            if c.execute(requete, {"pid_bloquant": pid_bloquant}).scalar() >= nombre:
                return True
        time.sleep(0.05)
    return False


def lancer_en_retenant(requete, parametres, *appels):
    """Une transaction tient un verrou pendant que les appels demarrent dans l'ordre et s'arretent, puis le rend."""
    sorties, bloques = [None] * len(appels), []

    def lancer(i):
        try:
            sorties[i] = appels[i]()
        except Exception as exc:  # noqa: BLE001
            sorties[i] = type(exc).__name__

    fils = [threading.Thread(target=lancer, args=(i,)) for i in range(len(appels))]
    with engine.connect() as c:
        tenue = c.begin()
        c.execute(text(requete), parametres)
        pid_bloquant = c.execute(text("SELECT pg_backend_pid()")).scalar()
        for attendus, f in enumerate(fils, 1):
            f.start()
            bloques.append(attendre_blocages(attendus, pid_bloquant))
        tenue.commit()
    for f in fils:
        f.join()
    return bloques, sorties


# Chaque preparation rend l'appel qui supprime : seul cet appel est joue en concurrence.
def lot_a_l_ecran(ids, adm, jeton_v1):
    return lambda: call("POST", "/assets/suppression-lot", {"ids": ids, "simulation": False}, cookie=adm)[0]


def lot_v1(ids, adm, jeton_v1):
    bearer, delegation = jeton_v1
    s, b = call("POST", "/v1/materiel/suppression-lot?dry_run=true", {"ids": ids}, bearer=bearer, delegation=delegation)
    assert s == 200 and b.get("confirmation"), (s, b)
    url = "/confirmations/" + b["confirmation"]["id"]
    s, carte = call("GET", url, cookie=adm)
    assert s == 200, (s, carte)
    return lambda: call("POST", url + "/valider", {"empreinte": carte["empreinte"]}, cookie=adm)[0]


def annulation_d_import(ids, adm, jeton_v1):
    with Session(engine) as s:
        lot = ImportLot(cree_par="zzca", kind="materiel", elements={"ids": {"actif": ids}})
        s.add(lot)
        s.commit()
        url = f"/import/lots/{lot.id}/annuler"
    return lambda: call("POST", url, cookie=adm)[0]


def un_seul_a_l_ecran(ids, adm, jeton_v1):
    return lambda: call("DELETE", f"/assets/{ids[0]}", cookie=adm)[0]


def un_seul_v1(ids, adm, jeton_v1):
    bearer, delegation = jeton_v1
    s, b = call("DELETE", f"/v1/materiel/{ids[0]}?dry_run=true", bearer=bearer, delegation=delegation)
    assert s == 200 and b.get("confirmation"), (s, b)
    url = "/confirmations/" + b["confirmation"]["id"]
    carte = call("GET", url, cookie=adm)[1]
    return lambda: call("POST", url + "/valider", {"empreinte": carte["empreinte"]}, cookie=adm)[0]


def recreer_la_cle_materiel_des_tickets():
    """Apres une restauration, PostgreSQL peut vider les lignes avant tickets.asset_id : on reproduit cet ordre."""
    trouver = text("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                   "WHERE confrelid = 'assets'::regclass AND conrelid = 'tickets'::regclass")
    with engine.begin() as c:
        nom, definition = c.execute(trouver).one()
        c.execute(text(f"ALTER TABLE tickets DROP CONSTRAINT {nom}"))
        c.execute(text(f"ALTER TABLE tickets ADD CONSTRAINT {nom} {definition}"))


SUPPRESSIONS = (("lot a l'ecran", lot_a_l_ecran), ("lot /v1", lot_v1), ("annulation d'un import", annulation_d_import))


def anonymiser(*ticket_ids):
    """Comme la purge RGPD des tickets clos : tous les tickets dans la meme transaction."""
    with Session(engine) as s:
        for tid in ticket_ids:
            t = s.get(Ticket, tid)
            t.statut, t.ferme_le = "ferme", datetime(2000, 1, 1)
            s.add(t)
        s.commit()

    def appel():
        with Session(engine) as s:
            return 200 if svc.purger_tickets_clos(s, "zzca", ids=list(ticket_ids)) == len(ticket_ids) else 0

    return appel


def creer_paire(nom, entite_id):
    with Session(engine) as s:
        paire = [Asset(identifiant_interne=f"ZZCA-{nom}-{n}", type="ZZCA poste", entite_id=entite_id) for n in (1, 2)]
        s.add_all(paire)
        s.commit()
        return [a.id for a in paire]


def materiel_supprime_pendant_un_ticket(adm, entite_id, ouvrir, jeton_suppression):
    """Choisir comme materiel d'un ticket celui qu'on supprime : ni interblocage ni 500, et rien d'ecrit a moitie."""
    jeton_tickets = jeton(adm, "ZZCA_TKT", ["tickets_ecriture", "tickets_creation"])[1]
    suppressions = SUPPRESSIONS + (("un seul a l'ecran", un_seul_a_l_ecran), ("un seul /v1", un_seul_v1))

    def etat(tid):
        with Session(engine) as s:
            t = s.get(Ticket, tid)
            return t.asset_id, t.criticite

    def existe(asset_id):
        with Session(engine) as s:
            return s.get(Asset, asset_id) is not None

    def modifier_a_l_ecran(nom, asset_id):
        tid = ouvrir("mat " + nom)[0]
        corps = {"asset_id": asset_id, "criticite": "critique"}
        return tid, lambda: call("PUT", f"/tickets/{tid}", corps, cookie=adm)[0]

    def modifier_v1(nom, asset_id):
        url, corps = "/v1/tickets/zzca-" + nom, {"nature_code": "correctif_securite", "titre": "ZZCA v1 " + nom}
        s, b = call("PUT", url, corps, bearer=jeton_tickets)
        assert s == 200, (s, b)
        tickets_crees.append(b["id"])
        with Session(engine) as session:
            identifiant = session.get(Asset, asset_id).identifiant_interne
        corps = {**corps, "criticite": "critique", "asset_identifiant": identifiant}
        return b["id"], lambda: call("PUT", url, corps, bearer=jeton_tickets)[0]

    def creer_a_l_ecran(nom, asset_id):
        corps = {"nature_code": "autre", "titre": "ZZCA neuf " + nom, "description": "ZZCA", "asset_id": asset_id}
        return "ZZCA neuf " + nom, lambda: call("POST", "/tickets", corps, cookie=adm)[0]

    def creer_v1(nom, asset_id):
        with Session(engine) as session:
            identifiant = session.get(Asset, asset_id).identifiant_interne
        corps = {"nature_code": "autre", "titre": "ZZCA neuf " + nom, "asset_identifiant": identifiant}
        return "ZZCA neuf " + nom, lambda: call("PUT", "/v1/tickets/zzca-" + nom, corps, bearer=jeton_tickets)[0]

    def crees(titre):
        with Session(engine) as s:
            return s.exec(select(func.count(Ticket.id)).where(Ticket.titre == titre)).one()

    verrou_ticket = "SELECT id FROM tickets WHERE id = :i FOR UPDATE"
    for i, (nom, preparer) in enumerate(suppressions):
        # La modification arrive la premiere : le materiel est deja une ligne du ticket, que la suppression verrouille.
        for voie, (cle, modifier) in enumerate((("ecran", modifier_a_l_ecran), ("/v1", modifier_v1))):
            paire = creer_paire(f"M{i}{voie}a", entite_id)
            tid, ecrire = modifier(f"a{i}{voie}", paire[0])
            s, b = call("POST", f"/tickets/{tid}/correctif/appareils", {"asset_ids": [paire[0]]}, cookie=adm)
            assert s == 200, (s, b)
            supprimer = preparer(paire, adm, jeton_suppression)
            bloques, sorties = lancer_en_retenant(verrou_ticket, {"i": tid}, ecrire, supprimer)
            show(f"modification {cle} puis suppression ({nom}) : ni interblocage ni 500",
                 bloques == [True, True] and sorties[0] == 200 and sorties[1] in (200, 204, 409)
                 and etat(tid) == ((None, "critique") if not existe(paire[0]) else (paire[0], "critique")),
                 (bloques, sorties, etat(tid), existe(paire[0])))

        # La suppression arrive la premiere et attend un autre ticket qui cite le materiel.
        for voie, (cle, preparer_ecriture) in enumerate((("modification a l'ecran", modifier_a_l_ecran),
                                                         ("modification /v1", modifier_v1),
                                                         ("creation a l'ecran", creer_a_l_ecran), ("creation /v1", creer_v1))):
            paire = creer_paire(f"M{i}{voie}b", entite_id)
            temoin = ouvrir(f"temoin {i} {voie}")[0]
            s, b = call("PUT", f"/tickets/{temoin}", {"asset_id": paire[0]}, cookie=adm)
            assert s == 200, (s, b)
            sujet, ecrire = preparer_ecriture(f"b{i}{voie}", paire[0])
            avant = etat(sujet) if cle.startswith("modification") else 0
            supprimer = preparer(paire, adm, jeton_suppression)
            bloques, sorties = lancer_en_retenant(verrou_ticket, {"i": temoin}, supprimer, ecrire)
            apres = etat(sujet) if cle.startswith("modification") else crees(sujet)
            show(f"suppression ({nom}) puis {cle} : refus et rien d'ecrit",
                 bloques == [True, True] and sorties[0] in (200, 204) and sorties[1] == (422 if "/v1" in cle else 404)
                 and apres == avant,
                 (bloques, sorties, avant, apres))


def ticket_face_aux_autres_ecritures(adm, entite_id, autre_entite_id):
    """Ticket contre une remise, la suppression de son materiel, sa cloture ou la suppression du salarie."""
    jeton_tickets = jeton(adm, "ZZCA_TKS", ["tickets_ecriture", "tickets_creation"])[1]
    jeton_borne = jeton(adm, "ZZCA_TKB", ["tickets_ecriture", "tickets_creation"], entites=[entite_id])[1]
    numeros = iter(range(1, 100))

    def salarie():
        n = next(numeros)
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-CAV{n}", "nom": f"ZZCAV{n}", "prenom": "Test",
                                       "email": f"zzca.v{n}@exemple.test", "entite_id": entite_id}, cookie=adm)
        assert s == 201, (s, u)
        return u["id"], f"ZZ-TEST-CAV{n}"

    def materiel():
        return creer_paire(f"V{next(numeros)}", entite_id)[0]

    def identifiant(asset_id):
        with Session(engine) as s:
            return s.get(Asset, asset_id).identifiant_interne

    def etat(tid):
        with Session(engine) as s:
            t = s.get(Ticket, tid)
            return t.asset_id, t.criticite, t.nature_code

    def nombre(titre):
        with Session(engine) as s:
            return s.exec(select(func.count(Ticket.id)).where(Ticket.titre == titre)).one()

    def v1(cle, corps, bearer=jeton_tickets):
        return call("PUT", "/v1/tickets/" + cle, corps, bearer=bearer)

    def ticket(voie, **champs):
        """Ticket ouvert par la voie donnee ; rend son id et l'appel qui le modifie par la meme voie."""
        cle = f"zzca-v{next(numeros)}"
        asset_id, matricule = champs.get("asset_id"), champs.pop("matricule", None)
        if voie == "ecran":
            s, t = call("POST", "/tickets", {"nature_code": "autre", "titre": "ZZCA " + cle, "description": "ZZCA", **champs},
                        cookie=adm)
            assert s == 201, (s, t)
            tickets_crees.append(t["id"])
            return t["id"], lambda m: (lambda: call("PUT", f"/tickets/{t['id']}", m, cookie=adm)[0])
        corps = {"nature_code": "autre", "titre": "ZZCA " + cle}
        if asset_id:
            corps["asset_identifiant"] = identifiant(asset_id)
        if matricule:
            corps["demandeur_matricule"] = matricule
        s, t = v1(cle, corps)
        assert s == 200, (s, t)
        tickets_crees.append(t["id"])

        def modifier(m):
            envoi = {**corps, **{k: v for k, v in m.items() if k != "asset_id"}}
            if "asset_id" in m:
                envoi["asset_identifiant"] = identifiant(m["asset_id"])
            return lambda: v1(cle, envoi)[0]

        return t["id"], modifier

    def remise(user_id, asset_id):
        return lambda: call("POST", "/assignments", {"user_id": user_id, "asset_ids": [asset_id], "sans_charte": True},
                            cookie=adm)[0]

    verrou_materiel = "SELECT id FROM assets WHERE id = :i FOR UPDATE"
    verrou_ticket = "SELECT id FROM tickets WHERE id = :i FOR UPDATE"
    for voie in ("ecran", "/v1"):
        (uid, matricule), asset_id, titre = salarie(), materiel(), f"ZZCA remise creation {voie}"
        corps = {"nature_code": "autre", "titre": titre}
        if voie == "ecran":
            creation = {**corps, "description": "ZZCA", "asset_id": asset_id, "user_id": uid}
            creer = lambda: call("POST", "/tickets", creation, cookie=adm)[0]  # noqa: E731
        else:
            creation = {**corps, "asset_identifiant": identifiant(asset_id), "demandeur_matricule": matricule}
            creer = lambda: v1(f"zzca-v{next(numeros)}", creation)[0]  # noqa: E731
        bloques, sorties = lancer_en_retenant(verrou_materiel, {"i": asset_id}, creer, remise(uid, asset_id))
        show(f"creation {voie} puis remise du meme materiel : les deux aboutissent",
             bloques == [True, True] and sorties[0] in (200, 201) and sorties[1] == 201 and nombre(titre) == 1,
             (bloques, sorties, nombre(titre)))

        (uid, matricule), asset_id = salarie(), materiel()
        tid, modifier = ticket(voie, **({"user_id": uid} if voie == "ecran" else {"matricule": matricule}))
        ecrire = modifier({"asset_id": asset_id, "criticite": "critique"})
        bloques, sorties = lancer_en_retenant(verrou_materiel, {"i": asset_id}, ecrire, remise(uid, asset_id))
        show(f"modification {voie} (materiel et criticite) puis remise : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 201] and etat(tid)[:2] == (asset_id, "critique"),
             (bloques, sorties, etat(tid)))

        asset_id = materiel()
        tid, modifier = ticket(voie, asset_id=asset_id)
        bloques, sorties = lancer_en_retenant(verrou_ticket, {"i": tid}, modifier({"nature_code": "correctif_securite"}),
                                              un_seul_a_l_ecran([asset_id], adm, None))
        show(f"passage en nature correctif {voie} puis suppression du materiel : ni interblocage ni 500",
             bloques == [True, True] and sorties[0] == 200 and sorties[1] in (200, 204)
             and etat(tid)[::2] == (None, "correctif_securite"), (bloques, sorties, etat(tid)))

        for libelle, ecriture, attendu in (("clos", "statut = 'ferme'", 409), ("anonymise", "anonymise_le = now()", 404)):
            tid, modifier = ticket(voie)
            avant = etat(tid)
            if (voie, libelle) == ("/v1", "clos"):
                attendu = 200  # le contrat /v1 annonce inchange pour un ticket clos
            bloques, sorties = lancer_en_retenant(f"UPDATE tickets SET {ecriture} WHERE id = :i", {"i": tid},
                                                  modifier({"criticite": "critique"}))
            show(f"ticket {libelle} pendant l'attente d'une modification {voie} : {attendu}, rien d'ecrit",
                 bloques == [True] and sorties == [attendu] and etat(tid) == avant,
                 (bloques, sorties, avant, etat(tid)))

        (uid, matricule), titre = salarie(), f"ZZCA salarie supprime {voie}"
        corps = {"nature_code": "autre", "titre": titre}
        if voie == "ecran":
            creation = {**corps, "description": "ZZCA", "user_id": uid}
            creer = lambda: call("POST", "/tickets", creation, cookie=adm)[0]  # noqa: E731
        else:
            creation = {**corps, "demandeur_matricule": matricule}
            creer = lambda: v1(f"zzca-v{next(numeros)}", creation)[0]  # noqa: E731
        bloques, sorties = lancer_en_retenant("DELETE FROM users WHERE id = :i", {"i": uid}, creer)
        show(f"salarie supprime pendant une creation {voie} : 404, aucun ticket",
             bloques == [True] and sorties == [404] and nombre(titre) == 0, (bloques, sorties, nombre(titre)))

    asset_id = materiel()
    s, b = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCA fiche", "description": "ZZCA",
                                     "asset_id": asset_id}, cookie=adm)
    assert s == 201, (s, b)
    tickets_crees.append(b["id"])
    fiche = lambda: call("PUT", f"/tickets/{b['id']}/correctif", {"importance_choisie": "critique", "analyse": "ZZCA"},  # noqa: E731
                         cookie=adm)[0]
    bloques, sorties = lancer_en_retenant(verrou_ticket, {"i": b["id"]}, fiche, un_seul_a_l_ecran([asset_id], adm, None))
    show("fiche correctif puis suppression du materiel : ni interblocage ni 500",
         bloques == [True, True] and sorties[0] == 200 and sorties[1] in (200, 204) and etat(b["id"])[:2] == (None, "critique"),
         (bloques, sorties, etat(b["id"])))

    # Le jeton borne a l'entite A a vu le materiel ou le salarie en A ; ils en sortent avant le verrou.
    changer = ("WITH v AS (SELECT id FROM {t} WHERE id = :i FOR UPDATE) "
               "UPDATE {t} SET entite_id = :e FROM v WHERE {t}.id = v.id")
    for objet, table, refus in (("materiel", "assets", 422), ("salarie", "users", 404)):
        (uid, matricule), asset_id, titre = salarie(), materiel(), f"ZZCA entite {objet}"
        corps = {"nature_code": "autre", "titre": titre}
        corps.update({"asset_identifiant": identifiant(asset_id)} if objet == "materiel" else {"demandeur_matricule": matricule})
        bloques, sorties = lancer_en_retenant(
            changer.format(t=table), {"i": asset_id if objet == "materiel" else uid, "e": autre_entite_id},
            lambda: v1(f"zzca-v{next(numeros)}", corps, jeton_borne)[0])
        show(f"{objet} change d'entite pendant une creation /v1 : {refus}, aucun ticket",
             bloques == [True] and sorties == [refus] and nombre(titre) == 0, (bloques, sorties, nombre(titre)))

    asset_id, cle = materiel(), "zzca-ventite"
    corps = {"nature_code": "autre", "titre": "ZZCA entite modification", "entite_code": "ZZCAA"}
    s, t = v1(cle, corps, jeton_borne)
    assert s == 200, (s, t)
    tickets_crees.append(t["id"])
    envoi = {**corps, "asset_identifiant": identifiant(asset_id)}
    bloques, sorties = lancer_en_retenant(changer.format(t="assets"), {"i": asset_id, "e": autre_entite_id},
                                          lambda: v1(cle, envoi, jeton_borne)[0])
    show("materiel change d'entite pendant une modification /v1 : 422, rien d'ecrit",
         bloques == [True] and sorties == [422] and etat(t["id"])[0] is None, (bloques, sorties, etat(t["id"])))


def ticket_face_aux_clics(adm, entite_id):
    """Ticket contre le clic de confirmation d'une remise ou d'une suppression de salarie, qui tient le compte de la personne."""
    jeton_id, bearer = jeton(adm, "ZZCA_TKC", ["remises_ecriture", "salaries_suppression",
                                                  "correctifs_ecriture"], assistant=True)
    s, d = call("POST", "/delegations", {"token_id": jeton_id}, cookie=adm)
    assert s == 201, (s, d)
    assistant = {"bearer": bearer, "delegation": d["delegation"]}
    with Session(engine) as s_:
        moi = s_.exec(select(Account.id).where(Account.username == ADMIN)).one()

    def salarie(n):
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-CAC{n}", "nom": f"ZZCAC{n}", "prenom": "Test",
                                       "email": f"zzca.c{n}@exemple.test", "entite_id": entite_id}, cookie=adm)
        assert s == 201, (s, u)
        with Session(engine) as session:
            session.add(ExternalLink(systeme=f"zzca-tkc#{moi}", objet="user", externe_id=f"zzca-c{n}", kikan_id=u["id"]))
            session.commit()
        return u["id"]

    def clic(methode, url, corps=None, cookie=adm, jeton_de=assistant, avec_code=False):
        s, b = call(methode, url + "?dry_run=true", corps, **jeton_de)
        assert s == 200 and b.get("confirmation"), (s, b)
        url_conf = "/confirmations/" + b["confirmation"]["id"]
        empreinte = call("GET", url_conf, cookie=cookie)[1]["empreinte"]

        def valider():
            statut, rendu = call("POST", url_conf + "/valider", {"empreinte": empreinte}, cookie=cookie)
            return (statut, (rendu or {}).get("code")) if avec_code else statut
        return valider

    def ticket(titre, **champs):
        s, t = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCA " + titre, "description": "ZZCA",
                                         **champs}, cookie=adm)
        assert s == 201, (s, t)
        tickets_crees.append(t["id"])
        return t["id"]

    n = 0
    for libelle, champs in (("materiel et assigne", {"assigne_a_account_id": moi}), ("materiel et criticite", {"criticite": "critique"})):
        n += 1
        uid, asset_id, tid = salarie(n), creer_paire(f"C{n}", entite_id)[0], ticket(f"clic {n}")
        valider = clic("POST", "/v1/remises", {"id_externe": f"zzca-r{n}", "salarie_id_externe": f"zzca-c{n}",
                                               "materiel_ids": [asset_id]})
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM assets WHERE id = :i FOR UPDATE", {"i": asset_id},
            lambda: call("PUT", f"/tickets/{tid}", {"asset_id": asset_id, **champs}, cookie=adm)[0], valider)
        show(f"modification ({libelle}) puis clic de remise du meme materiel : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    uid, tid = salarie(3), None
    tid = ticket("clic 3", user_id=uid)
    valider = clic("DELETE", f"/v1/salaries/{uid}")
    bloques, sorties = lancer_en_retenant(
        "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
        lambda: call("PUT", f"/tickets/{tid}", {"assigne_a_account_id": moi}, cookie=adm)[0], valider)
    show("modification (assigne) puis clic de suppression du salarie : les deux aboutissent",
         bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    uid = salarie(4)
    tid = ticket("clic 4", user_id=uid)
    valider = clic("DELETE", f"/v1/salaries/{uid}")
    bloques, sorties = lancer_en_retenant(
        "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
        lambda: call("PUT", f"/tickets/{tid}/correctif", {"importance_choisie": "critique"}, cookie=adm)[0], valider)
    show("fiche correctif puis clic de suppression du salarie : les deux aboutissent",
         bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    # Statut et commentaire signent le ticket ou le commentaire du compte qui agit : le clic tient ce compte avant le ticket.
    ecritures = (("statut", "statut", {"statut": "en_cours"}, 200), ("commentaire", "commentaires", {"contenu": "ZZCA"}, 201))
    for n, (libelle, chemin, corps, attendu) in enumerate(ecritures, 30):
        uid = salarie(n)
        tid = ticket(f"clic {n}", user_id=uid)
        valider = clic("DELETE", f"/v1/salaries/{uid}")
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
            lambda: call("POST", f"/tickets/{tid}/{chemin}", corps, cookie=adm)[0], valider)
        show(f"{libelle} puis clic de suppression du salarie : les deux aboutissent",
             bloques == [True, True] and sorties == [attendu, 200], (bloques, sorties))

    # Meme croisement depuis le portail (compte du salarie) et /v1 (aucun compte cite).
    from app.auth import hash_password
    bearer_v1 = jeton(adm, "ZZCA_TKS", ["tickets_ecriture"])[1]
    n = 31
    for libelle, chemin, corps, attendu in (("statut", "statut", {"statut": "annule"}, 200),
                                            ("commentaire", "commentaires", {"contenu": "ZZCA"}, 201)):
        for voie in ("portail", "/v1"):
            n += 1
            uid = salarie(n)
            tid = ticket(f"clic {n}", user_id=uid)
            if voie == "portail":
                nom = f"zzca_portail{n}"
                with Session(engine) as session:
                    session.add(Account(username=nom, hashed_password=hash_password(PW), role="demandeur", actif=True, user_id=uid))
                    session.commit()
                cookie = login(nom, PW)
                appel = (lambda t, c, k: lambda: call("POST", f"/tickets/{t}/{chemin}", c, cookie=k)[0])(tid, corps, cookie)
            else:
                with Session(engine) as session:
                    ref = session.get(Ticket, tid).reference
                appel = (lambda r, c: lambda: call("POST", f"/v1/tickets/{r}/{chemin}", c, bearer=bearer_v1)[0])(ref, corps)
            valider = clic("DELETE", f"/v1/salaries/{uid}")
            bloques, sorties = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, appel, valider)
            show(f"{libelle} ({voie}) puis clic de suppression du salarie : les deux aboutissent",
                 bloques == [True, True] and sorties == [attendu, 200], (bloques, sorties))

    # Clic de confirmation d'une fiche correctif : il tient la confirmation et le ticket, puis signe le commentaire du compte.
    def reference(tid):
        with Session(engine) as session:
            return session.get(Ticket, tid).reference

    fiches = (("analyse seule", {"analyse": "ZZCA"}), ("analyse et importance", {"analyse": "ZZCA", "importance_choisie": "critique"}))
    for n, (libelle, fiche) in enumerate(fiches, 5):
        uid = salarie(n)
        tid = ticket(f"clic {n}", user_id=uid)
        valider_fiche = clic("PUT", f"/v1/tickets/{reference(tid)}/correctif", fiche)
        supprimer = clic("DELETE", f"/v1/salaries/{uid}")
        bloques, sorties = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
                                              valider_fiche, supprimer)
        show(f"clic de fiche correctif ({libelle}) puis clic de suppression du salarie : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    for n, (libelle, fiche) in enumerate(fiches):
        nom = f"zzca_clic{n}"
        with Session(engine) as session:
            compte = Account(username=nom, hashed_password=hash_password(PW), role="informatique", actif=True, portee_globale=True)
            session.add(compte)
            session.commit()
            compte_id = compte.id
        cookie = login(nom, PW)
        jeton_clic, bearer_clic = jeton(adm, f"ZZCA_TKE{n}", ["correctifs_ecriture"], assistant=True)
        s, d = call("POST", "/delegations", {"token_id": jeton_clic}, cookie=cookie)
        assert s == 201, (s, d)
        tid = ticket(f"compte {n}")
        valider_fiche = clic("PUT", f"/v1/tickets/{reference(tid)}/correctif", fiche, cookie=cookie,
                             jeton_de={"bearer": bearer_clic, "delegation": d["delegation"]})
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, valider_fiche,
            lambda: call("PUT", f"/auth/accounts/{compte_id}", {"actif": False}, cookie=adm)[0])
        show(f"clic de fiche correctif ({libelle}) puis desactivation du compte qui clique : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    # Niveau de securite et piece jointe : le dossier et la piece sont signes du compte qui agit, apres le ticket.
    jeton_sec, bearer_sec = jeton(adm, "ZZCA_TKN", ["tickets_securite_ecriture"], assistant=True)
    s, d = call("POST", "/delegations", {"token_id": jeton_sec}, cookie=adm)
    assert s == 201, (s, d)
    assistant_sec = {"bearer": bearer_sec, "delegation": d["delegation"]}

    def portail(n, uid):
        nom = f"zzca_pj{n}"
        with Session(engine) as session:
            session.add(Account(username=nom, hashed_password=hash_password(PW), role="demandeur", actif=True, user_id=uid))
            session.commit()
        return login(nom, PW)

    def niveau(tid, cookie):
        return call("POST", f"/tickets/{tid}/securite/niveau", {"niveau_securite": "incident"}, cookie=cookie)[0]

    def croiser_ticket(libelle, tid, premiere, seconde, attendus):
        bloques, sorties = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, premiere, seconde)
        show(f"{libelle} : les deux aboutissent", bloques == [True, True] and sorties == attendus, (bloques, sorties))

    uid = salarie(50)
    tid = ticket("niveau ecran", user_id=uid, signaler_securite=True)
    croiser_ticket("niveau de securite a l'ecran puis clic de suppression du salarie", tid,
                   lambda: niveau(tid, adm), clic("DELETE", f"/v1/salaries/{uid}"), [200, 200])

    uid = salarie(51)
    tid = ticket("niveau clic", user_id=uid, signaler_securite=True)
    valider_niveau = clic("POST", f"/v1/tickets/{reference(tid)}/securite/niveau", {"niveau_securite": "incident"},
                          jeton_de=assistant_sec)
    croiser_ticket("clic de niveau de securite puis clic de suppression du salarie", tid,
                   valider_niveau, clic("DELETE", f"/v1/salaries/{uid}"), [200, 200])

    # Le clic de suppression compte les pieces jointes : une piece arrivee entre-temps l'annule, sans rien ecrire.
    refus = (409, "confirmation_situation_modifiee")
    uid = salarie(52)
    tid = ticket("piece ecran", user_id=uid)
    croiser_ticket("piece jointe a l'ecran puis clic de suppression du salarie", tid,
                   lambda: joindre(tid, adm), clic("DELETE", f"/v1/salaries/{uid}", avec_code=True), [201, refus])

    bearer_pj = jeton(adm, "ZZCA_TKJ", ["tickets_ecriture"])[1]
    uid = salarie(60)
    tid = ticket("piece v1", user_id=uid)
    croiser_ticket("piece jointe sur /v1 puis suppression du salarie (ecran)", tid,
                   (lambda r: lambda: joindre(r, bearer=bearer_pj))(reference(tid)),
                   (lambda u: lambda: call("DELETE", f"/users/{u}", cookie=adm)[0])(uid), [201, 204])

    # Portail : le compte du salarie signe ; la suppression le tient, a l'ecran comme au clic.
    ecritures_portail = (("piece jointe", lambda tid, cookie: joindre(tid, cookie)),
                         ("commentaire", lambda tid, cookie: call("POST", f"/tickets/{tid}/commentaires", {"contenu": "ZZCA"},
                                                                  cookie=cookie)[0]))
    n = 52
    for libelle, ecrire in ecritures_portail:
        for voie in ("ecran", "clic"):
            n += 1
            uid = salarie(n)
            tid = ticket(f"portail {n}", user_id=uid)
            cookie = portail(n, uid)
            avec_code = libelle == "piece jointe"
            supprimer = (clic("DELETE", f"/v1/salaries/{uid}", avec_code=avec_code) if voie == "clic"
                         else (lambda u: lambda: call("DELETE", f"/users/{u}", cookie=adm)[0])(uid))
            croiser_ticket(f"{libelle} du portail puis suppression du salarie ({voie})", tid,
                           (lambda t, c, f: lambda: f(t, c))(tid, cookie, ecrire), supprimer,
                           [201, 204 if voie == "ecran" else refus if avec_code else 200])

    # Desactivation du compte qui agit : au clic elle attend la confirmation tenue ; a l'ecran elle attend au plus l'ecriture.
    n = 56
    for libelle, preparer_ecriture, attendu in (
            ("niveau de securite a l'ecran", lambda tid, cookie, deleg: lambda: niveau(tid, cookie), 200),
            ("clic de niveau de securite", lambda tid, cookie, deleg: clic(
                "POST", f"/v1/tickets/{reference(tid)}/securite/niveau", {"niveau_securite": "incident"},
                cookie=cookie, jeton_de=deleg), 200),
            ("piece jointe a l'ecran", lambda tid, cookie, deleg: lambda: joindre(tid, cookie), 201)):
        n += 1
        nom = f"zzca_sec{n}"
        with Session(engine) as session:
            compte = Account(username=nom, hashed_password=hash_password(PW), role="informatique", actif=True, portee_globale=True)
            session.add(compte)
            session.commit()
            compte_id = compte.id
        cookie = login(nom, PW)
        jeton_n, bearer_n = jeton(adm, f"ZZCA_TKN{n}", ["tickets_securite_ecriture"], assistant=True)
        s, d = call("POST", "/delegations", {"token_id": jeton_n}, cookie=cookie)
        assert s == 201, (s, d)
        tid = ticket(f"compte {n}", signaler_securite=True)
        appel = preparer_ecriture(tid, cookie, {"bearer": bearer_n, "delegation": d["delegation"]})
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, appel,
            lambda: call("PUT", f"/auth/accounts/{compte_id}", {"actif": False}, cookie=adm)[0])
        show(f"{libelle} puis desactivation du compte qui agit : les deux aboutissent",
             bloques[0] and sorties == [attendu, 200], (bloques, sorties))

    # Simulation /v1 du niveau : la demande cite le compte, pris avant le ticket.
    uid = salarie(61)
    tid = ticket("niveau simulation", user_id=uid, signaler_securite=True)
    simuler = (lambda r: lambda: call("POST", f"/v1/tickets/{r}/securite/niveau?dry_run=true", {"niveau_securite": "incident"},
                                      **assistant_sec)[0])(reference(tid))
    bloques, sorties = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
                                          simuler, clic("DELETE", f"/v1/salaries/{uid}"))
    # La suppression passe des que la simulation a tout rendu : celle-ci peut ne plus trouver le ticket, anonymise (404).
    show("simulation /v1 du niveau puis clic de suppression du salarie : pas d'interblocage, la suppression aboutit",
         bloques == [True, True] and sorties[0] in (200, 404) and sorties[1] == 200, (bloques, sorties))

    # Droits relus apres l'attente du compte : un compte desactive ou retrograde entre-temps est refuse comme a l'entree.
    tenir = "WITH v AS (SELECT id FROM accounts WHERE id = :i FOR UPDATE) "
    desactiver = tenir + "UPDATE accounts SET actif = false WHERE id IN (SELECT id FROM v)"
    retrograder = tenir + "UPDATE accounts SET role = 'rh' WHERE id IN (SELECT id FROM v)"
    partir = tenir + "UPDATE users SET statut = 'en_depart' WHERE id IN (SELECT user_id FROM accounts WHERE id IN (SELECT id FROM v))"

    def fichiers():
        return sum(1 for f in (pathlib.Path(filestore.LOCAL_ROOT) / "pieces-jointes").rglob("*") if f.is_file())

    def refus_apres_attente(libelle, compte_id, changement, tid, appel, attendu):
        with Session(engine) as session:
            avant = session.get(Ticket, tid).niveau_securite
        deposes = fichiers()
        bloques, sorties = lancer_en_retenant(changement, {"i": compte_id}, appel)
        with Session(engine) as session:
            niveau_apres = session.get(Ticket, tid).niveau_securite
            pieces = session.exec(select(func.count()).select_from(Attachment).where(
                Attachment.entity_type == "ticket", Attachment.entity_id == tid)).one()
        obtenu = (bloques, sorties, niveau_apres == avant, pieces, fichiers() - deposes)
        show(f"{libelle} pendant l'attente : refus, rien d'ecrit", obtenu == ([True], [attendu], True, 0, 0), obtenu)

    n = 62
    for qui, changement, attendu in (("desactive", desactiver, 401), ("retrograde", retrograder, 403)):
        for libelle, ecrire in (("niveau de securite", niveau), ("piece jointe", joindre)):
            n += 1
            nom = f"zzca_dr{n}"
            with Session(engine) as session:
                compte = Account(username=nom, hashed_password=hash_password(PW), role="informatique", actif=True,
                                 portee_globale=True)
                session.add(compte)
                session.commit()
                compte_id = compte.id
            tid = ticket(f"droits {n}", signaler_securite=True)
            refus_apres_attente(f"{libelle}, compte {qui}", compte_id, changement, tid,
                                (lambda t, c, f: lambda: f(t, c))(tid, login(nom, PW), ecrire), attendu)
    for qui, changement, attendu in (("compte desactive", desactiver, 401), ("salarie en depart", partir, 403)):
        n += 1
        uid = salarie(n)
        tid = ticket(f"droits {n}", user_id=uid)
        cookie = portail(n, uid)
        with Session(engine) as session:
            compte_id = session.exec(select(Account.id).where(Account.user_id == uid)).one()
        refus_apres_attente(f"piece jointe du portail, {qui}", compte_id, changement, tid,
                            (lambda t, c: lambda: joindre(t, c))(tid, cookie), attendu)

    def compte_informatique(nom):
        with Session(engine) as session:
            compte = Account(username=nom, hashed_password=hash_password(PW), role="informatique", actif=True, portee_globale=True)
            session.add(compte)
            session.commit()
            return compte.id, login(nom, PW)

    # Statut et commentaire : droits relus apres l'attente du compte, rien d'ecrit et aucune trace (donc aucun e-mail).
    def commenter(tid, cookie):
        return call("POST", f"/tickets/{tid}/commentaires", {"contenu": "ZZCA"}, cookie=cookie)[0]

    def resoudre(tid, cookie):
        return call("POST", f"/tickets/{tid}/statut", {"statut": "resolu"}, cookie=cookie)[0]

    def reouvrir(tid, cookie):
        return call("POST", f"/tickets/{tid}/statut", {"statut": "en_cours"}, cookie=cookie)[0]

    def preparer_statut(tid, *statuts):
        for statut in statuts:
            assert call("POST", f"/tickets/{tid}/statut", {"statut": statut}, cookie=adm)[0] == 200

    def rien_apres_attente(libelle, compte_id, changement, tid, appel, attendu):
        def etat_ticket():
            attendre_file()
            with Session(engine) as session:
                t = session.get(Ticket, tid)
                commentaires = session.exec(select(func.count()).select_from(TicketComment).where(
                    TicketComment.ticket_id == tid)).one()
                traces = session.exec(select(func.count()).select_from(AuditLog).where(
                    AuditLog.target == t.reference, AuditLog.action.like("ticket_%"))).one()
                return t.statut, commentaires, traces
        avant = etat_ticket()
        bloques, sorties = lancer_en_retenant(changement, {"i": compte_id}, appel)
        obtenu = (bloques, sorties, etat_ticket() == avant)
        show(f"{libelle} pendant l'attente : refus, rien d'ecrit", obtenu == ([True], [attendu], True), obtenu)

    n = 70
    for qui, changement, attendu in (("desactive", desactiver, 401), ("retrograde", retrograder, 403)):
        for libelle, ecrire, statuts in (("changement de statut", resoudre, ("en_cours",)), ("commentaire", commenter, ())):
            n += 1
            compte_id, cookie = compte_informatique(f"zzca_sc{n}")
            tid = ticket(f"droits {n}")
            preparer_statut(tid, *statuts)
            rien_apres_attente(f"{libelle}, compte {qui}", compte_id, changement, tid,
                               (lambda t, c, f: lambda: f(t, c))(tid, cookie, ecrire), attendu)
    for libelle, ecrire, statuts in (("changement de statut", reouvrir, ("en_cours", "resolu")), ("commentaire", commenter, ())):
        for qui, changement, attendu in (("compte desactive", desactiver, 401), ("salarie en depart", partir, 403)):
            n += 1
            uid = salarie(n)
            tid = ticket(f"droits {n}", user_id=uid)
            preparer_statut(tid, *statuts)
            cookie = portail(n, uid)
            with Session(engine) as session:
                compte_id = session.exec(select(Account.id).where(Account.user_id == uid)).one()
            rien_apres_attente(f"{libelle} du portail, {qui}", compte_id, changement, tid,
                               (lambda t, c, f: lambda: f(t, c))(tid, cookie, ecrire), attendu)

    # Resultat d'un appareil et deploiement : le compte signe la ligne.
    def ligne_de(tid):
        s, r = call("POST", f"/tickets/{tid}/correctif/appareils", {"libelle": "ZZCA appareil"}, cookie=adm)
        assert s == 200, (s, r)
        return r["lignes"][0]

    n = 80
    for libelle, ecriture in (
            ("resultat d'appareil", lambda tid, ligne, cookie: call(
                "PUT", f"/tickets/{tid}/correctif/appareils/{ligne}", {"etat": "corrige"}, cookie=cookie)[0]),
            ("deploiement", lambda tid, ligne, cookie: call(
                "POST", f"/tickets/{tid}/correctif/deploiement",
                {"date_deploiement": jour_local().isoformat(), "outil": "ZZCA", "corriges_attendus": 1}, cookie=cookie)[0])):
        for contre in ("clic de suppression du salarie", "desactivation du compte"):
            n += 1
            compte_id, cookie = compte_informatique(f"zzca_ap{n}")
            uid = salarie(n)
            tid = ticket(f"appareil {n}", user_id=uid)
            ligne = ligne_de(tid)
            autre = (clic("DELETE", f"/v1/salaries/{uid}") if contre.startswith("clic")
                     else (lambda c: lambda: call("PUT", f"/auth/accounts/{c}", {"actif": False}, cookie=adm)[0])(compte_id))
            croiser_ticket(f"{libelle} puis {contre}", tid,
                           (lambda t, x, c, f: lambda: f(t, x, c))(tid, ligne, cookie, ecriture), autre, [200, 200])

    # Demande de poste decidee au clic : la decision cite le compte qui valide, qu'une desactivation tient.
    n = 90
    for verbe in ("accepter", "refuser"):
        n += 1
        compte_id, cookie = compte_informatique(f"zzca_po{n}")
        jeton_po, bearer_po = jeton(adm, f"ZZCA_TKO{n}", ["postes_validation"], assistant=True)
        s, d = call("POST", "/delegations", {"token_id": jeton_po}, cookie=cookie)
        assert s == 201, (s, d)
        s, demande = call("POST", "/postes/demandes", {"libelle": f"ZZCA poste {verbe}", "motif": "ZZCA"}, cookie=adm)
        assert s == 202, (s, demande)
        corps = {"libelle": f"ZZCA poste {verbe}"} if verbe == "accepter" else {}
        valider = clic("POST", f"/v1/parametres/postes/demandes/{demande['id']}/{verbe}", corps,
                       cookie=cookie, jeton_de={"bearer": bearer_po, "delegation": d["delegation"]})
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM poste_demandes WHERE id = :i FOR UPDATE", {"i": demande["id"]}, valider,
            (lambda c: lambda: call("PUT", f"/auth/accounts/{c}", {"actif": False}, cookie=adm)[0])(compte_id))
        show(f"clic pour {verbe} une demande de poste puis desactivation du compte qui clique : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    # Jeton limite a une entite : sur un ticket hors portee tenu par une autre ecriture, ni attente ni reponse differente.
    with Session(engine) as session:
        dans = session.exec(select(Entite.id).order_by(Entite.id)).first()
    jeton_lim, bearer_lim = jeton(adm, "ZZCA_TKL", ["tickets_securite_ecriture", "correctifs_ecriture"], assistant=True,
                                  entites=[dans])
    s, d = call("POST", "/delegations", {"token_id": jeton_lim}, cookie=adm)
    assert s == 201, (s, d)
    limite = {"bearer": bearer_lim, "delegation": d["delegation"]}
    hors = ticket("hors portee", signaler_securite=True)
    routes = (("POST", "/securite/niveau", {"niveau_securite": "incident"}),
              ("PUT", "/securite", {"cause_racine": "ZZCA"}),
              ("PUT", "/correctif", {"analyse": "ZZCA"}))
    for methode, suite, corps in routes:
        appel = lambda ref: call(methode, f"/v1/tickets/{ref}{suite}?dry_run=true", corps, **limite)
        inconnu, ref_hors, obtenu = appel("ZZCA-INCONNU"), reference(hors), []
        bloques, _ = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": hors},
                                        lambda: obtenu.append(appel(ref_hors)))
        show(f"simulation {methode} {suite} hors portee, ticket tenu : ni attente ni difference avec un ticket inconnu",
             bloques == [False] and obtenu == [inconnu] and inconnu[0] == 404, (bloques, obtenu, inconnu))
    # La portee reste relue sous verrou : un ticket sorti du perimetre pendant l'attente est refuse.
    with engine.begin() as c:
        c.execute(text("UPDATE tickets SET entite_id = :e WHERE id = :i"), {"e": dans, "i": hors})
    obtenu, ref_hors = [], reference(hors)
    bloques, _ = lancer_en_retenant(
        "UPDATE tickets SET entite_id = NULL WHERE id = :i", {"i": hors},
        lambda: obtenu.append(call("POST", f"/v1/tickets/{ref_hors}/securite/niveau?dry_run=true",
                                   {"niveau_securite": "incident"}, **limite)[0]))
    show("ticket sorti de la portee pendant l'attente : 404", bloques == [True] and obtenu == [404], (bloques, obtenu))

    # Decision sur une proposition de l'IA locale : elle signe la proposition du compte qui decide.
    jeton_ia = jeton(adm, "ZZCA_TKP", ["tickets_creation", "tickets_proposition"])[1]
    with Session(engine) as session:
        nature = session.exec(select(TicketNature.code).where(
            TicketNature.actif, TicketNature.suivi_correctif.is_(False), TicketNature.signale_securite.is_(False),
            TicketNature.code != "autre").order_by(TicketNature.code)).first()

    def propose(n, matricule=None):
        corps = {"nature_code": "autre", "titre": f"ZZCA avant {n}"}
        if matricule:
            corps["demandeur_matricule"] = matricule
        s, t = call("PUT", f"/v1/tickets/zzca-ia{n}", corps, bearer=jeton_ia)
        assert s == 200, (s, t)
        tickets_crees.append(t["id"])
        s, p = call("PUT", f"/v1/tickets/{t['reference']}/proposition",
                    {"nature_code": nature, "criticite": "critique", "titre": f"ZZCA apres {n}"}, bearer=jeton_ia)
        assert s == 200, (s, p)
        return t["id"], t["reference"]

    def decision(action, tid, cookie):
        corps = {"version": 1}
        if action == "appliquer":
            corps["champs"] = {"nature_code": "autre", "criticite": "moyenne", "titre": etat_ia(tid)[0]}
        return lambda: call("POST", f"/tickets/{tid}/proposition/{action}", corps, cookie=cookie)[0]

    def etat_ia(tid):
        with Session(engine) as session:
            t, p = session.get(Ticket, tid), session.get(TicketPropositionIA, tid)
            return t.titre, t.nature_code, t.criticite, p.statut, p.titre_precedent, p.champs_appliques

    def preparer(action, n, matricule=None):
        tid, ref = propose(n, matricule)
        if action == "retablir-titre":
            assert decision("appliquer", tid, adm)() == 200
        return tid, ref

    decisions = ("appliquer", "ecarter", "retablir-titre")
    for i, action in enumerate(decisions):
        uid = salarie(10 + i)
        tid, _ = preparer(action, 10 + i, f"ZZ-TEST-CAC{10 + i}")
        supprimer = clic("DELETE", f"/v1/salaries/{uid}")
        bloques, sorties = lancer_en_retenant("SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid},
                                              decision(action, tid, adm), supprimer)
        show(f"proposition ({action}) puis clic de suppression du salarie : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))

    for i, action in enumerate(decisions):
        n, nom = 20 + i, f"zzca_dec{i}"
        with Session(engine) as session:
            compte = Account(username=nom, hashed_password=hash_password(PW), role="informatique", actif=True, portee_globale=True)
            session.add(compte)
            session.commit()
            compte_id = compte.id
        cookie = login(nom, PW)
        tid, ref = preparer(action, n)
        depuis = dernier_audit()
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, decision(action, tid, cookie),
            lambda: call("PUT", f"/auth/accounts/{compte_id}", {"actif": False}, cookie=adm)[0])
        show(f"proposition ({action}) puis desactivation du compte qui decide : les deux aboutissent",
             bloques == [True, True] and sorties == [200, 200], (bloques, sorties))
        attendu, trace = {
            "appliquer": ((f"ZZCA apres {n}", nature, "critique", "appliquee", f"ZZCA avant {n}", "nature_code,criticite,titre"),
                          ("ticket_proposition_ia_appliquee", f"nature=autre->{nature}, criticite=moyenne->critique, titre modifi")),
            "ecarter": ((f"ZZCA avant {n}", "autre", "moyenne", "ecartee", None, ""), ("ticket_proposition_ia_ecartee", "")),
            "retablir-titre": ((f"ZZCA avant {n}", nature, "critique", "appliquee", None, "nature_code,criticite"),
                               ("ticket_proposition_ia_titre_retabli", "")),
        }[action]
        traces = audits(ref, depuis)
        show(f"proposition ({action}) : ticket, proposition, titre precedent et journal justes",
             etat_ia(tid) == attendu and any(a == trace[0] and d.startswith(trace[1]) for a, d in traces),
             (etat_ia(tid), traces))

    # Compte assigne supprime pendant l'attente : meme reponse qu'un compte inconnu.
    for voie in ("creation", "modification"):
        with Session(engine) as session:
            compte = Account(username="zzca_part_" + voie, hashed_password=hash_password(PW), role="informatique",
                             actif=True, portee_globale=True)
            session.add(compte)
            session.commit()
            compte_id = compte.id
        titre = f"compte supprime {voie}"
        if voie == "creation":
            corps = {"nature_code": "autre", "titre": "ZZCA " + titre, "description": "ZZCA", "assigne_a_account_id": compte_id}
            ecrire = lambda: call("POST", "/tickets", corps, cookie=adm)[0]  # noqa: E731
        else:
            tid = ticket(titre)
            ecrire = lambda: call("PUT", f"/tickets/{tid}", {"assigne_a_account_id": compte_id}, cookie=adm)[0]  # noqa: E731
        bloques, sorties = lancer_en_retenant("DELETE FROM accounts WHERE id = :i", {"i": compte_id}, ecrire)
        show(f"compte assigne supprime pendant une {voie} : 422", bloques == [True] and sorties == [422], (bloques, sorties))

    # /v1 : un ticket passe en signalement de securite pendant l'attente ne se modifie plus.
    jeton_tickets = jeton(adm, "ZZCA_TKD", ["tickets_ecriture", "tickets_creation"])[1]
    corps = {"nature_code": "autre", "titre": "ZZCA signalement"}
    s, t = call("PUT", "/v1/tickets/zzca-sig", corps, bearer=jeton_tickets)
    assert s == 200, (s, t)
    tickets_crees.append(t["id"])
    recu = {}

    def modifier():
        s, b = call("PUT", "/v1/tickets/zzca-sig", {**corps, "criticite": "critique"}, bearer=jeton_tickets)
        recu.update(b or {})
        return s

    bloques, sorties = lancer_en_retenant("UPDATE tickets SET niveau_securite = 'signale' WHERE id = :i", {"i": t["id"]},
                                          modifier)
    with Session(engine) as session:
        criticite = session.get(Ticket, t["id"]).criticite
    show("signalement pendant l'attente d'une modification /v1 : inchange, rien d'ecrit",
         bloques == [True] and sorties == [200] and recu.get("resultat") == "inchange" and criticite == "moyenne",
         (bloques, sorties, recu, criticite))


def changer_statut(ticket_id, statut, cookie):
    return call("POST", f"/tickets/{ticket_id}/statut", {"statut": statut}, cookie=cookie)


def statut_et_etats(ticket_id):
    with Session(engine) as s:
        return s.get(Ticket, ticket_id).statut, etats(ticket_id)


def cas_par_cas(adm, ouvrir):
    print("== 9. Cas par cas et cloture ==")
    tid, ref = ouvrir("cas par cas")
    url = f"/tickets/{tid}/correctif/appareils"
    for libelle in ("ZZCA A", "ZZCA B", "ZZCA C"):
        call("POST", url, {"libelle": libelle}, cookie=adm)
    a, b, c = [x["id"] for x in lignes(tid)]
    changer_statut(tid, "en_cours", adm)
    depuis = dernier_audit()
    call("PUT", f"{url}/{a}", {"etat": "en_echec"}, cookie=adm)
    call("PUT", f"{url}/{b}", {"etat": "regression"}, cookie=adm)
    s, r = call("PUT", f"{url}/{a}", {"etat": "relance", "cause": "poste_eteint"}, cookie=adm)
    show("relance d'un poste eteint : toujours dans la file", s == 200 and r["etat"] == "relance", r)
    s, r = call("PUT", f"{url}/{a}", {"etat": "relance", "cause": "poste_eteint"}, cookie=adm)
    show("seconde relance -> 409", s == 409 and r["code"] == "ticket_appareil_deja_relance", (s, r))
    s, r = call("PUT", f"{url}/{a}", {"etat": "corrige", "cause": "autre"}, cookie=adm)
    show("corrige sans action -> 422", s == 422 and r["code"] == "ticket_appareil_action_requise", (s, r))
    s, r = changer_statut(tid, "resolu", adm)
    show("resolution avec 3 appareils restants -> 409 avec le nombre", s == 409 and ": 3." in r["detail"], (s, r))
    _, sans = jeton(adm, "ZZCA_E5T", ["tickets_ecriture", "tickets_lecture"])
    _, avec = jeton(adm, "ZZCA_E5TC", ["tickets_ecriture", "tickets_lecture", "correctifs_lecture"])
    v1 = f"/v1/tickets/{ref}/statut"
    s, r = call("POST", v1, {"statut": "resolu"}, bearer=sans)
    show("/v1 sans lecture de la liste : 409 sans aucun nombre", s == 409 and not any(x.isdigit() for x in r["detail"]), (s, r))
    s, r = call("POST", v1, {"statut": "resolu"}, bearer=avec)
    show("/v1 avec lecture : 409 avec le nombre", s == 409 and ": 3." in r["detail"], (s, r))
    _, les2 = jeton(adm, "ZZCA_CAS", ["correctifs_lecture", "correctifs_ecriture"])
    s, r = call("PUT", f"/v1/tickets/{ref}/correctif/appareils/{a}", {"etat": "a_la_main"}, bearer=les2)
    show("jeton sans compte : prise en charge sans technicien -> 422", s == 422, (s, r))
    s, r = call("PUT", f"/v1/tickets/{ref}/correctif/appareils/{a}",
                {"etat": "corrige", "cause": "autre", "action": "ZZCA secret action"}, bearer=les2)
    show("/v1 : corrige avec cause et action", s == 200, (s, r))
    s, r = call("PUT", f"{url}/{b}", {"etat": "a_la_main"}, cookie=adm)
    s, r = call("PUT", f"{url}/{b}", {"etat": "exception", "motif": "ZZCA secret motif",
                                      "date_revue": str(date.today() + timedelta(days=30))}, cookie=adm)
    show("regression prise en charge puis en exception", s == 200, (s, r))
    s, r = call("PUT", f"{url}/{c}", {"etat": "non_concerne", "motif": "ZZCA absent"}, cookie=adm)
    s, vue = call("GET", url, cookie=adm)
    show("liste : compteurs, cause, motif, date de revue", vue["restants"] == 0 and vue["exceptions"] == 1
         and vue["non_concernes"] == 1 and vue["appareils"][1]["cause"] == "regression" and vue["appareils"][1]["date_revue"], vue)
    traces = str(audits(ref, depuis))
    show("audit : ni action, ni motif, ni libelle", "secret" not in traces and "ZZCA" not in traces
         and "etat=exception cause=regression" in traces, traces)
    s, r = call("PUT", f"/v1/tickets/{ref}/correctif/appareils/{a}", {"etat": "corrige", "cause": "poste_eteint"}, bearer=les2)
    s2, vue = call("GET", url, cookie=adm)
    ligne_a = vue["appareils"][0]
    show("/v1 : cause corrigee, action et technicien gardes, tracee", s == 200 and ligne_a["action"] == "ZZCA secret action"
         and ligne_a["cause"] == "poste_eteint" and ligne_a["antecedent"] == "en_echec"
         and "correction=cause" in str(audits(ref, depuis)), (s, r, ligne_a))
    tid2, _ = ouvrir("memoire")
    url2 = f"/tickets/{tid2}/correctif/appareils"
    call("POST", url2, {"libelle": "ZZCA M"}, cookie=adm)
    m = lignes(tid2)[0]["id"]
    call("PUT", f"{url2}/{m}", {"etat": "en_echec"}, cookie=adm)
    call("PUT", f"{url2}/{m}", {"etat": "a_faire"}, cookie=adm)
    call("PUT", f"{url2}/{m}", {"etat": "en_echec"}, cookie=adm)
    call("PUT", f"{url2}/{m}", {"etat": "a_la_main"}, cookie=adm)
    attendre_file()
    with Session(engine) as se:
        technicien = se.get(TicketCorrectifAppareil, m).technicien_account_id
        depuis2 = se.exec(select(func.max(AuditLog.id))).one()
    ref2 = call("GET", f"/tickets/{tid2}", cookie=adm)[1]["reference"]
    s, r = call("PUT", f"/v1/tickets/{ref2}/correctif/appareils/{m}",
                {"etat": "en_echec", "cause": "autre", "action": "ZZCA", "technicien_id": technicien}, bearer=les2)
    attendre_file()
    with Session(engine) as se:
        auteurs = set(se.exec(select(AuditLog.actor).where(AuditLog.target == ref2, AuditLog.id > depuis2)).all())
    show("technicien declare par un jeton : accepte, le journal nomme le jeton", s == 200 and auteurs == {"api:ZZCA_CAS"},
         (s, r, auteurs))
    call("PUT", f"{url2}/{m}", {"etat": "a_faire"}, cookie=adm)
    s, r = call("PUT", f"{url2}/{m}", {"etat": "corrige"}, cookie=adm)
    show("echec remis a faire : corrige sans cause -> 422", s == 422, (s, r))
    s, r = call("DELETE", f"/v1/tickets/{ref}/correctif/appareils/{a}", bearer=les2)
    show("appareil deja en echec : pas de retrait", s == 409 and "terminez-le" in r["detail"], (s, r))
    s, r = changer_statut(tid, "resolu", adm)
    show("tout solde : ticket resolu", s == 200 and r["statut"] == "resolu", (s, r))
    s, r = call("POST", url, {"libelle": "ZZCA tardif"}, cookie=adm)
    s2, r2 = call("PUT", f"{url}/{a}", {"etat": "a_faire"}, cookie=adm)
    show("ticket resolu : aucun appareil a traiter de plus", s == s2 == 409 and len(lignes(tid)) == 3
         and etats(tid)[0] == "corrige", (s, r, s2, r2))


def technicien_supprime(adm, ouvrir):
    from app.auth import hash_password

    print("== 12. Technicien supprime pendant l'ecriture d'un appareil ==")
    with Session(engine) as session:
        compte = Account(username="zzca_part_tech", hashed_password=hash_password(PW), role="informatique",
                         actif=True, portee_globale=True)
        session.add(compte)
        session.commit()
        compte_id = compte.id
    tid, _ = ouvrir("technicien supprime")
    url = f"/tickets/{tid}/correctif/appareils"
    call("POST", url, {"libelle": "ZZCA T"}, cookie=adm)
    ligne = lignes(tid)[0]["id"]
    bloques, sorties = lancer_en_retenant(
        "DELETE FROM accounts WHERE id = :i", {"i": compte_id},
        lambda: call("PUT", f"{url}/{ligne}", {"etat": "en_echec", "technicien_id": compte_id}, cookie=adm)[0])
    show("technicien supprime pendant l'ecriture : 422, rien d'ecrit",
         bloques == [True] and sorties == [422] and etats(tid) == ["a_faire"], (bloques, sorties, etats(tid)))


def non_concerne(adm, ouvrir):
    print("== 10. Non concerne : le ticket est resolu avec la fiche ==")
    fiche = {"applicabilite": "non_concerne", "analyse": "ZZCA secret analyse"}
    tid, ref = ouvrir("non concerne")
    call("POST", f"/tickets/{tid}/correctif/appareils", {"libelle": "ZZCA A"}, cookie=adm)
    ligne = lignes(tid)[0]["id"]
    s, r = call("PUT", f"/tickets/{tid}/correctif", fiche, cookie=adm)
    with Session(engine) as se:
        ecrit = se.get(TicketCorrectif, tid).applicabilite
    show("appareil restant : 409 avec le nombre, rien d'ecrit", s == 409 and ": 1." in r["detail"] and ecrit == "a_analyser"
         and statut_et_etats(tid)[0] == "nouveau", (s, r, ecrit))
    call("PUT", f"/tickets/{tid}/correctif/appareils/{ligne}", {"etat": "non_concerne", "motif": "ZZCA"}, cookie=adm)
    v1 = f"/v1/tickets/{ref}/correctif"
    droits = ["correctifs_ecriture", "tickets_ecriture", "tickets_lecture", "correctifs_lecture"]
    _, seul = jeton(adm, "ZZCA_NC_SEUL", ["correctifs_ecriture"])
    complet_id, complet = jeton(adm, "ZZCA_NC_TOUT", droits)
    id_ass, ass = jeton(adm, "ZZCA_NC_ASS", droits, assistant=True)
    s, d = call("POST", "/delegations", {"token_id": id_ass}, cookie=adm)
    assert s == 201, (s, d)
    s, r = call("PUT", v1, fiche, bearer=seul)
    show("/v1 sans droit de statut : 403, rien d'ecrit", s == 403 and statut_et_etats(tid)[0] == "nouveau", (s, r))
    s, r = call("PUT", v1 + "?dry_run=true", fiche, bearer=ass, delegation=d["delegation"])
    show("jeton assistant : 403, rien d'ecrit", s == 403 and statut_et_etats(tid)[0] == "nouveau", (s, r))
    s, r = call("PUT", v1 + "?dry_run=true", fiche, bearer=complet)
    show("dry_run : accepte, rien d'ecrit", s == 200 and statut_et_etats(tid)[0] == "nouveau", (s, r))
    depuis = dernier_audit()
    s, r = call("PUT", v1, fiche, bearer=complet)
    traces = audits(ref, depuis)
    show("/v1 : ticket resolu et trace, sans le motif", s == 200 and statut_et_etats(tid)[0] == "resolu"
         and ("ticket_statut", f"nouveau->resolu jeton={complet_id}") in [tuple(t) for t in traces] and "secret" not in str(traces), (s, r, traces))
    depuis = dernier_audit()
    s, r = call("PUT", v1, {**fiche, "contournement": "ZZCA"}, bearer=seul)
    show("ticket deja resolu : fiche ecrite sans second statut", s == 200
         and "ticket_statut" not in [a for a, _ in audits(ref, depuis)], (s, r))
    tid, _ = ouvrir("non concerne ecran")
    s, r = call("PUT", f"/tickets/{tid}/correctif", {**fiche, "importance_choisie": "faible"}, cookie=adm)
    show("ecran, avec changement d'importance : resolu", s == 200 and statut_et_etats(tid)[0] == "resolu", (s, r))


def cloture_croisee(adm, ouvrir, jeton_v1, ents):
    print("== 11. Cloture, appareils et suppression en meme temps ==")
    preparations = SUPPRESSIONS + (("un seul a l'ecran", un_seul_a_l_ecran), ("un seul /v1", un_seul_v1))
    ecritures = (("remise a faire", "corrige", {"etat": "a_faire"}),
                 ("correction a la main", "en_echec", {"etat": "corrige", "cause": "autre", "action": "ZZCA"}))
    for i, (nom, preparer) in enumerate(preparations):
        for j, (ecriture, depart, corps) in enumerate(ecritures):
            for resolution_d_abord, par_la_fiche in ((True, False), (False, False), (True, True), (False, True)):
                paire = creer_paire(f"R{i}{j}{int(resolution_d_abord)}{int(par_la_fiche)}", ents["A"])
                tid, _ = ouvrir(f"cloture {i} {j} {resolution_d_abord} {par_la_fiche}")
                url = f"/tickets/{tid}/correctif/appareils"
                call("POST", url, {"asset_ids": [paire[0]]}, cookie=adm)
                ligne = lignes(tid)[0]["id"]
                call("PUT", f"{url}/{ligne}", {"etat": depart}, cookie=adm)
                with Session(engine) as s:
                    t = s.get(Ticket, tid)
                    t.asset_id, t.statut = paire[0], "en_cours"
                    s.add(t)
                    s.commit()
                supprimer = preparer(paire, adm, jeton_v1)
                resoudre = lambda: changer_statut(tid, "resolu", adm)[0]
                if par_la_fiche:
                    resoudre = lambda: call("PUT", f"/tickets/{tid}/correctif", {
                        "applicabilite": "non_concerne", "analyse": "ZZCA", "importance_choisie": "faible"}, cookie=adm)[0]
                ecrire = lambda: call("PUT", f"{url}/{ligne}", corps, cookie=adm)[0]
                suite = (resoudre, ecrire) if resolution_d_abord else (ecrire, resoudre)
                bloques, sorties = lancer_en_retenant(
                    "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": tid}, supprimer, *suite)
                statut, finals = statut_et_etats(tid)
                codes = sorties[1:]
                show(f"{nom}, {ecriture}, {'fiche' if par_la_fiche else 'statut'}, {'resolution' if resolution_d_abord else 'ecriture'} d'abord : ni interblocage ni 500",
                     bloques == [True] * 3 and sorties[0] in (200, 204) and all(x in (200, 409) for x in codes)
                     and not (statut == "resolu" and set(finals) - {"corrige", "non_concerne", "exception"}),
                     (bloques, sorties, statut, finals))


def main():
    adm = login(ADMIN, ADMIN_PW)
    ents, users = {}, {}
    for c in "AB":
        s, e = call("POST", "/entites", {"nom": f"ZZCA Entite {c}", "code": f"ZZCA{c}"}, cookie=adm)
        assert s == 201, (s, e)
        ents[c] = e["id"]
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-CA{c}", "nom": f"ZZCANOM{c}", "prenom": "Test",
                                       "email": f"zzca.{c.lower()}@exemple.test", "entite_id": e["id"]}, cookie=adm)
        assert s == 201, (s, u)
        users[c] = u["id"]
    from app.auth import hash_password
    with Session(engine) as s:
        for nom, role in (("rh", "rh"), ("lec", "lecture"), ("dem", "demandeur")):
            s.add(Account(username="zzca_" + nom, hashed_password=hash_password(PW), role=role, actif=True,
                          portee_globale=role != "demandeur", user_id=users["A"] if role == "demandeur" else None))
        actifs = [Asset(identifiant_interne=f"ZZCA-PC-{n:02d}", numero_serie=f"ZZCASN{n:02d}", type="ZZCA poste",
                        entite_id=ents["A"]) for n in range(1, 25)]
        actifs.append(Asset(identifiant_interne="ZZCA-HORS", entite_id=ents["B"]))
        for a in actifs:
            s.add(a)
        s.commit()
        ids = [a.id for a in actifs]

    def ouvrir(titre):
        s, t = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCA " + titre, "description": "ZZCA",
                                         "user_id": users["A"]}, cookie=adm)
        assert s == 201, (s, t)
        tickets_crees.append(t["id"])
        return t["id"], t["reference"]

    tid, ref = ouvrir("principal")
    base = f"/tickets/{tid}/correctif"
    url = base + "/appareils"

    def routes(i, ligne=1):
        racine = f"/tickets/{i}/correctif"
        return [("GET", racine + "/appareils", None), ("POST", racine + "/appareils", {"libelle": "ZZCA intrus"}),
                ("POST", racine + "/appareils", {"inconnu": 1}), ("PUT", f"{racine}/appareils/{ligne}", {"pilote": True}),
                ("PUT", f"{racine}/appareils/{ligne}", {"etat": "exception", "motif": "z", "date_revue": str(date.today())}),
                ("DELETE", f"{racine}/appareils/{ligne}", None),
                ("POST", racine + "/deploiement", {"date_deploiement": str(date.today()), "outil": "z", "corriges_attendus": 0})]

    print("== 1. Ecran : droits ==")
    call("POST", url, {"libelle": "ZZCA temoin"}, cookie=adm)
    temoin = lignes(tid)[0]["id"]
    absent = call("GET", "/tickets/99999999/correctif/appareils", cookie=adm)
    show("ticket inexistant -> 404", absent[0] == 404, absent)
    for role in ("rh", "lec", "dem"):
        ck = login("zzca_" + role, PW)
        vus = [call(m, p, c, cookie=ck) for i in (tid, 99999999) for m, p, c in routes(i, temoin)]
        show(f"{role} : 404 identique a un ticket inexistant sur les cinq routes, corps invalide compris",
             all(v == absent for v in vus), vus)
    show("sans session -> 401", all(call(m, p, c)[0] == 401 for m, p, c in routes(tid, temoin)))
    show("aucun refus n'a ecrit", [(x["libelle"], x["pilote"]) for x in lignes(tid)] == [("ZZCA temoin", False)])
    s, _ = call("DELETE", f"{url}/{temoin}", cookie=adm)
    show("retrait d'une erreur de saisie", s == 200 and lignes(tid) == [], s)

    print("== 2. Ajout, pilote, deploiement ==")
    depuis = dernier_audit()
    s, r = call("POST", url, {"asset_ids": ids[:2], "pilote": True}, cookie=adm)
    show("ajout par ids au groupe pilote", s == 200 and r["ajoutes"] == 2, r)
    colles = ", ".join(f"zzca-pc-{n:02d}" for n in range(3, 24)) + "\nZZCASN24"
    s, r = call("POST", url, {"identifiants": colles}, cookie=adm)
    show("ajout par identifiants colles, serie comprise", s == 200 and r["ajoutes"] == 22 and len(lignes(tid)) == 24, r)
    s, r = call("POST", url, {"identifiants": "ZZCA-HORS, ZZCA-INCONNU"}, cookie=adm)
    show("identifiant inconnu -> 422 qui le nomme, rien d'ajoute", s == 422 and "ZZCA-INCONNU" in str(r) and len(lignes(tid)) == 24, r)
    s, vue = call("GET", url, cookie=adm)
    show("liste : materiel rendu, aucun nom de salarie", s == 200 and vue["total"] == 24 and vue["pilotes"] == 2
         and vue["appareils"][0]["materiel"]["identifiant_interne"] == "ZZCA-PC-01" and "ZZCANOM" not in str(vue), vue)
    show("liste ecran : bornes de la date du deploiement", (vue.get("deploiement_min"), vue.get("deploiement_max"))
         == (str(jour_local()), str(jour_local())), vue)
    pilote = vue["appareils"][0]["id"]
    s, _ = call("PUT", f"{url}/{pilote}", {"etat": "en_echec"}, cookie=adm)
    show("pilote en echec note", s == 200 and etats(tid)[0] == "en_echec")
    echecs = [a["id"] for a in vue["appareils"][1:5]]
    depl = {"echecs": echecs, "date_deploiement": jour_local().isoformat(), "outil": "ZZCA outil", "corriges_attendus": 19}
    for nom, corps, code in (("nombre annonce faux", {**depl, "corriges_attendus": 18}, 409),
                             ("ligne inconnue", {**depl, "echecs": [999999999]}, 422),
                             ("date future", {**depl, "date_deploiement": str(date.today() + timedelta(days=3))}, 422),
                             ("outil vide", {**depl, "outil": " "}, 422),
                             ("identifiant en echec inconnu", {**depl, "echecs_identifiants": "ZZCA-HORS"}, 422),
                             ("champ inconnu", {**depl, "zz": 1}, 422)):
        s, b = call("POST", base + "/deploiement", corps, cookie=adm)
        show(f"{nom} -> {code}", s == code, (s, b))
    show("aucun refus n'a modifie", etats(tid) == ["en_echec"] + ["a_faire"] * 23, etats(tid))
    s, r = call("POST", base + "/deploiement", depl, cookie=adm)
    show("24 appareils dont 1 pilote deja en echec, 4 echecs : 19 corriges, 5 en echec",
         s == 200 and (r["corriges"], r["en_echec"], set(r["laisses"].values())) == (19, 5, {0}), r)
    faits = lignes(tid)
    show("corriges avec date et auteur, outil garde", all(str(x["resultat_le"]) == depl["date_deploiement"] and x["technicien_account_id"]
         for x in faits if x["etat"] == "corrige") and call("GET", url, cookie=adm)[1]["outil"] == "ZZCA outil")
    traces = audits(ref, depuis)
    show("audit : numeros de ligne seulement", {a for a, _ in traces} >= {"ticket_correctif_appareils_ajout",
         "ticket_correctif_appareil_resultat", "ticket_correctif_deploiement"} and "ZZCA" not in str(traces).upper(), traces)
    s, t = call("GET", f"/tickets/{tid}", cookie=adm)
    show("fiche du ticket : aucun appareil", "ZZCA-PC" not in str(t))
    s, p = call("GET", "/tickets", cookie=login("zzca_dem", PW))
    show("portail salarie : rien", s == 200 and "ZZCA-PC" not in str(p) and "appareil" not in str(p), p)

    print("== 3. /v1 ==")
    _, sans = jeton(adm, "ZZCA_SANS", ["tickets_lecture", "tickets_ecriture"])
    _, lec = jeton(adm, "ZZCA_LEC", ["correctifs_lecture"])
    _, ecr = jeton(adm, "ZZCA_ECR", ["correctifs_ecriture"])
    _, les2 = jeton(adm, "ZZCA_LES2", ["correctifs_lecture", "correctifs_ecriture"])
    _, lim = jeton(adm, "ZZCA_LIM", ["correctifs_lecture", "correctifs_ecriture"], entites=[ents["B"]])
    id2, ref2 = ouvrir("v1")
    v1 = f"/v1/tickets/{ref2}/correctif"
    ecritures = [("POST", v1 + "/appareils", {"libelle": "ZZCA v1"}), ("PUT", v1 + "/appareils/1", {"pilote": True}),
                 ("DELETE", v1 + "/appareils/1", None),
                 ("POST", v1 + "/deploiement", {"date_deploiement": str(date.today()), "outil": "z", "corriges_attendus": 0})]
    show("jeton sans droit -> 403 partout", call("GET", v1 + "/appareils", bearer=sans)[0] == 403
         and all(call(m, p, c, bearer=sans)[0] == 403 for m, p, c in ecritures))
    show("lecture seule n'ecrit pas, ecriture seule ne lit pas",
         all(call(m, p, c, bearer=lec)[0] == 403 for m, p, c in ecritures) and call("GET", v1 + "/appareils", bearer=ecr)[0] == 403)
    show("deploiement avec la seule ecriture -> 403", call(*ecritures[3], bearer=ecr)[0] == 403)
    s, r = call("POST", v1 + "/appareils?dry_run=true", {"asset_ids": ids[:3]}, bearer=les2)
    show("dry_run : nombres annonces, rien d'ecrit", s == 200 and r["ajoutes"] == 3 and "lignes" not in r and lignes(id2) == [], r)
    s, r = call("POST", v1 + "/appareils", {"asset_ids": ids[:1]}, bearer=ecr)
    s2, r2 = call("POST", v1 + "/appareils", {"asset_ids": ids[:1]}, bearer=ecr)
    show("ecriture seule : ne dit pas si l'appareil etait deja la", s == s2 == 200 and set(r) == set(r2)
         and not {"ajoutes", "deja_presents", "lignes"} & set(r2) and len(lignes(id2)) == 1, (r, r2))
    depuis = dernier_audit()
    s, vue = call("GET", v1 + "/appareils", bearer=lec)
    show("lecture tracee, sans nom de technicien", s == 200 and vue["total"] == 1 and "technicien" not in str(vue)
         and [a for a, _ in audits(ref2, depuis)] == ["api_ticket_correctif_appareils_lecture"], vue)
    s, vue = call("GET", v1 + "/appareils", bearer=lim)
    inexistant = call("GET", "/v1/tickets/TKT-1999-9999/correctif/appareils", bearer=lim)
    show("jeton d'une autre entite : 404 identique a un ticket inexistant", (s, vue) == inexistant and s == 404, (s, vue))

    id_ass, ass = jeton(adm, "ZZCA_ASS", ["correctifs_lecture", "correctifs_ecriture"], assistant=True)
    s, d = call("POST", "/delegations", {"token_id": id_ass}, cookie=adm)
    assert s == 201, (s, d)
    d = d["delegation"]
    show("assistant : lit", call("GET", v1 + "/appareils", bearer=ass, delegation=d)[0] == 200)
    avant = lignes(id2)
    sorties = [call(m, p + suffixe, c, bearer=ass, delegation=d)[0] for m, p, c in ecritures for suffixe in ("", "?dry_run=true")]
    show("assistant : aucune ecriture, meme simulee", sorties == [403] * 8 and lignes(id2) == avant, sorties)

    print("== 4. Ticket de securite ==")
    s, b = call("POST", f"/tickets/{id2}/securite/niveau", {"niveau_securite": "signale"}, cookie=adm)
    assert s == 200, (s, b)
    s, vue = call("GET", v1 + "/appareils", bearer=lec)
    show("/v1 : lignes masquees, nombres gardes", s == 200 and vue["texte_masque"] is True and vue["appareils"] == []
         and vue["total"] == 1 and "ZZCA-PC" not in str(vue), vue)
    show("/v1 : ecritures refusees 403", all(call(m, p, c, bearer=les2)[0] == 403 for m, p, c in ecritures))

    print("== 5. Ecritures simultanees ==")
    id3, _ = ouvrir("concurrence")
    url3 = f"/tickets/{id3}/correctif/appareils"
    sorties = en_parallele(*[lambda: call("POST", url3, {"asset_ids": ids[:10], "libelle": "ZZCA Srv"}, cookie=adm)] * 4)
    show("meme ajout en parallele : ni doublon ni 500", [s for s, _ in sorties] == [200] * 4 and len(lignes(id3)) == 11, sorties)
    depl3 = {"date_deploiement": jour_local().isoformat(), "outil": "ZZCA", "corriges_attendus": 11}
    sorties = en_parallele(*[lambda: call("POST", f"/tickets/{id3}/correctif/deploiement", depl3, cookie=adm)] * 2)
    show("deux validations du meme nombre : une passe, l'autre 409", sorted(s for s, _ in sorties) == [200, 409], sorties)

    s_, t_ = jeton(adm, "ZZCA_SUP", ["materiel_suppression"], assistant=True)
    sd, d = call("POST", "/delegations", {"token_id": s_}, cookie=adm)
    assert sd == 201, (sd, d)
    jeton_v1 = (t_, d["delegation"])

    # Lignes creees dans l'ordre inverse des materiels : la suppression et l'autre traitement les prenaient en sens contraire.
    # "cite" : le materiel est aussi celui du ticket (tickets.asset_id), que la suppression vide.
    for i, (nom, preparer) in enumerate(SUPPRESSIONS):
        for autre in ("deploiement", "anonymisation"):
            for cite in (False, True):
                paire = creer_paire(f"X{i}{autre[0]}{int(cite)}", ents["A"])
                id4, _ = ouvrir(f"croise {i} {autre} {cite}")
                url4 = f"/tickets/{id4}/correctif"
                for asset_id in reversed(paire):
                    call("POST", url4 + "/appareils", {"asset_ids": [asset_id]}, cookie=adm)
                if cite:
                    with Session(engine) as s:
                        t = s.get(Ticket, id4)
                        t.asset_id = paire[0]
                        s.add(t)
                        s.commit()
                depl4 = {"date_deploiement": jour_local().isoformat(), "outil": "ZZCA", "corriges_attendus": 2}
                supprimer = preparer(paire, adm, jeton_v1)
                second = ((lambda: call("POST", url4 + "/deploiement", depl4, cookie=adm)[0]) if autre == "deploiement"
                          else anonymiser(id4))
                bloques, sorties = lancer_en_retenant(
                    "SELECT id FROM ticket_correctif_appareils WHERE id = :i FOR UPDATE", {"i": lignes(id4)[1]["id"]},
                    supprimer, second)
                finales = [(x["asset_id"], x["etat"]) for x in lignes(id4)]
                attendu = [(None, "corrige")] * 2 if autre == "deploiement" else []
                show(f"suppression ({nom}{', materiel du ticket' if cite else ''}) pendant : {autre} : ni interblocage ni 500",
                     bloques == [True, True] and sorties == [200, 200] and finales == attendu, (bloques, sorties, finales))

        # Deux tickets anonymises ensemble ; la ligne du second ticket est la plus ancienne.
        paire = creer_paire(f"D{i}", ents["A"])
        premier, second = ouvrir(f"deux {i} a")[0], ouvrir(f"deux {i} b")[0]
        for tid2, asset_id in ((second, paire[0]), (premier, paire[1])):
            call("POST", f"/tickets/{tid2}/correctif/appareils", {"asset_ids": [asset_id]}, cookie=adm)
        sc, note = call("POST", f"/tickets/{second}/commentaires", {"contenu": "ZZCA note"}, cookie=adm)
        assert sc in (200, 201), (sc, note)
        supprimer = preparer(paire, adm, jeton_v1)
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM ticket_comments WHERE ticket_id = :i FOR UPDATE", {"i": second},
            anonymiser(premier, second), supprimer)
        show(f"suppression ({nom}) pendant l'anonymisation de deux tickets : ni interblocage ni 500",
             bloques == [True, True] and sorties == [200, 200] and lignes(premier) + lignes(second) == [], (bloques, sorties))

    recreer_la_cle_materiel_des_tickets()
    for i, (nom, preparer) in enumerate((("un seul a l'ecran", un_seul_a_l_ecran), ("un seul /v1", un_seul_v1))):
        paire = creer_paire(f"S{i}", ents["A"])
        id6, _ = ouvrir(f"seul {i}")
        url6 = f"/tickets/{id6}/correctif"
        call("POST", url6 + "/appareils", {"libelle": "ZZCA srv"}, cookie=adm)
        call("POST", url6 + "/appareils", {"asset_ids": [paire[0]]}, cookie=adm)
        with Session(engine) as s:
            t = s.get(Ticket, id6)
            t.asset_id = paire[0]
            s.add(t)
            s.commit()
        depl6 = {"date_deploiement": jour_local().isoformat(), "outil": "ZZCA", "corriges_attendus": 2}
        supprimer = preparer(paire, adm, jeton_v1)
        bloques, sorties = lancer_en_retenant(
            "SELECT id FROM ticket_correctif_appareils WHERE id = :i FOR UPDATE", {"i": lignes(id6)[0]["id"]},
            lambda: call("POST", url6 + "/deploiement", depl6, cookie=adm)[0], supprimer)
        show(f"suppression ({nom}) pendant un deploiement, apres restauration : ni interblocage ni 500",
             bloques == [True, True] and sorties[0] == 200 and sorties[1] in (200, 204) and etats(id6) == ["corrige"] * 2,
             (bloques, sorties))

    # Annulation d'un import pendant un ajout : salarie importe avec un ticket, dont le materiel importe est ajoute au meme moment.
    s_, u5 = call("POST", "/users", {"matricule": "ZZ-TEST-CAI", "nom": "ZZCANOMI", "prenom": "Test",
                                     "email": "zzca.i@exemple.test", "entite_id": ents["A"]}, cookie=adm)
    assert s_ == 201, (s_, u5)
    with Session(engine) as s:
        actif = Asset(identifiant_interne="ZZCA-IMP-1", entite_id=ents["A"])
        lot = ImportLot(cree_par="zzca", kind="materiel")
        s.add_all([actif, lot])
        s.commit()
        lot.elements = {"ids": {"actif": [actif.id], "salarie": [u5["id"]]}}
        s.add(lot)
        s.commit()
        lot_id, actif_id = lot.id, actif.id
    s_, t5 = call("POST", "/tickets", {"nature_code": "correctif_securite", "titre": "ZZCA import", "description": "ZZCA",
                                       "user_id": u5["id"]}, cookie=adm)
    assert s_ == 201, (s_, t5)
    tickets_crees.append(t5["id"])

    def annuler_le_lot():
        with Session(engine) as s:
            import_undo.annuler(s, s.get(ImportLot, lot_id), "zzca")
        return 200

    # L'annulation demarre la premiere : elle prenait le ticket puis le materiel, l'ajout le materiel puis le ticket.
    bloques, sorties = lancer_en_retenant(
        "SELECT id FROM tickets WHERE id = :i FOR UPDATE", {"i": t5["id"]}, annuler_le_lot,
        lambda: call("POST", f"/tickets/{t5['id']}/correctif/appareils", {"asset_ids": [actif_id]}, cookie=adm)[0])
    show("annulation d'un import pendant un ajout : ni interblocage ni 500", bloques == [True, True]
         and sorties[0] == 200 and sorties[1] in (404, 409, 422) and lignes(t5["id"]) == [], (bloques, sorties))

    print("== 6. Nature, cloture, materiel supprime, anonymisation ==")
    call("PUT", f"/tickets/{id3}", {"nature_code": "autre"}, cookie=adm)
    show("hors suivi : liste introuvable, lignes gardees", call("GET", url3, cookie=adm)[0] == 404 and len(lignes(id3)) == 11)
    call("PUT", f"/tickets/{id3}", {"nature_code": "correctif_securite"}, cookie=adm)
    show("retour : les appareils reapparaissent", call("GET", url3, cookie=adm)[1]["total"] == 11)
    with Session(engine) as s:
        s.delete(s.get(Asset, ids[9]))
        s.commit()
    s, vue = call("GET", url3, cookie=adm)
    show("materiel supprime : ligne gardee et comptee", s == 200 and vue["total"] == 11
         and sum(a["materiel"] is None and a["libelle"] is None for a in vue["appareils"]) == 1, vue)
    with Session(engine) as s:
        t = s.get(Ticket, id3)
        t.statut = "ferme"
        s.add(t)
        s.commit()
    show("ticket ferme : lecture seule", call("GET", url3, cookie=adm)[0] == 200
         and call("POST", url3, {"libelle": "ZZCA tard"}, cookie=adm)[0] == 409)
    with Session(engine) as s:
        svc.anonymiser_ticket(s, s.get(Ticket, id3))
        s.commit()
        cor = s.get(TicketCorrectif, id3).model_dump()
    show("anonymisation : lignes et outil effaces, nombres gardes", lignes(id3) == [] and cor["outil"] is None
         and (cor["nb_appareils"], cor["nb_corriges"], cor["nb_corriges_a_temps"]) == (11, 11, 11), cor)
    show("ticket anonymise -> 404", call("GET", url3, cookie=adm)[0] == 404)

    print("== 7. Materiel choisi pendant sa suppression ==")
    materiel_supprime_pendant_un_ticket(adm, ents["A"], ouvrir, jeton_v1)

    print("== 8. Ticket face aux autres ecritures ==")
    ticket_face_aux_autres_ecritures(adm, ents["A"], ents["B"])
    ticket_face_aux_clics(adm, ents["A"])


    cas_par_cas(adm, ouvrir)
    non_concerne(adm, ouvrir)
    technicien_supprime(adm, ouvrir)
    cloture_croisee(adm, ouvrir, jeton_v1, ents)


if __name__ == "__main__":
    cleanup()
    try:
        main()
    finally:
        cleanup()
    print("ECHECS: %d" % fails)
    sys.exit(1 if fails else 0)
