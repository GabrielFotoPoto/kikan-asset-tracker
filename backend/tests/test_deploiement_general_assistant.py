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
"""Lot 6 API assistant : deploiement general sous carte sur /v1 pour l'assistant informatique seul.
Donnees fictives ZZ-TEST-* / DEMO-PC-* uniquement. ASCII strict.
"""
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import (  # noqa: E402
    apitoken,
    confirmation_regles,
    confirmations,
    correctifs_appareils as appareils,
    tickets as svc,
)
from app.apitoken import ApiAuth  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    ApiDelegation,
    ApiToken,
    Asset,
    AuditLog,
    Confirmation,
    Entite,
    Role,
    Ticket,
    TicketCorrectif,
    TicketCorrectifAppareil,
    TicketNature,
    utcnow,
)
from app.routers import api_v1, api_v1_correctifs_appareils, integrations  # noqa: E402
from app.routers.correctifs_appareils import Deploiement  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402


@pytest.fixture()
def base(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(api_v1, "audit", lambda *_a, **_k: None)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setattr(api_v1_correctifs_appareils, "audit", lambda *_a, **_k: None)
    monkeypatch.setattr(api_v1_correctifs_appareils, "client_ip", lambda _r: None)
    monkeypatch.setattr(confirmations, "audit_scelle", lambda *_a, **_k: None)
    monkeypatch.setattr(confirmations, "sceller", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "audit", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "audit_scelle", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "sceller", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "ecrire_dans_session", lambda *_a, **_k: None)
    seq = {"n": 0}

    def fake_ref(_s, annee):
        seq["n"] += 1
        return f"TKT-{annee}-{seq['n']:04d}"

    monkeypatch.setattr(svc, "prochaine_reference", fake_ref)

    with Session(engine) as s:
        s.add(TicketNature(code="correctif_securite", libelle="Correctif de securite", signale_securite=False,
                           suivi_correctif=True, actif=True, ordre=65))
        e1 = Entite(code="ENT1", nom="Entite Un")
        e2 = Entite(code="ENT2", nom="Entite Deux")
        s.add_all([e1, e2])
        s.commit()
        s.refresh(e1)
        s.refresh(e2)

        it = Account(username="it.depl@exemple.test", nom_affiche="IT Deploiement", password_hash="x",
                     role=Role.informatique, actif=True, portee_globale=True)
        s.add(it)
        s.commit()
        s.refresh(it)

        a1 = Asset(identifiant_interne="DEMO-PC-1", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
        a2 = Asset(identifiant_interne="DEMO-PC-2", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
        a3 = Asset(identifiant_interne="DEMO-PC-3", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e1.id)
        a_hors = Asset(identifiant_interne="DEMO-PC-9", type="Ordinateur", marque="Acme", modele="Pro", entite_id=e2.id)
        s.add_all([a1, a2, a3, a_hors])
        s.commit()
        for a in (a1, a2, a3, a_hors):
            s.refresh(a)

        t_cor = svc.creer_ticket(s, it, nature_code="correctif_securite", titre="ZZ-TEST-6 Correctif",
                                 criticite="haute", entite_id_override=e1.id, canal="it")
        t_clos = svc.creer_ticket(s, it, nature_code="correctif_securite", titre="ZZ-TEST-CLOS",
                                  criticite="haute", entite_id_override=e1.id, canal="it")
        t_clos.statut = "resolu"
        s.add(t_clos)
        t_sec = svc.creer_ticket(s, it, nature_code="correctif_securite", titre="ZZ-TEST-SEC",
                                 criticite="haute", signaler_securite=True, entite_id_override=e1.id, canal="it")
        t_hors = svc.creer_ticket(s, it, nature_code="correctif_securite", titre="ZZ-TEST-HORS",
                                  criticite="haute", entite_id_override=e2.id, canal="it")
        s.commit()

        appareils.ajouter(s, it, t_cor.id, scope=GLOBAL, asset_ids=[a1.id, a2.id, a3.id], pilote=False)
        s.commit()
        lignes = s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == t_cor.id)).all()

        yield {
            "session": s, "it": it, "e1": e1, "e2": e2,
            "a1": a1, "a2": a2, "a3": a3, "a_hors": a_hors,
            "t_cor": t_cor, "t_clos": t_clos, "t_sec": t_sec, "t_hors": t_hors,
            "lignes": lignes,
        }


def _assistant(session, droits, *, responsable: Account, entite_ids: list[int] | None = None):
    jeton = ApiToken(
        nom="ZZ Assistant Deploiement", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
        droits=",".join(droits), portee_globale=entite_ids is None,
        expire_le=date.today() + timedelta(days=30), cree_par=responsable.username,
        cree_par_account_id=responsable.id, confirmation_requise=True,
        roles_delegants="informatique",
    )
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    deleg = ApiDelegation(secret_hash=secrets.token_hex(16), token_id=jeton.id, account_id=responsable.id,
                          jti="jti-depl", expire_le=utcnow() + timedelta(hours=1))
    session.add(deleg)
    session.commit()
    session.refresh(deleg)
    scope = GLOBAL if entite_ids is None else Scope(globale=False, ids=frozenset(entite_ids))
    effectifs = confirmation_regles.droits_effectifs(jeton.droits, "informatique", jeton.roles_delegants)
    return ApiAuth(token=jeton, scope=scope, droits=effectifs, delegation=deleg, account=responsable, ip="192.0.2.10"), jeton


def _outil(session, droits, *, responsable: Account):
    jeton = ApiToken(
        nom="ZZ Outil Deploiement", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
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


def test_regles_droit_deploiement_general():
    assert "correctifs_deploiement_ecriture" in apitoken.DROITS
    assert "correctifs_deploiement_ecriture" in confirmation_regles.DROITS_RESERVES_ASSISTANT
    assert "correctifs_deploiement_ecriture" in confirmation_regles.ROLE_DROITS["informatique"]
    assert "correctifs_deploiement_ecriture" not in confirmation_regles.ROLE_DROITS["rh"]
    assert "correctifs_deploiement_ecriture" not in confirmation_regles.ROLE_DROITS["lecture"]
    assert ("POST", "/v1/tickets/{reference}/correctif/deploiement") in confirmation_regles.CONFIRMABLES

    with pytest.raises(HTTPException) as exc:
        integrations._verifier_usage("outil", [], True, ["correctifs_deploiement_ecriture"])
    assert exc.value.status_code == 422


def test_carte_deploiement_general_montre_ticket_nombres_et_effet_et_valide(base):
    s = base["session"]
    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    echec_id = base["lignes"][0].id
    payload = Deploiement(echecs=[echec_id], date_deploiement=jour_local(), outil="WSUS", corriges_attendus=2)

    rep = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    assert rep.status_code == 202
    import json
    corps = json.loads(rep.body)
    assert corps["simulation"] is True
    assert corps["resultat"] == "modifie"
    conf_info = corps["confirmation"]
    conf_id = conf_info["id"]

    # Rien d'ecrit avant le clic
    lignes_avant = s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == base["t_cor"].id)).all()
    assert all(l.etat == "a_faire" for l in lignes_avant)

    # Lecture de la carte par la personne : ticket, nombre d'appareils concernes et effet exact
    carte = confirmations.vue_carte(s, conf_id, base["it"])
    recap = {ligne["champ"]: ligne["valeur"] for ligne in carte["recapitulatif"]}
    assert recap["ticket"] == "ZZ-TEST-6 Correctif"
    assert recap["corriges"] == "2"
    assert recap["en_echec"] == "1"
    assert recap["laisses"] == "0"
    assert recap["restants"] == "3 -> 1"
    assert recap["outil"] == "WSUS"

    # Validation humaine -> ecrit les etats et l'outil
    clic = confirmations.Clic(account=base["it"], jti="jti-depl", empreinte=conf_info["empreinte"], ip="192.0.2.10")
    res = confirmations.valider(s, conf_id, clic)
    assert res["resultat"] == "modifie"
    lignes_apres = s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == base["t_cor"].id)).all()
    assert sum(1 for l in lignes_apres if l.etat == "corrige") == 2
    assert sum(1 for l in lignes_apres if l.etat == "en_echec") == 1
    assert s.get(TicketCorrectif, base["t_cor"].id).outil == "WSUS"


