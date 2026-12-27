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

"""Reprise des PDF scelles (signatures et revues d'acces) restes dans le tampon local, et copie vers le moteur actif.

Usage :
  docker exec -i kikan-api python - < tests/reprise_documents_check.py

Vraie base PostgreSQL ; les stockages (tampon local compris) sont remplaces dans ce seul processus : l'API n'est pas touchee.
Le partage fictif commande la panne, l'alteration et le moment exact ou une autre operation (purge, seconde reprise) passe.
Cree des donnees ZZRD (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import itertools
import logging
import os
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")
os.environ["KIKAN_ATTACHMENTS_BACKEND"] = "local"   # les pieces jointes de la base de test restent hors de cet essai
sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import audit_attente, audit_chaine, filestore, purge, revue_acces  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.db import engine  # noqa: E402
from app.depot_verrou import DEPOT_EN_COURS  # noqa: E402
from app.models import Assignment, AuditAttente, AuditLog, EmployeeStatus, PurgeDocument, RevueAcces, Signature, User  # noqa: E402
from app.routers import storage_admin  # noqa: E402

MARQUEUR = "ZZRD"
NOM_FICTIF = "ZZRDNOMFICTIF"   # present dans la cle des signatures : ne doit jamais sortir dans une erreur ni un journal
TOURS = 10
echecs = 0
numero = 0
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
        self.fichiers, self.metas = {}, {}
        self.identifiants = itertools.count(1) if identifiants else None   # comme DocuWare : un nouveau document par depot
        self.reinitialiser()

    def reinitialiser(self):
        self.en_panne = self.altere = self.suppression_refusee = False
        self.pendant_ecriture = lambda cle: None

    def write(self, key, data, meta=None):
        self.metas.setdefault(key, []).append(meta)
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


class TamponObserve(filestore.LocalBackend):
    """Vrai tampon local (dossier temporaire) : note, a chaque effacement, si la base designait deja la copie distante."""

    def __init__(self, racine):
        super().__init__(racine)
        self.effacements, self.en_panne = [], False

    def delete(self, key):
        if self.en_panne:
            raise filestore.StorageError("Suppression locale impossible : essai")
        with Session(engine) as s:
            refs = [*s.exec(select(Signature.ged_reference)).all(), *s.exec(select(RevueAcces.rapport_ref)).all()]
        self.effacements.append(f"local:{key}" not in refs)
        super().delete(key)


partage, ancien, ged = FauxPartage(), FauxPartage(), FauxPartage(identifiants=True)
tampon = TamponObserve(tempfile.mkdtemp())


PASSAGE = uuid.uuid4().hex   # empreintes propres a ce passage : le journal d'audit garde celles des precedents


def pdf(cle):
    return f"%PDF-1.4 document fictif {PASSAGE} {cle}".encode()


def ajouter_signature(moteur="local"):
    """Salarie sorti depuis longtemps (donc purgeable) avec un PDF de remise range sur `moteur`."""
    global numero
    numero += 1
    cle = f"2019/2019_01_02_{NOM_FICTIF}_{numero:04d}.pdf"
    filestore.get_backend(moteur).write(cle, pdf(cle))
    with Session(engine) as s:
        salarie = User(nom=NOM_FICTIF, prenom="Demo", matricule=f"{MARQUEUR}{numero}", statut=EmployeeStatus.sorti,
                       date_sortie=date(2019, 1, 1))
        s.add(salarie)
        s.flush()
        remise = Assignment(user_id=salarie.id, cree_par=MARQUEUR)
        s.add(remise)
        s.flush()
        sig = Signature(assignment_id=remise.id, ged_reference=f"{moteur}:{cle}", empreinte_doc=filestore.sha256_hex(pdf(cle)),
                        horodatage=datetime(2019, 1, 2))
        s.add(sig)
        s.commit()
        return SimpleNamespace(type=Signature, id=sig.id, cle=cle, salarie=salarie.id, ref=sig.ged_reference)


def ajouter_revue(moteur="local"):
    global numero
    numero += 1
    cle = f"2026/2026_01_02_REVUE-ACCES_{numero:03d}.pdf"
    filestore.get_backend(moteur).write(cle, pdf(cle))
    with Session(engine) as s:
        revue = RevueAcces(titre=f"{MARQUEUR} revue", statut="cloturee", cloture_le=datetime(2026, 1, 2), cloture_par="demo",
                           rapport_ref=f"{moteur}:{cle}", rapport_empreinte=filestore.sha256_hex(pdf(cle)))
        s.add(revue)
        s.commit()
        return SimpleNamespace(type=RevueAcces, id=revue.id, cle=cle, ref=revue.rapport_ref)


def en_base(doc):
    """(reference, empreinte) enregistrees, ou None si la ligne n'existe plus."""
    with Session(engine) as s:
        ligne = s.get(doc.type, doc.id)
        if ligne is None:
            return None
        return (ligne.ged_reference, ligne.empreinte_doc) if doc.type is Signature else (ligne.rapport_ref, ligne.rapport_empreinte)


