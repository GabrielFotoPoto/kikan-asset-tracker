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
    assert "preparation_situation_modifiee" in exc.value.message or "chang\u00e9" in exc.value.message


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
         patch("app.preparations_service.load_template", return_value={"vide": True}), \
         patch("app.preparations_service.build_receipt", return_value=b"pdf"), \
         patch("app.preparations_service.seal_pdf", return_value=b"sealed"), \
         patch("app.preparations_service.store_document", return_value="2027/doc_rest.pdf"), \
         patch("app.routers.assignments.audit"), \
         patch("app.preparations_service.webhooks.declarer"):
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
         patch("app.preparations_service.load_template", return_value={"vide": True}), \
         patch("app.preparations_service.build_receipt", return_value=b"pdf"), \
         patch("app.preparations_service.seal_pdf", return_value=b"sealed"), \
         patch("app.preparations_service.store_document", return_value="2027/doc_ech.pdf"), \
         patch("app.routers.assignments.audit"), \
         patch("app.preparations_service.webhooks.declarer"):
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


def test_carte_validation_echange_et_restitution_completes(session: Session):
    from app.models import Account, AccountScope, ApiDelegation, ApiToken, Confirmation, Policy, Role

    data = _seed_base(session)
    acc = Account(id=10, username="admin@exemple.test", role=Role.informatique, password_hash="x", actif=True)
    tok = ApiToken(id=10, nom="assistant", token_hash="h", prefixe="kkn_test", source="glpi",
                   droits="remises_ecriture", portee_globale=True, confirmation_requise=True,
                   roles_delegants="informatique", actif=True, expire_le=date.today() + timedelta(days=30))
    deleg = ApiDelegation(id=10, secret_hash="sh-1", token_id=10, account_id=10, jti="jti-1",
                          cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(hours=2))
    pol = Policy(titre="Charte IT", version="1.0", texte="Regles", fichier_ref="charte.pdf",
                 statut="active", entite_id=data["e1"].id)
    session.add_all([acc, tok, deleg, pol])
    session.flush()
    session.add(AccountScope(account_id=acc.id, entite_id=data["e1"].id))
    from app import confirmation_regles as regles
    session.add_all([
        ExternalLink(systeme=regles.espace_liens("glpi", acc.id), objet="user", kikan_id=data["u1"].id, externe_id="U-1"),
    ])
    session.commit()

    conf_ech = Confirmation(
        id="c-ech-1", delegation_id=deleg.id, token_id=tok.id, account_id=acc.id, jti="jti-1", entite_id=data["e1"].id,
        operation="echanges_preparations.creer", cible="/v1/echanges/preparations", version_contrat="1.99.0", statut="en_attente", empreinte="emp1",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(minutes=30),
        contenu={
            "id_externe": "ECH-1",
            "salarie_id_externe": "U-1",
            "nouveaux_ids": [data["nouveau"].id],
            "anciens": [{"asset_id": data["ancien"].id, "destination": "reforme"}],
            "besoin_ids": [data["besoin"].id],
            "joindre_charte": True,
            "note": "Remplacement",
        },
    )
    conf_rest = Confirmation(
        id="c-rest-1", delegation_id=deleg.id, token_id=tok.id, account_id=acc.id, jti="jti-1", entite_id=data["e1"].id,
        operation="restitutions_preparations.creer", cible="/v1/restitutions/preparations", version_contrat="1.99.0", statut="en_attente", empreinte="emp2",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(minutes=30),
        contenu={
            "id_externe": "REST-1",
            "salarie_id_externe": "U-1",
            "asset_ids": None,
            "note": "Depart",
        },
    )
    session.add_all([conf_ech, conf_rest])
    session.commit()

    carte_ech = confirmations.vue_carte(session, "c-ech-1", acc)
    recap_ech = {l["champ"]: l["valeur"] for l in carte_ech["recapitulatif"]}
    libelles_ech = {l["champ"]: l["libelle"] for l in carte_ech["recapitulatif"]}
    assert "Camille Martin" in (recap_ech.get("salarie") or "")
    assert "DEMO-PC-042" in (recap_ech.get("nouveaux_materiels") or "")
    assert "Nova" in (recap_ech.get("nouveaux_materiels") or "")
    assert libelles_ech.get("nouveaux_materiels") == "Nouveaux mat\u00e9riels"
    assert "DEMO-PC-011" in (recap_ech.get("anciens_materiels") or "")
    assert "r\u00e9form\u00e9" in (recap_ech.get("anciens_materiels") or "")
    assert "PC portable" in (recap_ech.get("besoins") or "")
    assert "Charte IT" in (recap_ech.get("charte") or "")
    assert f"{data['ancien'].id} (r\u00e9form\u00e9)" in (recap_ech.get("anciens") or "")

    carte_rest = confirmations.vue_carte(session, "c-rest-1", acc)
    recap_rest = {l["champ"]: l["valeur"] for l in carte_rest["recapitulatif"]}
    libelles_rest = {l["champ"]: l["libelle"] for l in carte_rest["recapitulatif"]}
    assert libelles_rest.get("materiel") == "Mat\u00e9riel"
    assert "DEMO-PC-011" in (recap_rest.get("materiel") or "")
    assert "DEMO-TEL-019" in (recap_rest.get("materiel") or "")
    assert "Tout" in (recap_rest.get("asset_ids") or "")


