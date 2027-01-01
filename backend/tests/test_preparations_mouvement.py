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

"""Tests unitaires pour les preparations d'echange et de restitution a signer (#745)."""
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import confirmations, durees_jetons_assistant, models, preparations_api, preparations_service, purge
from app.arrivees import Refus
from app.models import (
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    Besoin,
    EmployeeStatus,
    Entite,
    ExternalLink,
    PreparationActif,
    PreparationMouvement,
    Setting,
    User,
)
from app.scope import Scope


@pytest.fixture()
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _seed_base(session: Session):
    e1 = Entite(code="E1", nom="Entite 1")
    e2 = Entite(code="E2", nom="Entite 2")
    session.add(e1)
    session.add(e2)
    session.flush()

    u1 = User(nom="Martin", prenom="Camille", email="camille.martin@exemple.test", matricule="DEMO-1042",
              entite_id=e1.id, statut=EmployeeStatus.actif)
    u2 = User(nom="Dupont", prenom="Alex", email="alex.dupont@exemple.test", matricule="DEMO-1089",
              entite_id=e2.id, statut=EmployeeStatus.actif)
    session.add(u1)
    session.add(u2)
    session.flush()

    ancien = Asset(type="PC portable", marque="Nova", modele="12", numero_serie="SN-N12-011",
                   identifiant_interne="DEMO-PC-011", statut=AssetStatus.affecte, entite_id=e1.id)
    ancien2 = Asset(type="Telephone", marque="Vega", modele="S", numero_serie="SN-VG-019",
                    identifiant_interne="DEMO-TEL-019", statut=AssetStatus.affecte, entite_id=e1.id)
    nouveau = Asset(type="PC portable", marque="Nova", modele="14", numero_serie="SN-N14-042",
                    identifiant_interne="DEMO-PC-042", statut=AssetStatus.stock, entite_id=e1.id)
    hors = Asset(type="PC portable", marque="Nova", modele="14", numero_serie="SN-HORS-1",
                 identifiant_interne="DEMO-HORS-1", statut=AssetStatus.stock, entite_id=e2.id)
    session.add_all([ancien, ancien2, nouveau, hors])
    session.flush()

    remise_init = Assignment(user_id=u1.id, statut="en_cours", cree_par="admin", type="remise")
    session.add(remise_init)
    session.flush()
    session.add(AssignmentAsset(assignment_id=remise_init.id, asset_id=ancien.id))
    session.add(AssignmentAsset(assignment_id=remise_init.id, asset_id=ancien2.id))

    besoin = Besoin(user_id=u1.id, type="PC portable", statut="demande", quantite=1)
    session.add(besoin)
    session.commit()
    return {
        "e1": e1, "e2": e2, "u1": u1, "u2": u2,
        "ancien": ancien, "ancien2": ancien2, "nouveau": nouveau, "hors": hors,
        "remise": remise_init, "besoin": besoin,
    }


def test_duree_preparation_defaut_et_bornes(session: Session):
    assert durees_jetons_assistant.preparation_signature_validite_heures(session) == 72
    session.add(Setting(key="preparation_signature_validite_heures", value="9999"))
    session.commit()
    assert durees_jetons_assistant.preparation_signature_validite_heures(session) == 72

    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(preparation_signature_validite_heures=0)
    with pytest.raises(ValidationError):
        durees_jetons_assistant.DureesJetonsAssistantIn(preparation_signature_validite_heures=721)


def test_c1_preparation_echange_ne_mute_pas_stock_ni_besoin(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    prep = preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "stock"}],
        besoin_ids=[data["besoin"].id],
        joindre_charte=False, policy_id=None, note="Renouvellement", cree_par="assistant",
    )
    assert prep.statut == "a_signer"
    assert prep.type == "echange"
    session.refresh(data["nouveau"])
    session.refresh(data["ancien"])
    session.refresh(data["besoin"])
    assert data["nouveau"].statut == AssetStatus.stock
    assert data["ancien"].statut == AssetStatus.affecte
    assert data["besoin"].statut == "demande"