def test_deploiement_general_conflit_409_si_liste_ou_ticket_change_apres_carte(base):
    s = base["session"]
    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    payload = Deploiement(echecs=[], date_deploiement=jour_local(), outil="Intune", corriges_attendus=3)

    rep = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    import json
    conf_info = json.loads(rep.body)["confirmation"]
    conf_id = conf_info["id"]

    # Une ligne change entre la carte et le clic
    l0 = base["lignes"][0]
    l0.etat = "corrige"
    s.add(l0)
    s.commit()

    clic = confirmations.Clic(account=base["it"], jti="jti-depl", empreinte=conf_info["empreinte"], ip="192.0.2.10")
    code, _ = _refus(confirmations.valider, s, conf_id, clic)
    assert code == 409
    assert s.get(TicketCorrectif, base["t_cor"].id).outil is None

    # Etat du ticket change entre la carte et le clic -> 409, rien d'ecrit
    l0.etat = "a_faire"
    s.add(l0)
    s.commit()
    rep2 = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    conf_info2 = json.loads(rep2.body)["confirmation"]
    base["t_cor"].statut = "resolu"
    s.add(base["t_cor"])
    s.commit()

    clic2 = confirmations.Clic(account=base["it"], jti="jti-depl", empreinte=conf_info2["empreinte"], ip="192.0.2.10")
    code2, _ = _refus(confirmations.valider, s, conf_info2["id"], clic2)
    assert code2 == 409
    assert s.get(TicketCorrectif, base["t_cor"].id).outil is None


