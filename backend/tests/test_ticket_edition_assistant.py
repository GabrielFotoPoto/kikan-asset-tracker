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
"""Lot 3 API assistant : modifier nature, criticite ou materiel d'un ticket par reference, sous carte.
Donnees fictives uniquement (ZZ-TEST-*, DEMO-PC-*, @exemple.test). ASCII strict.
"""
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import BackgroundTasks, HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import apitoken, confirmation_regles, confirmations, tickets as svc  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import (Account, ApiDelegation, ApiToken, Asset, AssetStatus, Assignment, AssignmentAsset, Confirmation,  # noqa: E402
                        Entite, Role, Ticket, TicketCorrectif, TicketNature, User, utcnow)
from app.routers import api_v1  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_correctifs_nature_delais import session_db as base_tickets  # noqa: E402,F401

OUVERTURE = datetime(2026, 12, 18, 10, 0, 0)


@pytest.fixture()
def base(base_tickets, monkeypatch):  # noqa: F811
    s, acc, audits = base_tickets
    monkeypatch.setattr(svc, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(api_v1, "audit", svc.audit)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    e1 = Entite(code="ENT1", nom="Entite Un")
    e2 = Entite(code="ENT2", nom="Entite Deux")
    s.add(e1)
    s.add(e2)
    s.commit()
    s.refresh(e1)
    s.refresh(e2)
    u1 = User(matricule="ZZ-TEST-U1", nom="Un", prenom="Alice", email="alice.un@exemple.test", entite_id=e1.id)
    u2 = User(matricule="ZZ-TEST-U2", nom="Deux", prenom="Bob", email="bob.deux@exemple.test", entite_id=e1.id)
    s.add(u1)
    s.add(u2)
    s.commit()
    s.refresh(u1)
    s.refresh(u2)
    a1 = Asset(identifiant_interne="DEMO-PC-1", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
    a2 = Asset(identifiant_interne="DEMO-PC-2", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
    a_hors = Asset(identifiant_interne="DEMO-PC-9", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e2.id)
    s.add(a1)
    s.add(a2)
    s.add(a_hors)
    s.commit()
    s.refresh(a1)
    s.refresh(a2)
    s.refresh(a_hors)
    t_ouvert = svc.creer_ticket(
        s, acc, nature_code="panne_materiel", titre="ZZ-TEST-3 Ticket ouvert", criticite="moyenne",
        user_id=u1.id, asset_id=a1.id, canal="it",
    )
    t_hors = svc.creer_ticket(
        s, acc, nature_code="panne_materiel", titre="ZZ-TEST-HORS", criticite="faible",
        entite_id_override=e2.id, canal="it",
    )
    t_sec = svc.creer_ticket(
        s, acc, nature_code="panne_materiel", titre="ZZ-TEST-SEC", criticite="haute",
        signaler_securite=True, entite_id_override=e1.id, canal="it",
    )
    t_clos = svc.creer_ticket(
        s, acc, nature_code="panne_materiel", titre="ZZ-TEST-CLOS", criticite="moyenne",
        entite_id_override=e1.id, canal="it",
    )
    svc.changer_statut(s, acc, t_clos.id, "en_cours")
    svc.changer_statut(s, acc, t_clos.id, "resolu")
    svc.changer_statut(s, acc, t_clos.id, "ferme")
    s.commit()
    return {
        "session": s, "acc": acc, "audits": audits,
        "e1": e1, "e2": e2, "u1": u1, "u2": u2, "a1": a1, "a2": a2, "a_hors": a_hors,
        "t_ouvert": t_ouvert, "t_hors": t_hors, "t_sec": t_sec, "t_clos": t_clos,
    }


def _assistant(session, droits, *, role=Role.informatique, entite_ids=None):
    uname = f"it.{secrets.token_hex(4)}@exemple.test"
    acc = Account(username=uname, nom_affiche="IT Assistant", password_hash="x", role=role, actif=True,
                  portee_globale=entite_ids is None)
    session.add(acc)
    session.commit()
    session.refresh(acc)
    jeton = ApiToken(nom="ZZ Assistant", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
                     droits=",".join(droits), portee_globale=entite_ids is None,
                     expire_le=date.today() + timedelta(days=30), cree_par="it.assistant@exemple.test",
                     confirmation_requise=True, roles_delegants=role.value if isinstance(role, Role) else role)
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    deleg = ApiDelegation(secret_hash=secrets.token_hex(16), token_id=jeton.id, account_id=acc.id, jti="jti-test",
                          expire_le=utcnow() + timedelta(hours=1))
    session.add(deleg)
    session.commit()
    session.refresh(deleg)
    scope = GLOBAL if entite_ids is None else Scope(globale=False, ids=frozenset(entite_ids))
    effectifs = confirmation_regles.droits_effectifs(jeton.droits, acc.role.value, jeton.roles_delegants)
    return ApiAuth(token=jeton, scope=scope, droits=effectifs, delegation=deleg, account=acc), acc, jeton, deleg


def _outil(session, droits, *, entite_ids=None):
    jeton = ApiToken(nom="ZZ Outil", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
                     droits=",".join(droits), portee_globale=entite_ids is None,
                     expire_le=date.today() + timedelta(days=30), cree_par="tech.test",
                     confirmation_requise=False)
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    scope = GLOBAL if entite_ids is None else Scope(globale=False, ids=frozenset(entite_ids))
    return ApiAuth(token=jeton, scope=scope, droits=frozenset(droits))


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    return exc.value.status_code, exc.value.detail


def test_regles_et_droits_edition_ticket():
    assert "tickets_edition" in apitoken.DROITS
    assert ("PATCH", "/v1/tickets/{reference}") in confirmation_regles.CONFIRMABLES
    assert ("PUT", "/v1/tickets/{id_externe}") not in confirmation_regles.CONFIRMABLES
    assert confirmation_regles.DROIT_ECRITURE["ticket_edition"] == "tickets_edition"
    assert "tickets_edition" in confirmation_regles.DROITS_RESERVES_ASSISTANT
    assert "tickets_edition" in confirmation_regles.ROLE_DROITS["informatique"]
    assert "tickets_edition" not in confirmation_regles.ROLE_DROITS["rh"]
    assert "tickets_edition" not in confirmation_regles.ROLE_DROITS["lecture"]


def test_assistant_simule_criticite_carte_avant_apres_et_valide(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    scellees = []
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: scellees.extend(traces))
    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})

    corps = api_v1.TicketEditionIn(criticite="haute")
    sim = api_v1.patch_ticket_v1(None, t.reference, corps, BackgroundTasks(), dry_run=True, auth=auth, session=s)
    assert sim["simulation"] is True and sim["resultat"] == "modifie" and sim["id"] is None
    assert sim["reference"] == t.reference
    conf_info = sim["confirmation"]
    assert conf_info["operation"] == "ticket_edition.modifier"
    recap = {l["champ"]: l["valeur"] for l in conf_info["recapitulatif"]}
    assert recap["criticite_precedente"] == "moyenne"
    assert recap["criticite"] == "haute"
    # Rien ecrit avant le clic
    s.refresh(t)
    assert t.criticite == "moyenne"

    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=conf_info["empreinte"], ip=None)
    valide = confirmations.valider(s, conf_info["id"], clic)
    assert valide["statut"] == "validee" and valide["resultat"] == "modifie"
    s.refresh(t)
    assert t.criticite == "haute"
    assert any(a["action"] == "api_ticket_edition" and a.get("confirme_par") == acc.username for a in scellees)

    # Rejeu sans changement -> inchange sans carte
    rejeu = api_v1.patch_ticket_v1(None, t.reference, corps, BackgroundTasks(), dry_run=True, auth=auth, session=s)
    assert rejeu["resultat"] == "inchange" and rejeu.get("confirmation") is None