def lisible_sur(doc, moteur):
    ref, empreinte = en_base(doc)
    return ref.startswith(moteur + ":") and filestore.sha256_hex(filestore.read_document(ref)) == empreinte


def dans_tampon(doc):
    try:
        return tampon.read(doc.cle) == pdf(doc.cle)
    except filestore.StorageError:
        return False


def synchroniser():
    with Session(engine) as s:
        return filestore.sync_pending(s)


def migrer(simulation=False):
    with Session(engine) as s:
        return filestore.migrate_to_active(s, dry_run=simulation)


def en_attente():
    with Session(engine) as s:
        return storage_admin.status(s)["documents"]["en_attente_de_depot"]


SESSION_BLOQUEUSE = [None]


def purger(doc):
    with Session(engine) as s:
        SESSION_BLOQUEUSE[0] = s
        try:
            return purge.purger(s, MARQUEUR, ids=[doc.salarie])
        finally:
            SESSION_BLOQUEUSE[0] = None


def suivis_de_purge(cle):
    with Session(engine) as s:
        return [(d.reference, d.statut) for d in s.exec(select(PurgeDocument)).all() if cle in d.reference]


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


def nettoyer():
    for p in (partage, ancien, ged):
        p.reinitialiser()
        p.fichiers.clear()
    tampon.en_panne = False
    with Session(engine) as s:
        for requete in (f"DELETE FROM purge_documents WHERE reference LIKE '%{NOM_FICTIF}%'",
                        f"DELETE FROM signatures WHERE assignment_id IN (SELECT id FROM assignments WHERE cree_par = '{MARQUEUR}')",
                        f"DELETE FROM assignments WHERE cree_par = '{MARQUEUR}'",
                        f"DELETE FROM users WHERE matricule LIKE '{MARQUEUR}%'",
                        f"DELETE FROM revues_acces WHERE titre LIKE '{MARQUEUR}%'"):
            s.execute(text(requete))
        s.commit()


def verifier_panne_puis_retour():
    avant = en_attente()
    partage.en_panne = True
    sig = ajouter_signature()
    with Session(engine) as s:   # vraie cloture : rapport fabrique, scelle, puis garde en local car le partage est en panne
        revue = RevueAcces(titre=f"{MARQUEUR} cloture pendant la panne")
        s.add(revue)
        s.commit()
        revue_acces.cloturer(s, SimpleNamespace(id=None, username="zz_demo"), revue, lambda: None)
        rapport = SimpleNamespace(type=RevueAcces, id=revue.id, cle=revue.rapport_ref.partition(":")[2], ref=revue.rapport_ref)
    verifier("panne : le rapport de revue scelle reste dans le tampon local", rapport.ref.startswith("local:"), rapport.ref)
    verifier("etat du stockage : la signature ET le rapport de revue sont en attente", en_attente() - avant == 2, en_attente() - avant)
    r = synchroniser()
    verifier("reprise pendant la panne : deux echecs, rien n'est perdu", r["failed"] == 2 and r["synced"] == 0
             and en_base(sig)[0] == sig.ref and en_base(rapport)[0] == rapport.ref and dans_tampon(sig)
             and filestore.sha256_hex(tampon.read(rapport.cle)) == en_base(rapport)[1], r)
    verifier("reprise en echec : le document encore attendu n'est jamais inscrit a la purge",
             not suivis_de_purge(sig.cle) and not suivis_de_purge(rapport.cle), suivis_de_purge(sig.cle))
    partage.en_panne = False
    r = synchroniser()
    verifier("retour du partage : les deux types de PDF sont repris", (r["pending"], r["synced"], r["failed"]) == (2, 2, 0), r)
    verifier("signature relue sur le partage, empreinte identique", lisible_sur(sig, "webdav"), en_base(sig))
    verifier("rapport de revue relu sur le partage, empreinte identique", lisible_sur(rapport, "webdav"), en_base(rapport))
    verifier("tampon vide, plus rien en attente", not os.path.exists(tampon._path(sig.cle))
             and not os.path.exists(tampon._path(rapport.cle)) and en_attente() == avant)
    metas = partage.metas[rapport.cle]
    verifier("rapport repris avec les memes informations d'indexation qu'a la cloture", len(metas) == 3 and metas[0] == metas[-1], metas)


