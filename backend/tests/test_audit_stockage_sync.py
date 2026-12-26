# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Audit S5 (intention scellee avant depot, resultat en file) des synchronisations du stockage."""
from contextlib import contextmanager
from datetime import datetime
import itertools
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import audit, audit_attente, audit_chaine, auth, filestore, siem  # noqa: E402
from app.models import (  # noqa: E402
    Account, Assignment, Attachment, AuditAttente, AuditLog, RevueAcces, Role, Signature, Ticket, User,
)
from app.routers import storage_admin  # noqa: E402

NOM_FICTIF = "ZZSYNCNOMFICTIF"
CLE_SIG = f"2026/2026_12_26_REMISE_{NOM_FICTIF}_001.pdf"
CLE_REVUE = "2026/2026_12_26_REVUE-ACCES_42.pdf"
CLE_PJ = f"pieces-jointes/2026/zz_pj_{NOM_FICTIF}.txt"
CLE_PJ_2 = f"pieces-jointes/2026/zz_pj_2_{NOM_FICTIF}.txt"
CLE_PJ_3 = f"pieces-jointes/2026/zz_pj_3_{NOM_FICTIF}.txt"


class FauxDistant:
    def __init__(self, *, identifiants: bool = False):
        self.fichiers = {}
        self.ecritures = []
        self.identifiants = itertools.count(1) if identifiants else None
        self.pendant_ecriture = lambda _cle: None
        self.echouer_sur = set()

    def write(self, key, data, meta=None):
        if key in self.echouer_sur:
            raise filestore.StorageError("Echec simule sur ce document")
        cle = f"{next(self.identifiants)}/{key}" if self.identifiants else key
        self.fichiers[cle] = data
        self.ecritures.append(cle)
        self.pendant_ecriture(cle)
        return cle

    def read(self, key):
        if key not in self.fichiers:
            raise filestore.StorageError("Document introuvable")
        return self.fichiers[key]

    def delete(self, key):
        self.fichiers.pop(key, None)


class VerrouRefuse(Exception):
    pgcode = audit_attente.VERROU_REFUSE