def test_c2_refus_outil_ou_non_informatique(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    session.add(ExternalLink(systeme="glpi", objet="user", kikan_id=data["u1"].id, externe_id="U-1"))
    session.commit()

    for profil in ("outil", "rh", "lecture", "demandeur"):
        with pytest.raises(Refus) as exc:
            preparations_api.creer_preparation_echange(
                session, "glpi", scope,
                {
                    "id_externe": f"ECH-{profil}",
                    "salarie_id_externe": "U-1",
                    "nouveaux_ids": [data["nouveau"].id],
                    "anciens": [{"asset_id": data["ancien"].id, "destination": "rendu"}],
                },
                profil=profil, acteur="bot",
            )
        assert exc.value.code == 403

        with pytest.raises(Refus) as exc_r:
            preparations_api.creer_preparation_restitution(
                session, "glpi", scope,
                {
                    "id_externe": f"REST-{profil}",
                    "salarie_id_externe": "U-1",
                    "asset_ids": [data["ancien"].id],
                },
                profil=profil, acteur="bot",
            )
        assert exc_r.value.code == 403


def test_c3_hors_perimetre_404_neutre(session: Session):
    data = _seed_base(session)
    scope_e1 = Scope(globale=False, ids=frozenset({data["e1"].id}))
    session.add(ExternalLink(systeme="glpi", objet="user", kikan_id=data["u2"].id, externe_id="U-2"))
    session.add(ExternalLink(systeme="glpi", objet="user", kikan_id=data["u1"].id, externe_id="U-1"))
    session.commit()

    # Salarie hors perimetre -> 404
    with pytest.raises(Refus) as exc:
        preparations_api.creer_preparation_restitution(
            session, "glpi", scope_e1,
            {"id_externe": "REST-HORS", "salarie_id_externe": "U-2"},
            profil="informatique", acteur="tech",
        )
    assert exc.value.code == 404

    # Materiel hors perimetre -> 404
    with pytest.raises(Refus) as exc_m:
        preparations_api.creer_preparation_echange(
            session, "glpi", scope_e1,
            {
                "id_externe": "ECH-HORS",
                "salarie_id_externe": "U-1",
                "nouveaux_ids": [data["hors"].id],
                "anciens": [{"asset_id": data["ancien"].id, "destination": "rendu"}],
            },
            profil="informatique", acteur="tech",
        )
    assert exc_m.value.code == 404


def test_c8_doublon_preparation_sur_meme_materiel_refuse_409(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "stock"}],
        besoin_ids=[], joindre_charte=False, policy_id=None, note=None, cree_par="tech",
    )
    with pytest.raises(Refus) as exc:
        preparations_service.creer_preparation_restitution(
            session, scope, data["u1"],
            asset_ids=[data["ancien"].id], note=None, cree_par="tech",
        )
    assert exc.value.code == 409


def test_c4_materiel_modifie_entre_preparation_et_signature_409(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    prep = preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "stock"}],
        besoin_ids=[], joindre_charte=False, policy_id=None, note=None, cree_par="tech",
    )
    # Le nouveau materiel est remis a quelqu'un d'autre entre-temps
    data["nouveau"].statut = AssetStatus.affecte
    session.add(data["nouveau"])
    session.commit()

    with pytest.raises(Refus) as exc:
        preparations_service.verifier_situation_preparation(session, prep)
    assert exc.value.code == 409
    assert "preparation_situation_modifiee" in exc.value.message or "changé" in exc.value.message


