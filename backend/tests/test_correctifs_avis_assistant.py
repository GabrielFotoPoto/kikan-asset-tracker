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

"""Actualiser l'avis d'un ticket de correctif par un assistant, sous carte (POST /v1/tickets/{reference}/correctif/actualisation
avec dry_run=true). SQLite memoire et transport factice : aucun appel reseau reel. Donnees fictives. ASCII strict.
"""
from datetime import date, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import anti_flood, certfr, confirmation_regles as regles, confirmations, correctifs  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import ApiDelegation, ApiToken, AuditLog, Confirmation, Role, Ticket, utcnow  # noqa: E402
from app.routers import api_v1  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_certfr import _payload_avis_valide  # noqa: E402
from tests.test_correctifs_import import REF, _creer, _jeton, _ligne, _refus, _regler, base, source  # noqa: E402,F401
from tests.test_correctifs_nature_delais import session_db as base_correctifs  # noqa: E402,F401

ROUTE = ("POST", "/v1/tickets/{reference}/correctif/actualisation")
GENRE = "ticket_correctif_avis"


@pytest.fixture()
def ticket(base, source, monkeypatch):  # noqa: F811
    """Un ticket de correctif dont l'avis a ete revise depuis l'import (titre et une CVE de plus)."""
    s, acc, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    cree, _ = _creer(s, acc)
    correctifs.modifier_fiche(s, acc, cree.id, {"analyse": "ZZ analyse du technicien"})
    _reviser(source, "ZZ Avis revise")
    source.appels.clear()
    source.transaction_ouverte.clear()
    return cree


def _reviser(source, titre):  # noqa: F811
    revise = _payload_avis_valide(REF)
    revise["cves"].append({"name": "CVE-2026-99003"})
    revise["title"] = titre
    source.reponse = revise


def _assistant(s, acc, *, droits=("correctifs_ecriture",), scope=GLOBAL):
    jeton = ApiToken(nom="ZZ Assistant", source="assistant", token_hash=secrets.token_hex(32), prefixe="zza",
                     droits=",".join(droits), expire_le=date.today() + timedelta(days=30), actif=True,
                     confirmation_requise=True, roles_delegants="informatique", portee_globale=True, cree_par="tech.test")
    s.add(jeton)
    s.flush()
    delegation = ApiDelegation(token_id=jeton.id, account_id=acc.id, jti="jti-zz", secret_hash=secrets.token_hex(32),
                               expire_le=utcnow() + timedelta(minutes=30))
    s.add(delegation)
    s.commit()
    return ApiAuth(token=jeton, scope=scope, droits=frozenset(droits), delegation=delegation, account=acc)


def _simuler(s, auth, reference, *, dry_run=True, **corps):
    return api_v1.actualiser_correctif_v1(None, api_v1.ActualisationIn(**corps), reference=reference, dry_run=dry_run,
                                          auth=auth, session=s)


def _cliquer(s, acc, confirmation):
    return confirmations.valider(s, confirmation["id"], confirmations.Clic(account=acc, jti="jti-zz",
                                                                           empreinte=confirmation["empreinte"]))


def _cartes(s):
    return s.exec(select(Confirmation)).all()


def _journal(s):
    return [(ligne.action, ligne.target, ligne.detail or "", ligne.confirme_par) for ligne in s.exec(select(AuditLog)).all()]


def test_regles_du_genre():
    assert regles.CONFIRMABLES[ROUTE] == GENRE
    assert regles.DROIT_ECRITURE[GENRE] == "correctifs_ecriture"
    assert "correctifs_ecriture" not in regles.ROLE_DROITS["rh"] and "correctifs_ecriture" not in regles.ROLE_DROITS["lecture"]
    assert regles.operation_de(GENRE, "modifie") == "ticket_correctif_avis.actualiser"
    assert regles.cible_de(GENRE, {"reference": "tkt-2026-0001"}) == "tickets/TKT-2026-0001/correctif/avis"
    assert regles.action_clic(GENRE) == "api_ticket_correctif_avis_actualisation"


def test_la_carte_couvre_tous_les_champs_compares_de_l_avis():
    champs = {champ for champ, _ in regles.CHAMPS[GENRE]}
    assert set(certfr.CHAMPS_COMPARES) | set(certfr.CHAMPS_TOTAUX) <= champs


