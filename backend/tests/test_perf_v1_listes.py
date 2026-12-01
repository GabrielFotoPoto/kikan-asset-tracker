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

"""Tests unitaires : pagination SQL de /v1/revues/acces et /v1/rgpd/documents, et agregats SQL de stockage."""
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from app import attachments as att_svc, filestore, revue_acces
from app.models import (Account, AccountScope, ApiToken, ApiTokenScope, Application, Attachment, Entite, PurgeDocument,
                        Role, Signature, User, UserApplication)
from app.routers import auth as auth_router, integrations as integrations_router, revues as revues_router, rgpd as rgpd_router, storage_admin
from app.scope import GLOBAL, Scope


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


@contextmanager
def capturer_sql(eng):
    requetes = []

    def avant(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(" ".join(statement.split()))

    event.listen(eng, "before_cursor_execute", avant)
    try:
        yield requetes
    finally:
        event.remove(eng, "before_cursor_execute", avant)


def _reference_stockage_python(session: Session) -> tuple[dict[str, int], int, int, dict[str, int], int, int, int]:
    per_backend = Counter()
    pending = 0
    unreadable = 0
    for sig in session.exec(select(Signature)).all():
        if not sig.ged_reference:
            continue
        try:
            per_backend[filestore.parse_reference(sig.ged_reference)[0]] += 1
        except filestore.StorageError:
            unreadable += 1
        if filestore.is_pending(sig.ged_reference):
            pending += 1
    pj_per_backend = Counter()
    pj_pending = 0
    pj_total = 0
    pj_volume = 0
    for att in session.exec(select(Attachment)).all():
        pj_total += 1
        pj_volume += att.size_bytes or 0
        try:
            pj_per_backend[filestore.parse_reference(att.storage_ref)[0]] += 1
        except filestore.StorageError:
            pass
        if filestore.is_attachment_pending(att.storage_ref):
            pj_pending += 1
    return dict(per_backend), pending, unreadable, dict(pj_per_backend), pj_total, pj_pending, pj_volume


def test_acces_pagine_deterministe_homonymes_et_perimetre(engine_memoire):
    with Session(engine_memoire) as session:
        e1 = Entite(code="E1", nom="Entite Une")
        e2 = Entite(code="E2", nom="Entite Deux")
        app_a = Application(nom="App Alpha")
        app_b = Application(nom="App Beta")
        session.add_all([e1, e2, app_a, app_b])
        session.flush()

        # Homonymes stricts (meme nom, prenom, application) : l'ordre doit rester deterministe par UserApplication.id.
        users = [
            User(nom="Dupont", prenom="Jean", matricule=f"M{i:03d}", entite_id=e1.id, service="IT")
            for i in range(5)
        ] + [
            User(nom="Martin", prenom="Claire", matricule="M900", entite_id=e2.id, service="RH"),
            User(nom="Sans", prenom="Entite", matricule="M901", entite_id=None, service="Ext"),
        ]
        session.add_all(users)
        session.flush()

        for u in users:
            session.add(UserApplication(user_id=u.id, application_id=app_a.id, acces=True, attribue_par="admin"))
            session.add(UserApplication(user_id=u.id, application_id=app_b.id, acces=False, attribue_par="admin"))
        session.commit()

        complet = revue_acces.acces(session, GLOBAL)
        assert len(complet) == 14

        with capturer_sql(engine_memoire) as requetes:
            cumules = []
            for off in range(0, 14, 3):
                total, page = revue_acces.acces_pagine(session, GLOBAL, limit=3, offset=off)
                assert total == 14
                cumules.extend(page)
            assert cumules == complet
        # 5 pages x 2 requetes (COUNT + LIMIT/OFFSET) = 10 requetes SQL.
        assert len(requetes) == 10

        # Compatibilite ecran sans pagination : une seule requete SQL grace au outerjoin Entite.
        with capturer_sql(engine_memoire) as req_ui:
            total_ui, lignes_ui = revues_router.lire_acces(session, GLOBAL, "informatique", None, None)
        assert total_ui == 14 and lignes_ui == complet
        assert len(req_ui) == 1

        # Minimisation du role lecture conservee sur une page.
        total_lec, page_lec = revues_router.lire_acces(session, GLOBAL, "lecture", None, app_a.id, limit=2, offset=1)
        assert total_lec == 7 and len(page_lec) == 2
        assert all("service" not in r for r in page_lec)

        # Perimetre restreint + 404 sur entite hors perimetre.
        scope_e1 = Scope(False, {e1.id})
        total_e1, page_e1 = revues_router.lire_acces(session, scope_e1, "rh", None, None, limit=4, offset=2)
        assert total_e1 == 10 and len(page_e1) == 4
        assert all(r["entite"] == "Entite Une" and r["service"] == "IT" for r in page_e1)
        with pytest.raises(HTTPException) as exc:
            revues_router.lire_acces(session, scope_e1, "rh", e2.id, None, limit=10, offset=0)
        assert exc.value.status_code == 404


def test_rgpd_documents_pagination_sql_et_compat_ecran(engine_memoire):
    with Session(engine_memoire) as session:
        docs = [
            PurgeDocument(
                reference=f"local:2025/DOC_{i:03d}.pdf",
                moteur="local" if i % 2 == 0 else "sharepoint",
                statut="quarantaine" if i % 2 == 0 else "ged_a_supprimer",
                empreinte=f"{i:064x}",
                echeance=date(2025, 1, 1 + (i // 3)),
            )
            for i in range(9)
        ]
        session.add_all(docs)
        session.commit()

        vue_complete = rgpd_router.lister_documents(session)
        assert vue_complete["total"] == 9
        assert len(vue_complete["documents"]) == 9

        # L'ecran garde exactement les deux cles historiques et toute la liste.
        ecran = rgpd_router.documents(session)
        assert set(ecran) == {"aujourdhui", "documents"}
        assert len(ecran["documents"]) == 9

        with capturer_sql(engine_memoire) as requetes:
            reconstruit = []
            for off in (0, 4, 8):
                page = rgpd_router.lister_documents(session, limit=4, offset=off)
                assert page["total"] == 9
                reconstruit.extend(page["documents"])
        assert reconstruit == vue_complete["documents"]
        assert len(requetes) == 6
        assert all("LIMIT" in q and "OFFSET" in q or "count(" in q.lower() for q in requetes)


@pytest.mark.parametrize("active,att_raw,local_root", [
    ("local", "inherit", "/archive"),
    ("smb", "inherit", "/archive"),
    ("sharepoint", "local", "/archive"),
    ("docuware", "webdav", "/var/kikan_archive"),
    ("inconnu", "smb", "/archive"),
])
def test_storage_status_agregats_sql_equivalents_au_calcul_python(engine_memoire, monkeypatch, tmp_path, active, att_raw, local_root):
    monkeypatch.setattr(filestore, "ACTIVE", active)
    monkeypatch.setattr(filestore, "ATTACHMENTS_BACKEND_RAW", att_raw)
    monkeypatch.setenv("KIKAN_ATTACHMENTS_BACKEND", att_raw)
    monkeypatch.setattr(filestore, "LOCAL_ROOT", local_root)
    monkeypatch.setattr(filestore, "describe_active", lambda: {})
    monkeypatch.setattr(filestore, "describe_attachments", lambda: {})
    monkeypatch.setattr(filestore, "archive_disk_free_bytes", lambda: 123456)

    refs_signatures = [
        None,
        "",
        "local:2026/2026_01_01_DUPONT_A_001.pdf",
        "local:chartes/charte_v1.pdf",
        "local:pieces-jointes/pj_legacy.pdf",
        "local:a/.hidden",
        "local:a/foo..bar.pdf",
        "smb:2026/2026_01_02_DURAND_B_002.pdf",
        "webdav:2026/doc.pdf",
        "sharepoint:2026/sp-id-1.pdf",
        "docuware:2026/dw_42.pdf",
        f"{local_root.rstrip('/')}/2026/ancien.pdf",
        f"{local_root.rstrip('/')}/chartes/ancienne_charte.pdf",
        "/autre_archive/2026/hors_racine.pdf",
        "local:",
        "local:.",
        "local:..",
        "local:./a.pdf",
        "local:../secret.pdf",
        "local:a/./b.pdf",
        "local:a/../b.pdf",
        "local:a/.",
        "local:a/..",
        "local:a//b.pdf",
        "local:/abs.pdf",
        "local:dir/",
        "local:avec espace.pdf",
        "local:accent_e_cible\xe9.pdf",
        "local:retour\n.pdf",
        "autre_moteur:2026/x.pdf",
        "SMB:2026/majuscules.pdf",
        "Local:2026/majuscules.pdf",
        "smb:",
        f"{local_root.rstrip('/')}/",
    ]
    refs_pj = [
        ("", 100),
        ("local:pieces-jointes/tkt/1.png", 1024),
        ("smb:pieces-jointes/tkt/2.pdf", 2048),
        ("webdav:pieces-jointes/tkt/3.webp", 512),
        (f"{local_root.rstrip('/')}/pieces-jointes/old.jpg", 256),
        ("local:../hors.png", 64),
        ("invalide:foo/bar.png", 32),
    ]

    with Session(engine_memoire) as session:
        for i, ref in enumerate(refs_signatures):
            session.add(Signature(
                assignment_id=i + 1,
                ged_reference=ref,
            ))
        for i, (ref, sz) in enumerate(refs_pj):
            session.add(Attachment(
                entity_type="ticket",
                entity_id=1,
                storage_ref=ref,
                sha256=f"{i:064x}",
                mime_type="application/pdf",
                size_bytes=sz,
                display_name=f"f{i}.pdf",
            ))
        session.commit()

        ref_per_backend, ref_pend, ref_unread, ref_pj_per, ref_pj_tot, ref_pj_pend, ref_pj_vol = _reference_stockage_python(session)

        with capturer_sql(engine_memoire) as requetes:
            etat = storage_admin.status(session)

        assert etat["documents"] == {
            "par_backend": ref_per_backend,
            "en_attente_de_depot": ref_pend,
            "references_illisibles": ref_unread,
        }
        assert etat["pieces_jointes"]["par_backend"] == ref_pj_per
        assert etat["pieces_jointes"]["total"] == ref_pj_tot
        assert etat["pieces_jointes"]["en_attente_de_depot"] == ref_pj_pend
        assert etat["pieces_jointes"]["volume_octets"] == ref_pj_vol
        # Seulement des agregats SQL (GROUP BY), jamais de SELECT * sur signatures ni attachments.
        assert any("GROUP BY" in q for q in requetes)
        assert not any(q.startswith("SELECT signatures.id") for q in requetes)
        assert not any(q.startswith("SELECT attachments.id") for q in requetes)
        assert len(requetes) <= 3


def test_comptes_pagination_sql_et_compat_ecran(engine_memoire):
    with Session(engine_memoire) as session:
        e1 = Entite(code="E1", nom="Entite Une")
        e2 = Entite(code="E2", nom="Entite Deux")
        session.add_all([e1, e2])
        session.flush()
        # Usernames dans l'ordre inverse des ids pour verifier le tri deterministe par id croissant (sans fuiter username).
        comptes = [
            Account(
                username=f"user_{10 - i:02d}",
                hashed_password="x",
                role=Role.rh if i % 2 else Role.lecture,
                actif=(i % 3 != 0),
                portee_globale=(i == 0),
            )
            for i in range(9)
        ]
        session.add_all(comptes)
        session.flush()
        session.add(AccountScope(account_id=comptes[1].id, entite_id=e2.id))
        session.add(AccountScope(account_id=comptes[1].id, entite_id=e1.id))
        session.add(AccountScope(account_id=comptes[4].id, entite_id=e1.id))
        session.commit()

        # Ecran : complet et trie par username.
        ecran = auth_router.lister_comptes(session)
        assert [c.username for c in ecran] == sorted(c.username for c in comptes)

        # Pagination SQL : COUNT + ORDER BY id ASC LIMIT/OFFSET + 1 seul SELECT IN sur les scopes de la page.
        cumules = []
        with capturer_sql(engine_memoire) as requetes:
            for off in range(0, 9, 4):
                total, page = auth_router.lister_comptes_pagine(session, limit=4, offset=off)
                assert total == 9
                cumules.extend(page)
        assert [c.id for c in cumules] == sorted(c.id for c in comptes)
        assert cumules[1].entites == sorted([e1.id, e2.id])
        assert cumules[4].entites == [e1.id]
        assert len(requetes) == 9  # 3 pages x (COUNT + SELECT LIMIT/OFFSET + SELECT scopes IN)
        assert any("LIMIT" in q for q in requetes)
        assert any("OFFSET" in q for q in requetes)

        # Page vide au-dela de la fin : pas de requete AccountScope.
        with capturer_sql(engine_memoire) as req_vide:
            total_v, page_v = auth_router.lister_comptes_pagine(session, limit=4, offset=50)
        assert total_v == 9 and page_v == []
        assert len(req_vide) == 2

        with pytest.raises(ValueError):
            auth_router.lister_comptes_pagine(session, limit=0)
        with pytest.raises(ValueError):
            auth_router.lister_comptes_pagine(session, offset=-1)


def test_jetons_pagination_sql_et_compat_ecran(engine_memoire):
    with Session(engine_memoire) as session:
        e1 = Entite(code="E1", nom="Entite Une")
        e2 = Entite(code="E2", nom="Entite Deux")
        session.add_all([e1, e2])
        session.flush()
        jetons = [
            ApiToken(
                nom=f"Jeton {i:02d}",
                token_hash=f"{i:064x}",
                prefixe=f"tk{i:06d}",
                source="api",
                droits="assets_lecture",
                portee_globale=(i % 2 == 0),
                mode_strict=True,
                expire_le=date(2027, 1, 1),
                actif=(i % 4 != 0),
                cree_par="admin",
                hebergement="externe",
            )
            for i in range(9)
        ]
        session.add_all(jetons)
        session.flush()
        session.add(ApiTokenScope(token_id=jetons[1].id, entite_id=e2.id))
        session.add(ApiTokenScope(token_id=jetons[1].id, entite_id=e1.id))
        session.add(ApiTokenScope(token_id=jetons[5].id, entite_id=e1.id))
        session.commit()

        complet = integrations_router.lister_jetons(session)
        assert [j["id"] for j in complet] == sorted((t.id for t in jetons), reverse=True)

        cumules = []
        with capturer_sql(engine_memoire) as requetes:
            for off in range(0, 9, 4):
                total, page = integrations_router.lister_jetons_pagine(session, limit=4, offset=off)
                assert total == 9
                cumules.extend(page)
        assert cumules == complet
        assert len(requetes) == 9  # 3 pages x 3 requetes (pas de N+1)
        assert any("LIMIT" in q for q in requetes)
        assert any("OFFSET" in q for q in requetes)

        with capturer_sql(engine_memoire) as req_vide:
            total_v, page_v = integrations_router.lister_jetons_pagine(session, limit=4, offset=50)
        assert total_v == 9 and page_v == []
        assert len(req_vide) == 2

        with pytest.raises(ValueError):
            integrations_router.lister_jetons_pagine(session, limit=0)
        with pytest.raises(ValueError):
            integrations_router.lister_jetons_pagine(session, offset=-1)
