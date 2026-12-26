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

"""Audit transactionnel des synchronisations du stockage (POST /storage/sync et POST /storage/pieces-jointes/sync)."""
from contextlib import contextmanager
from datetime import datetime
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
    Account, Assignment, Attachment, AuditLog, RevueAcces, Role, Signature, Ticket, User,
)
from app.routers import storage_admin  # noqa: E402

NOM_FICTIF = "ZZSYNCNOMFICTIF"
CLE_SIG = f"2026/2026_12_26_REMISE_{NOM_FICTIF}_001.pdf"
CLE_REVUE = "2026/2026_12_26_REVUE-ACCES_42.pdf"
CLE_PJ = f"pieces-jointes/2026/zz_pj_{NOM_FICTIF}.txt"
CLE_PJ_KO = f"pieces-jointes/2026/zz_pj_ko_{NOM_FICTIF}.txt"


class FauxDistant:
    def __init__(self):
        self.fichiers = {}

    def write(self, key, data, meta=None):
        self.fichiers[key] = data
        return key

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
    monkeypatch.setattr(siem, "recharger", lambda *_a, **_k: None)
    monkeypatch.setattr(audit_attente, "_direct_jusqu_a", 0.0)
    monkeypatch.setattr(filestore, "ACTIVE", "webdav")
    monkeypatch.setenv("KIKAN_ATTACHMENTS_BACKEND", "webdav")
    monkeypatch.setattr(
        filestore, "get_backend",
        lambda name, profile="default": tampon if name == "local" else distant,
    )

    @contextmanager
    def verrou_ok():
        yield True

    monkeypatch.setattr(storage_admin, "depot_unique", verrou_ok)
    with Session(moteur) as s:
        audit_chaine.ecrire_entree(s, "systeme", "audit_chaine_activee", activation=True)
        s.commit()
        yield SimpleNamespace(session=s, engine=moteur, tampon=tampon, distant=distant)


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


def _traces_action(session, action):
    return session.exec(select(AuditLog).where(AuditLog.action == action)).all()


def test_sync_ecrit_une_trace_scellee_avec_compteurs_sans_nom_ni_fichier(env_sync):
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

    traces = _traces_action(env_sync.session, "stockage_sync")
    assert len(traces) == 1
    assert traces[0].actor == "zz-info"
    assert traces[0].detail == "3 deplace(s), 0 echec(s)"
    texte = f"{traces[0].target or ''} {traces[0].detail or ''}"
    for interdit in (NOM_FICTIF, CLE_SIG, CLE_REVUE, CLE_PJ, ".pdf", ".txt"):
        assert interdit not in texte


def test_sync_pieces_jointes_ecrit_une_trace_avec_deplaces_et_echecs(env_sync):
    _, _, pj, ticket = _ajouter_documents(env_sync)
    pj_ko = Attachment(
        entity_type="ticket",
        entity_id=ticket.id,
        display_name=f"absent_{NOM_FICTIF}.txt",
        mime_type="text/plain",
        size_bytes=12,
        sha256="0" * 64,
        storage_ref=f"local:{CLE_PJ_KO}",
    )
    env_sync.session.add(pj_ko)
    env_sync.session.commit()
    admin = SimpleNamespace(username="zz-info")

    r = storage_admin.sync_attachments(env_sync.session, admin=admin)

    assert (r["pending"], r["synced"], r["failed"]) == (2, 1, 1)
    env_sync.session.expire_all()
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"webdav:{CLE_PJ}"
    assert env_sync.session.get(Attachment, pj_ko.id).storage_ref == f"local:{CLE_PJ_KO}"

    traces = _traces_action(env_sync.session, "stockage_pj_sync")
    assert len(traces) == 1
    assert traces[0].actor == "zz-info"
    assert traces[0].detail == "1 deplace(s), 1 echec(s)"
    texte = f"{traces[0].target or ''} {traces[0].detail or ''}"
    for interdit in (NOM_FICTIF, CLE_PJ, CLE_PJ_KO, ".txt"):
        assert interdit not in texte


def test_sync_rien_a_synchroniser_ne_cree_aucune_trace(env_sync):
    admin = SimpleNamespace(username="zz-info")
    r_doc = storage_admin.sync(env_sync.session, admin=admin)
    r_pj = storage_admin.sync_attachments(env_sync.session, admin=admin)

    assert (r_doc["pending"], r_doc["synced"], r_doc["failed"]) == (0, 0, 0)
    assert (r_pj["pending"], r_pj["synced"], r_pj["failed"]) == (0, 0, 0)
    assert _traces_action(env_sync.session, "stockage_sync") == []
    assert _traces_action(env_sync.session, "stockage_pj_sync") == []


def test_sync_journal_occupe_annule_references_et_garde_tampon_local(env_sync, monkeypatch):
    sig, revue, pj, _ = _ajouter_documents(env_sync)

    def refuser(*_a, **_k):
        raise OperationalError("zz", {}, VerrouRefuse())

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    admin = SimpleNamespace(username="zz-info")

    with pytest.raises(audit.JournalOccupe) as exc_info:
        storage_admin.sync(env_sync.session, admin=admin)
    assert exc_info.value.status_code == 503

    env_sync.session.expire_all()
    assert env_sync.session.get(Signature, sig.id).ged_reference == f"local:{CLE_SIG}"
    assert env_sync.session.get(RevueAcces, revue.id).rapport_ref == f"local:{CLE_REVUE}"
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"local:{CLE_PJ}"
    assert os.path.exists(env_sync.tampon._path(CLE_SIG))
    assert os.path.exists(env_sync.tampon._path(CLE_REVUE))
    assert os.path.exists(env_sync.tampon._path(CLE_PJ))
    assert _traces_action(env_sync.session, "stockage_sync") == []


def test_sync_pj_journal_occupe_annule_references_et_garde_tampon_local(env_sync, monkeypatch):
    _, _, pj, _ = _ajouter_documents(env_sync)

    def refuser(*_a, **_k):
        raise OperationalError("zz", {}, VerrouRefuse())

    monkeypatch.setattr(audit, "ecrire_dans_session", refuser)
    admin = SimpleNamespace(username="zz-info")

    with pytest.raises(audit.JournalOccupe) as exc_info:
        storage_admin.sync_attachments(env_sync.session, admin=admin)
    assert exc_info.value.status_code == 503

    env_sync.session.expire_all()
    assert env_sync.session.get(Attachment, pj.id).storage_ref == f"local:{CLE_PJ}"
    assert os.path.exists(env_sync.tampon._path(CLE_PJ))
    assert _traces_action(env_sync.session, "stockage_pj_sync") == []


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
    assert _traces_action(env_sync.session, "stockage_sync") == []
    assert _traces_action(env_sync.session, "stockage_pj_sync") == []