def test_simulation_cree_une_carte_qui_liste_les_differences_sans_rien_ecrire(base, ticket):  # noqa: F811
    s, acc, audits = base
    avant = _ligne(s, ticket.id).model_dump()
    audits.clear()
    rendu = _simuler(s, _assistant(s, acc), ticket.reference)

    assert rendu["applique"] is False and {d["champ"] for d in rendu["differences"]} == {"titre", "cves", "cves_total"}
    assert _ligne(s, ticket.id).model_dump() == avant, "rien d'ecrit avant le clic"
    conf = rendu["confirmation"]
    assert conf["operation"] == "ticket_correctif_avis.actualiser" and len(_cartes(s)) == 1
    recap = {ligne["champ"]: ligne["valeur"] for ligne in confirmations.vue_carte(s, conf["id"], acc)["recapitulatif"]}
    assert recap["reference"] == ticket.reference and recap["reference_certfr"] == REF
    assert recap["champs_modifies"] == "titre, cves, cves_total"
    assert recap["titre"] == "ZZ Avis revise" and "CVE-2026-99003" in recap["cves"] and recap["cves_total"] == "3"
    assert recap["resume"] is None, "un champ inchange n'est pas montre comme ecrit"
    simulations = [a for a in audits if a["action"] == "api_ticket_correctif_avis_actualisation_simulation"]
    assert len(simulations) == 1 and simulations[0]["target"] == ticket.reference
    assert REF in simulations[0]["detail"] and "ZZ Avis revise" not in simulations[0]["detail"]


def test_clic_ecrit_la_copie_montree_sans_toucher_aux_saisies_ni_appeler_sous_verrou(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    avant = _ligne(s, ticket.id).model_dump()
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]

    assert _cliquer(s, acc, conf)["statut"] == "validee"
    apres = _ligne(s, ticket.id).model_dump()
    copie = json.loads(apres["avis_copie"])
    assert copie["titre"] == "ZZ Avis revise" and "CVE-2026-99003" in str(copie["cves"])
    assert {c for c in apres if apres[c] != avant[c]} <= {"avis_copie", "avis_copie_le"}, "saisies du technicien intactes"
    assert len(source.appels) == 2 and source.transaction_ouverte == [False, False], "jamais d'appel externe sous verrou"
    traces = {action: (cible, detail, par) for action, cible, detail, par in _journal(s)}
    assert traces["ticket_correctif_avis_actualisation"][::2] == (ticket.reference, acc.username)
    assert traces["api_ticket_correctif_avis_actualisation"][::2] == (ticket.reference, acc.username)
    assert "confirmation_validee" in traces
    assert all("ZZ Avis revise" not in detail and "ZZ analyse" not in detail for _, _, detail, _ in _journal(s))
    assert _refus(_cliquer, s, acc, conf)[0] == 409, "rejeu du clic"


