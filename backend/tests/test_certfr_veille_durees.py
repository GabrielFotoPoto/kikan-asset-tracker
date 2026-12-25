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
"""Durees reglables de la veille CERT-FR : intervalle de lecture, signalement sur l'accueil, conservation des avis traites.
SQLite memoire et transport factice : aucun appel reseau. ASCII strict.
"""
from datetime import date, timedelta
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402

from app import arrivees, certfr_veille_service as service, parametrage_api, parametrage_regles  # noqa: E402
from app import tickets as svc  # noqa: E402
from app.accueil_service import compteurs_accueil  # noqa: E402
from app.models import CertfrAvisPropose  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_certfr_veille_activation import _activer, _refus, _regler, base  # noqa: E402,F401
from tests.test_certfr_veille_service import (  # noqa: F401  (fixtures partagees)
    LE_22, Session, _lire, _lister, engine, sources,
)

INTERVALLE = "correctif_veille_intervalle_heures"
ALERTE = "correctif_veille_alerte_heures"
CONSERVATION = "correctif_veille_conservation_jours"
DEFAUTS = {INTERVALLE: 6, ALERTE: 48, CONSERVATION: 90}
PROFIL = parametrage_regles.PROFILS_ADMIN[0]


def _lues(reglages: dict) -> dict:
    return {cle: reglages[cle] for cle in DEFAUTS}


def _regler_v1(engine, item: dict) -> dict:
    with Session(engine) as s:
        resultat = parametrage_api.modifier_parametres_tickets(s, Scope(GLOBAL), item, profil=PROFIL)
        s.commit()
        return resultat


def _signalement(engine, quand) -> int | None:
    with Session(engine) as s:
        compteurs = compteurs_accueil(s, Scope(GLOBAL), "informatique", aujourd_hui=date(2026, 12, 22), maintenant=quand)
    return compteurs.get("veille_jours_sans_lecture")


def _avis_traite(engine, reference: str, il_y_a: timedelta) -> None:
    with Session(engine) as s:
        s.add(CertfrAvisPropose(reference=reference, type="avis", titre="DEMO", resume="DEMO", publie_le=date(2026, 12, 1),
                                lu_le=LE_22, statut="ecarte", traite_le=LE_22 - il_y_a))
        s.commit()


def _purger(engine) -> int:
    with Session(engine) as s:
        return service.purger(s, LE_22)


def test_sans_reglage_saisi_les_durees_d_origine(base, sources):
    engine, _, _ = base
    _activer(engine)
    assert _lues(_regler(engine)) == DEFAUTS
    assert _lire() is True
    assert _lire(LE_22 + timedelta(hours=5, minutes=59)) is False
    assert _lire(LE_22 + timedelta(hours=6)) is True
    assert _signalement(engine, LE_22 + timedelta(hours=53)) is None
    assert _signalement(engine, LE_22 + timedelta(hours=55)) == 2
    _avis_traite(engine, "CERTFR-2026-AVI-8001", timedelta(days=89))
    _avis_traite(engine, "CERTFR-2026-AVI-8002", timedelta(days=91))
    assert _purger(engine) == 1


def test_intervalle_de_douze_heures(base, sources):
    engine, _, _ = base
    _activer(engine, correctif_veille_intervalle_heures=12)
    assert _lire() is True
    assert _lire(LE_22 + timedelta(hours=7)) is False
    assert _lire(LE_22 + timedelta(hours=12)) is True


def test_signalement_regle(base, sources):
    engine, _, _ = base
    _activer(engine, correctif_veille_alerte_heures=72)
    _lire()
    assert _signalement(engine, LE_22 + timedelta(hours=71)) is None
    assert _signalement(engine, LE_22 + timedelta(hours=72)) == 3


def test_conservation_reduite_purge_les_avis_traites_plus_anciens(base):
    engine, _, _ = base
    _avis_traite(engine, "CERTFR-2026-AVI-8001", timedelta(days=31))
    _avis_traite(engine, "CERTFR-2026-AVI-8002", timedelta(days=29))
    assert _purger(engine) == 0
    _regler(engine, correctif_veille_conservation_jours=30)
    assert _purger(engine) == 1