def test_deploiement_general_refus_droits_et_tickets_interdits(base):
    s = base["session"]
    payload = Deploiement(echecs=[], date_deploiement=jour_local(), outil="WSUS", corriges_attendus=0)

    # Sans correctifs_lecture -> 403
    sans_lec, _ = _assistant(s, {"correctifs_deploiement_ecriture"}, responsable=base["it"])
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_cor"].reference, dry_run=True, auth=sans_lec, session=s)[0] == 403

    # Sans correctifs_deploiement_ecriture -> 403
    sans_droit, _ = _assistant(s, {"correctifs_lecture", "correctifs_ecriture"}, responsable=base["it"])
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_cor"].reference, dry_run=True, auth=sans_droit, session=s)[0] == 403

    # Hors simulation (dry_run=False) -> 403
    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_cor"].reference, dry_run=False, auth=auth, session=s)[0] == 403

    # Ticket clos -> refuse (409 ou 422), aucune carte
    nb_avant = len(s.exec(select(Confirmation)).all())
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_clos"].reference, dry_run=True, auth=auth, session=s)[0] in (409, 422)

    # Ticket securite -> 403, aucune carte
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_sec"].reference, dry_run=True, auth=auth, session=s)[0] == 403

    # Ticket hors portee -> 404, aucune carte
    auth_e1, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"},
                            responsable=base["it"], entite_ids=[base["e1"].id])
    assert _refus(api_v1_correctifs_appareils.post_deploiement_v1,
                  None, payload, reference=base["t_hors"].reference, dry_run=True, auth=auth_e1, session=s)[0] == 404

    assert len(s.exec(select(Confirmation)).all()) == nb_avant


def test_carte_deploiement_apercu_echecs_et_compteur_strict(base):
    s = base["session"]
    l0, l1, l2 = base["lignes"][0], base["lignes"][1], base["lignes"][2]
    # l0 : deja en echec (ancien), non coche -> ne doit pas etre compte
    l0.etat = "en_echec"
    # l1 : deja corrige, coche en echec -> doit apparaitre dans l'apercu avec "corrig\u00e9 -> en \u00e9chec"
    l1.etat = "corrige"
    # l2 : a_faire avec antecedent regression, coche en echec -> compte et montre "r\u00e9gression"
    l2.etat = "a_faire"
    l2.antecedent = "regression"
    s.add_all([l0, l1, l2])
    s.commit()

    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    payload = Deploiement(echecs=[l1.id, l2.id], date_deploiement=jour_local(), outil="WSUS", corriges_attendus=0)
    rep = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    assert rep.status_code == 202
    import json
    conf_id = json.loads(rep.body)["confirmation"]["id"]
    carte = confirmations.vue_carte(s, conf_id, base["it"])
    recap = {ligne["champ"]: ligne["valeur"] for ligne in carte["recapitulatif"]}

    assert recap["en_echec"] == "2"
    assert "echecs.0" in recap and "echecs.1" in recap
    assert "DEMO-PC-2" in recap["echecs.0"]
    assert "corrig\u00e9 -> en \u00e9chec" in recap["echecs.0"]
    assert "DEMO-PC-3" in recap["echecs.1"]
    assert "r\u00e9gression" in recap["echecs.1"]
    assert "DEMO-PC-1" not in recap.get("echecs.0", "") + recap.get("echecs.1", "")

    # Ancien echec seul non coche -> en_echec = "0"
    payload_sans_echec = Deploiement(echecs=[], date_deploiement=jour_local(), outil="WSUS", corriges_attendus=0)
    rep_zero = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload_sans_echec, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    carte_zero = confirmations.vue_carte(s, json.loads(rep_zero.body)["confirmation"]["id"], base["it"])
    recap_zero = {ligne["champ"]: ligne["valeur"] for ligne in carte_zero["recapitulatif"]}
    assert recap_zero["en_echec"] == "0"
    assert "echecs.0" not in recap_zero

    # Plafond APERCU_MAX (25) avec "+ n autres"
    t_grand = svc.creer_ticket(s, base["it"], nature_code="correctif_securite", titre="ZZ-TEST-6 Grand",
                               criticite="haute", entite_id_override=base["e1"].id, canal="it")
    s.commit()
    for i in range(27):
        appareils.ajouter(s, base["it"], t_grand.id, scope=GLOBAL, libelle=f"POSTE-{i:02d}", pilote=False)
    s.commit()
    lignes_grand = s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == t_grand.id)).all()
    payload_grand = Deploiement(echecs=[l.id for l in lignes_grand], date_deploiement=jour_local(),
                                outil="WSUS", corriges_attendus=0)
    rep_grand = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload_grand, reference=t_grand.reference, dry_run=True, auth=auth, session=s,
    )
    carte_grand = confirmations.vue_carte(s, json.loads(rep_grand.body)["confirmation"]["id"], base["it"])
    recap_grand = {ligne["champ"]: ligne["valeur"] for ligne in carte_grand["recapitulatif"]}
    assert recap_grand["en_echec"] == "27"
    assert "echecs.24" in recap_grand
    assert "echecs.25" not in recap_grand
    assert recap_grand["echecs.suite"] == "+ 2 autres"