def test_badges_actifs_masque_salarie_hors_perimetre(session: Session):
    data = _seed_base(session)
    # Materiel en E1, salarie en E2
    data["nouveau"].entite_id = data["e1"].id
    detenu_u2 = Asset(type="Ecran", marque="Nova", modele="24", numero_serie="SN-U2-1",
                      identifiant_interne="DEMO-ECR-2", statut=AssetStatus.affecte, entite_id=data["e2"].id)
    session.add_all([data["nouveau"], detenu_u2])
    session.flush()
    remise_u2 = Assignment(user_id=data["u2"].id, statut="en_cours", cree_par="admin", type="remise")
    session.add(remise_u2)
    session.flush()
    session.add(AssignmentAsset(assignment_id=remise_u2.id, asset_id=detenu_u2.id))
    session.commit()
    scope_global = Scope(globale=True, ids=frozenset())
    prep = preparations_service.creer_preparation_echange(
        session, scope_global, data["u2"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": detenu_u2.id, "destination": "rendu"}],
        besoin_ids=[], joindre_charte=False, policy_id=None, note=None, cree_par="admin",
    )
    session.commit()

    scope_e1 = Scope(globale=False, ids=frozenset({data["e1"].id}))
    hors = preparations_service.badges_actifs(session, [data["nouveau"].id], voir_salarie=True, scope=scope_e1)
    assert hors[data["nouveau"].id] == {"type": "echange"}

    scope_e2 = Scope(globale=False, ids=frozenset({data["e2"].id}))
    dedans = preparations_service.badges_actifs(session, [data["nouveau"].id], voir_salarie=True, scope=scope_e2)
    assert dedans[data["nouveau"].id]["preparation_id"] == prep.id
    assert dedans[data["nouveau"].id]["salarie"] == "Alex Dupont"


def test_suppression_materiel_et_colonne_entite_id(session: Session):
    from fastapi import HTTPException
    from app.models import Account, Role
    from app.routers import assets as assets_router

    assert not hasattr(PreparationMouvement, "entite_id")
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    acc = Account(id=1, username="tech@exemple.test", role=Role.informatique, password_hash="x")

    prep = preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[data["nouveau"].id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids=[], joindre_charte=False, policy_id=None, note=None, cree_par="tech",
    )
    session.commit()

    with pytest.raises(HTTPException) as exc:
        assets_router.delete_asset(data["nouveau"].id, session=session, scope=scope, account=acc)
    assert exc.value.status_code == 409

    lot_res = assets_router.delete_assets_batch(
        assets_router.SuppressionLot(ids=[data["nouveau"].id], simulation=True),
        session=session, scope=scope, account=acc,
    )
    assert lot_res["supprimes"] == []
    assert len(lot_res["refuses"]) == 1

    preparations_service.annuler_preparation(session, scope, prep.id, acteur="tech")
    session.commit()

    with patch("app.routers.assets.audit_scelle"):
        assets_router.delete_asset(data["nouveau"].id, session=session, scope=scope, account=acc)
    assert session.get(Asset, data["nouveau"].id) is None


def test_expirer_et_purger_trois_etats_clos_et_trace_expiration(session: Session):
    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    now = datetime.utcnow()

    prep_exp = preparations_service.creer_preparation_restitution(
        session, scope, data["u1"], asset_ids=[data["ancien"].id], note=None, cree_par="tech",
    )
    prep_exp.expire_le = now - timedelta(hours=1)
    session.add(prep_exp)

    prep_ann = preparations_service.creer_preparation_restitution(
        session, scope, data["u1"], asset_ids=[data["ancien2"].id], note=None, cree_par="tech",
    )
    prep_ann.expire_le = now + timedelta(days=20)
    session.add(prep_ann)
    session.commit()

    preparations_service.annuler_preparation(session, scope, prep_ann.id, acteur="tech")
    prep_ann.traite_le = now - timedelta(hours=25)
    session.add(prep_ann)

    prep_sig = PreparationMouvement(
        type="restitution", statut="signee", user_id=data["u1"].id,
        nouveaux_ids_json=[], anciens_json=[], besoin_ids_json=[],
        joindre_charte=False, empreinte_etat="e", cree_par="tech",
        cree_le=now - timedelta(hours=30), expire_le=now + timedelta(days=10),
        traite_le=now - timedelta(hours=25), traite_par="tech",
    )
    session.add(prep_sig)
    session.commit()

    with patch("app.preparations_service.audit_en_file") as mock_audit:
        res = preparations_service.expirer_et_purger(session, maintenant=now)
    assert res["expirees"] == 1
    assert res["supprimees"] == 2
    assert mock_audit.called
    assert session.get(PreparationMouvement, prep_ann.id) is None
    assert session.get(PreparationMouvement, prep_sig.id) is None
    assert session.get(PreparationMouvement, prep_exp.id).statut == "expiree"


def test_suppressions_lot_v1_et_annulation_import_preparation_active_puis_close(session: Session):
    from app import import_undo, suppressions_api
    from app.models import Account, ImportLot, Role
    from app.routers import assets as assets_router

    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    acc = Account(id=1, username="tech@exemple.test", role=Role.informatique, password_hash="x")

    # Trois actifs sur E1 pour tester les 3 chemins (lot UI reel, /v1 unitaire+lot, annulation d'import)
    a_lot = Asset(type="PC", marque="Dell", modele="L5", numero_serie="DEMO-SN-LOT", identifiant_interne="DEMO-LOT-1",
                  entite_id=data["e1"].id, statut=AssetStatus.stock)
    a_v1 = Asset(type="PC", marque="Dell", modele="L6", numero_serie="DEMO-SN-V1", identifiant_interne="DEMO-V1-1",
                 entite_id=data["e1"].id, statut=AssetStatus.stock)
    a_imp = Asset(type="PC", marque="Dell", modele="L7", numero_serie="DEMO-SN-IMP", identifiant_interne="DEMO-IMP-1",
                  entite_id=data["e1"].id, statut=AssetStatus.stock)
    session.add_all([a_lot, a_v1, a_imp])
    session.flush()

    lot = ImportLot(
        kind="assets", cree_par="tech", nb_creees=1,
        elements={"ids": {"actif": [a_imp.id]}},
    )
    session.add(lot)
    session.flush()

    prep = preparations_service.creer_preparation_echange(
        session, scope, data["u1"],
        nouveaux_ids=[a_lot.id, a_v1.id, a_imp.id],
        anciens=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids=[], joindre_charte=False, policy_id=None, note=None, cree_par="tech",
    )
    session.commit()

    # 1) Suppression en lot reelle (simulation=False) refusee tant que active
    res_lot_ko = assets_router.delete_assets_batch(
        assets_router.SuppressionLot(ids=[a_lot.id], simulation=False),
        session=session, scope=scope, account=acc,
    )
    assert res_lot_ko["supprimes"] == []
    assert len(res_lot_ko["refuses"]) == 1
    assert session.get(Asset, a_lot.id) is not None

    # 2) Suppression par /v1 refusee tant que active (unitaire et lot)
    with pytest.raises(Refus) as exc_v1:
        suppressions_api.preparer(session, "materiel_suppression", {"asset_id": a_v1.id}, scope, profil="informatique")
    assert exc_v1.value.code == 409
    res_v1_lot_ko = suppressions_api.preparer(
        session, "materiel_suppression_lot", {"ids": [a_v1.id]}, scope, profil="informatique",
    )
    assert res_v1_lot_ko["apercu"]["supprimes"] == []
    assert len(res_v1_lot_ko["apercu"]["refuses"]) == 1

    # 3) Annulation d'import bloquee tant que active
    analyse_ko = import_undo.analyser(session, lot, scope)
    assert not analyse_ko["annulable"]
    assert any("preparation" in b.lower() or "signer" in b.lower() for b in analyse_ko["bloquants"])

    # Cloture de la preparation -> les 3 suppressions doivent reussir sans 500
    preparations_service.annuler_preparation(session, scope, prep.id, acteur="tech")
    session.commit()

    with patch("app.routers.assets.sceller"):
        res_lot_ok = assets_router.delete_assets_batch(
            assets_router.SuppressionLot(ids=[a_lot.id], simulation=False),
            session=session, scope=scope, account=acc,
        )
    assert res_lot_ok["supprimes"] == [a_lot.id]
    assert session.get(Asset, a_lot.id) is None

    prep_v1 = suppressions_api.preparer(
        session, "materiel_suppression", {"asset_id": a_v1.id}, scope, profil="informatique",
    )
    exec_v1 = suppressions_api.executer(
        session, "materiel_suppression", prep_v1["contenu"], scope,
        profil="informatique", etat_attendu=prep_v1["etat"],
    )
    session.commit()
    assert exec_v1["id"] == a_v1.id
    assert session.get(Asset, a_v1.id) is None

    analyse_ok = import_undo.analyser(session, lot, scope)
    assert analyse_ok["annulable"]
    undo_res = import_undo.annuler(session, lot, "tech", commit=False)
    session.commit()
    assert undo_res["supprimes"] >= 1
    assert session.get(Asset, a_imp.id) is None


def test_anciens_echanges_lus_controle_portee(session: Session):
    data = _seed_base(session)
    a_e2 = Asset(
        type="PC", marque="Dell", modele="E2", numero_serie="DEMO-SN-E2",
        identifiant_interne="DEMO-E2-1", entite_id=data["e2"].id, statut=AssetStatus.affecte,
    )
    session.add(a_e2)
    session.flush()
    scope_e1 = Scope(globale=False, ids=frozenset({data["e1"].id}))
    contenu = {"anciens": [
        {"asset_id": data["ancien"].id, "destination": "stock"},
        {"asset_id": a_e2.id, "destination": "reforme"},
    ]}
    texte = confirmations._anciens_echanges_lus(session, contenu, scope_e1)
    assert "DEMO-PC-011" in texte
    assert "-> remis en stock" in texte
    assert f"{a_e2.id} : introuvable -> r\u00e9form\u00e9" in texte
    assert "DEMO-E2-1" not in texte
    assert "DEMO-SN-E2" not in texte


def test_badges_actifs_exige_scope(session: Session):
    with pytest.raises(TypeError):
        preparations_service.badges_actifs(session, [1], voir_salarie=True)


def test_policy_id_indexe_dans_modele_et_migration_0064():
    from pathlib import Path
    from app.models import PreparationMouvement

    assert PreparationMouvement.__table__.c.policy_id.index is True
    mig = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0064_preparations_mouvement.py"
    src = mig.read_text(encoding="utf-8")
    assert 'create_index("ix_preparations_mouvement_policy_id", "preparations_mouvement", ["policy_id"])' in src
    assert 'drop_index("ix_preparations_mouvement_policy_id", table_name="preparations_mouvement")' in src


def test_suppression_salarie_avec_preparation_active_puis_close(session: Session):
    from fastapi import HTTPException
    from app import suppressions_api
    from app.models import Account
    from app.routers import users as users_router

    data = _seed_base(session)
    acc = Account(username="admin", password_hash="x", role="informatique")
    session.add(acc)
    session.flush()
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))

    u_del = User(matricule="ZZ-TEST-DEL-1", nom="Test", prenom="Un", entite_id=data["e1"].id, statut=EmployeeStatus.actif)
    u_lot = User(matricule="ZZ-TEST-DEL-2", nom="Test", prenom="Deux", entite_id=data["e1"].id, statut=EmployeeStatus.actif)
    u_v1 = User(matricule="ZZ-TEST-DEL-3", nom="Test", prenom="Trois", entite_id=data["e1"].id, statut=EmployeeStatus.actif)
    session.add_all([u_del, u_lot, u_v1])
    session.flush()

    p_del = PreparationMouvement(
        type="restitution", statut="a_signer", user_id=u_del.id,
        nouveaux_ids_json=[], anciens_json=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids_json=[], joindre_charte=False, policy_id=None, note=None,
        empreinte_etat="emp-del", cree_par="tech",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(hours=24),
    )
    session.add(p_del)
    session.flush()
    session.add(PreparationActif(preparation_id=p_del.id, asset_id=data["ancien"].id, role="ancien", destination="rendu"))
    p_lot = PreparationMouvement(
        type="restitution", statut="a_signer", user_id=u_lot.id,
        nouveaux_ids_json=[], anciens_json=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids_json=[], joindre_charte=False, policy_id=None, note=None,
        empreinte_etat="emp-lot", cree_par="tech",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(hours=24),
    )
    p_v1 = PreparationMouvement(
        type="restitution", statut="a_signer", user_id=u_v1.id,
        nouveaux_ids_json=[], anciens_json=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids_json=[], joindre_charte=False, policy_id=None, note=None,
        empreinte_etat="emp-v1", cree_par="tech",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(hours=24),
    )
    session.add_all([p_lot, p_v1])
    session.flush()

    # 1) Refus quand la preparation est active
    with pytest.raises(HTTPException) as exc_del:
        users_router.delete_user(u_del.id, session=session, account=acc)
    assert exc_del.value.status_code == 409

    res_lot_ko = users_router.delete_users_batch(
        users_router.SuppressionLot(ids=[u_lot.id], simulation=False),
        session=session, scope=scope, account=acc,
    )
    assert res_lot_ko["supprimes"] == []
    assert len(res_lot_ko["refuses"]) == 1

    with pytest.raises(Refus) as exc_v1:
        suppressions_api.preparer(session, "salarie_suppression", {"user_id": u_v1.id}, scope, profil="informatique")
    assert exc_v1.value.code == 409

    # 2) Close (annulee, signee, ou expiree meme encore a_signer) -> suppression autorisee et cascade propre
    preparations_service.annuler_preparation(session, scope, p_del.id, acteur="tech")
    p_lot.statut = "a_signer"
    p_lot.expire_le = datetime.utcnow() - timedelta(minutes=5)
    p_v1.statut = "expiree"
    p_v1.traite_le = datetime.utcnow()
    session.add_all([p_lot, p_v1])
    session.flush()

    users_router.delete_user(u_del.id, session=session, account=acc)
    assert session.get(User, u_del.id) is None
    assert session.get(PreparationMouvement, p_del.id) is None
    assert session.exec(select(PreparationActif).where(PreparationActif.preparation_id == p_del.id)).all() == []

    res_lot_ok = users_router.delete_users_batch(
        users_router.SuppressionLot(ids=[u_lot.id], simulation=False),
        session=session, scope=scope, account=acc,
    )
    assert res_lot_ok["supprimes"] == [u_lot.id]
    assert session.get(User, u_lot.id) is None
    assert session.get(PreparationMouvement, p_lot.id) is None

    prep_v1 = suppressions_api.preparer(
        session, "salarie_suppression", {"user_id": u_v1.id}, scope, profil="informatique",
    )
    exec_v1 = suppressions_api.executer(
        session, "salarie_suppression", prep_v1["contenu"], scope,
        profil="informatique", etat_attendu=prep_v1["etat"],
    )
    assert exec_v1["id"] == u_v1.id
    assert session.get(User, u_v1.id) is None
    assert session.get(PreparationMouvement, p_v1.id) is None


