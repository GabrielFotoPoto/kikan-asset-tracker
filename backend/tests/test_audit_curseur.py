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

"""Lecture incrementale de GET /v1/audit par rang de chaine (apres_seq) pour la collecte par un SIEM."""
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app import audit_revues_regles as regles
from app.models import AuditLog
from app.routers import api_v1, audit_log

BIGINT_MAX = 9_223_372_036_854_775_807


def _session():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _rec):
        dbapi_conn.create_function("translate", 3, lambda s, frm, to: s)

    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _remplir(session, n=5, **extra):
    for rang in range(1, n + 1):
        session.add(AuditLog(ts=datetime(2026, 1, 1, 0, 0, rang), actor=f"ZZ-TEST-{rang}", action=f"zz_action_{rang}",
                             ip="10.0.0.9", detail="detail fictif", chaine_seq=rang, chaine_empreinte=f"{rang:064x}", **extra))
    session.commit()


def _apres(session, apres_seq, **kw):
    reglages = {"action": None, "confirmees": False, "limit": 200}
    reglages.update(kw)
    return audit_log.lire_journal_apres(session, apres_seq=apres_seq, **reglages)


def test_apres_seq_2_rend_les_rangs_3_4_5_en_ordre_croissant():
    with _session() as s:
        _remplir(s)
        total, lignes, a_suite = _apres(s, 2)
    assert [ligne.chaine_seq for ligne in lignes] == [3, 4, 5]
    assert total == 3 and a_suite is False


def test_chaque_entree_porte_son_rang_et_son_empreinte_et_rien_d_autre_de_sensible():
    with _session() as s:
        _remplir(s)
        _, lignes, _ = _apres(s, 2)
    sorties = [regles.entree_journal(ligne) for ligne in lignes]
    assert [(e["chaine_seq"], e["chaine_empreinte"]) for e in sorties] == [(r, f"{r:064x}") for r in (3, 4, 5)]
    for sortie in sorties:
        assert set(sortie) == set(regles.CHAMPS_JOURNAL)
        assert "ip" not in sortie and "detail" not in sortie and "chaine_precedent" not in sortie


def test_pseudonyme_demandeur_toujours_masque_avec_le_curseur():
    with _session() as s:
        s.add(AuditLog(actor="dem-42", action="zz_demande", target="dem-42", chaine_seq=1, chaine_empreinte="a" * 64))
        s.commit()
        _, lignes, _ = _apres(s, 0)
    sortie = regles.entree_journal(lignes[0])
    assert sortie["actor"] == "demandeur" and sortie["target"] == "demandeur"
    assert "dem-42" not in str(sortie)


def test_pages_sans_trou_ni_doublon_et_moyen_explicite_de_continuer():
    with _session() as s:
        _remplir(s, 7)
        vus, curseur, pages = [], 0, 0
        while True:
            _, lignes, a_suite = _apres(s, curseur, limit=3)
            assert len(lignes) <= 3
            vus += [ligne.chaine_seq for ligne in lignes]
            pages += 1
            if not a_suite:
                break
            curseur = lignes[-1].chaine_seq
    assert vus == [1, 2, 3, 4, 5, 6, 7] and pages == 3


def test_page_pleine_sans_reste_n_annonce_pas_de_suite():
    with _session() as s:
        _remplir(s, 4)
        _, lignes, a_suite = _apres(s, 2, limit=2)
    assert [ligne.chaine_seq for ligne in lignes] == [3, 4] and a_suite is False


def test_curseur_a_la_tete_ou_au_dela_rend_une_page_vide():
    with _session() as s:
        _remplir(s)
        for rang in (5, 6, BIGINT_MAX):
            total, lignes, a_suite = _apres(s, rang)
            assert (total, lignes, a_suite) == (0, [], False)


def test_les_lignes_sans_rang_d_avant_la_chaine_ne_sont_pas_servies():
    with _session() as s:
        s.add(AuditLog(actor="ZZ-TEST-ancien", action="zz_avant_chaine"))
        _remplir(s, 2)
        _, lignes, _ = _apres(s, 0)
    assert [ligne.chaine_seq for ligne in lignes] == [1, 2]


