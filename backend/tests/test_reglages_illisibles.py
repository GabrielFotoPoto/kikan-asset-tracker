# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek, DeepSeek).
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

"""Reglages numeriques illisibles : aucune erreur 500, conservation la plus longue pour les durees de purge.

Sans base de donnees : appsettings.get est remplace par un dictionnaire en memoire. Donnees fictives uniquement.
ASCII strict : les caracteres non ASCII sont ecrits en echappements unicode.
"""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app import appsettings, attachments, campagnes, ldap_auth, purge, tickets, vm_service  # noqa: E402
from app.routers import portail  # noqa: E402

EXPOSANT = "\u00b2"
GEANT = "9" * 40
ILLISIBLES = (EXPOSANT, "abc", "", "-5", GEANT)


def avec(monkeypatch, valeurs):
    monkeypatch.setattr(appsettings, "get", lambda _session, cle, defaut=None: valeurs.get(cle, defaut))


def test_fonction_de_lecture_partagee():
    lire = getattr(appsettings, "lire_entier", None)
    assert lire is not None
    assert lire(None, 42, 1, 10) == 42
    assert lire("7", 42, 1, 10) == 7
    assert lire("12", 42, 1, 10) == 10
    assert lire("0", 42, 1, 10) == 1
    for brut in ILLISIBLES:
        assert lire(brut, 42, 1, 10) == 42
        assert lire(brut, 42, 1, 10, illisible=10) == 10


CONSERVATIONS = [
    ("salaries sortis", purge.retention_mois, purge.RETENTION_KEY, 12, purge.RETENTION_MAX, (0, 12, 240)),
    ("delai de grace", purge.delai_grace, purge.GRACE_KEY, 30, purge.GRACE_MAX, (0, 7, 365)),
    ("journal", purge.retention_audit_mois, purge.AUDIT_RETENTION_KEY, 0, 0, (0, 6, 120)),
    ("tickets clos", tickets.retention_tickets_clos_mois, tickets.RETENTION_TICKETS_CLOS_KEY, 24,
     tickets.RETENTION_TICKETS_CLOS_MAX, (0, 24, 120)),
    ("violations", tickets.retention_violations_mois, tickets.RETENTION_VIOLATIONS_KEY, 60,
     tickets.RETENTION_VIOLATIONS_MAX, (12, 60, 120)),
    ("statistiques tickets", tickets.retention_stats_tickets_mois, tickets.RETENTION_STATS_TICKETS_KEY, 60,
     tickets.RETENTION_STATS_TICKETS_MAX, (12, 60, 120)),
    ("VM disparues", vm_service.retention_mois, vm_service.RETENTION_KEY, 12,
     vm_service.RETENTION_MAX, (1, 12, 120)),
]


@pytest.mark.parametrize("nom, lire, cle, defaut, illisible, valides", CONSERVATIONS, ids=[c[0] for c in CONSERVATIONS])
def test_conservation_absente_garde_le_defaut(monkeypatch, nom, lire, cle, defaut, illisible, valides):
    avec(monkeypatch, {})
    assert lire(None) == defaut


@pytest.mark.parametrize("nom, lire, cle, defaut, illisible, valides", CONSERVATIONS, ids=[c[0] for c in CONSERVATIONS])
def test_conservation_valide_inchangee(monkeypatch, nom, lire, cle, defaut, illisible, valides):
    for valeur in valides:
        avec(monkeypatch, {cle: str(valeur)})
        assert lire(None) == valeur


@pytest.mark.parametrize("nom, lire, cle, defaut, illisible, valides", CONSERVATIONS, ids=[c[0] for c in CONSERVATIONS])
def test_conservation_illisible_ou_hors_bornes_purge_le_plus_tard(monkeypatch, nom, lire, cle, defaut, illisible, valides):
    hors_bornes = [str(illisible + 1) if illisible else "1"]
    if 0 not in valides:
        hors_bornes.append("0")
    for brut in ILLISIBLES + ("999999", *hors_bornes):
        avec(monkeypatch, {cle: brut})
        assert lire(None) == illisible, (nom, brut)


@pytest.mark.parametrize("valeur, attendu", [("999999", 120), ("0", 12), ("-5", 60), (EXPOSANT, 60), (GEANT, 60)])
def test_trace_reprise_garde_son_comportement_et_ne_plante_pas(monkeypatch, valeur, attendu):
    avec(monkeypatch, {purge.REPRISE_RETENTION_KEY: valeur})
    assert purge.retention_reprise_audit_mois(None) == attendu