def test_import_undo_salarie_preparation_active_puis_close(session: Session):
    from app import import_undo
    from app.models import ImportLot

    data = _seed_base(session)
    scope = Scope(globale=False, ids=frozenset({data["e1"].id}))
    u_imp = User(matricule="ZZ-TEST-IMP-U1", nom="Imp", prenom="Salarie", entite_id=data["e1"].id, statut=EmployeeStatus.actif)
    session.add(u_imp)
    session.flush()

    lot = ImportLot(
        kind="salaries", cree_par="admin", statut="actif", nb_creees=1,
        elements={"ids": {"salarie": [u_imp.id]}},
    )
    session.add(lot)
    session.flush()

    prep = PreparationMouvement(
        type="restitution", statut="a_signer", user_id=u_imp.id,
        nouveaux_ids_json=[], anciens_json=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
        besoin_ids_json=[], joindre_charte=False, policy_id=None, note=None,
        empreinte_etat="emp-imp", cree_par="tech",
        cree_le=datetime.utcnow(), expire_le=datetime.utcnow() + timedelta(hours=24),
    )
    session.add(prep)
    session.flush()
    analyse_ko = import_undo.analyser(session, lot, scope)
    assert not analyse_ko["annulable"]
    assert any("preparation" in b.lower() or "pr\u00e9paration" in b.lower() for b in analyse_ko["bloquants"])

    # Preparation expiree mais encore a_signer compte comme close
    prep.expire_le = datetime.utcnow() - timedelta(minutes=1)
    session.add(prep)
    session.flush()

    analyse_ok = import_undo.analyser(session, lot, scope)
    assert analyse_ok["annulable"]
    undo_res = import_undo.annuler(session, lot, "tech", commit=False)
    session.flush()
    assert undo_res["supprimes"] >= 1
    assert session.get(User, u_imp.id) is None
    assert session.get(PreparationMouvement, prep.id) is None