def verifier_migration():
    docs = [ajouter_signature("smb"), ajouter_revue("smb")]
    r = migrer(simulation=True)
    verifier("copie vers le moteur actif, simulation : les deux types annonces, rien ecrit",
             r["a_copier"] == 2 and r["copies"] == 0 and not partage.fichiers, r)
    r = migrer()
    verifier("copie vers le moteur actif : les deux types copies et relus", r["copies"] == 2 and r["echecs"] == 0
             and all(lisible_sur(d, "webdav") for d in docs), r)
    verifier("copie : rien n'est supprime de l'ancien emplacement", all(ancien.fichiers.get(d.cle) == pdf(d.cle) for d in docs))


def verifier_empreintes():
    for libelle, preparer in (
            ("copie distante differente a la relecture", lambda d: setattr(partage, "altere", True)),
            ("tampon different de l'empreinte enregistree", lambda d: tampon.write(d.cle, b"%PDF contenu altere"))):
        for ajouter in (ajouter_signature, ajouter_revue):
            doc = ajouter()
            preparer(doc)
            contenu = tampon.read(doc.cle)
            avant = en_base(doc)
            journal.clear()
            r = synchroniser()
            nom = f"{libelle} ({doc.type.__tablename__})"
            verifier(f"{nom} : echec, tampon garde, base inchangee", r["failed"] == 1 and r["synced"] == 0
                     and tampon.read(doc.cle) == contenu and en_base(doc) == avant, r)
            sorties = " ".join(journal)
            document = f"{doc.type.__tablename__}#{doc.id}"
            verifier(f"{nom} : erreur tracee (reponse et journal), sans cle ni nom", r["errors"][0].get("document") == document
                     and "mpreinte" in r["errors"][0]["detail"] and document in sorties
                     and not any(interdit in sorties + str(r) for interdit in (NOM_FICTIF, doc.cle)), (r, sorties))
            nettoyer()


def verifier_pannes_entre_les_etapes():
    for ajouter in (ajouter_signature, ajouter_revue):
        doc = ajouter()
        table = doc.type.__tablename__

        def base_en_panne(_conn, _cur, requete, *_):
            if requete.startswith(f"UPDATE {table}"):
                raise RuntimeError("panne fictive de la base")

        event.listen(engine, "before_cursor_execute", base_en_panne)
        try:
            r = synchroniser()
        finally:
            event.remove(engine, "before_cursor_execute", base_en_panne)
        verifier(f"panne entre la copie et la base ({table}) : tampon garde, reference inchangee",
                 r["failed"] == 1 and dans_tampon(doc) and en_base(doc)[0] == doc.ref, r)

        def arret_brutal(_cle):
            raise KeyboardInterrupt   # comme un arret du processus : aucun traitement d'erreur de la reprise ne s'execute

        partage.pendant_ecriture = arret_brutal
        try:
            synchroniser()
        except KeyboardInterrupt:
            pass
        verifier(f"processus arrete juste apres la copie ({table}) : tampon garde, reference inchangee",
                 dans_tampon(doc) and en_base(doc)[0] == doc.ref)
        partage.pendant_ecriture = lambda cle: None
        tampon.en_panne = True
        r = synchroniser()
        verifier(f"panne a l'effacement du tampon ({table}) : la base designe deja la copie, lisible",
                 lisible_sur(doc, "webdav") and dans_tampon(doc) and len(r["errors"]) == 1, r)
        tampon.en_panne = False
        r = synchroniser()
        verifier(f"reprise suivante ({table}) : rien a refaire, document toujours lisible",
                 r["pending"] == 0 and lisible_sur(doc, "webdav"), r)
        nettoyer()