def test_assistant_simule_nature_et_materiel_et_detachement(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    a2 = base["a2"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)
    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})

    corps = api_v1.TicketEditionIn(nature_code="incident_logiciel", asset_identifiant=a2.identifiant_interne)
    sim = api_v1.patch_ticket_v1(None, t.reference, corps, BackgroundTasks(), dry_run=True, auth=auth, session=s)
    recap = {l["champ"]: l["valeur"] for l in sim["confirmation"]["recapitulatif"]}
    assert recap["nature_precedente"] == "panne_materiel"
    assert recap["nature_code"] == "incident_logiciel"
    assert recap["materiel_precedent"] == "DEMO-PC-1"
    assert recap["materiel"] == "DEMO-PC-2"

    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim["confirmation"]["id"], clic)
    s.refresh(t)
    assert t.nature_code == "incident_logiciel" and t.asset_id == a2.id

    # Detacher le materiel avec null
    detache = api_v1.TicketEditionIn.model_validate({"asset_identifiant": None})
    sim2 = api_v1.patch_ticket_v1(None, t.reference, detache, BackgroundTasks(), dry_run=True, auth=auth, session=s)
    recap2 = {l["champ"]: l["valeur"] for l in sim2["confirmation"]["recapitulatif"]}
    assert recap2["materiel_precedent"] == "DEMO-PC-2"
    assert recap2["materiel"] == "aucun"
    clic2 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim2["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim2["confirmation"]["id"], clic2)
    s.refresh(t)
    assert t.asset_id is None


def test_assistant_materiel_hors_portee_404_sans_echo(base):
    s = base["session"]
    t = base["t_ouvert"]
    auth, _, _, _ = _assistant(s, {"tickets_edition"}, entite_ids=[base["e1"].id])
    corps = api_v1.TicketEditionIn(asset_identifiant="DEMO-PC-9")
    status, detail = _refus(api_v1.patch_ticket_v1, None, t.reference, corps, BackgroundTasks(),
                            dry_run=True, auth=auth, session=s)
    assert status == 404
    assert "DEMO-PC-9" not in str(detail)
    assert s.exec(select(Confirmation)).all() == []


def test_assistant_droits_dry_run_hors_perimetre_et_champs_interdits(base):
    s = base["session"]
    t = base["t_ouvert"]
    corps = api_v1.TicketEditionIn(criticite="haute")

    # Jeton sans tickets_edition (meme avec tickets_ecriture ou tickets_suivi_ecriture) -> 403
    sans, _, _, _ = _assistant(s, {"tickets_suivi_ecriture", "tickets_lecture"})
    assert _refus(api_v1.patch_ticket_v1, None, t.reference, corps, BackgroundTasks(),
                  dry_run=True, auth=sans, session=s)[0] == 403

    # Sans dry_run=true -> 403
    auth, _, _, _ = _assistant(s, {"tickets_edition"}, entite_ids=[base["e1"].id])
    assert _refus(api_v1.patch_ticket_v1, None, t.reference, corps, BackgroundTasks(),
                  dry_run=False, auth=auth, session=s)[0] == 403

    # Delegant RH -> 403
    rh, _, _, _ = _assistant(s, {"tickets_edition"}, role=Role.rh, entite_ids=[base["e1"].id])
    assert _refus(api_v1.patch_ticket_v1, None, t.reference, corps, BackgroundTasks(),
                  dry_run=True, auth=rh, session=s)[0] == 403

    # Ticket hors portee -> 404
    assert _refus(api_v1.patch_ticket_v1, None, base["t_hors"].reference, corps, BackgroundTasks(),
                  dry_run=True, auth=auth, session=s)[0] == 404

    # Ticket de securite -> 403
    assert _refus(api_v1.patch_ticket_v1, None, base["t_sec"].reference, corps, BackgroundTasks(),
                  dry_run=True, auth=auth, session=s)[0] == 403

    # Ticket clos -> 409
    assert _refus(api_v1.patch_ticket_v1, None, base["t_clos"].reference, corps, BackgroundTasks(),
                  dry_run=True, auth=auth, session=s)[0] == 409

    # Champs hors perimetre (titre, demandeur) -> 422
    with pytest.raises(ValidationError):
        api_v1.TicketEditionIn(titre="Interdit")
    with pytest.raises(ValidationError):
        api_v1.TicketEditionIn(demandeur_email="alice.un@exemple.test")

    assert s.exec(select(Confirmation)).all() == []


def test_assistant_situation_modifiee_ou_droit_retire_entre_carte_et_clic(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)
    auth, acc, jeton, deleg = _assistant(s, {"tickets_edition"})

    # 1. Ticket modifie entre carte et clic -> 409, rien d'ecrit
    sim1 = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(criticite="haute"),
                                  BackgroundTasks(), dry_run=True, auth=auth, session=s)
    svc.modifier_ticket(s, base["acc"], t.id, criticite="faible")
    clic1 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim1["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim1["confirmation"]["id"], clic1)[0] == 409
    s.refresh(t)
    assert t.criticite == "faible"

    # 2. Droit retire entre carte et clic -> 403
    sim2 = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(criticite="critique"),
                                  BackgroundTasks(), dry_run=True, auth=auth, session=s)
    jeton.droits = "tickets_lecture"
    s.add(jeton)
    s.commit()
    clic2 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim2["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim2["confirmation"]["id"], clic2)[0] == 403
    s.refresh(t)
    assert t.criticite == "faible"


def test_assistant_materiel_hors_affectation_et_outil_direct(base):
    s = base["session"]
    t = base["t_ouvert"]
    a2 = base["a2"]
    # Affecter a2 a u2 (autre salarie que u1)
    a2.statut = AssetStatus.affecte
    s.add(a2)
    remise = Assignment(user_id=base["u2"].id, statut="en_cours")
    s.add(remise)
    s.commit()
    s.refresh(remise)
    s.add(AssignmentAsset(assignment_id=remise.id, asset_id=a2.id))
    s.commit()

    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})
    # Sans materiel_hors_affectation -> 409
    assert _refus(api_v1.patch_ticket_v1, None, t.reference,
                  api_v1.TicketEditionIn(asset_identifiant="DEMO-PC-2"),
                  BackgroundTasks(), dry_run=True, auth=auth, session=s)[0] == 409

    # Jeton outil (meme avec tickets_ecriture ou tickets_edition) -> 403, rien d'ecrit
    for droit in ("tickets_ecriture", "tickets_edition"):
        outil = _outil(s, {droit})
        assert _refus(api_v1.patch_ticket_v1, None, t.reference, api_v1.TicketEditionIn(criticite="haute"),
                      BackgroundTasks(), dry_run=False, auth=outil, session=s)[0] == 403
        assert _refus(api_v1.patch_ticket_v1, None, t.reference, api_v1.TicketEditionIn(criticite="haute"),
                      BackgroundTasks(), dry_run=True, auth=outil, session=s)[0] == 403
    s.refresh(t)
    assert t.criticite == "moyenne"


