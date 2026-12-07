# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits et minimisation des lectures /v1 de l'import et des connecteurs (lot 1g, partie 1).

Fonctions pures, testees sans base (backend/tests/test_connecteurs_regles.py) : les routes /v1 appellent les memes
fonctions que l'ecran, puis retirent ici ce qui aiderait un attaquant ou designe une personne : adresses de serveur,
identifiants de tenant et de client, DN, chemins, comptes des operateurs, adresse e-mail du compte de test, textes d'erreur.
Aucune de ces lectures ne joint LDAP, GLPI ni Microsoft 365, ni ne resout un nom.
"""
import time
from datetime import datetime, timezone

# Reserves au role informatique, comme a l'ecran.
DROITS = frozenset({"import_lecture", "connecteurs_lecture"})
CHAMPS_REGLAGES_SSO = ("mode_local", "creation_auto", "exiger_mfa", "role_it", "role_rh", "role_demandeur",
                       "demandeur_membres_tenant", "secret_expire", "ttl")
CHAMPS_LOT = ("id", "kind", "titre", "cree_le", "nb_creees", "statut", "annule_le")
CHAMPS_GLPI = ("actif", "verifier_cert", "types_computer", "types_phone", "entites", "champs", "entite_kikan", "entite_glpi",
               "profil")


def etat_sso(config: dict, reglages: dict, comptes_secours: int, avertissement: str | None, validite_test_sec: int,
             maintenant: float | None = None) -> dict:
    """Etat de la connexion Microsoft 365 : sans tenant, client, adresses ni compte qui a fait le test."""
    test = reglages.get("test")
    maintenant = time.time() if maintenant is None else maintenant
    dernier_test = None
    if isinstance(test, dict) and test.get("ts"):
        dernier_test = {"le": datetime.fromtimestamp(test["ts"], timezone.utc).replace(tzinfo=None),
                        "role": test.get("role"), "mfa": bool(test.get("mfa")),
                        "recent": maintenant - test["ts"] <= validite_test_sec}
    return {
        "configure": config["configure"], "secret_present": config["secret_present"], "manque": config["manque"],
        "reglages": {c: reglages[c] for c in CHAMPS_REGLAGES_SSO},
        "actif": reglages["actif"], "dernier_test": dernier_test,
        "comptes_secours": comptes_secours, "avertissement": avertissement,
    }


def lot_import(lot: dict) -> dict:
    """Import reel sans le compte qui l'a fait ni celui qui l'a annule."""
    return {c: lot[c] for c in CHAMPS_LOT}


def config_glpi(vue: dict) -> dict:
    """Reglages GLPI sans l'adresse du serveur ; jetons seulement signales comme definis."""
    return {"config": {c: vue["config"][c] for c in CHAMPS_GLPI}, "jeton_defini": vue["jeton_defini"],
            "jeton_application_defini": vue["jeton_application_defini"], "configure": vue["pret"]}


def passage_glpi(passage: dict) -> dict:
    """Synchronisation GLPI : sens, dates et comptes, sans le compte qui l'a lancee ni le texte de l'erreur."""
    return {"id": passage["id"], "sens": passage["sens"], "debut": passage["debut"], "fin": passage["fin"],
            "resume": passage["resume"], "erreur": bool(passage["erreurs"])}


def etat_webhooks(etat: dict) -> dict:
    """Envoi des evenements sortants sans le nom d'hote : seul un booleen dit si une destination est definie."""
    return {**{c: v for c, v in etat.items() if c != "hote"}, "hote_defini": bool(etat["hote"])}


def etat_ldap(etat: dict) -> dict:
    """Annuaire LDAP sans serveurs, base, DN de service, mot de passe, chemin du certificat ni DN du groupe."""
    config = etat["config"]
    return {
        "configure": config["configure"], "manque": config["manque"], "port": config["port"], "tls": config["tls"],
        "mot_de_passe_present": config["bind_password_present"], "autorite_ca_definie": bool(config["ca_bundle"]),
        "delai_sec": config["timeout_sec"],
        "reglages": {"actif": etat["reglages"]["actif"], "attribut": etat["reglages"]["attribut"],
                     "groupe_defini": bool(etat["reglages"]["groupe_dn"])},
        "actif": etat["actif"],
    }