def verifier_reprises_simultanees():
    """Sans le verrou de depot (appel direct) : la bascule de reference suffit a ne rien perdre, meme si le verrou est perdu."""
    for moteur, distant in (("webdav", partage), ("docuware", ged)):
        filestore.ACTIVE = moteur
        for libelle, operations in (("deux synchronisations", (synchroniser, synchroniser)),
                                    ("synchronisation et copie croisees", (synchroniser, migrer)),
                                    ("deux copies", (migrer, migrer))):
            sains, orphelins, erreurs = 0, 0, []
            for _ in range(TOURS):
                docs = [ajouter_signature(), ajouter_revue(), ajouter_signature("smb"), ajouter_revue("smb")]
                rendez_vous = threading.Barrier(2)

                def attendre_l_autre(_cle):   # les deux reprises ont copie le meme document avant que l'une ecrive en base
                    try:
                        rendez_vous.wait(timeout=0.3)
                    except threading.BrokenBarrierError:
                        pass

                distant.pendant_ecriture = attendre_l_autre
                erreurs += [r for r in ensemble(*operations) if isinstance(r, Exception)]
                distant.pendant_ecriture = lambda cle: None
                synchroniser()
                migrer()
                sains += all(lisible_sur(d, moteur) for d in docs)
                attendus = {en_base(d)[0].partition(":")[2] for d in docs}
                suivis = {ref.partition(":")[2] for d in docs for ref, _ in suivis_de_purge(d.cle)}
                orphelins += len(set(distant.fichiers) - attendus - suivis)
                nettoyer()
                with Session(engine) as s:
                    s.execute(text("DELETE FROM purge_documents WHERE reference LIKE '%REVUE-ACCES%'"))
                    s.commit()
            verifier(f"{libelle} en meme temps vers {moteur}, {TOURS} tours : les 4 PDF toujours lisibles",
                     sains == TOURS and not erreurs, (sains, erreurs))
            verifier(f"{libelle} en meme temps vers {moteur} : aucune copie orpheline sans suivi", orphelins == 0, orphelins)
    filestore.ACTIVE = "webdav"


def verifier_verrou_de_depot():
    """Par les routes de l'ecran : une seule reprise a la fois, synchronisation et copie comprises."""
    admin = SimpleNamespace(username="zz_demo")

    def ecran_sync():
        with Session(engine) as s:
            return storage_admin.sync(s, admin=admin)

    def ecran_migrer(simulation=False):
        with Session(engine) as s:
            return storage_admin.migrate(dry_run=simulation, session=s, admin=admin)

    for libelle, premiere, seconde in (("copie pendant une synchronisation", ecran_sync, ecran_migrer),
                                       ("synchronisation pendant une copie", ecran_migrer, ecran_sync),
                                       ("copie pendant une copie", ecran_migrer, ecran_migrer)):
        docs = [ajouter_signature(), ajouter_revue(), ajouter_signature("smb"), ajouter_revue("smb")]
        commencee, terminer = threading.Event(), threading.Event()

        def retenir(_cle):
            commencee.set()
            terminer.wait(timeout=30)

        partage.pendant_ecriture = retenir
        fil = threading.Thread(target=premiere)
        fil.start()
        commencee.wait(timeout=30)
        try:
            seconde()
            refus = None
        except HTTPException as exc:
            refus = (exc.status_code, exc.detail)
        simulation = ecran_migrer(simulation=True)
        terminer.set()
        fil.join(timeout=60)
        partage.pendant_ecriture = lambda cle: None
        verifier(f"{libelle} : refusee (409), sans attendre", refus == (409, DEPOT_EN_COURS), refus)
        verifier(f"{libelle} : la simulation, en lecture seule, reste possible", simulation["simulation"] is True)
        ecran_sync()
        ecran_migrer()
        verifier(f"{libelle} : verrou rendu, les 4 PDF finissent sur le partage", all(lisible_sur(d, "webdav") for d in docs))
        nettoyer()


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


