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

"""Reprise des pieces jointes de tickets restees dans le tampon local, pendant une purge ou une autre reprise.

Usage :
  docker exec -i kikan-api python - < tests/reprise_pieces_jointes_check.py

Vraie base PostgreSQL ; les stockages (tampon local compris) sont remplaces dans ce seul processus : l'API n'est pas touchee.
Seules les pieces ZZRP de cet essai sont reprises, celles des autres suites sont laissees de cote. Meme principe que
reprise_documents_check.py (PDF scelles). Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import itertools
import logging
import os
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")
sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import attachments, audit_attente, audit_chaine, filestore, purge, tickets  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Attachment, AuditAttente, AuditLog, PurgeDocument, Ticket  # noqa: E402
from app.routers import storage_admin, tickets as ecran  # noqa: E402

MARQUEUR = "ZZRP"
NOM_FICTIF = "ZZRPNOMFICTIF"   # nom de fichier d'origine : ne doit jamais sortir dans une erreur ni un journal
PREFIXE = f"pieces-jointes/2019/{MARQUEUR}"
TOURS = 30
echecs = 0
journal = []


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (" | " + str(detail)[:300] if detail and not condition else ""))


class Journal(logging.Handler):
    def emit(self, record):
        journal.append(self.format(record))


class FauxPartage:
    """Stockage distant en memoire. `pendant_ecriture(cle)` est appele une fois le document recu, avant sa relecture."""

    def __init__(self, identifiants=False):
        self.fichiers, self.metas = {}, []
        self.identifiants = itertools.count(1) if identifiants else None   # comme DocuWare : un nouveau document par depot
        self.reinitialiser()

    def reinitialiser(self):
        self.fichiers.clear()
        self.metas.clear()
        self.en_panne = self.altere = self.suppression_refusee = False
        self.pendant_ecriture = lambda cle: None

    def write(self, key, data, meta=None):
        self.metas.append(meta)
        if self.en_panne:
            raise filestore.StorageError("Partage fictif : stockage distant indisponible")
        cle = f"{next(self.identifiants)}/{key}" if self.identifiants else key
        self.fichiers[cle] = data + b"altere" if self.altere else data
        self.pendant_ecriture(cle)
        return cle

    def read(self, key):
        if self.en_panne:
            raise filestore.StorageError("Partage fictif : stockage distant indisponible")
        if key not in self.fichiers:
            raise filestore.StorageError("Partage fictif : document introuvable sur le stockage")
        return self.fichiers[key]

    def delete(self, key):
        if self.en_panne or self.suppression_refusee:
            raise filestore.StorageError("Partage fictif : suppression refusee")
        self.fichiers.pop(key, None)


partage, ged, tampon = FauxPartage(), FauxPartage(identifiants=True), filestore.LocalBackend(tempfile.mkdtemp())
DISTANTS = {"webdav": partage, "docuware": ged}


def choisir(moteur):
    os.environ["KIKAN_ATTACHMENTS_BACKEND"] = moteur


def ajouter(statut="ferme"):
    """Ticket (purgeable s'il est ferme) avec une piece jointe restee dans le tampon local."""
    cle = f"{PREFIXE}{uuid.uuid4().hex}.txt"
    contenu = f"piece jointe fictive {cle}".encode()
    tampon.write(cle, contenu)
    with Session(engine) as s:
        ticket = Ticket(reference=f"{MARQUEUR}-{uuid.uuid4().hex[:12]}", nature_code="autre", titre=MARQUEUR, statut=statut,
                        cree_le=datetime(2019, 1, 2), ferme_le=datetime(2019, 1, 3) if statut == "ferme" else None)
        s.add(ticket)
        s.flush()
        pj = Attachment(entity_type="ticket", entity_id=ticket.id, storage_ref=f"local:{cle}", size_bytes=len(contenu),
                        sha256=filestore.sha256_hex(contenu), mime_type="text/plain", display_name=f"{NOM_FICTIF}.txt")
        s.add(pj)
        s.commit()
        tickets_crees.append(ticket.id)
        return SimpleNamespace(id=pj.id, ticket=ticket.id, cle=cle, contenu=contenu, ref=f"local:{cle}", empreinte=pj.sha256)


tickets_crees = []


def reference(pj):
    with Session(engine) as s:
        ligne = s.get(Attachment, pj.id)
        return ligne and ligne.storage_ref


def lisible_sur(pj, moteur):
    ref = reference(pj)
    return bool(ref) and ref.startswith(moteur + ":") and filestore.read_attachment(ref) == pj.contenu


def dans_tampon(pj):
    return os.path.exists(tampon._path(pj.cle))


def synchroniser():
    with Session(engine) as s:
        return filestore.sync_pending_attachments(s)


def reprendre():
    """Reprise dont l'interruption compte comme un echec de l'essai en cours, sans empecher les suivants."""
    try:
        return synchroniser()
    except Exception as exc:  # noqa: BLE001
        return {"synced": 0, "failed": 0, "interrompue": type(exc).__name__}


PID_BLOQUEUR = [None]


def purger(pj):
    with Session(engine) as s:
        PID_BLOQUEUR[0] = s.execute(text("SELECT pg_backend_pid()")).scalar()
        try:
            return tickets.purger_tickets_clos(s, MARQUEUR, ids=[pj.ticket])
        finally:
            PID_BLOQUEUR[0] = None


def supprimer_a_l_ecran(pj):
    with Session(engine) as s:
        PID_BLOQUEUR[0] = s.execute(text("SELECT pg_backend_pid()")).scalar()
        try:
            ecran.delete_ticket_attachment(pj.ticket, pj.id, session=s, admin=SimpleNamespace(username="zz_demo", role="informatique"))
        finally:
            PID_BLOQUEUR[0] = None


def suivis(pj):
    with Session(engine) as s:
        return [(d.reference, d.statut, d.type_doc, d.reference_quarantaine)
                for d in s.exec(select(PurgeDocument).order_by(PurgeDocument.id)).all() if pj.cle in d.reference]


def fichiers(pj):
    """References de tous les exemplaires de la piece, tampon et quarantaines compris."""
    trouves = [f"{moteur}:{cle}" for moteur, distant in DISTANTS.items() for cle in list(distant.fichiers) if pj.cle in cle]
    return trouves + [f"local:{cle}" for cle in (pj.cle, f"A_PURGER/{pj.cle}") if os.path.exists(tampon._path(cle))]


def non_suivis(pj):
    """Exemplaires que ni la piece en base ni la purge ne designent, a l'endroit exact ou elles les attendent."""
    attendus = {reference(pj)} | {quarantaine if statut == "quarantaine" else ref for ref, statut, _, quarantaine in suivis(pj)}
    return [ref for ref in fichiers(pj) if ref not in attendus]


def ensemble(*operations):
    """Lance les operations au meme instant, chacune dans son fil et sa connexion ; renvoie leurs resultats ou exceptions."""
    depart, resultats = threading.Barrier(len(operations)), [None] * len(operations)

    def lancer(i, operation):
        depart.wait()
        try:
            resultats[i] = operation()
        except Exception as exc:  # noqa: BLE001
            resultats[i] = exc

    fils = [threading.Thread(target=lancer, args=(i, op)) for i, op in enumerate(operations)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join(timeout=60)
    return resultats


def attendre_blocage(fil, pid_bloquant, delai=20):
    """Rend la main des que `fil` attend un verrou de la base, ou qu'il est termine."""
    fin = time.monotonic() + delai
    while fil.is_alive() and time.monotonic() < fin:
        with engine.connect() as c:
            if c.execute(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                              "AND datname = current_database() "
                              "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                         {"pid_bloquant": pid_bloquant}).scalar():
                return
        time.sleep(0.05)


def nettoyer():
    choisir("webdav")
    for distant in DISTANTS.values():
        distant.reinitialiser()
    with Session(engine) as s:
        s.execute(text("DELETE FROM purge_documents WHERE reference LIKE :cle"), {"cle": f"%{PREFIXE}%"})
        s.execute(text("DELETE FROM attachments WHERE display_name LIKE :nom"), {"nom": f"{NOM_FICTIF}%"})
        s.execute(text("DELETE FROM tickets WHERE id = ANY(:ids)"), {"ids": tickets_crees})
        s.commit()
    tickets_crees.clear()


def verifier_erreurs():
    def panne(_pj):
        partage.en_panne = True

    def base_en_panne(_conn, _cur, requete, *_):
        if requete.startswith("UPDATE attachments"):
            raise RuntimeError("panne fictive de la base")

    for libelle, preparer in (("stockage de nouveau indisponible", panne),
                              ("copie differente a la relecture", lambda pj: setattr(partage, "altere", True)),
                              ("tampon different de l'empreinte enregistree", lambda pj: tampon.write(pj.cle, b"contenu altere")),
                              ("base en panne apres la copie",
                               lambda pj: event.listen(engine, "before_cursor_execute", base_en_panne))):
        pj = ajouter()
        preparer(pj)
        contenu = tampon.read(pj.cle)
        journal.clear()
        try:
            r = synchroniser()
        finally:
            if event.contains(engine, "before_cursor_execute", base_en_panne):
                event.remove(engine, "before_cursor_execute", base_en_panne)
        sorties = " ".join(journal)
        verifier(f"{libelle} : echec, tampon garde, base inchangee, rien inscrit a la purge",
                 (r["pending"], r["synced"], r["failed"]) == (1, 0, 1) and tampon.read(pj.cle) == contenu
                 and reference(pj) == pj.ref and not suivis(pj), (r, reference(pj), suivis(pj)))
        verifier(f"{libelle} : erreur tracee (reponse et journal) par l'identifiant, sans cle ni nom d'origine",
                 r["errors"][0].get("document") == f"attachments#{pj.id}" and f"attachments#{pj.id}" in sorties
                 and not any(interdit in sorties + str(r) for interdit in (NOM_FICTIF, pj.cle)), (r, sorties))
        nettoyer()


def verifier_reprise_simple():
    pj = ajouter()
    r = synchroniser()
    verifier("stockage revenu : piece reprise, relue sur le partage, tampon vide",
             (r["active"], r["pending"], r["synced"], r["failed"], r["errors"]) == ("webdav", 1, 1, 0, [])
             and lisible_sur(pj, "webdav") and not dans_tampon(pj) and not suivis(pj), (r, reference(pj)))
    verifier("stockage revenu : meme indexation qu'avant", partage.metas == [{"type": "PieceJointe"}], partage.metas)
    verifier("reprise suivante : rien a refaire", synchroniser()["pending"] == 0)


def verifier_reprises_simultanees():
    """Sans le verrou de depot (appel direct) : la bascule de reference suffit, meme si le verrou est perdu."""
    for moteur, distant in DISTANTS.items():
        lisibles, uniques, orphelins, erreurs = 0, 0, [], []
        for _ in range(TOURS):
            choisir(moteur)
            pj = ajouter()
            rendez_vous = threading.Barrier(2)

            def attendre_l_autre(_cle):   # les deux reprises ont copie la piece avant que l'une ecrive en base
                try:
                    rendez_vous.wait(timeout=5)
                except threading.BrokenBarrierError:
                    erreurs.append("pas simultane")

            distant.pendant_ecriture = attendre_l_autre
            resultats = ensemble(synchroniser, synchroniser)
            erreurs += [r for r in resultats if isinstance(r, Exception) or r["errors"]]
            uniques += sum(r["synced"] for r in resultats if isinstance(r, dict)) == 1
            lisibles += lisible_sur(pj, moteur) and not dans_tampon(pj)
            orphelins += non_suivis(pj)
            nettoyer()
        verifier(f"deux reprises simultanees vers {moteur}, {TOURS} tours : piece lisible, tampon vide",
                 lisibles == TOURS and not erreurs, (lisibles, erreurs))
        verifier(f"deux reprises simultanees vers {moteur} : un seul envoi retenu", uniques == TOURS, uniques)
        verifier(f"deux reprises simultanees vers {moteur} : aucune copie orpheline sans suivi", not orphelins, orphelins)


def verifier_suppressions_simultanees():
    """La purge (ou la suppression a l'ecran) part au meme instant que la reprise, avec un decalage different a chaque tour."""
    for libelle, statut, supprimer in (("purge du ticket", "ferme", purger), ("suppression a l'ecran", "nouveau", supprimer_a_l_ecran)):
        for moteur, distant in DISTANTS.items():
            restes, erreurs, avant = [], [], 0
            for tour in range(TOURS):
                choisir(moteur)
                pj = ajouter(statut)
                distant.pendant_ecriture = lambda cle: time.sleep(0.01)
                reprise, suppression = ensemble(
                    synchroniser, lambda: (time.sleep(tour * 0.0015), supprimer(pj)))
                erreurs += [r for r in (reprise, suppression) if isinstance(r, Exception)]
                avant += isinstance(reprise, dict) and reprise["synced"]
                if reference(pj) is not None:
                    restes.append("ligne encore en base")
                restes += non_suivis(pj)
                if supprimer is purger and not any(statut_ in ("quarantaine", "ged_a_supprimer") for _, statut_, _, _ in suivis(pj)):
                    restes.append("quarantaine absente")
                nettoyer()
            verifier(f"{libelle} et reprise vers {moteur} au meme instant, {TOURS} tours : ni orphelin, ni fichier recree",
                     not restes and not erreurs, (len(restes), restes[:2], erreurs[:2]))
            print(f"  (reprise passee la premiere : {avant} tours sur {TOURS})")


def verifier_ordres_forces():
    # 1. La suppression passe entierement pendant la copie.
    for libelle, statut, supprimer in (("purge", "ferme", purger), ("suppression a l'ecran", "nouveau", supprimer_a_l_ecran)):
        pj, suivante = ajouter(statut), ajouter()

        def supprimer_une_fois(_cle):
            partage.pendant_ecriture = lambda cle: None
            supprimer(pj)

        partage.pendant_ecriture = supprimer_une_fois
        r = reprendre()
        verifier(f"{libelle} pendant la copie : la copie est retiree du partage", reference(pj) is None
                 and not [f for f in fichiers(pj) if f.startswith("webdav:")] and not non_suivis(pj), (fichiers(pj), suivis(pj)))
        verifier(f"{libelle} pendant la copie : la piece suivante est quand meme reprise",
                 (r["synced"], r["failed"]) == (1, 0) and lisible_sur(suivante, "webdav"), r)
        with Session(engine) as s:
            traces = s.exec(select(AuditLog).where(AuditLog.action == "rgpd_document_supprime", AuditLog.target == pj.empreinte)).all()
        verifier(f"{libelle} pendant la copie : retrait trace par empreinte, sans cle ni nom", len(traces) == 1
                 and traces[0].actor == "systeme" and NOM_FICTIF not in str(traces[0].detail) and pj.cle not in str(traces[0].detail), traces)
        nettoyer()

    # 2. La suppression a deja lu la reference quand la reprise veut la changer.
    for libelle, statut, supprimer, module, fonction in (
            ("purge", "ferme", purger, filestore, "parse_reference"),
            ("suppression a l'ecran", "nouveau", supprimer_a_l_ecran, attachments, "supprimer_piece_jointe")):
        pj = ajouter(statut)
        reprise, fil_principal, origine = threading.Thread(target=reprendre), threading.get_ident(), getattr(module, fonction)

        def lancer_la_reprise(*args):
            if threading.get_ident() == fil_principal and not reprise.ident:
                reprise.start()
                attendre_blocage(reprise, PID_BLOQUEUR[0])
            return origine(*args)

        setattr(module, fonction, lancer_la_reprise)
        try:
            supprimer(pj)
        finally:
            setattr(module, fonction, origine)
        reprise.join(timeout=60)
        verifier(f"reprise pendant la {libelle} : aucun exemplaire oublie", reference(pj) is None and not non_suivis(pj),
                 (non_suivis(pj), suivis(pj)))
        nettoyer()

    # 3. Verrou de depot perdu : une autre reprise depose la piece, puis la purge la prend en charge pendant la copie.
    for cas, en_panne in (("pas encore deplacee", True), ("deja en quarantaine", False)):
        pj = ajouter()

        def reprendre_puis_purger(cle):
            partage.pendant_ecriture = lambda _: None
            reprendre()
            partage.en_panne = en_panne
            purger(pj)
            partage.en_panne = False
            partage.fichiers[cle] = pj.contenu   # l'ecriture de la premiere reprise se termine apres la purge

        partage.pendant_ecriture = reprendre_puis_purger
        reprendre()
        with Session(engine) as s:
            purge.deplacer_en_attente(s, MARQUEUR)
        verifier(f"copie suivie par la purge, {cas} : seule reste la piece intacte en quarantaine",
                 partage.fichiers == {f"A_PURGER/{pj.cle}": pj.contenu} and len(suivis(pj)) == 1, (fichiers(pj), suivis(pj)))
        nettoyer()

    # 4. La copie faite pendant la purge ne peut pas etre retiree : elle est suivie comme piece jointe (jamais restaurable).
    for libelle, moteur, statut, empecher in (
            ("refus du partage", "webdav", "a_deplacer", lambda: setattr(partage, "suppression_refusee", True)),
            ("partage en panne avant la relecture", "webdav", "a_deplacer", lambda: setattr(partage, "en_panne", True)),
            ("GED que Kikan ne purge jamais", "docuware", "ged_a_supprimer", lambda: None)):
        choisir(moteur)
        pj, distant = ajouter(), DISTANTS[moteur]

        def purger_puis_empecher(_cle):
            distant.pendant_ecriture = lambda cle: None
            purger(pj)
            empecher()

        distant.pendant_ecriture = purger_puis_empecher
        reprendre()
        sur_moteur = [(s_[1], s_[2]) for s_ in suivis(pj) if s_[0].startswith(moteur + ":")]
        verifier(f"copie non retiree ({libelle}) : suivie pour suppression, comme piece jointe",
                 sur_moteur == [(statut, "piece_jointe")] and not non_suivis(pj), suivis(pj))
        distant.en_panne = distant.suppression_refusee = False
        with Session(engine) as s:
            purge.deplacer_en_attente(s, MARQUEUR)
        verifier(f"stockage revenu ({libelle}) : toujours aucun exemplaire sans suivi", not non_suivis(pj), (fichiers(pj), suivis(pj)))
        nettoyer()


def verifier_audit_pj_sync_s5():
    """Modele S5 pour POST /storage/pieces-jointes/sync sur PostgreSQL reel avec VERROU_CHAINE vraiment tenu."""
    acteur = f"{MARQUEUR}_s5_{uuid.uuid4().hex[:8]}"
    admin = SimpleNamespace(username=acteur)

    def traces_journal(action):
        with Session(engine) as s:
            return s.exec(
                select(AuditLog).where(AuditLog.actor == acteur, AuditLog.action == action).order_by(AuditLog.id)
            ).all()

    def traces_file(action):
        with Session(engine) as s:
            return s.exec(
                select(AuditAttente).where(AuditAttente.actor == acteur, AuditAttente.action == action).order_by(AuditAttente.id)
            ).all()

    # 1. Journal occupe avant depot -> 503, 0 fichier envoye (WebDAV et DocuWare).
    for moteur in ("webdav", "docuware"):
        choisir(moteur)
        distant = DISTANTS[moteur]
        pj = ajouter("ouvert")
        audit_attente._direct_jusqu_a = 0.0
        with engine.connect() as lock_conn:
            lock_conn.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
            try:
                with Session(engine) as s:
                    storage_admin.sync_attachments(s, admin=admin)
                statut = 200
            except JournalOccupe as exc:
                statut = exc.status_code
            lock_conn.rollback()
        verifier(f"S5 PG PJ ({moteur}) journal occupe avant depot : 503, 0 fichier envoye, ref inchangee",
                 statut == 503 and not distant.fichiers and reference(pj) == pj.ref and dans_tampon(pj),
                 (statut, list(distant.fichiers), reference(pj)))
        nettoyer()

    # 2. Journal occupe pendant depot (WebDAV et DocuWare) -> 200, refs justes, 0 doublon, resultat en file.
    for moteur in ("webdav", "docuware"):
        choisir(moteur)
        distant = DISTANTS[moteur]
        audit_attente._direct_jusqu_a = 0.0
        p1, p2 = ajouter("ouvert"), ajouter("ouvert")
        avant_file = len(traces_file("stockage_pj_sync"))
        lock_conn = engine.connect()
        verrou_pris = {"ok": False}

        def bloquer_journal(_cle):
            if not verrou_pris["ok"]:
                lock_conn.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
                verrou_pris["ok"] = True

        distant.pendant_ecriture = bloquer_journal
        try:
            with Session(engine) as s:
                r = storage_admin.sync_attachments(s, admin=admin)
        finally:
            lock_conn.rollback()
            lock_conn.close()
        apres_file = traces_file("stockage_pj_sync")
        verifier(f"S5 PG PJ ({moteur}) journal occupe pendant depot : 200, refs justes, 0 doublon, resultat en file",
                 r.get("synced") == 2 and r.get("failed") == 0
                 and len(distant.fichiers) == 2
                 and lisible_sur(p1, moteur) and lisible_sur(p2, moteur)
                 and len(apres_file) == avant_file + 1
                 and apres_file[-1].detail == "2 deplace(s), 0 echec(s)",
                 (r, len(distant.fichiers), [e.detail for e in apres_file]))
        nettoyer()

    # 3. Echec 2e sur 3 -> 1er et 3e deposes, trace "2 deplace(s), 1 echec(s)".
    choisir("webdav")
    audit_attente._direct_jusqu_a = 0.0
    p1, p2, p3 = ajouter("ouvert"), ajouter("ouvert"), ajouter("ouvert")
    avant_file = len(traces_file("stockage_pj_sync"))
    orig_write = partage.write

    def ecrire_avec_echec_p2(key, data, meta=None):
        if key == p2.cle:
            raise filestore.StorageError("Panne simulee sur la 2e piece jointe")
        return orig_write(key, data, meta)

    partage.write = ecrire_avec_echec_p2
    try:
        with Session(engine) as s:
            r = storage_admin.sync_attachments(s, admin=admin)
    finally:
        partage.write = orig_write
    apres_file = traces_file("stockage_pj_sync")
    verifier("S5 PG PJ echec 2e sur 3 : 1er et 3e deposes, trace '2 deplace(s), 1 echec(s)'",
             (r.get("pending"), r.get("synced"), r.get("failed")) == (3, 2, 1)
             and lisible_sur(p1, "webdav") and reference(p2) == p2.ref and lisible_sur(p3, "webdav")
             and len(apres_file) == avant_file + 1
             and apres_file[-1].detail == "2 deplace(s), 1 echec(s)"
             and NOM_FICTIF not in str(apres_file[-1].detail),
             (r, reference(p2), [e.detail for e in apres_file]))
    nettoyer()

    # 4. Depot deja en cours -> 409 et aucune trace d'intention.
    choisir("webdav")
    audit_attente._direct_jusqu_a = 0.0
    ajouter("ouvert")
    avant_intentions = len(traces_journal("stockage_pj_sync_demande"))
    commencee, terminer = threading.Event(), threading.Event()

    def retenir(_cle):
        commencee.set()
        terminer.wait(timeout=30)

    partage.pendant_ecriture = retenir
    autre_admin = SimpleNamespace(username=f"{MARQUEUR}_autre")

    def premier_depot():
        with Session(engine) as s:
            storage_admin.sync_attachments(s, admin=autre_admin)

    fil = threading.Thread(target=premier_depot)
    fil.start()
    commencee.wait(timeout=30)
    try:
        with Session(engine) as s:
            storage_admin.sync_attachments(s, admin=admin)
        refus = None
    except HTTPException as exc:
        refus = exc.status_code
    terminer.set()
    fil.join(timeout=30)
    verifier("S5 PG PJ depot deja en cours : 409 et aucune trace d'intention",
             refus == 409 and len(traces_journal("stockage_pj_sync_demande")) == avant_intentions,
             (refus, len(traces_journal("stockage_pj_sync_demande")), avant_intentions))
    with Session(engine) as s:
        s.execute(text("DELETE FROM audit_attente WHERE actor IN (:a, :b)"), {"a": acteur, "b": autre_admin.username})
        s.commit()


def main():
    logging.getLogger("kikan.filestore").addHandler(Journal())
    filestore._instances.update({("attachments", "local"): tampon, ("attachments", "webdav"): partage, ("attachments", "docuware"): ged})
    en_attente = filestore.is_attachment_pending
    filestore.is_attachment_pending = lambda ref: PREFIXE in (ref or "") and en_attente(ref)
    nettoyer()
    try:
        for essai in (verifier_reprise_simple, verifier_erreurs, verifier_reprises_simultanees, verifier_suppressions_simultanees,
                      verifier_ordres_forces, verifier_audit_pj_sync_s5):
            print(f"== {essai.__name__} ==")
            try:
                essai()
            except Exception as exc:  # noqa: BLE001  (les essais suivants tournent quand meme)
                verifier(f"{essai.__name__} : interrompu", False, repr(exc))
            nettoyer()
    finally:
        nettoyer()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