@pytest.mark.parametrize("brut", ["365.0", "", "abc", "0", "5", "29", "366", EXPOSANT, "9" * 5000])
def test_veille_conservation_deja_illisible_garde_le_maximum(monkeypatch, brut):
    avec(monkeypatch, {tickets.VEILLE_CONSERVATION_KEY: brut})
    assert tickets.veille_conservation_jours(None) == tickets.VEILLE_CONSERVATION_MAX


@pytest.mark.parametrize("valeur", ILLISIBLES)
@pytest.mark.parametrize("nom, lire, cle, defaut", [
    ("taille piece jointe", attachments.taille_max_mio, attachments.TAILLE_MAX_KEY, attachments.TAILLE_MAX_DEFAUT_MIO),
    ("plafond pieces jointes", attachments.plafond_global_mio, attachments.PLAFOND_GLOBAL_KEY,
     attachments.PLAFOND_GLOBAL_DEFAUT_MIO),
    ("cloture auto", tickets.cloture_auto_jours, tickets.CLOTURE_AUTO_KEY, tickets.CLOTURE_AUTO_DEFAUT),
    ("delai correctif court", tickets.correctif_delai_court_jours, tickets.CORRECTIF_DELAI_COURT_KEY,
     tickets.CORRECTIF_DELAI_COURT_DEFAUT),
    ("delai correctif long", tickets.correctif_delai_long_jours, tickets.CORRECTIF_DELAI_LONG_KEY,
     tickets.CORRECTIF_DELAI_LONG_DEFAUT),
    ("alerte correctif", tickets.correctif_alerte_avant_jours, tickets.CORRECTIF_ALERTE_AVANT_KEY,
     tickets.CORRECTIF_ALERTE_AVANT_DEFAUT),
    ("intervalle veille", tickets.veille_intervalle_heures, tickets.VEILLE_INTERVALLE_KEY,
     tickets.VEILLE_INTERVALLE_DEFAUT),
    ("alerte veille", tickets.veille_alerte_heures, tickets.VEILLE_ALERTE_KEY, tickets.VEILLE_ALERTE_DEFAUT),
    ("seuil campagne", campagnes.seuil_mails, campagnes.SEUIL_KEY, campagnes.SEUIL_DEFAUT),
    ("activation portail", portail._activation_heures, portail.ACTIVATION_HEURES_KEY, portail.ACTIVATION_HEURES_DEFAUT),
])
def test_autre_reglage_illisible_garde_le_defaut(monkeypatch, nom, lire, cle, defaut, valeur):
    avec(monkeypatch, {cle: valeur})
    assert lire(None) == defaut, (nom, valeur)


@pytest.mark.parametrize("valeur", ILLISIBLES)
def test_fenetre_campagne_illisible_reste_desactivee(monkeypatch, valeur):
    avec(monkeypatch, {campagnes.FENETRE_KEY: valeur})
    assert campagnes.fenetre_heures(None) == campagnes.FENETRE_DESACTIVE


@pytest.mark.parametrize("valeur, attendu", [("1", 1), ("5", 5), ("10", 10)])
def test_taille_piece_jointe_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {attachments.TAILLE_MAX_KEY: valeur})
    assert attachments.taille_max_mio(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("10", 10), ("2048", 2048), ("51200", 51200)])
def test_plafond_piece_jointe_valide_inchange(monkeypatch, valeur, attendu):
    avec(monkeypatch, {attachments.PLAFOND_GLOBAL_KEY: valeur})
    assert attachments.plafond_global_mio(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("0", 0), ("24", 24), ("48", 48), ("72", 72)])
def test_fenetre_campagne_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {campagnes.FENETRE_KEY: valeur})
    assert campagnes.fenetre_heures(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("1", 1), ("5", 5), ("50", 50)])
def test_seuil_campagne_valide_inchange(monkeypatch, valeur, attendu):
    avec(monkeypatch, {campagnes.SEUIL_KEY: valeur})
    assert campagnes.seuil_mails(None) == attendu


@pytest.mark.parametrize("valeur", ["0", "51", "999999"])
def test_seuil_campagne_hors_bornes_garde_le_defaut(monkeypatch, valeur):
    avec(monkeypatch, {campagnes.SEUIL_KEY: valeur})
    assert campagnes.seuil_mails(None) == campagnes.SEUIL_DEFAUT