def test_la_vue_des_avis_annonce_l_intervalle_et_la_conservation(base):
    engine, _, _ = base
    _regler(engine, correctif_veille_intervalle_heures=2, correctif_veille_conservation_jours=60)
    veille = _lister(engine)["veille"]
    assert (veille["intervalle_heures"], veille["conservation_jours"]) == (2, 60)


@pytest.mark.parametrize("champs", [
    {INTERVALLE: 0}, {INTERVALLE: 25}, {ALERTE: 23}, {ALERTE: 169}, {CONSERVATION: 29}, {CONSERVATION: 366},
    {INTERVALLE: 24, ALERTE: 24}, {INTERVALLE: True},
])
@pytest.mark.parametrize("voie", ["interne", "v1"])
def test_valeur_hors_bornes_ou_incoherente_refusee_rien_d_ecrit(base, champs, voie):
    engine, _, _ = base
    avant = _regler(engine)
    saisie = {**champs, "correctif_delai_court_jours": 20}
    if voie == "interne":
        code, detail = _refus(_regler, engine, **saisie)
    else:
        with pytest.raises(arrivees.Refus) as refus:
            _regler_v1(engine, saisie)
        code, detail = refus.value.code, refus.value.message
    assert (code, detail) == (422, svc.DUREES_VEILLE_REFUSEES)
    assert _regler(engine) == avant


def test_intervalle_porte_au_signalement_deja_regle_refuse(base):
    engine, _, _ = base
    _regler(engine, correctif_veille_alerte_heures=24)
    assert _refus(_regler, engine, correctif_veille_intervalle_heures=24)[0] == 422
    assert _regler(engine)[INTERVALLE] == 6


def test_bornes_admises(base):
    engine, _, _ = base
    for valeurs in ({INTERVALLE: 1, ALERTE: 24, CONSERVATION: 30}, {INTERVALLE: 24, ALERTE: 168, CONSERVATION: 365}):
        assert _lues(_regler(engine, **valeurs)) == valeurs


@pytest.mark.parametrize("voie", ["interne", "v1"])
def test_audit_ancienne_et_nouvelle_valeur(base, voie):
    engine, _, traces = base
    saisie = {INTERVALLE: 12, ALERTE: 72, CONSERVATION: 30}
    if voie == "interne":
        _regler(engine, **saisie)
        detail = traces[-1][3]
    else:
        detail = _regler_v1(engine, saisie)["diffs"]
    for attendu in (f"{INTERVALLE}=6->12", f"{ALERTE}=48->72", f"{CONSERVATION}=90->30"):
        assert attendu in detail


def test_trace_impossible_rien_n_est_ecrit(base, monkeypatch):
    engine, _, _ = base

    def echec(*_a, **_k):
        raise RuntimeError("audit indisponible")

    monkeypatch.setattr(svc, "audit_scelle", echec)
    with pytest.raises(RuntimeError):
        _regler(engine, correctif_veille_conservation_jours=30)
    monkeypatch.setattr(svc, "audit_scelle", lambda *_a, **_k: None)
    assert _regler(engine)[CONSERVATION] == 90


@pytest.mark.parametrize("droits", [("parametrage_lecture",), ()])
def test_v1_sans_droit_de_parametrage_meme_refus_que_les_autres_reglages(base, droits):
    from fastapi import HTTPException

    from app.routers import api_v1

    engine, _, _ = base

    def need(droit):
        if droit not in droits:
            raise HTTPException(403, "Droit insuffisant")

    auth = SimpleNamespace(need=need, has=lambda d: d in droits, scope=Scope(GLOBAL), assistant=False)
    with Session(engine) as s:
        for champ in (INTERVALLE, "correctif_veille_certfr"):
            donnees = api_v1.ParametresTicketsIn(**{champ: 12 if champ == INTERVALLE else True})
            with pytest.raises(HTTPException) as refus:
                api_v1.modifier_parametres_tickets_v1(None, donnees, auth=auth, session=s)
            assert refus.value.status_code == 403
        if not droits:
            with pytest.raises(HTTPException) as refus:
                api_v1.lire_parametres_tickets_v1(auth=auth, session=s)
            assert refus.value.status_code == 403
    assert _regler(engine)[INTERVALLE] == 6
