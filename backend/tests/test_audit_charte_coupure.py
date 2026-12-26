# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Depot de charte : si la connexion tombe juste apres un COMMIT reussi, les fichiers actifs sont gardes (S5)."""
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app import confirmations, filestore
from app.models import Policy
from app.routers import policies as policies_router
from app.scope import GLOBAL


@pytest.fixture
def engine_memoire():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _ecrire_charte_disque(tmp_path, monkeypatch, policy_id: int) -> tuple[str, str]:
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)
    ref_pdf = f"local:chartes/{policy_id}/charte.pdf"
    ref_src = f"local:chartes/{policy_id}/origine.md"
    local.write(f"chartes/{policy_id}/charte.pdf", b"%PDF-1.4\nfictif")
    local.write(f"chartes/{policy_id}/origine.md", b"# Charte fictive")
    return ref_pdf, ref_src


def test_clic_coupure_apres_commit_reussi_garde_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Critere 1 : depot par clic, COMMIT reussi puis perte de connexion -> fichiers conserves."""
    with Session(engine_memoire) as session:
        p = Policy(version="1.0", titre="ZZ Charte", statut="active",
                   fichier_ref="local:chartes/1/charte.pdf", source_ref="local:chartes/1/origine.md")
        session.add(p)
        session.flush()
        ref_pdf, ref_src = _ecrire_charte_disque(tmp_path, monkeypatch, p.id)
        p.fichier_ref, p.source_ref = ref_pdf, ref_src
        session.add(p)
        session.commit()  # simule un COMMIT reussi juste avant la coupure

        supprimes = []
        monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref) or True)
        session.rollback()
        session.info["refs_stockees_confirmation"] = [ref_pdf, ref_src]
        confirmations._nettoyer_refs_stockees(session)

    assert supprimes == []


def test_clic_echec_avant_commit_supprime_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Critere 3 : depot par clic dont le commit echoue vraiment (base joignable) -> fichiers supprimes."""
    ref_pdf, ref_src = _ecrire_charte_disque(tmp_path, monkeypatch, 2)
    supprimes = []
    monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref) or True)
    with Session(engine_memoire) as session:
        p = Policy(version="1.0", titre="ZZ Charte", statut="active",
                   fichier_ref=ref_pdf, source_ref=ref_src)
        session.add(p)
        session.flush()
        session.rollback()
        session.info["refs_stockees_confirmation"] = [ref_pdf, ref_src]
        confirmations._nettoyer_refs_stockees(session)

    assert supprimes == [ref_pdf, ref_src]


def test_clic_relecture_base_impossible_garde_fichiers(tmp_path, monkeypatch):
    """Fail-closed : si la relecture en base echoue, les fichiers sont conserves (purge apres 24 h si orphelins)."""
    ref_pdf, ref_src = _ecrire_charte_disque(tmp_path, monkeypatch, 3)
    supprimes = []
    monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref) or True)

    def _panne_bind():
        raise OperationalError("SELECT 1", {}, Exception("base injoignable"))

    fausse_session = SimpleNamespace(
        info={"refs_stockees_confirmation": [ref_pdf, ref_src]},
        get_bind=_panne_bind,
    )
    confirmations._nettoyer_refs_stockees(fausse_session)

    assert supprimes == []


def test_ecran_coupure_apres_commit_reussi_garde_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Critere 2 : depot a l'ecran, COMMIT reussi puis perte de connexion -> fichiers conserves."""
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)
    monkeypatch.setattr(policies_router, "store_document",
                        lambda key, data: (local.write(key, data), f"local:{key}")[1])
    monkeypatch.setattr(policies_router.charte, "normalize",
                        lambda fn, raw, titre: ("markdown", b"%PDF-1.4\nfictif", 1))
    monkeypatch.setattr(policies_router.charte, "avertissement_depot", lambda pdf: None)

    supprimes = []
    monkeypatch.setattr(policies_router, "delete_document", lambda ref: supprimes.append(ref) or True)

    with Session(engine_memoire) as session:
        vrai_commit = session.commit

        def _commit_puis_coupure():
            vrai_commit()
            raise OperationalError("COMMIT", {}, Exception("connexion coupee"))

        session.commit = _commit_puis_coupure
        upload = UploadFile(filename="charte.md", file=BytesIO(b"# Charte fictive"))
        admin = SimpleNamespace(username="admin_fictif")
        scope = GLOBAL

        with pytest.raises(OperationalError):
            policies_router.upload_policy(
                file=upload, titre="ZZ Charte", entite_id=None,
                session=session, account=admin, scope=scope,
            )

    assert supprimes == []