def verifier_quarantaine(libelle, doc):
    """La purge garde son effet habituel : un seul suivi, le PDF intact dans A_PURGER, rien sur le partage."""
    quarantaine = [r for r in suivis_de_purge(doc.cle) if r[1] == "quarantaine"]
    sur_partage = [cle for cle in partage.fichiers if doc.cle in cle]
    verifier(f"{libelle} : ligne supprimee, le PDF ne reapparait pas sur le partage", en_base(doc) is None and not sur_partage,
             (en_base(doc), sur_partage))
    with Session(engine) as s:
        refs = [d.reference_quarantaine for d in s.exec(select(PurgeDocument)).all() if doc.cle in d.reference]
    verifier(f"{libelle} : quarantaine inchangee, PDF intact dans A_PURGER",
             len(quarantaine) == 1 and refs == [f"local:A_PURGER/{doc.cle}"] and filestore.read_document(refs[0]) == pdf(doc.cle),
             (quarantaine, refs))


def verifier_purge_pendant_reprise():
    # 1. La purge passe entierement pendant la copie du premier document, et emporte aussi le suivant.
    premier, second, revue = ajouter_signature(), ajouter_signature(), ajouter_revue()

    def purger_les_deux(_cle):
        partage.pendant_ecriture = lambda cle: None
        purger(premier)
        purger(second)

    partage.pendant_ecriture = purger_les_deux
    try:
        r = synchroniser()
    except Exception as exc:  # noqa: BLE001
        r = {"interrompue": type(exc).__name__}
    verifier_quarantaine("purge pendant la copie", premier)
    with Session(engine) as s:
        traces = s.exec(select(AuditLog).where(AuditLog.action == "rgpd_document_supprime",
                                               AuditLog.target == filestore.sha256_hex(pdf(premier.cle)))).all()
    verifier("purge pendant la copie : suppression de la copie tracee par empreinte, sans cle ni nom",
             len(traces) == 1 and traces[0].actor == "systeme" and NOM_FICTIF not in str(traces[0].detail), traces)
    verifier_quarantaine("purge avant le tour du document", second)
    verifier("purge pendant la reprise : les autres documents sont quand meme repris",
             r.get("synced") == 1 and r.get("failed") == 0 and lisible_sur(revue, "webdav"), r)
    nettoyer()

    # 2. La purge a deja lu la reference quand la reprise veut la changer.
    doc = ajouter_signature()
    reprise = threading.Thread(target=synchroniser)
    moteur_origine = purge._moteur

    def lancer_la_reprise(reference):
        if not reprise.ident:
            reprise.start()
            attendre_blocage(reprise, SESSION_BLOQUEUSE[0].execute(text("SELECT pg_backend_pid()")).scalar())
        return moteur_origine(reference)

    purge._moteur = lancer_la_reprise
    try:
        purger(doc)
    finally:
        purge._moteur = moteur_origine
    reprise.join(timeout=60)
    verifier_quarantaine("reprise pendant la purge", doc)
    nettoyer()

    # 3. Verrou de depot perdu : pendant la copie, une autre reprise depose le document, puis la purge le prend en charge. La
    #    premiere reprise ne supprime pas le PDF que la quarantaine attend, et ne laisse pas celui qu'elle a remis apres coup.
    for cas, partage_en_panne in (("pas encore deplacee", True), ("deja en quarantaine", False)):
        doc = ajouter_signature()

        def reprendre_puis_purger(cle):
            partage.pendant_ecriture = lambda _: None
            synchroniser()
            partage.en_panne = partage_en_panne
            purger(doc)
            partage.en_panne = False
            partage.fichiers[cle] = pdf(doc.cle)   # l'ecriture de la premiere reprise se termine apres la purge

        partage.pendant_ecriture = reprendre_puis_purger
        synchroniser()
        with Session(engine) as s:
            purge.deplacer_en_attente(s, MARQUEUR)
        verifier(f"copie suivie par la purge, {cas} : seul reste le PDF intact en quarantaine",
                 suivis_de_purge(doc.cle) == [(f"webdav:{doc.cle}", "quarantaine")]
                 and partage.fichiers == {f"A_PURGER/{doc.cle}": pdf(doc.cle)}, (suivis_de_purge(doc.cle), list(partage.fichiers)))
        nettoyer()

    # 4. Le partage tombe apres l'ecriture, alors que la purge vient de passer : la reprise echoue, sa copie est quand meme suivie.
    doc = ajouter_signature()

    def purger_puis_tomber(_cle):
        purger(doc)
        partage.en_panne = True

    partage.pendant_ecriture = purger_puis_tomber
    r = synchroniser()
    partage.reinitialiser()
    verifier("purge pendant la copie, puis panne avant la relecture : copie suivie pour suppression",
             r["failed"] == 1 and (f"webdav:{doc.cle}", "a_deplacer") in suivis_de_purge(doc.cle), (r, suivis_de_purge(doc.cle)))
    with Session(engine) as s:
        purge.deplacer_en_attente(s, MARQUEUR)
    verifier("partage revenu : la copie quitte son emplacement d'origine", doc.cle not in partage.fichiers, list(partage.fichiers))
    nettoyer()

    # 5. La copie faite pendant la purge ne peut pas etre supprimee (refus du partage, ou GED que Kikan ne purge jamais) : elle
    #    est suivie comme les autres PDF purges.
    for moteur, distant, statut in (("webdav", partage, "a_deplacer"), ("docuware", ged, "ged_a_supprimer")):
        filestore.ACTIVE = moteur
        doc = ajouter_signature()

        def purger_puis_refuser(_cle):
            distant.pendant_ecriture = lambda cle: None
            purger(doc)
            distant.suppression_refusee = moteur == "webdav"

        distant.pendant_ecriture = purger_puis_refuser
        synchroniser()
        suivis = [s_ for s_ in suivis_de_purge(doc.cle) if s_[0].startswith(moteur + ":")]
        verifier(f"copie non supprimee sur {moteur} : suivie pour suppression ({statut}), jamais orpheline",
                 [s_[1] for s_ in suivis] == [statut], suivis_de_purge(doc.cle))
        nettoyer()
    filestore.ACTIVE = "webdav"