def test_assistant_refuse_nature_signale_securite_simulation_et_clic(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)
    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})

    # 1. Simulation avec nature qui signale la securite -> 403, sans carte ni ecriture
    assert _refus(api_v1.patch_ticket_v1, None, t.reference,
                  api_v1.TicketEditionIn(nature_code="message_suspect"),
                  BackgroundTasks(), dry_run=True, auth=auth, session=s)[0] == 403
    assert s.exec(select(Confirmation)).all() == []
    s.refresh(t)
    assert t.nature_code == "panne_materiel" and t.niveau_securite == "aucun"

    # 2. Nature bascule en signale_securite=True entre la simulation et le clic -> 403 au clic, rien d'ecrit
    sim = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(nature_code="incident_logiciel"),
                                 BackgroundTasks(), dry_run=True, auth=auth, session=s)
    nat = s.exec(select(TicketNature).where(TicketNature.code == "incident_logiciel")).first()
    nat.signale_securite = True
    s.add(nat)
    s.commit()

    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim["confirmation"]["id"], clic)[0] == 403
    s.refresh(t)
    assert t.nature_code == "panne_materiel" and t.niveau_securite == "aucun"


def test_assistant_carte_et_empreinte_suivi_correctif_et_echeance(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)
    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})

    # 1. Passage vers une nature avec suivi_correctif -> carte montre suivi et echeance avant/apres
    sim1 = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(nature_code="correctif_securite"),
                                  BackgroundTasks(), dry_run=True, auth=auth, session=s)
    recap1 = {l["champ"]: l["valeur"] for l in sim1["confirmation"]["recapitulatif"]}
    assert recap1["suivi_correctif_precedent"] == "inactif"
    assert recap1["suivi_correctif"] == "actif"
    assert recap1["echeance_precedente"] == "aucune"
    assert recap1["echeance"] != "aucune"

    clic1 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim1["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim1["confirmation"]["id"], clic1)
    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True
    ech_initiale = cor.echeance_le

    # 2. Changement de criticite sur un ticket suivi -> carte montre l'echeance avant/apres
    # D'abord passer en faible (delai long), puis tester faible -> haute (delai court)
    svc.modifier_ticket(s, base["acc"], t.id, criticite="faible")
    s.refresh(cor)
    ech_faible = cor.echeance_le

    sim2 = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(criticite="haute"),
                                  BackgroundTasks(), dry_run=True, auth=auth, session=s)
    recap2 = {l["champ"]: l["valeur"] for l in sim2["confirmation"]["recapitulatif"]}
    assert recap2["echeance_precedente"] == ech_faible.isoformat()
    assert recap2["echeance"] != ech_faible.isoformat()

    # 3. Echeance modifiee sur le suivi correctif entre carte et clic -> 409, rien d'ecrit
    cor.echeance_le = ech_faible + timedelta(days=5)
    s.add(cor)
    s.commit()
    clic2 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim2["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim2["confirmation"]["id"], clic2)[0] == 409
    s.refresh(t)
    assert t.criticite == "faible"
    assert ech_initiale != ech_faible


def test_assistant_materiel_precedent_hors_portee_chaine_vide_et_hors_affectation(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    a1, a2, a_hors = base["a1"], base["a2"], base["a_hors"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)

    # 5a. Ticket de e1 attache a a_hors (entite e2) : l'assistant limite a e1 ne doit pas voir l'identifiant DEMO-PC-9
    t.asset_id = a_hors.id
    s.add(t)
    s.commit()
    auth_e1, _, _, _ = _assistant(s, {"tickets_edition"}, entite_ids=[base["e1"].id])
    sim_hors = api_v1.patch_ticket_v1(None, t.reference, api_v1.TicketEditionIn(asset_identifiant=a2.identifiant_interne),
                                      BackgroundTasks(), dry_run=True, auth=auth_e1, session=s)
    recap_hors = {l["champ"]: l["valeur"] for l in sim_hors["confirmation"]["recapitulatif"]}
    assert recap_hors["materiel_precedent"] == "materiel hors perimetre"
    assert "DEMO-PC-9" not in str(sim_hors)

    # Remettre a1 sur t pour la suite
    t.asset_id = a1.id
    s.add(t)
    s.commit()

    # 5b. Chaine vide sur asset_identifiant ou asset_id_externe -> 422 (seul null detache)
    auth, acc, _, deleg = _assistant(s, {"tickets_edition"})
    for payload in ({"asset_identifiant": ""}, {"asset_identifiant": "   "}, {"asset_id_externe": ""}):
        corps_vide = api_v1.TicketEditionIn.model_validate(payload)
        assert _refus(api_v1.patch_ticket_v1, None, t.reference, corps_vide,
                      BackgroundTasks(), dry_run=True, auth=auth, session=s)[0] == 422

    # 5c. materiel_hors_affectation=True alors que a2 est en stock (non affecte a un autre salarie) :
    # ne doit figurer ni dans la carte ni dans les traces d'audit
    scellees = []
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: scellees.extend(traces))
    corps_stock = api_v1.TicketEditionIn(asset_identifiant=a2.identifiant_interne, materiel_hors_affectation=True)
    sim_stock = api_v1.patch_ticket_v1(None, t.reference, corps_stock,
                                       BackgroundTasks(), dry_run=True, auth=auth, session=s)
    recap_stock = {l["champ"]: l["valeur"] for l in sim_stock["confirmation"]["recapitulatif"]}
    assert recap_stock.get("materiel_hors_affectation") is None
    clic_stock = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim_stock["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim_stock["confirmation"]["id"], clic_stock)
    assert not any(a["action"] == "ticket_materiel_hors_affectation" for a in scellees)


def test_assistant_refus_au_clic_securite_clos_portee_materiel(base, monkeypatch):
    s = base["session"]
    t = base["t_ouvert"]
    a1, a2, e1, e2 = base["a1"], base["a2"], base["e1"], base["e2"]
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: None)

    def _simuler_et_cliquer(auth_sim, acc_clic, deleg_clic, corps, muter):
        sim = api_v1.patch_ticket_v1(None, t.reference, corps, BackgroundTasks(),
                                     dry_run=True, auth=auth_sim, session=s)
        muter()
        clic = confirmations.Clic(account=acc_clic, jti=deleg_clic.jti,
                                  empreinte=sim["confirmation"]["empreinte"], ip=None)
        code, _ = _refus(confirmations.valider, s, sim["confirmation"]["id"], clic)
        s.refresh(t)
        assert t.criticite == "moyenne" and t.asset_id == a1.id
        return code

    # 1. Ticket devenu securite avant le clic -> 404 neutre, rien d'ecrit
    auth, acc, jeton, deleg = _assistant(s, {"tickets_edition"})
    assert _simuler_et_cliquer(
        auth, acc, deleg, api_v1.TicketEditionIn(criticite="haute"),
        lambda: (setattr(t, "niveau_securite", "signale"), s.add(t), s.commit()),
    ) == 404
    t.niveau_securite = "aucun"
    s.add(t)
    s.commit()

    # 2. Ticket clos avant le clic -> 409, rien d'ecrit
    assert _simuler_et_cliquer(
        auth, acc, deleg, api_v1.TicketEditionIn(criticite="haute"),
        lambda: (setattr(t, "statut", "ferme"), s.add(t), s.commit()),
    ) == 409
    t.statut = "ouvert"
    s.add(t)
    s.commit()

    # 3. Portee reduite avant le clic -> 404, rien d'ecrit
    def _reduire_portee():
        jeton.portee_globale = False
        s.add(jeton)
        s.commit()
    assert _simuler_et_cliquer(auth, acc, deleg, api_v1.TicketEditionIn(criticite="haute"), _reduire_portee) == 404

    # 4. Materiel sorti de la portee avant le clic -> 404, rien d'ecrit
    auth_e1, acc_e1, _, deleg_e1 = _assistant(s, {"tickets_edition"}, entite_ids=[e1.id])
    assert _simuler_et_cliquer(
        auth_e1, acc_e1, deleg_e1, api_v1.TicketEditionIn(asset_identifiant=a2.identifiant_interne),
        lambda: (setattr(a2, "entite_id", e2.id), s.add(a2), s.commit()),
    ) == 404
    a2.entite_id = e1.id
    s.add(a2)
    s.commit()

    # 5. Materiel supprime avant le clic -> 404, rien d'ecrit
    assert _simuler_et_cliquer(
        auth_e1, acc_e1, deleg_e1, api_v1.TicketEditionIn(asset_identifiant=a2.identifiant_interne),
        lambda: (s.delete(a2), s.commit()),
    ) == 404