def test_deploiement_identifiants_colles_figes_a_la_simulation(base):
    s = base["session"]
    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    payload = Deploiement(echecs=[], echecs_identifiants="DEMO-PC-1", date_deploiement=jour_local(),
                          outil="WSUS", corriges_attendus=2)
    rep = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    assert rep.status_code == 202
    import json
    conf_info = json.loads(rep.body)["confirmation"]
    conf_id = conf_info["id"]
    conf = s.get(Confirmation, conf_id)
    assert conf.contenu["echecs"] == [base["lignes"][0].id]
    assert conf.contenu["echecs_identifiants"] is None

    # Deux identifiants sont echanges entre la carte et le clic
    a1, a2 = base["a1"], base["a2"]
    a1.identifiant_interne = "ZZ-TEMP-SWAP"
    s.add(a1)
    s.commit()
    a2.identifiant_interne = "DEMO-PC-1"
    s.add(a2)
    s.commit()
    a1.identifiant_interne = "DEMO-PC-2"
    s.add(a1)
    s.commit()

    clic = confirmations.Clic(account=base["it"], jti="jti-depl", empreinte=conf_info["empreinte"], ip="192.0.2.10")
    res = confirmations.valider(s, conf_id, clic)
    assert res["resultat"] == "modifie"

    s.refresh(base["lignes"][0])
    s.refresh(base["lignes"][1])
    assert base["lignes"][0].etat == "en_echec"
    assert base["lignes"][1].etat == "corrige"


def test_deploiement_ancien_outil_sur_carte_et_conflit_409_si_modifie(base):
    s = base["session"]
    cor = s.get(TicketCorrectif, base["t_cor"].id)
    cor.outil = "SCCM"
    s.add(cor)
    s.commit()

    auth, _ = _assistant(s, {"correctifs_deploiement_ecriture", "correctifs_lecture"}, responsable=base["it"])
    import json

    # Outil different -> ancien_outil montre sur la carte
    payload_diff = Deploiement(echecs=[], date_deploiement=jour_local(), outil="WSUS", corriges_attendus=3)
    rep = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload_diff, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    assert rep.status_code == 202
    conf_info = json.loads(rep.body)["confirmation"]
    carte = confirmations.vue_carte(s, conf_info["id"], base["it"])
    recap = {ligne["champ"]: ligne["valeur"] for ligne in carte["recapitulatif"]}
    assert recap["ancien_outil"] == "SCCM"

    # Meme outil -> ancien_outil absent de la carte
    payload_meme = Deploiement(echecs=[], date_deploiement=jour_local(), outil="SCCM", corriges_attendus=3)
    rep_meme = api_v1_correctifs_appareils.post_deploiement_v1(
        None, payload_meme, reference=base["t_cor"].reference, dry_run=True, auth=auth, session=s,
    )
    carte_meme = confirmations.vue_carte(s, json.loads(rep_meme.body)["confirmation"]["id"], base["it"])
    recap_meme = {ligne["champ"]: ligne["valeur"] for ligne in carte_meme["recapitulatif"]}
    assert "ancien_outil" not in recap_meme

    # Outil modifie entre la carte et le clic -> 409
    cor.outil = "Ansible"
    s.add(cor)
    s.commit()
    clic = confirmations.Clic(account=base["it"], jti="jti-depl", empreinte=conf_info["empreinte"], ip="192.0.2.10")
    code, _ = _refus(confirmations.valider, s, conf_info["id"], clic)
    assert code == 409
    assert s.get(TicketCorrectif, base["t_cor"].id).outil == "Ansible"


def test_deploiement_texte_403_openapi():
    from app import openapi_v1
    doc = openapi_v1.document_v1()
    desc_403 = doc["paths"]["/v1/tickets/{reference}/correctif/deploiement"]["post"]["responses"]["403"]["description"]
    assert "correctifs_deploiement_ecriture" in desc_403
    assert "correctifs_lecture" in desc_403
    assert "correctifs_appareils_ecriture" not in desc_403