def verifier_audit_sync_s5():
    """Modele S5 sur PostgreSQL reel avec VERROU_CHAINE vraiment tenu : intention scellee avant depot, resultat en file."""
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

    # 1. Journal occupe avant le depot (VERROU_CHAINE tenu sur une autre connexion PG) -> 503, 0 fichier envoye, 0 ref changee.
    for moteur, distant in (("webdav", partage), ("docuware", ged)):
        filestore.ACTIVE = moteur
        doc = ajouter_signature()
        audit_attente._direct_jusqu_a = 0.0
        with engine.connect() as lock_conn:
            lock_conn.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
            try:
                with Session(engine) as s:
                    storage_admin.sync(s, admin=admin)
                statut = 200
            except JournalOccupe as exc:
                statut = exc.status_code
            lock_conn.rollback()
        ref, _ = en_base(doc)
        verifier(f"S5 PG ({moteur}) journal occupe avant depot : 503, 0 fichier envoye, ref inchangee",
                 statut == 503 and not distant.fichiers and ref == f"local:{doc.cle}" and dans_tampon(doc),
                 (statut, list(distant.fichiers), ref))
        nettoyer()
    filestore.ACTIVE = "webdav"

    # 2. Journal qui devient occupe pendant le depot (y compris DocuWare : 0 doublon) -> 200, refs justes, resultat en file.
    for moteur, distant in (("webdav", partage), ("docuware", ged)):
        filestore.ACTIVE = moteur
        audit_attente._direct_jusqu_a = 0.0
        d1, d2 = ajouter_signature(), ajouter_revue()
        avant_file = len(traces_file("stockage_sync"))
        lock_conn = engine.connect()
        verrou_pris = {"ok": False}

        def bloquer_journal(_cle):
            if not verrou_pris["ok"]:
                lock_conn.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
                verrou_pris["ok"] = True

        distant.pendant_ecriture = bloquer_journal
        try:
            with Session(engine) as s:
                r = storage_admin.sync(s, admin=admin)
        finally:
            lock_conn.rollback()
            lock_conn.close()
        apres_file = traces_file("stockage_sync")
        verifier(f"S5 PG ({moteur}) journal occupe pendant depot : 200, refs justes, 0 doublon, resultat en file",
                 r.get("synced") == 2 and r.get("failed") == 0
                 and len(distant.fichiers) == 2
                 and lisible_sur(d1, moteur) and lisible_sur(d2, moteur)
                 and len(apres_file) == avant_file + 1
                 and apres_file[-1].detail == "2 deplace(s), 0 echec(s)",
                 (r, len(distant.fichiers), [e.detail for e in apres_file]))
        nettoyer()
    filestore.ACTIVE = "webdav"

    # 3. Echec au 2e fichier sur 3 -> le 1er et le 3e restent deposes, trace "2 deplace(s), 1 echec(s)".
    audit_attente._direct_jusqu_a = 0.0
    d1, d2, d3 = ajouter_signature(), ajouter_signature(), ajouter_signature()
    avant_file = len(traces_file("stockage_sync"))
    orig_write = partage.write

    def ecrire_avec_echec_d2(key, data, meta=None):
        if key == d2.cle:
            raise filestore.StorageError("Panne simulee sur le 2e document")
        return orig_write(key, data, meta)

    partage.write = ecrire_avec_echec_d2
    try:
        with Session(engine) as s:
            r = storage_admin.sync(s, admin=admin)
    finally:
        partage.write = orig_write
    apres_file = traces_file("stockage_sync")
    ref2, _ = en_base(d2)
    verifier("S5 PG echec 2e sur 3 : 1er et 3e deposes, 2e reste local, trace '2 deplace(s), 1 echec(s)'",
             (r.get("pending"), r.get("synced"), r.get("failed")) == (3, 2, 1)
             and lisible_sur(d1, "webdav") and ref2 == f"local:{d2.cle}" and lisible_sur(d3, "webdav")
             and len(apres_file) == avant_file + 1
             and apres_file[-1].detail == "2 deplace(s), 1 echec(s)"
             and NOM_FICTIF not in str(apres_file[-1].detail),
             (r, ref2, [e.detail for e in apres_file]))
    nettoyer()

    # 4. Depot deja en cours -> 409 et aucune nouvelle trace d'intention.
    audit_attente._direct_jusqu_a = 0.0
    ajouter_signature()
    avant_intentions = len(traces_journal("stockage_sync_demande"))
    commencee, terminer = threading.Event(), threading.Event()

    def retenir(_cle):
        commencee.set()
        terminer.wait(timeout=30)

    partage.pendant_ecriture = retenir
    autre_admin = SimpleNamespace(username=f"{MARQUEUR}_autre")

    def premier_depot():
        with Session(engine) as s:
            storage_admin.sync(s, admin=autre_admin)

    fil = threading.Thread(target=premier_depot)
    fil.start()
    commencee.wait(timeout=30)
    try:
        with Session(engine) as s:
            storage_admin.sync(s, admin=admin)
        refus = None
    except HTTPException as exc:
        refus = exc.status_code
    terminer.set()
    fil.join(timeout=30)
    verifier("S5 PG depot deja en cours : 409 et aucune trace d'intention",
             refus == 409 and len(traces_journal("stockage_sync_demande")) == avant_intentions,
             (refus, len(traces_journal("stockage_sync_demande")), avant_intentions))
    with Session(engine) as s:
        s.execute(text("DELETE FROM audit_attente WHERE actor IN (:a, :b)"), {"a": acteur, "b": autre_admin.username})
        s.commit()


def main():
    logging.getLogger("kikan.filestore").addHandler(Journal())
    filestore.ACTIVE = "webdav"
    filestore._instances.update({("default", "local"): tampon, ("default", "webdav"): partage, ("default", "smb"): ancien,
                                 ("default", "docuware"): ged})
    nettoyer()
    if en_attente():
        sys.exit("Base non nettoyee (tests/cleanup_test_data.sql) : d'autres documents attendent un depot")
    try:
        for essai in (verifier_panne_puis_retour, verifier_migration, verifier_empreintes, verifier_pannes_entre_les_etapes,
                      verifier_reprises_simultanees, verifier_verrou_de_depot, verifier_purge_pendant_reprise,
                      verifier_audit_sync_s5):
            print(f"== {essai.__name__} ==")
            try:
                essai()
            except Exception as exc:  # noqa: BLE001  (les essais suivants tournent quand meme)
                verifier(f"{essai.__name__} : interrompu", False, repr(exc))
            nettoyer()
            filestore.ACTIVE = "webdav"
        verifier("le tampon n'est jamais efface avant que la base designe la copie",
                 bool(tampon.effacements) and all(tampon.effacements), tampon.effacements)
    finally:
        nettoyer()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