def test_charte_hors_portee_refusee_et_masquee(session: Session):
    from app.models import Policy

    data = _seed_base(session)
    scope_e1 = Scope(globale=False, ids=frozenset({data["e1"].id}))
    pol_e2 = Policy(
        titre="Charte E2", version="1.0", fichier_ref="charte-e2.pdf",
        sha256="b" * 64, statut="active", entite_id=data["e2"].id,
    )
    session.add(pol_e2)
    session.flush()

    with pytest.raises(Refus) as exc:
        preparations_service.creer_preparation_echange(
            session, scope_e1, data["u1"],
            nouveaux_ids=[data["nouveau"].id],
            anciens=[{"asset_id": data["ancien"].id, "destination": "rendu"}],
            besoin_ids=[], joindre_charte=True, policy_id=pol_e2.id, note=None, cree_par="tech",
        )
    assert exc.value.code == 422
    assert "Charte inconnue" in exc.value.message

    assert confirmations._charte_echange_lue(
        session, {"joindre_charte": True, "policy_id": pol_e2.id}, data["u1"], scope_e1,
    ) == "introuvable"


def test_carte_restitution_masque_materiel_hors_portee(session: Session):
    data = _seed_base(session)
    a_e2 = Asset(
        type="PC", marque="Dell", modele="E2", numero_serie="DEMO-SN-E2-R",
        identifiant_interne="DEMO-E2-REST", entite_id=data["e2"].id, statut=AssetStatus.affecte,
    )
    session.add(a_e2)
    session.flush()
    rem = Assignment(user_id=data["u1"].id, cree_par="admin")
    session.add(rem)
    session.flush()
    session.add(AssignmentAsset(assignment_id=rem.id, asset_id=a_e2.id))
    session.flush()

    scope_e1 = Scope(globale=False, ids=frozenset({data["e1"].id}))
    txt_cible = confirmations._materiel_lu(
        session, "restitutions_preparations", {"asset_ids": [a_e2.id]}, scope_e1, user=data["u1"],
    )
    assert txt_cible == f"{a_e2.id} : introuvable"
    assert "DEMO-E2-REST" not in txt_cible

    txt_tout = confirmations._materiel_lu(
        session, "restitutions_preparations", {}, scope_e1, user=data["u1"],
    )
    assert f"{a_e2.id} : introuvable" in txt_tout
    assert "DEMO-E2-REST" not in txt_tout
    assert "DEMO-SN-E2-R" not in txt_tout


def test_expirer_et_purger_tri_et_verrou_suppression():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "preparations_service.py").read_text(encoding="utf-8")
    bloc = src.split("def expirer_et_purger", 1)[1].split("def actifs_dans_preparation_active", 1)[0]
    assert bloc.count("order_by(PreparationMouvement.id)") == 2
    assert bloc.count("with_for_update(skip_locked=True)") == 2



