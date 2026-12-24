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

"""Rapport par ligne (retires/refuses) du retrait direct depuis Anomalies, garde par le recu du clic et par la relecture
/v1 (GET /v1/confirmations/{id}), meme apres l'effacement de `contenu` (revue PR #571)."""
import os
import secrets
from datetime import timedelta
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import confirmations
from app.models import Confirmation

JETON, COMPTE = SimpleNamespace(nom="ZZ Assistant"), SimpleNamespace(username="zz.test")


def _conf(**kw) -> Confirmation:
    maintenant = confirmations.utcnow()
    base = dict(id="c" * 32, token_id=1, delegation_id=1, account_id=1, jti="jti", operation="retrait_anomalies.retirer",
               cible="revues/anomalies", contenu={"acces_ids": [501, 502]}, empreinte="e" * 64, version_contrat="1.43.0",
               statut="en_attente", resultat=None, reference=None, effet_detail=None, objet_id=None,
               cree_le=maintenant, expire_le=maintenant + timedelta(minutes=5), termine_le=None)
    base.update(kw)
    return Confirmation(**base)


class _SessionValidation:
    def __init__(self):
        self.ajouts = []
        self.commits = 0
        self.info = {}

    def add(self, obj):
        self.ajouts.append(obj)

    def commit(self):
        self.commits += 1


def test_executer_et_valider_garde_le_rapport_par_ligne_apres_effacement(monkeypatch):
    conf = _conf()
    resultat = {"resultat": "modifie", "id": 0, "etat": "e1", "retires": [501], "refuses": [{"acces_id": 502, "raison": "x"}]}
    monkeypatch.setattr(confirmations, "_executer", lambda *_a, **_k: resultat)
    monkeypatch.setattr(confirmations, "sceller", lambda *_a, **_k: None)   # les traces ont leurs essais
    session = _SessionValidation()

    out = confirmations._executer_et_valider(session, conf, token=JETON, account=COMPTE, contenu_avant={}, ip=None)

    assert out == resultat
    assert conf.contenu is None   # efface comme avant
    assert conf.effet_detail == {"retires": [501], "refuses": [{"acces_id": 502, "raison": "x"}]}
    assert session.commits == 1


def test_executer_et_valider_sans_rapport_par_ligne_laisse_effet_detail_vide(monkeypatch):
    """Les autres genres (ex. revue_creation) ne mettent jamais de rapport : effet_detail reste null, pas un dict vide."""
    conf = _conf(operation="revue_creation.lancer", contenu={"entite_ids": [], "application_ids": []})
    resultat = {"resultat": "cree", "id": 7, "etat": "e1"}
    monkeypatch.setattr(confirmations, "_executer", lambda *_a, **_k: resultat)
    monkeypatch.setattr(confirmations, "sceller", lambda *_a, **_k: None)   # les traces ont leurs essais
    session = _SessionValidation()

    confirmations._executer_et_valider(session, conf, token=JETON, account=COMPTE, contenu_avant={}, ip=None)

    assert conf.effet_detail is None


def test_vue_assistant_relit_le_rapport_par_ligne_apres_validation(monkeypatch):
    conf = _conf(statut="validee", resultat="modifie", reference="0",
                 effet_detail={"retires": [501], "refuses": [{"acces_id": 502, "raison": "deja retire"}]})
    monkeypatch.setattr(confirmations, "_a_jour", lambda *_a, **_k: None)

    class _SessionLecture:
        def get(self, _modele, _id):
            return conf

    token = type("T", (), {"id": 1})()
    delegation = type("D", (), {"id": 1})()
    out = confirmations.vue_assistant(_SessionLecture(), conf.id, token, delegation)

    assert out["retires"] == [501]
    assert out["refuses"] == [{"acces_id": 502, "raison": "deja retire"}]


def test_vue_assistant_masque_le_rapport_tant_que_non_validee(monkeypatch):
    """Meme si effet_detail etait deja rempli (ne devrait jamais arriver avant validee), rien n'est montre."""
    conf = _conf(statut="en_attente", effet_detail={"retires": [501], "refuses": []})
    monkeypatch.setattr(confirmations, "_a_jour", lambda *_a, **_k: None)

    class _SessionLecture:
        def get(self, _modele, _id):
            return conf

    token = type("T", (), {"id": 1})()
    delegation = type("D", (), {"id": 1})()
    out = confirmations.vue_assistant(_SessionLecture(), conf.id, token, delegation)

    assert out["retires"] is None and out["refuses"] is None


class _SessionCarte:
    def __init__(self, conf):
        self._conf = conf

    def get(self, _modele, _id):
        return None   # ni jeton ni entite : la carte les affiche "-"


def _vue_carte(monkeypatch, conf):
    monkeypatch.setattr(confirmations, "_de_ce_compte", lambda *_a, **_k: conf)
    monkeypatch.setattr(confirmations, "_a_jour", lambda *_a, **_k: None)
    return confirmations.vue_carte(_SessionCarte(conf), conf.id, account=None)


def test_vue_carte_relit_le_rapport_par_ligne_apres_rechargement(monkeypatch):
    """A CORRIGER (revue PR #571) : le recu a l'ecran, apres rechargement de la carte, montre le meme rapport par ligne."""
    conf = _conf(statut="validee", resultat="modifie", reference="0",
                 effet_detail={"retires": [501], "refuses": [{"acces_id": 502, "raison": "deja retire"}]})
    out = _vue_carte(monkeypatch, conf)
    assert out["retires"] == [501]
    assert out["refuses"] == [{"acces_id": 502, "raison": "deja retire"}]


def test_vue_carte_masque_le_rapport_tant_que_non_validee(monkeypatch):
    conf = _conf(statut="refusee", effet_detail={"retires": [501], "refuses": []})
    out = _vue_carte(monkeypatch, conf)
    assert out["retires"] is None and out["refuses"] is None