@pytest.mark.parametrize("valeur, attendu", [("0", 0), ("7", 7), ("90", 90)])
def test_cloture_auto_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {tickets.CLOTURE_AUTO_KEY: valeur})
    assert tickets.cloture_auto_jours(None) == attendu


def test_delais_cibles_valides_inchanges(monkeypatch):
    avec(monkeypatch, {})
    assert tickets.delais_cibles(None) == tickets.DELAIS_CIBLES_DEFAUT
    avec(monkeypatch, {"tickets_delai_critique_h": "2", "tickets_delai_haute_h": "12",
                       "tickets_delai_moyenne_h": "48", "tickets_delai_faible_h": "240"})
    assert tickets.delais_cibles(None) == {"critique": 2, "haute": 12, "moyenne": 48, "faible": 240}


@pytest.mark.parametrize("valeur, attendu", [("1", 1), ("14", 14), ("90", 90)])
def test_delai_correctif_court_valide_inchange(monkeypatch, valeur, attendu):
    avec(monkeypatch, {tickets.CORRECTIF_DELAI_COURT_KEY: valeur})
    assert tickets.correctif_delai_court_jours(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("1", 1), ("6", 6), ("24", 24)])
def test_intervalle_veille_valide_inchange(monkeypatch, valeur, attendu):
    avec(monkeypatch, {tickets.VEILLE_INTERVALLE_KEY: valeur})
    assert tickets.veille_intervalle_heures(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("24", 24), ("48", 48), ("168", 168)])
def test_alerte_veille_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {tickets.VEILLE_ALERTE_KEY: valeur})
    assert tickets.veille_alerte_heures(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [("24", 24), ("72", 72), ("168", 168)])
def test_activation_portail_valide_inchangee(monkeypatch, valeur, attendu):
    avec(monkeypatch, {portail.ACTIVATION_HEURES_KEY: valeur})
    assert portail._activation_heures(None) == attendu


@pytest.mark.parametrize("valeur, attendu", [(None, 636), ("", 636), ("389", 389), ("636", 636)])
def test_port_ldap_valide_ou_absent_inchange(monkeypatch, valeur, attendu):
    monkeypatch.setenv("KIKAN_LDAP_TLS", "ldaps")
    if valeur is None:
        monkeypatch.delenv("KIKAN_LDAP_PORT", raising=False)
    else:
        monkeypatch.setenv("KIKAN_LDAP_PORT", valeur)
    assert ldap_auth._port() == attendu


@pytest.mark.parametrize("valeur, attendu", [(None, 389), ("", 389), ("389", 389), ("636", 636)])
def test_port_ldap_starttls_inchange(monkeypatch, valeur, attendu):
    monkeypatch.setenv("KIKAN_LDAP_TLS", "starttls")
    if valeur is None:
        monkeypatch.delenv("KIKAN_LDAP_PORT", raising=False)
    else:
        monkeypatch.setenv("KIKAN_LDAP_PORT", valeur)
    assert ldap_auth._port() == attendu


@pytest.mark.parametrize("valeur", ILLISIBLES + ("70000", "0"))
@pytest.mark.parametrize(("tls", "attendu"), [("ldaps", 636), ("starttls", 389)])
def test_port_ldap_illisible_ou_hors_bornes_garde_le_defaut(monkeypatch, tls, attendu, valeur):
    monkeypatch.setenv("KIKAN_LDAP_TLS", tls)
    monkeypatch.setenv("KIKAN_LDAP_PORT", valeur)
    assert ldap_auth._port() == attendu


@pytest.mark.parametrize("valeur, attendu", [(None, 5), ("", 5), ("1", 1), ("5", 5), ("15", 15)])
def test_timeout_ldap_valide_ou_absent_inchange(monkeypatch, valeur, attendu):
    if valeur is None:
        monkeypatch.delenv("KIKAN_LDAP_TIMEOUT_SEC", raising=False)
    else:
        monkeypatch.setenv("KIKAN_LDAP_TIMEOUT_SEC", valeur)
    assert ldap_auth._timeout() == attendu


@pytest.mark.parametrize("valeur", ILLISIBLES)
def test_timeout_ldap_illisible_garde_le_defaut(monkeypatch, valeur):
    monkeypatch.setenv("KIKAN_LDAP_TIMEOUT_SEC", valeur)
    assert ldap_auth._timeout() == 5