def test_filtres_action_et_confirmees_restent_valables_avec_le_curseur():
    with _session() as s:
        s.add(AuditLog(actor="a", action="api_lu", chaine_seq=1, chaine_empreinte="1" * 64))
        s.add(AuditLog(actor="a", action="zz_autre", chaine_seq=2, chaine_empreinte="2" * 64))
        s.add(AuditLog(actor="a", action="api_ecrit", confirme_par="b", chaine_seq=3, chaine_empreinte="3" * 64))
        s.commit()
        _, par_action, _ = _apres(s, 0, action="api_")
        _, confirmees, _ = _apres(s, 0, confirmees=True)
    assert [ligne.chaine_seq for ligne in par_action] == [1, 3]
    assert [ligne.chaine_seq for ligne in confirmees] == [3]


def _param(nom):
    route = next(r for r in api_v1.router.routes if getattr(r, "path", None) == "/v1/audit")
    return next(p for p in route.dependant.query_params if p.name == nom)


@pytest.mark.parametrize("valeur", [-1, "abc", "", "1.5", BIGINT_MAX + 1, 99_999_999_999_999_999_999])
def test_apres_seq_invalide_ou_hors_borne_est_refuse_en_422(valeur):
    _, erreurs = _param("apres_seq").validate(valeur, {}, loc=("query", "apres_seq"))
    assert erreurs


@pytest.mark.parametrize("valeur", [0, 2, BIGINT_MAX])
def test_apres_seq_valide_est_accepte(valeur):
    retour, erreurs = _param("apres_seq").validate(valeur, {}, loc=("query", "apres_seq"))
    assert not erreurs and retour == valeur


def test_apres_seq_absent_reste_le_comportement_historique():
    assert _param("apres_seq").default is None
    assert _param("tri").default == "id" and _param("sens").default == "desc" and _param("offset").default == 0


@pytest.mark.parametrize("incompatible", ["tri", "sens", "offset"])
def test_apres_seq_refuse_tri_sens_et_offset_en_422_sans_detail_interne(incompatible):
    with pytest.raises(HTTPException) as err:
        api_v1._refuser_parametres_incompatibles_avec_apres_seq({"apres_seq": "1", incompatible: "0"})
    assert err.value.status_code == 422
    assert incompatible in str(err.value.detail) and "Traceback" not in str(err.value.detail)
    api_v1._refuser_parametres_incompatibles_avec_apres_seq({"apres_seq": "1", "limit": "10", "action": "api_"})


def test_la_reponse_decrit_le_rang_de_continuation():
    champs = api_v1.revues_api.JournalOut.model_fields
    assert {"total", "entrees", "dernier_seq", "a_suite"} <= set(champs)
    entree = api_v1.revues_api.EntreeJournalOut.model_fields
    assert {"chaine_seq", "chaine_empreinte"} <= set(entree)
    assert not {"ip", "detail"} & set(entree)


def test_entree_du_journal_sans_rang_ni_empreinte_reste_valide():
    ligne = SimpleNamespace(id=1, ts=datetime(2026, 1, 1), actor="api:outil", action="api_x", target=None, status=200,
                            confirme_par=None, chaine_seq=None, chaine_empreinte=None)
    assert regles.entree_journal(ligne)["chaine_seq"] is None


def test_doc_signale_le_trou_de_purge_et_le_rang_attendu():
    doc = audit_log.lire_journal_apres.__doc__ or ""
    assert "apres_seq + 1" in doc and "trou" in doc.lower() and "purge" in doc.lower()
    assert "sans trou ni doublon" not in doc.lower()
    route = next(r for r in api_v1.router.routes if getattr(r, "path", None) == "/v1/audit")
    description = route.description or ""
    assert "apres_seq + 1" in description and "trou" in description.lower() and "purge" in description.lower()
    racine = Path(__file__).resolve().parents[2]
    api_md = racine / "docs" / "API.md"
    if api_md.is_file():
        texte = api_md.read_text(encoding="utf-8")
        assert "apres_seq + 1" in texte and "trou" in texte.lower() and "purge RGPD" in texte
    changelog = racine / "CHANGELOG.md"
    if changelog.is_file():
        texte = changelog.read_text(encoding="utf-8")
        assert "sans trou ni doublon entre deux pages" not in texte
        assert "apres_seq + 1" in texte


def test_trou_de_purge_est_visible_par_le_saut_de_rang():
    with _session() as s:
        s.add(AuditLog(actor="a", action="avant", chaine_seq=1, chaine_empreinte="1" * 64))
        s.add(AuditLog(actor="a", action="apres_purge", chaine_seq=3, chaine_empreinte="3" * 64))
        s.commit()
        _, lignes, _ = _apres(s, 1)
    assert [ligne.chaine_seq for ligne in lignes] == [3]


def test_contrat_total_reste_entier_non_nullable():
    assert api_v1.revues_api.JournalOut.model_fields["total"].annotation is int