def test_c5_preparation_expiree_et_purge(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    prep = preparations_service.creer_preparation_restitution(
        session, scope, data["u1"],
        asset_ids=[data["ancien"].id], note=None, cree_par="tech",
    )
    prep.expire_le = datetime.utcnow() - timedelta(hours=1)
    session.add(prep)
    session.commit()

    with pytest.raises(Refus) as exc:
        preparations_service.verifier_situation_preparation(session, prep)
    assert exc.value.code == 409

    res = preparations_service.expirer_et_purger(session, maintenant=datetime.utcnow())
    assert res["expirees"] == 1
    session.refresh(prep)
    assert prep.statut == "expiree"

    # Purge apres conservation technique (24 h par defaut)
    res2 = preparations_service.expirer_et_purger(session, maintenant=datetime.utcnow() + timedelta(hours=25))
    assert res2["supprimees"] == 1
    assert session.get(PreparationMouvement, prep.id) is None


def test_c10_effacement_rgpd_salarie_supprime_preparations_en_cascade(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    prep = preparations_service.creer_preparation_restitution(
        session, scope, data["u1"],
        asset_ids=[data["ancien"].id], note=None, cree_par="tech",
    )
    session.add(ExternalLink(systeme="glpi", objet=preparations_api.OBJET, kikan_id=prep.id, externe_id="P-1"))
    session.commit()

    data["u1"].statut = EmployeeStatus.sorti
    data["u1"].date_sortie = date(2020, 1, 1)
    session.add(data["u1"])
    session.commit()

    # Effacement RGPD du salarie (mock sceller pour eviter le moteur annexe PostgreSQL en test SQLite)
    with patch("app.purge.sceller"), patch("app.purge.deplacer_en_attente", return_value={"deplaces": 0, "en_attente": 0}), \
         patch("app.purge.tickets_svc.purger_tickets_salarie", return_value=0), \
         patch("app.auth.supprimer_compte_salarie"), \
         patch("app.revue_acces.effacer_lignes_salaries", return_value=0):
        purge.purger(session, "admin", ids=[data["u1"].id])

    assert session.exec(select(PreparationMouvement)).all() == []
    assert session.exec(select(PreparationActif)).all() == []
    assert session.exec(select(ExternalLink).where(ExternalLink.objet == preparations_api.OBJET)).all() == []


def test_c6_c7_c9_signature_echange_et_restitution_partielle_et_concurrence(session: Session):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.models import Account, Role
    from app.routers import assignments as assignments_router

    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    acc = Account(id=1, username="tech@exemple.test", role=Role.informatique, password_hash="x")
    req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})

    # 1) Restitution partielle preparee (C9) : seul `ancien2` est restitue
    prep_rest = preparations_service.creer_preparation_restitution(
        session, scope, data["u1"], asset_ids=[data["ancien2"].id], note=None, cree_par="tech",
    )
    session.commit()

    sign_payload = assignments_router.SignerPreparationRequest(
        consent=True,
        signature_image="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
        strokes=2,
        duration_ms=500,
    )
    with patch("app.routers.assignments.prepare_signature", return_value=(b"png", {"w": 1}, "manuscrite")), \
         patch("app.routers.assignments.load_template", return_value={"vide": True}), \
         patch("app.routers.assignments.build_receipt", return_value=b"pdf"), \
         patch("app.routers.assignments.seal_pdf", return_value=b"sealed"), \
         patch("app.routers.assignments.store_document", return_value="2027/doc_rest.pdf"), \
         patch("app.routers.assignments.audit"), \
         patch("app.routers.assignments.webhooks.declarer"):
        sig = assignments_router.signer_preparation(prep_rest.id, sign_payload, req, session=session, account=acc, scope=scope)
    assert sig.id is not None
    session.refresh(data["ancien2"])
    session.refresh(data["ancien"])
    session.refresh(data["remise"])
    session.refresh(prep_rest)
    assert data["ancien2"].statut == AssetStatus.rendu
    assert data["ancien"].statut == AssetStatus.affecte
    assert data["remise"].statut == "en_cours"  # remise d'origine non cloturee tant que ancien reste affecte
    assert prep_rest.statut == "signee"

    # 2) Seconde soumission sur la meme preparation -> 409 (C7)
    with pytest.raises(HTTPException) as exc_dup:
        assignments_router.signer_preparation(prep_rest.id, sign_payload, req, session=session, account=acc, scope=scope)
    assert exc_dup.value.status_code == 409

    # 3) Echange prepare puis signe (C6) : `nouveau` affecte, `ancien` remis en stock, `besoin` solde
    prep_ech = preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "stock"}],
        besoin_ids=[data["besoin"].id],
        joindre_charte=False, policy_id=None, note="OK", cree_par="tech",
    )
    session.commit()
    with patch("app.routers.assignments.prepare_signature", return_value=(b"png", {"w": 1}, "manuscrite")), \
         patch("app.routers.assignments.load_template", return_value={"vide": True}), \
         patch("app.routers.assignments.build_receipt", return_value=b"pdf"), \
         patch("app.routers.assignments.seal_pdf", return_value=b"sealed"), \
         patch("app.routers.assignments.store_document", return_value="2027/doc_ech.pdf"), \
         patch("app.routers.assignments.audit"), \
         patch("app.routers.assignments.webhooks.declarer"):
        sig2 = assignments_router.signer_preparation(prep_ech.id, sign_payload, req, session=session, account=acc, scope=scope)
    assert sig2.id is not None
    session.refresh(data["nouveau"])
    session.refresh(data["ancien"])
    session.refresh(data["besoin"])
    session.refresh(data["remise"])
    assert data["nouveau"].statut == AssetStatus.affecte
    assert data["ancien"].statut == AssetStatus.stock
    assert data["besoin"].statut == "satisfait"
    assert data["remise"].statut == "restitue"
    assert prep_ech.statut == "signee"
