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

"""Schemas publics des lectures /v1 de l'import et des connecteurs (lot 1g, partie 1)."""
from pydantic import BaseModel

from .models import HorodatageUTC


class ColonneImportOut(BaseModel):
    nom: str
    obligatoire: bool
    aide: str


class SpecImportOut(BaseModel):
    kind: str
    ordre: int
    titre: str
    description: str
    colonnes: list[ColonneImportOut]
    exemples: list[list[str]]


class LotImportOut(BaseModel):
    id: int
    kind: str
    titre: str
    cree_le: HorodatageUTC
    nb_creees: int
    statut: str
    annule_le: HorodatageUTC | None


class AnnulationImportOut(BaseModel):
    annulable: bool
    statut: str
    a_supprimer: dict[str, int]
    deja_absents: int
    bloquants: list[str]


class DernierTestSsoOut(BaseModel):
    le: HorodatageUTC
    role: str | None
    mfa: bool
    recent: bool


class ReglagesSsoOut(BaseModel):
    mode_local: str
    creation_auto: bool
    exiger_mfa: bool
    role_it: str
    role_rh: str
    role_demandeur: str
    demandeur_membres_tenant: bool
    secret_expire: str
    ttl: int


class EtatSsoOut(BaseModel):
    configure: bool
    secret_present: bool
    manque: list[str]
    reglages: ReglagesSsoOut
    actif: bool
    dernier_test: DernierTestSsoOut | None
    comptes_secours: int
    avertissement: str | None


class ReglagesGlpiOut(BaseModel):
    actif: bool
    verifier_cert: bool
    types_computer: list[str]
    types_phone: list[str]
    entites: dict[str, int]
    champs: dict[str, str]
    entite_kikan: int | None
    entite_glpi: int
    profil: str


class ConfigGlpiOut(BaseModel):
    config: ReglagesGlpiOut
    jeton_defini: bool
    jeton_application_defini: bool
    configure: bool


class PassageGlpiOut(BaseModel):
    id: int
    sens: str
    debut: HorodatageUTC
    fin: HorodatageUTC | None
    resume: dict[str, int]
    erreur: bool


class ReglagesLdapOut(BaseModel):
    actif: bool
    attribut: str
    groupe_defini: bool


class EtatLdapOut(BaseModel):
    configure: bool
    manque: list[str]
    port: int
    tls: str
    mot_de_passe_present: bool
    autorite_ca_definie: bool
    delai_sec: int
    reglages: ReglagesLdapOut
    actif: bool


class EtatWebhooksOut(BaseModel):
    """Etat de l'envoi des evenements sortants : compteurs, jamais l'hote, l'URL, son chemin ni le secret."""
    actif: bool
    etat: str
    motif_desactivation: str | None
    hote_defini: bool
    evenements: list[str]
    envoyes: int
    echecs_definitifs: int
    abandonnes: int
    file: int
    file_max: int
    dernier_succes: str | None
    dernier_echec: str | None
    derniere_erreur: str | None
    tentatives_max: int
    delai_sec: float
    secret_defini: bool
    depuis: str
