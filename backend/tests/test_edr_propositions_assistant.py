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
"""Lot B API assistant : lecture des propositions EDR sur /v1 pour l'assistant informatique seul.
Donnees fictives ZZ-TEST-* / DEMO-PC-* uniquement. ASCII strict.
"""
from datetime import date, datetime, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine  # noqa: E402

from app import apitoken, auth as auth_svc, confirmation_regles, edr_propositions, lectures_regles, tickets as svc  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    ApiDelegation,
    ApiToken,
    Asset,
    EdrMachine,
    EdrMachineCve,
    EdrSource,
    Entite,
    Role,
    Setting,
    Ticket,
    TicketCorrectif,
    TicketNature,
    utcnow,
)
from app.routers import api_v1, api_v1_correctifs_appareils, integrations  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

NOW = datetime(2026, 12, 31, 12, 0, 0)


@pytest.fixture()
def base(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    scellees: list[dict] = []

    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    monkeypatch.setattr(
        edr_propositions, "audit_scelle",
        lambda _s, actor, action, target=None, ip=None, detail=None, **_kw: scellees.append(
            {"actor": actor, "action": action, "target": target, "ip": ip, "detail": detail}
        ),
    )
    monkeypatch.setattr(api_v1, "audit", lambda *_a, **_k: None)
    monkeypatch.setattr(
        api_v1, "audit_lecture",
        lambda actor, action, target=None, ip=None, detail=None, **_kw: scellees.append(
            {"actor": actor, "action": action, "target": target, "ip": ip, "detail": detail}
        ),
    )
    monkeypatch.setattr(api_v1_correctifs_appareils, "_auditer_lecture", lambda *_a, **_k: None)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setattr(svc, "audit", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "audit_scelle", lambda _s, *a, **k: None)
    monkeypatch.setattr(svc, "sceller", lambda _s, traces, **_k: None)
    monkeypatch.setattr(svc, "ecrire_dans_session", lambda _s, *a, **k: None)
    seq = {"n": 0}

    def fake_ref(_s, annee):
        seq["n"] += 1
        return f"TKT-{annee}-{seq['n']:04d}"

    monkeypatch.setattr(svc, "prochaine_reference", fake_ref)

    with Session(engine) as s:
        s.add(Setting(key="edr_actif", value="1"))
        s.add(TicketNature(code="panne_materiel", libelle="Panne materiel", signale_securite=False,
                           suivi_correctif=False, actif=True, ordre=10))
        s.add(TicketNature(code="correctif_securite", libelle="Correctif de securite", signale_securite=False,
                           suivi_correctif=True, actif=True, ordre=65))
        e1 = Entite(code="ENT1", nom="Entite Un")
        e2 = Entite(code="ENT2", nom="Entite Deux")
        s.add(e1)
        s.add(e2)
        s.commit()
        s.refresh(e1)
        s.refresh(e2)

        it_resp = Account(username="it.resp@exemple.test", nom_affiche="IT Resp", password_hash="x",
                          role=Role.informatique, actif=True, portee_globale=True)
        s.add(it_resp)
        s.commit()
        s.refresh(it_resp)

        a1 = Asset(identifiant_interne="DEMO-PC-1", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
        a2 = Asset(identifiant_interne="DEMO-PC-2", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e2.id)
        s.add(a1)
        s.add(a2)
        s.commit()
        s.refresh(a1)
        s.refresh(a2)

        src = EdrSource(nom="ZZ-TEST-EDR", type="csv", actif=True, derniere_lecture_le=NOW)
        s.add(src)
        s.commit()
        s.refresh(src)

        m1 = EdrMachine(source_id=src.id, id_edr="edr-1", nom="DEMO-PC-1", nom_hote="demo-pc-1.exemple.test",
                        derniere_vue_le=NOW, actif=True)
        m2 = EdrMachine(source_id=src.id, id_edr="edr-2", nom="DEMO-PC-2", nom_hote="demo-pc-2.exemple.test",
                        derniere_vue_le=NOW, actif=True)
        s.add(m1)
        s.add(m2)
        s.commit()
        s.refresh(m1)
        s.refresh(m2)

        s.add(EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-0001"))
        s.add(EdrMachineCve(machine_id=m2.id, cve_id="CVE-2026-0001"))

        t_cor = svc.creer_ticket(s, it_resp, nature_code="correctif_securite", titre="ZZ-TEST-EDR Correctif",
                                 criticite="haute", entite_id_override=e1.id, canal="it")
        cor = s.get(TicketCorrectif, t_cor.id)
        cor.avis_copie = json.dumps({"cves": ["CVE-2026-0001"], "logiciels": [], "titre": "Avis test"})
        s.add(cor)

        t_autre = svc.creer_ticket(s, it_resp, nature_code="panne_materiel", titre="ZZ-TEST-AUTRE",
                                   criticite="moyenne", entite_id_override=e1.id, canal="it")
        t_sec = svc.creer_ticket(s, it_resp, nature_code="correctif_securite", titre="ZZ-TEST-SEC",
                                 criticite="haute", signaler_securite=True, entite_id_override=e1.id, canal="it")
        t_hors = svc.creer_ticket(s, it_resp, nature_code="correctif_securite", titre="ZZ-TEST-HORS",
                                  criticite="haute", entite_id_override=e2.id, canal="it")
        s.commit()

        yield {
            "session": s, "scellees": scellees, "it_resp": it_resp,
            "e1": e1, "e2": e2, "a1": a1, "a2": a2,
            "t_cor": t_cor, "t_autre": t_autre, "t_sec": t_sec, "t_hors": t_hors,
        }


def _assistant(session, droits, *, responsable: Account, delegant: Account | None = None,
               entite_ids: list[int] | None = None):
    acc = delegant or responsable
    jeton = ApiToken(
        nom="ZZ Assistant EDR", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
        droits=",".join(droits), portee_globale=entite_ids is None,
        expire_le=date.today() + timedelta(days=30), cree_par=responsable.username,
        cree_par_account_id=responsable.id, confirmation_requise=True,
        roles_delegants=getattr(acc.role, "value", acc.role),
    )
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    deleg = ApiDelegation(secret_hash=secrets.token_hex(16), token_id=jeton.id, account_id=acc.id, jti="jti-test",
                          expire_le=utcnow() + timedelta(hours=1))
    session.add(deleg)
    session.commit()
    session.refresh(deleg)
    scope = GLOBAL if entite_ids is None else Scope(globale=False, ids=frozenset(entite_ids))
    effectifs = confirmation_regles.droits_effectifs(jeton.droits, getattr(acc.role, "value", acc.role),
                                                     jeton.roles_delegants)
    return ApiAuth(token=jeton, scope=scope, droits=effectifs, delegation=deleg, account=acc, ip="192.0.2.10"), jeton


def _outil(session, droits, *, responsable: Account):
    jeton = ApiToken(
        nom="ZZ Outil", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
        droits=",".join(droits), portee_globale=True, expire_le=date.today() + timedelta(days=30),
        cree_par=responsable.username, cree_par_account_id=responsable.id, confirmation_requise=False,
    )
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    return ApiAuth(token=jeton, scope=GLOBAL, droits=frozenset(droits), ip="192.0.2.10")


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    return exc.value.status_code, exc.value.detail


def test_regles_droit_edr_propositions_lecture():
    assert "edr_propositions_lecture" in apitoken.DROITS
    assert "edr_propositions_lecture" in confirmation_regles.ROLE_DROITS["informatique"]
    assert "edr_propositions_lecture" not in confirmation_regles.ROLE_DROITS["rh"]
    assert "edr_propositions_lecture" not in confirmation_regles.ROLE_DROITS["lecture"]
    assert "GET /v1/tickets/{reference}/correctif/propositions-edr" in lectures_regles.LECTURES_TRACEES

    # Outil ne peut jamais recevoir edr_propositions_lecture a la creation
    with pytest.raises(HTTPException) as exc:
        integrations._verifier_usage("outil", [], True, ["edr_propositions_lecture"])
    assert exc.value.status_code == 422


def test_assistant_informatique_lit_propositions_edr_et_trace(base):
    s = base["session"]
    auth, _ = _assistant(s, {"edr_propositions_lecture"}, responsable=base["it_resp"])
    out = api_v1.get_propositions_edr_v1(
        base["t_cor"].reference, page=1, par_page=50, niveau=None, auth=auth, session=s,
    )
    assert out.ticket_reference == base["t_cor"].reference
    assert out.total_propositions == 2
    assert {p.nom for p in out.propositions} == {"DEMO-PC-1", "DEMO-PC-2"}
    assert len(base["scellees"]) == 1
    trace = base["scellees"][0]
    assert trace["action"] == "edr_propositions_lecture"
    assert trace["actor"] == "api:ZZ Assistant EDR"
    assert "DEMO-PC-1" not in (trace.get("detail") or "")
    assert "CVE-2026-0001" not in (trace.get("detail") or "")

    # Portee limitee a e1 : ne voit que DEMO-PC-1
    base["scellees"].clear()
    auth_e1, _ = _assistant(s, {"edr_propositions_lecture"}, responsable=base["it_resp"],
                            entite_ids=[base["e1"].id])
    out_e1 = api_v1.get_propositions_edr_v1(
        base["t_cor"].reference, page=1, par_page=50, niveau=None, auth=auth_e1, session=s,
    )
    assert [p.nom for p in out_e1.propositions] == ["DEMO-PC-1"]


def test_edr_propositions_refus_sans_droit_outil_et_perte_role(base):
    s = base["session"]
    ref = base["t_cor"].reference

    # 1. Assistant sans le droit -> 404
    sans, _ = _assistant(s, {"correctifs_lecture", "tickets_lecture"}, responsable=base["it_resp"])
    assert _refus(api_v1.get_propositions_edr_v1,
                  ref, page=1, par_page=50, niveau=None, auth=sans, session=s)[0] == 404

    # 2. Jeton outil -> 403
    outil = _outil(s, {"edr_lecture", "correctifs_lecture"}, responsable=base["it_resp"])
    assert _refus(api_v1.get_propositions_edr_v1,
                  ref, page=1, par_page=50, niveau=None, auth=outil, session=s)[0] == 403

    # 3. Responsable perd le role informatique -> 404 tout de suite (meme avec autre delegant IT)
    autre_it = Account(username="autre.it@exemple.test", nom_affiche="Autre IT", password_hash="x",
                       role=Role.informatique, actif=True, portee_globale=True)
    s.add(autre_it)
    s.commit()
    s.refresh(autre_it)
    auth_droit, _ = _assistant(s, {"edr_propositions_lecture"}, responsable=base["it_resp"], delegant=autre_it)
    base["it_resp"].role = Role.rh
    s.add(base["it_resp"])
    s.commit()
    assert _refus(api_v1.get_propositions_edr_v1,
                  ref, page=1, par_page=50, niveau=None, auth=auth_droit, session=s)[0] == 404

    # 4. Responsable desactive -> 404 tout de suite
    base["it_resp"].role = Role.informatique
    base["it_resp"].actif = False
    s.add(base["it_resp"])
    s.commit()
    assert _refus(api_v1.get_propositions_edr_v1,
                  ref, page=1, par_page=50, niveau=None, auth=auth_droit, session=s)[0] == 404
    base["it_resp"].actif = True
    s.add(base["it_resp"])
    s.commit()

    # 5. Ticket hors portee -> 404 ; ticket non correctif -> 404 ; ticket securite -> 403
    auth_e1, _ = _assistant(s, {"edr_propositions_lecture"}, responsable=base["it_resp"],
                            entite_ids=[base["e1"].id])
    assert _refus(api_v1.get_propositions_edr_v1,
                  base["t_hors"].reference, page=1, par_page=50, niveau=None, auth=auth_e1, session=s)[0] == 404
    assert _refus(api_v1.get_propositions_edr_v1,
                  base["t_autre"].reference, page=1, par_page=50, niveau=None, auth=auth_e1, session=s)[0] == 404
    assert _refus(api_v1.get_propositions_edr_v1,
                  base["t_sec"].reference, page=1, par_page=50, niveau=None, auth=auth_e1, session=s)[0] == 403


def test_autres_routes_v1_ne_fuient_pas_propositions_edr(base):
    s = base["session"]
    sans, _ = _assistant(s, {"tickets_lecture", "correctifs_lecture", "recherche_lecture", "compteurs_tickets_lecture"},
                         responsable=base["it_resp"])
    # Aucune donnee EDR (CVE, nom_hote, id_edr) dans GET /v1/tickets/{ref}, GET /v1/tickets, POST /v1/recherche
    fiche = api_v1.get_ticket_v1(None, base["t_cor"].reference, auth=sans, session=s)
    liste = api_v1.list_tickets(None, limit=50, offset=0, auth=sans, session=s)
    appareils = api_v1_correctifs_appareils.get_appareils_v1(base["t_cor"].reference, auth=sans, session=s)
    rech = api_v1.rechercher_v1(None, api_v1.lectures.RechercheV1In(q="ZZ-TEST-EDR"), auth=sans, session=s)
    for rep in (fiche, liste, appareils, rech):
        texte = str(rep)
        assert "CVE-2026-0001" not in texte
        assert "demo-pc-1.exemple.test" not in texte
        assert "edr-1" not in texte


def test_edr_propositions_refus_delegant_rh_et_creation_jeton_non_it(base):
    s = base["session"]
    rh = Account(username="rh.deleg@exemple.test", nom_affiche="RH Deleg", password_hash="x",
                 role=Role.rh, actif=True, portee_globale=True)
    s.add(rh)
    s.commit()
    s.refresh(rh)

    # 4a) Jeton portant edr_propositions_lecture, responsable informatique, mais personne connectee au role rh -> 404
    auth_rh, _ = _assistant(s, {"edr_propositions_lecture", "tickets_lecture"},
                            responsable=base["it_resp"], delegant=rh)
    assert _refus(api_v1.get_propositions_edr_v1,
                  base["t_cor"].reference, page=1, par_page=50, niveau=None, auth=auth_rh, session=s)[0] == 404

    # 4b) Un compte non informatique ne peut pas creer un jeton avec le droit edr_propositions_lecture (403)
    # integrations.router porte dependencies=[Depends(require_roles("informatique"))] :
    assert any(
        getattr(d.dependency, "__qualname__", "").startswith("require_roles.")
        for d in integrations.router.dependencies
    )
    with pytest.raises(HTTPException) as exc:
        auth_svc.require_roles("informatique")(rh)
    assert exc.value.status_code == 403