def test_ecran_echec_stockage_supprime_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Critere 3 (ecran) : echec de stockage du second fichier -> premier fichier supprime, 503."""
    ecrits = []
    supprimes = []

    def _faux_store(key, data):
        if key.endswith("origine.md"):
            raise filestore.StorageError("stockage plein")
        ref = f"local:{key}"
        ecrits.append(ref)
        return ref

    monkeypatch.setattr(policies_router, "store_document", _faux_store)
    monkeypatch.setattr(policies_router, "delete_document", lambda ref: supprimes.append(ref) or True)
    monkeypatch.setattr(policies_router.charte, "normalize",
                        lambda fn, raw, titre: ("markdown", b"%PDF-1.4\nfictif", 1))

    with Session(engine_memoire) as session:
        upload = UploadFile(filename="charte.md", file=BytesIO(b"# Charte fictive"))
        admin = SimpleNamespace(username="admin_fictif")
        scope = GLOBAL

        with pytest.raises(HTTPException) as exc:
            policies_router.upload_policy(
                file=upload, titre="ZZ Charte", entite_id=None,
                session=session, account=admin, scope=scope,
            )

    assert exc.value.status_code == 503
    assert supprimes == ecrits and len(supprimes) == 1


def test_clic_perte_connexion_pendant_commit_garde_fichiers_sans_relire(engine_memoire, tmp_path, monkeypatch):
    """Point 1 (clic) : connection_invalidated=True alors que la ligne n'est pas encore visible -> fichiers gardes sans relecture."""
    ref_pdf, ref_src = _ecrire_charte_disque(tmp_path, monkeypatch, 10)
    supprimes = []
    relectures = []
    monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref) or True)
    monkeypatch.setattr(filestore, "refs_charte_en_base",
                        lambda _s, _r: relectures.append(1) or set())
    monkeypatch.setattr(confirmations, "_executer",
                        lambda s, *_a: (s.info["refs_stockees_confirmation"].extend([ref_pdf, ref_src]),
                                        {"resultat": "cree", "id": 10})[1])
    monkeypatch.setattr(confirmations, "_traces_du_clic", lambda *_a: [])
    monkeypatch.setattr(confirmations, "sceller", lambda *_a, **_k: None)
    monkeypatch.setattr(confirmations, "_effacer", lambda _c: None)

    conf = SimpleNamespace(operation="chartes.deposer", statut="en_attente", resultat=None, reference=None,
                           effet_detail=None, id="zz-c1", empreinte="a" * 64)
    token = SimpleNamespace(nom="zz")
    admin = SimpleNamespace(username="admin_fictif")

    with Session(engine_memoire) as session:
        session.info["refs_stockees_confirmation"] = []
        session.add = lambda _obj: None

        def _commit_perdu():
            raise OperationalError("COMMIT", {}, Exception("connexion perdue"), connection_invalidated=True)

        session.commit = _commit_perdu
        with pytest.raises(OperationalError):
            confirmations._executer_et_valider(session, conf, token, admin, {}, None)

    assert supprimes == [] and relectures == []


