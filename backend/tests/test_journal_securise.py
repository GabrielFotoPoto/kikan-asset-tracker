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
"""Journaux serveur : la pile d'appels est conservee, jamais le texte des exceptions ; empreinte de document salee ;
nettoyage du texte d'un serveur distant (relecture de #352)."""
import hashlib
import logging
import os

os.environ.setdefault("KIKAN_ENV", "development")

import pytest

from app import audit as audit_mod, filestore, journal_securise, main as main_mod

NOM = "ZZDUPONT"
CLE = f"2026/2026_11_02_{NOM}_ZZALICE_ZDA_001.pdf"
MESSAGE_SENSIBLE = f"/zz-secret/coffre/{CLE} INSERT INTO t VALUES ('{NOM}')"


def _declencheur_interne():
    raise RuntimeError(MESSAGE_SENSIBLE)


def _declencheur_chaine():
    try:
        _declencheur_interne()
    except RuntimeError as exc:
        raise ValueError("autre " + NOM) from exc


def _capturer(exc_factory):
    try:
        exc_factory()
    except Exception as exc:  # noqa: BLE001
        return exc
    raise AssertionError("aucune exception levee")


def test_pile_sans_message_garde_les_cadres_et_les_types_mais_aucun_texte():
    pile = journal_securise.pile_sans_message(_capturer(_declencheur_chaine))
    assert "_declencheur_chaine" in pile and "_declencheur_interne" in pile
    assert "test_journal_securise.py" in pile
    assert pile.startswith("ValueError") and "RuntimeError" in pile
    for interdit in (NOM, "zz-secret", "INSERT", "ZDA_001"):
        assert interdit not in pile


def test_erreur_journalise_message_et_pile_sans_texte_d_exception(caplog):
    log = logging.getLogger("kikan.test_journal")
    with caplog.at_level(logging.ERROR, logger="kikan.test_journal"):
        journal_securise.erreur(log, "Echec (%s)", "RuntimeError", exc=_capturer(_declencheur_interne))
    assert "Echec (RuntimeError)" in caplog.text
    assert "_declencheur_interne" in caplog.text
    assert NOM not in caplog.text and "INSERT" not in caplog.text


def test_erreur_ne_leve_jamais(monkeypatch, caplog):
    monkeypatch.setattr(journal_securise, "pile_sans_message", lambda _e: (_ for _ in ()).throw(OSError("x")))
    with caplog.at_level(logging.ERROR, logger="kikan.test_journal"):
        journal_securise.erreur(logging.getLogger("kikan.test_journal"), "Echec (%s)", "OSError", exc=ValueError("y"))
    assert "Echec (OSError)" in caplog.text


def test_echec_du_journal_d_audit_garde_sa_pile_sans_message(monkeypatch, caplog):
    def casse(_engine):
        raise RuntimeError(MESSAGE_SENSIBLE)

    monkeypatch.setattr(audit_mod, "Session", casse)
    with caplog.at_level(logging.ERROR, logger="kikan.audit"):
        audit_mod.audit("systeme", "depot_differe", target=CLE, detail="test")
    assert "Echec d'ecriture du journal d'audit" in caplog.text
    assert "audit.py" in caplog.text and "casse" in caplog.text
    assert NOM not in caplog.text and "INSERT" not in caplog.text and "zz-secret" not in caplog.text


def test_synchronisation_au_demarrage_garde_sa_pile_sans_message(monkeypatch, caplog):
    monkeypatch.setattr(main_mod, "depot_unique", lambda: (_ for _ in ()).throw(RuntimeError(MESSAGE_SENSIBLE)))
    with caplog.at_level(logging.ERROR, logger="kikan.main"):
        main_mod._sync_storage_in_background()
    assert "Synchronisation du stockage impossible au demarrage (RuntimeError)" in caplog.text
    assert "main.py" in caplog.text
    assert NOM not in caplog.text and "INSERT" not in caplog.text


def test_erreur_de_stockage_inattendue_garde_sa_pile_mais_pas_une_storageerror(caplog):
    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        filestore._motif_erreur(_capturer(_declencheur_interne))
    assert "stockage : erreur inattendue (RuntimeError)" in caplog.text
    assert "_declencheur_interne" in caplog.text and NOM not in caplog.text

    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="kikan.filestore"):
        filestore._journaliser_erreur_stockage("Depot (%s)", "x", exc=filestore.StorageError("Partage SMB : indisponible"))
    assert "Depot (x)" in caplog.text and "Traceback" not in caplog.text and "dans " not in caplog.text


# ------------------------------------------------------------------ empreinte salee
def _identifiant_avec_secret(monkeypatch, secret):
    monkeypatch.setenv("KIKAN_SECRET_KEY", secret)
    return filestore.identifiant_journal(CLE)


def test_empreinte_depend_du_secret_de_l_installation_et_n_est_pas_un_simple_sha256(monkeypatch):
    a1 = _identifiant_avec_secret(monkeypatch, "a" * 40)
    a2 = _identifiant_avec_secret(monkeypatch, "a" * 40)
    b = _identifiant_avec_secret(monkeypatch, "b" * 40)
    assert a1 == a2 and a1 != b
    sans_sel = hashlib.sha256(CLE.encode()).hexdigest()[:12]
    assert sans_sel not in a1 and sans_sel not in b


def test_empreinte_sans_secret_valide_reste_stable_dans_le_processus(monkeypatch):
    monkeypatch.setenv("KIKAN_SECRET_KEY", "court")
    assert filestore.identifiant_journal(CLE) == filestore.identifiant_journal(CLE)
    assert filestore.identifiant_journal(CLE) != filestore.identifiant_journal(CLE + "x")


# ------------------------------------------------------------------ nettoyage du texte d'un serveur distant
@pytest.mark.parametrize("texte,interdit", [
    ("Erreur sur https://srv-interne.local/coffre/x pour le dossier", "srv-interne"),
    (r"Acces refuse a \srv\partage\ZZDUPONT", "ZZDUPONT"),
    ("Le champ SALARIE n'accepte pas la valeur 'ZZDUPONT Alice'", "ZZDUPONT"),
    ('Valeur "ZZDUPONT" invalide', "ZZDUPONT"),
    ("Document ZZDUPONT_ALICE.pdf introuvable", "ZZDUPONT"),
    ("Dossier sites/ZZDUPONT/remises inconnu", "ZZDUPONT"),
])
def test_assainir_journal_masque_adresses_chemins_valeurs_et_noms_de_pdf(texte, interdit):
    propre = filestore._assainir_journal(texte)
    assert interdit not in propre
    assert "\n" not in propre


def test_assainir_journal_garde_un_diagnostic_lisible_et_tronque():
    assert filestore._assainir_journal("Index field not found") == "Index field not found"
    assert filestore._assainir_journal("Partage SMB : stockage d'acces refuse, l'operateur voit") \
        == "Partage SMB : stockage d'acces refuse, l'operateur voit"
    assert len(filestore._assainir_journal("x " * 500)) == 200