@pytest.fixture
def env_sync(tmp_path, monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    tampon = filestore.LocalBackend(str(tmp_path / "local"))
    distant = FauxDistant()
    ged = FauxDistant(identifiants=True)
    monkeypatch.setattr(siem, "recharger", lambda *_a, **_k: None)
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", 0.0)
    monkeypatch.setattr(filestore, "ACTIVE", "webdav")
    monkeypatch.setenv("KIKAN_ATTACHMENTS_BACKEND", "webdav")
    monkeypatch.setattr(
        filestore, "get_backend",
        lambda name, profile="default": tampon if name == "local" else (ged if name == "docuware" else distant),
    )

    @contextmanager
    def verrou_ok():
        yield True

    monkeypatch.setattr(storage_admin, "depot_unique", verrou_ok)
    with Session(moteur) as s:
        audit_chaine.ecrire_entree(s, "systeme", "audit_chaine_activee", activation=True)
        s.commit()
        yield SimpleNamespace(session=s, engine=moteur, tampon=tampon, distant=distant, ged=ged)


def _ajouter_documents(env):
    s, tampon = env.session, env.tampon
    pdf_sig = b"%PDF-1.4 signature fictive"
    pdf_revue = b"%PDF-1.4 revue fictive"
    txt_pj = b"piece jointe fictive"
    tampon.write(CLE_SIG, pdf_sig)
    tampon.write(CLE_REVUE, pdf_revue)
    tampon.write(CLE_PJ, txt_pj)

    salarie = User(matricule="ZZ-TEST-SYNC-1", nom=NOM_FICTIF, prenom="Test", email="zz.sync@exemple.test")
    s.add(salarie)
    s.flush()
    remise = Assignment(user_id=salarie.id, cree_par="zz-info")
    s.add(remise)
    s.flush()
    sig = Signature(
        assignment_id=remise.id,
        ged_reference=f"local:{CLE_SIG}",
        empreinte_doc=filestore.sha256_hex(pdf_sig),
        horodatage=datetime(2026, 12, 26, 10, 0, 0),
    )
    revue = RevueAcces(
        titre="ZZ-TEST revue",
        rapport_ref=f"local:{CLE_REVUE}",
        rapport_empreinte=filestore.sha256_hex(pdf_revue),
        cloture_le=datetime(2026, 12, 26, 10, 0, 0),
    )
    ticket = Ticket(reference="ZZ-SYNC-1", nature_code="autre", titre="ZZ ticket")
    s.add(ticket)
    s.flush()
    pj = Attachment(
        entity_type="ticket",
        entity_id=ticket.id,
        display_name=f"{NOM_FICTIF}.txt",
        mime_type="text/plain",
        size_bytes=len(txt_pj),
        sha256=filestore.sha256_hex(txt_pj),
        storage_ref=f"local:{CLE_PJ}",
    )
    s.add_all([sig, revue, pj])
    s.commit()
    return sig, revue, pj, ticket


def _ajouter_trois_pj(env):
    s, tampon = env.session, env.tampon
    ticket = Ticket(reference="ZZ-SYNC-PJ3", nature_code="autre", titre="ZZ ticket 3 pj")
    s.add(ticket)
    s.flush()
    pjs = []
    for idx, cle in enumerate((CLE_PJ, CLE_PJ_2, CLE_PJ_3), start=1):
        contenu = f"piece jointe fictive {idx}".encode()
        tampon.write(cle, contenu)
        pj = Attachment(
            entity_type="ticket",
            entity_id=ticket.id,
            display_name=f"{NOM_FICTIF}_{idx}.txt",
            mime_type="text/plain",
            size_bytes=len(contenu),
            sha256=filestore.sha256_hex(contenu),
            storage_ref=f"local:{cle}",
        )
        s.add(pj)
        pjs.append(pj)
    s.commit()
    return pjs


def _traces_journal(session, action):
    return session.exec(select(AuditLog).where(AuditLog.action == action)).all()


def _traces_file(session, action):
    return session.exec(select(AuditAttente).where(AuditAttente.action == action)).all()


def _verifier_sans_fuite(entree, interdits):
    texte = f"{entree.target or ''} {entree.detail or ''}"
    for interdit in interdits:
        assert interdit not in texte


def test_sync_scelle_intention_puis_resultat_en_file_sans_nom_ni_fichier(env_sync):
    sig, revue, pj, _ = _ajouter_documents(env_sync)
    admin = SimpleNamespace(username="zz-info")

    r = storage_admin.sync(env_sync.session, admin=admin)

    assert (r["pending"], r["synced"], r["failed"]) == (3, 3, 0)
    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference == f"webdav:{CLE_SIG}"
    assert env_sync.session.get(RevueAcces, revue.id).rapport_ref == f"webdav:{CLE_REVUE}"
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"webdav:{CLE_PJ}"
    assert not os.path.exists(env_sync.tampon._path(CLE_SIG))
    assert not os.path.exists(env_sync.tampon._path(CLE_PJ))

    intentions = _traces_journal(env_sync.session, "stockage_sync_demande")
    assert len(intentions) == 1
    assert intentions[0].actor == "zz-info"
    assert intentions[0].detail == "3 fichier(s) en attente"
    _verifier_sans_fuite(intentions[0], (NOM_FICTIF, CLE_SIG, CLE_REVUE, CLE_PJ, ".pdf", ".txt"))

    resultats = _traces_file(env_sync.session, "stockage_sync")
    assert len(resultats) == 1
    assert resultats[0].actor == "zz-info"
    assert resultats[0].detail == "3 deplace(s), 0 echec(s)"
    _verifier_sans_fuite(resultats[0], (NOM_FICTIF, CLE_SIG, CLE_REVUE, CLE_PJ, ".pdf", ".txt"))


def test_sync_rien_a_synchroniser_ne_cree_aucune_trace(env_sync):
    admin = SimpleNamespace(username="zz-info")
    r_doc = storage_admin.sync(env_sync.session, admin=admin)
    r_pj = storage_admin.sync_attachments(env_sync.session, admin=admin)

    assert (r_doc["pending"], r_doc["synced"], r_doc["failed"]) == (0, 0, 0)
    assert (r_pj["pending"], r_pj["synced"], r_pj["failed"]) == (0, 0, 0)
    for action in ("stockage_sync_demande", "stockage_sync", "stockage_pj_sync_demande", "stockage_pj_sync"):
        assert _traces_journal(env_sync.session, action) == []
        assert _traces_file(env_sync.session, action) == []


def test_critere1_journal_occupe_avant_depot_503_zero_fichier_envoye(env_sync, monkeypatch):
    sig, revue, pj, _ = _ajouter_documents(env_sync)

    def refuser(*_a, **_k):
        raise OperationalError("zz", {}, VerrouRefuse())

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    admin = SimpleNamespace(username="zz-info")

    with pytest.raises(audit.JournalOccupe) as exc_info:
        storage_admin.sync(env_sync.session, admin=admin)
    assert exc_info.value.status_code == 503

    assert env_sync.distant.ecritures == []
    assert env_sync.distant.fichiers == {}
    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference == f"local:{CLE_SIG}"
    assert env_sync.session.get(RevueAcces, revue.id).rapport_ref == f"local:{CLE_REVUE}"
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"local:{CLE_PJ}"
    assert os.path.exists(env_sync.tampon._path(CLE_SIG))
    assert os.path.exists(env_sync.tampon._path(CLE_PJ))
    assert _traces_journal(env_sync.session, "stockage_sync_demande") == []
    assert _traces_file(env_sync.session, "stockage_sync") == []


def test_critere1_pj_journal_occupe_avant_depot_503_zero_fichier_envoye(env_sync, monkeypatch):
    _, _, pj, _ = _ajouter_documents(env_sync)

    def refuser(*_a, **_k):
        raise OperationalError("zz", {}, VerrouRefuse())

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    admin = SimpleNamespace(username="zz-info")

    with pytest.raises(audit.JournalOccupe) as exc_info:
        storage_admin.sync_attachments(env_sync.session, admin=admin)
    assert exc_info.value.status_code == 503

    assert env_sync.distant.ecritures == []
    env_sync.session.expire_all()
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"local:{CLE_PJ}"
    assert os.path.exists(env_sync.tampon._path(CLE_PJ))
    assert _traces_journal(env_sync.session, "stockage_pj_sync_demande") == []
    assert _traces_file(env_sync.session, "stockage_pj_sync") == []


def test_critere2_journal_occupe_pendant_depot_repond_200_et_trace_en_file(env_sync, monkeypatch):
    sig, revue, pj, _ = _ajouter_documents(env_sync)
    ecrire_orig = audit.ecrire_dans_session
    journal_bloque = {"actif": False}

    def ecrire_conditionnel(*a, **k):
        if journal_bloque["actif"]:
            raise OperationalError("zz", {}, VerrouRefuse())
        return ecrire_orig(*a, **k)

    monkeypatch.setattr(audit, "ecrire_dans_session", ecrire_conditionnel)
    env_sync.distant.pendant_ecriture = lambda _cle: journal_bloque.__setitem__("actif", True)
    admin = SimpleNamespace(username="zz-info")

    r = storage_admin.sync(env_sync.session, admin=admin)

    assert (r["pending"], r["synced"], r["failed"]) == (3, 3, 0)
    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference == f"webdav:{CLE_SIG}"
    assert env_sync.session.get(RevueAcces, revue.id).rapport_ref == f"webdav:{CLE_REVUE}"
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"webdav:{CLE_PJ}"
    assert len(_traces_journal(env_sync.session, "stockage_sync_demande")) == 1
    resultats = _traces_file(env_sync.session, "stockage_sync")
    assert len(resultats) == 1
    assert resultats[0].detail == "3 deplace(s), 0 echec(s)"


def test_critere3_docuware_aucun_doublon_avant_ni_pendant_journal_occupe(env_sync, monkeypatch):
    monkeypatch.setattr(filestore, "ACTIVE", "docuware")
    monkeypatch.setenv("KIKAN_ATTACHMENTS_BACKEND", "local")
    sig, revue, _, _ = _ajouter_documents(env_sync)
    ecrire_orig = audit.ecrire_dans_session
    journal_bloque = {"actif": True}

    def ecrire_conditionnel(*a, **k):
        if journal_bloque["actif"]:
            raise OperationalError("zz", {}, VerrouRefuse())
        return ecrire_orig(*a, **k)

    monkeypatch.setattr(audit, "ecrire_dans_session", ecrire_conditionnel)
    admin = SimpleNamespace(username="zz-info")

    # Cas 1 : journal occupe avant depot -> 503, 0 ecriture sur DocuWare.
    with pytest.raises(audit.JournalOccupe):
        storage_admin.sync(env_sync.session, admin=admin)
    assert env_sync.ged.ecritures == []
    assert env_sync.ged.fichiers == {}

    # Cas 2 : journal libre pour l'intention puis occupe pendant le depot -> 1 seule ecriture par document, 0 doublon.
    journal_bloque["actif"] = False
    env_sync.ged.pendant_ecriture = lambda _cle: journal_bloque.__setitem__("actif", True)
    r = storage_admin.sync(env_sync.session, admin=admin)

    assert (r["pending"], r["synced"], r["failed"]) == (2, 2, 0)
    assert len(env_sync.ged.ecritures) == 2
    assert len(env_sync.ged.fichiers) == 2
    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference.startswith("docuware:")
    assert env_sync.session.get(RevueAcces, revue.id).rapport_ref.startswith("docuware:")
    assert len(_traces_file(env_sync.session, "stockage_sync")) == 1


def test_critere4_echec_2e_sur_3_garde_1er_et_3e_et_trace_2_deplaces_1_echec(env_sync):
    pjs = _ajouter_trois_pj(env_sync)
    env_sync.distant.echouer_sur.add(CLE_PJ_2)
    admin = SimpleNamespace(username="zz-info")

    r = storage_admin.sync_attachments(env_sync.session, admin=admin)

    assert (r["pending"], r["synced"], r["failed"]) == (3, 2, 1)
    env_sync.session.expire_all()
    assert env_sync.session.get(Attachment, pjs[0].id).storage_ref == f"webdav:{CLE_PJ}"
    assert env_sync.session.get(Attachment, pjs[1].id).storage_ref == f"local:{CLE_PJ_2}"
    assert env_sync.session.get(Attachment, pjs[2].id).storage_ref == f"webdav:{CLE_PJ_3}"
    assert not os.path.exists(env_sync.tampon._path(CLE_PJ))
    assert os.path.exists(env_sync.tampon._path(CLE_PJ_2))
    assert not os.path.exists(env_sync.tampon._path(CLE_PJ_3))

    intentions = _traces_journal(env_sync.session, "stockage_pj_sync_demande")
    assert len(intentions) == 1
    assert intentions[0].detail == "3 fichier(s) en attente"

    resultats = _traces_file(env_sync.session, "stockage_pj_sync")
    assert len(resultats) == 1
    assert resultats[0].actor == "zz-info"
    assert resultats[0].detail == "2 deplace(s), 1 echec(s)"
    _verifier_sans_fuite(resultats[0], (NOM_FICTIF, CLE_PJ, CLE_PJ_2, CLE_PJ_3, ".txt"))


def test_critere5_depot_deja_en_cours_409_aucune_trace_intention(env_sync, monkeypatch):
    _ajouter_documents(env_sync)

    @contextmanager
    def verrou_pris():
        yield False

    monkeypatch.setattr(storage_admin, "depot_unique", verrou_pris)
    admin = SimpleNamespace(username="zz-info")

    for route in (storage_admin.sync, storage_admin.sync_attachments):
        with pytest.raises(HTTPException) as exc_info:
            route(env_sync.session, admin=admin)
        assert exc_info.value.status_code == 409

    assert env_sync.distant.ecritures == []
    for action in ("stockage_sync_demande", "stockage_sync", "stockage_pj_sync_demande", "stockage_pj_sync"):
        assert _traces_journal(env_sync.session, action) == []
        assert _traces_file(env_sync.session, action) == []


@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.demandeur])
def test_sync_refuse_comptes_sans_droit_sans_ecriture_ni_trace(env_sync, role):
    sig, _, pj, _ = _ajouter_documents(env_sync)
    garde = storage_admin.router.dependencies[0].dependency
    compte = Account(username=f"zz-{role.value}", role=role, actif=True, hashed_password="x")

    with pytest.raises(HTTPException) as exc_info:
        garde(account=compte)
    assert exc_info.value.status_code == 403
    if role == Role.demandeur:
        assert "/storage/sync" not in auth.ALLOWED_FOR_DEMANDEUR
        assert "/storage/pieces-jointes/sync" not in auth.ALLOWED_FOR_DEMANDEUR

    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference == f"local:{CLE_SIG}"
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"local:{CLE_PJ}"
    for action in ("stockage_sync_demande", "stockage_sync", "stockage_pj_sync_demande", "stockage_pj_sync"):
        assert _traces_journal(env_sync.session, action) == []
        assert _traces_file(env_sync.session, action) == []