def test_ecran_perte_connexion_pendant_commit_garde_fichiers_sans_relire(engine_memoire, tmp_path, monkeypatch):
    """Point 1 (ecran) : connection_invalidated=True alors que la ligne n'est pas encore visible -> fichiers gardes sans relecture."""
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)
    monkeypatch.setattr(policies_router, "store_document",
                        lambda key, data: (local.write(key, data), f"local:{key}")[1])
    monkeypatch.setattr(policies_router.charte, "normalize",
                        lambda fn, raw, titre: ("markdown", b"%PDF-1.4\nfictif", 1))
    monkeypatch.setattr(policies_router.charte, "avertissement_depot", lambda pdf: None)

    supprimes = []
    relectures = []
    monkeypatch.setattr(policies_router, "delete_document", lambda ref: supprimes.append(ref) or True)
    monkeypatch.setattr(policies_router, "refs_charte_en_base",
                        lambda _s, _r: relectures.append(1) or set())

    with Session(engine_memoire) as session:
        def _commit_perdu():
            raise OperationalError("COMMIT", {}, Exception("connexion perdue"), connection_invalidated=True)

        session.commit = _commit_perdu
        upload = UploadFile(filename="charte.md", file=BytesIO(b"# Charte fictive"))
        admin = SimpleNamespace(username="admin_fictif")

        with pytest.raises(OperationalError):
            policies_router.upload_policy(
                file=upload, titre="ZZ Charte Perdue", entite_id=None,
                session=session, account=admin, scope=GLOBAL,
            )

    assert supprimes == [] and relectures == []


def test_ecran_echec_validation_base_joignable_efface_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Point 1 (ecran, cas contraire) : connection_invalidated=False, base joignable -> fichiers effaces."""
    local = filestore.LocalBackend(root=str(tmp_path))
    monkeypatch.setattr(filestore, "ACTIVE", "local")
    monkeypatch.setattr(filestore, "LOCAL_ROOT", str(tmp_path))
    monkeypatch.setattr(filestore, "get_backend", lambda name, profile="default": local)
    ecrits = []
    supprimes = []
    monkeypatch.setattr(policies_router, "store_document",
                        lambda key, data: (ecrits.append(f"local:{key}"), local.write(key, data), f"local:{key}")[2])
    monkeypatch.setattr(policies_router, "delete_document", lambda ref: supprimes.append(ref) or True)
    monkeypatch.setattr(policies_router.charte, "normalize",
                        lambda fn, raw, titre: ("markdown", b"%PDF-1.4\nfictif", 1))

    with Session(engine_memoire) as session:
        def _commit_refuse():
            raise OperationalError("COMMIT", {}, Exception("echec validation"), connection_invalidated=False)

        session.commit = _commit_refuse
        upload = UploadFile(filename="charte.md", file=BytesIO(b"# Charte fictive"))
        admin = SimpleNamespace(username="admin_fictif")

        with pytest.raises(OperationalError):
            policies_router.upload_policy(
                file=upload, titre="ZZ Charte Refusee", entite_id=None,
                session=session, account=admin, scope=GLOBAL,
            )

    assert supprimes == ecrits and len(supprimes) == 2


def test_clic_echec_validation_base_joignable_efface_fichiers(engine_memoire, tmp_path, monkeypatch):
    """Point 1 (clic, cas contraire) : connection_invalidated=False, base joignable -> fichiers effaces."""
    ref_pdf, ref_src = _ecrire_charte_disque(tmp_path, monkeypatch, 11)
    supprimes = []
    monkeypatch.setattr(confirmations, "delete_document", lambda ref: supprimes.append(ref) or True)
    monkeypatch.setattr(confirmations, "_executer",
                        lambda s, *_a: (s.info["refs_stockees_confirmation"].extend([ref_pdf, ref_src]),
                                        {"resultat": "cree", "id": 11})[1])
    monkeypatch.setattr(confirmations, "_traces_du_clic", lambda *_a: [])
    monkeypatch.setattr(confirmations, "sceller", lambda *_a, **_k: None)
    monkeypatch.setattr(confirmations, "_effacer", lambda _c: None)

    conf = SimpleNamespace(operation="chartes.deposer", statut="en_attente", resultat=None, reference=None,
                           effet_detail=None, id="zz-c2", empreinte="b" * 64)
    token = SimpleNamespace(nom="zz")
    admin = SimpleNamespace(username="admin_fictif")

    with Session(engine_memoire) as session:
        session.info["refs_stockees_confirmation"] = []
        session.add = lambda _obj: None

        def _commit_refuse():
            raise OperationalError("COMMIT", {}, Exception("echec validation"), connection_invalidated=False)

        session.commit = _commit_refuse
        with pytest.raises(OperationalError):
            confirmations._executer_et_valider(session, conf, token, admin, {}, None)

    assert supprimes == [ref_pdf, ref_src]