def test_avis_rechange_entre_la_carte_et_le_clic_refuse_sans_rien_ecrire(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    avant = _ligne(s, ticket.id).model_dump()
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    _reviser(source, "ZZ Avis revise une seconde fois")

    assert _refus(_cliquer, s, acc, conf)[0] == 409
    assert _ligne(s, ticket.id).model_dump() == avant
    carte = s.get(Confirmation, conf["id"])
    assert (carte.statut, carte.motif) == ("annulee", "situation_modifiee")
    assert "ticket_correctif_avis_actualisation" not in {action for action, *_ in _journal(s)}


def test_copie_du_ticket_changee_a_l_ecran_entre_la_carte_et_le_clic_refuse(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    montre = correctifs.actualiser(s, ticket.id, appliquer=False, empreinte=None, acteur="tech.test", cle="compte:1")
    correctifs.actualiser(s, ticket.id, appliquer=True, empreinte=montre["empreinte"], acteur="tech.test", cle="compte:1")
    apres_ecran = _ligne(s, ticket.id).model_dump()

    assert _refus(_cliquer, s, acc, conf)[0] == 409
    assert _ligne(s, ticket.id).model_dump() == apres_ecran


def test_premier_import_montre_totaux_et_champs_manquants_sur_la_carte(base, source, monkeypatch):  # noqa: F811
    s, acc, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: "127.0.0.1")
    source.reponse = certfr.CertFrInjoignableError()
    ticket, _ = _creer(s, acc)
    assert _ligne(s, ticket.id).avis_copie is None
    incomplet = _payload_avis_valide(REF)
    incomplet.pop("summary", None)
    source.reponse = incomplet

    rendu = _simuler(s, _assistant(s, acc), ticket.reference)
    champs_diff = {d["champ"] for d in rendu["differences"]}
    assert {"cves_total", "produits_total", "champs_manquants"} <= champs_diff
    recap = {ligne["champ"]: ligne["valeur"] for ligne in confirmations.vue_carte(s, rendu["confirmation"]["id"], acc)["recapitulatif"]}
    assert recap["cves_total"] == "2" and recap["produits_total"] == "1" and "resume" in recap["champs_manquants"]


def test_avis_illisible_au_clic_refuse_sans_rien_ecrire(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    avant = _ligne(s, ticket.id).model_dump()
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    source.reponse = certfr.CertFrInjoignableError()

    assert _refus(_cliquer, s, acc, conf)[0] == 503
    assert _ligne(s, ticket.id).model_dump() == avant
    assert s.get(Confirmation, conf["id"]).statut == "en_attente"

    _reviser(source, "ZZ Avis revise")
    assert _cliquer(s, acc, conf)["statut"] == "validee"


def test_trop_d_appels_au_clic_refuse_429_et_garde_la_carte_en_attente(base, source, ticket, monkeypatch):  # noqa: F811
    s, acc, _ = base
    avant = _ligne(s, ticket.id).model_dump()
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    source.appels.clear()
    monkeypatch.setattr(anti_flood, "consommer", lambda *a, **kw: False)

    assert _refus(_cliquer, s, acc, conf)[0] == 429
    assert _ligne(s, ticket.id).model_dump() == avant
    assert s.get(Confirmation, conf["id"]).statut == "en_attente"
    assert source.appels == []


def test_assistant_refuse_hors_simulation_ou_avec_appliquer(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    auth = _assistant(s, acc)
    assert _refus(_simuler, s, auth, ticket.reference, dry_run=False)[0] == 403
    assert _refus(_simuler, s, auth, ticket.reference, appliquer=True, empreinte="0" * 64)[0] == 403
    assert source.appels == [] and _cartes(s) == []


def test_sans_le_droit_403_identique_que_le_ticket_existe_ou_non(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    sans = _assistant(s, acc, droits=("correctifs_lecture", "tickets_lecture"))
    assert _refus(_simuler, s, sans, ticket.reference) == _refus(_simuler, s, sans, "TKT-1999-9999")
    assert _refus(_simuler, s, sans, ticket.reference)[0] == 403
    assert source.appels == [] and _cartes(s) == []


def test_hors_portee_404_identique_a_un_ticket_inexistant_et_ticket_de_securite_403(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    bornee = _assistant(s, acc, scope=Scope(globale=False, ids=frozenset({1})))
    hors, inexistant = _refus(_simuler, s, bornee, ticket.reference), _refus(_simuler, s, bornee, "TKT-1999-9999")
    assert hors[0] == 404 and hors == inexistant

    sensible = s.get(Ticket, ticket.id)
    sensible.niveau_securite = "signale"
    s.add(sensible)
    s.commit()
    assert _refus(_simuler, s, _assistant(s, acc), ticket.reference)[0] == 403
    assert source.appels == [] and _cartes(s) == []


def test_role_retire_avant_le_clic_refuse_sans_appel_ni_ecriture(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    avant = _ligne(s, ticket.id).model_dump()
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    acc.role = Role.rh
    s.add(acc)
    s.commit()
    source.appels.clear()

    assert _refus(_cliquer, s, acc, conf)[0] == 403
    assert _ligne(s, ticket.id).model_dump() == avant and source.appels == [], "aucun appel sortant pour un clic refuse"


def test_sans_difference_ou_avis_illisible_pas_de_carte(base, source, ticket):  # noqa: F811
    s, acc, _ = base
    auth = _assistant(s, acc)
    source.reponse = certfr.CertFrInjoignableError()
    illisible = _simuler(s, auth, ticket.reference)
    assert illisible["erreur"] and illisible.get("confirmation") is None

    source.reponse = _payload_avis_valide(REF)
    identique = _simuler(s, auth, ticket.reference)
    assert identique["differences"] == [] and identique.get("confirmation") is None
    assert _cartes(s) == []


def test_l_assistant_ne_fournit_aucune_adresse_a_suivre():
    """La reference de l'avis vient de la fiche du ticket : le corps n'accepte ni adresse ni reference."""
    for champ in ("url", "lien", "hote", "reference"):
        with pytest.raises(ValidationError):
            api_v1.ActualisationIn(**{champ: "https://exemple.test/avis"})


def test_jeton_outil_inchange_et_dry_run_n_ecrit_pas(base, source, ticket):  # noqa: F811
    s, _, _ = base
    outil = _jeton(s, {"correctifs_ecriture"})
    avant = _ligne(s, ticket.id).model_dump()
    montre = _simuler(s, outil, ticket.reference, dry_run=False)
    assert montre.get("confirmation") is None and _cartes(s) == []

    simule = _simuler(s, outil, ticket.reference, dry_run=True, appliquer=True, empreinte=montre["empreinte"])
    assert simule["applique"] is False and _ligne(s, ticket.id).model_dump() == avant

    fait = _simuler(s, outil, ticket.reference, dry_run=False, appliquer=True, empreinte=montre["empreinte"])
    assert fait["applique"] is True and json.loads(_ligne(s, ticket.id).avis_copie)["titre"] == "ZZ Avis revise"


def test_refus_du_clic_ne_laisse_aucune_exception_non_geree(base, source, ticket):  # noqa: F811
    """Import coupe entre la carte et le clic : 409, aucun appel sortant."""
    s, acc, _ = base
    conf = _simuler(s, _assistant(s, acc), ticket.reference)["confirmation"]
    _regler(s, actif=False)
    source.appels.clear()
    with pytest.raises(HTTPException) as refus:
        _cliquer(s, acc, conf)
    assert refus.value.status_code == 409 and source.appels == []
