# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Moteur pur de normalisation et de rapprochement (lot E1) : machines EDR <-> Kikan et avis CERT-FR.

Aucune dependance reseau ni base de donnees. Deux candidats possibles = ambiguite, jamais de choix automatique.
"""
from dataclasses import dataclass
import re
from typing import Iterable
import unicodedata

NIVEAU_CVE = "concerne_cve"
NIVEAU_PRODUIT = "a_verifier_produit"
NIVEAU_SANS = "sans_correspondance"

STATUT_RAPPROCHEE = "rapprochee"
STATUT_AMBIGUITE = "ambiguite"
STATUT_HORS_INVENTAIRE = "hors_inventaire"

_SERIES_GENERIQUES = frozenset({
    "TO BE FILLED BY O.E.M.",
    "TO BE FILLED BY OEM",
    "DEFAULT STRING",
    "NONE",
    "N/A",
    "NA",
    "NOT APPLICABLE",
    "NOT SPECIFIED",
    "SYSTEM SERIAL NUMBER",
    "CHASSIS SERIAL NUMBER",
    "UNKNOWN",
    "UNSPECIFIED",
    "INVALID",
    "EMPTY",
    "O.E.M.",
    "OEM",
})
_UUID_NULS = frozenset({
    "00000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff",
})
_CVE_RX = re.compile(r"^CVE-\d{4}-\d{4,}$")
_HEX32_RX = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True)
class CandidatKikan:
    type_objet: str  # "asset" ou "machine_virtuelle"
    objet_id: int
    nom: str
    numero_serie: str | None = None
    uuid_materiel: str | None = None
    identifiant_interne: str | None = None


@dataclass(frozen=True)
class LogicielEdrDonnee:
    produit: str
    version: str | None = None
    editeur: str | None = None


@dataclass(frozen=True)
class MachineEdrDonnee:
    id_edr: str
    nom_hote: str
    numero_serie: str | None = None
    uuid_materiel: str | None = None
    cves: tuple[str, ...] = ()
    logiciels: tuple[LogicielEdrDonnee, ...] = ()


@dataclass(frozen=True)
class ResultatRapprochementMachine:
    statut: str
    candidat: CandidatKikan | None
    cle: str | None
    candidats_ambigus: tuple[CandidatKikan, ...] = ()


@dataclass(frozen=True)
class ResultatRapprochementAvis:
    id_edr: str
    nom_hote: str
    niveau: str
    cves_trouvees: tuple[str, ...] = ()
    logiciels_trouves: tuple[str, ...] = ()


def normaliser_numero_serie(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    norm = " ".join(valeur.strip().upper().split())
    if len(norm) < 4 or norm in _SERIES_GENERIQUES:
        return None
    alnum = re.sub(r"[\s\-_.]", "", norm)
    if len(alnum) < 4 or len(set(alnum)) <= 1:
        return None
    return norm


def normaliser_uuid(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    hex_seul = valeur.strip().lower().replace("-", "")
    if not _HEX32_RX.match(hex_seul):
        return None
    canon = f"{hex_seul[0:8]}-{hex_seul[8:12]}-{hex_seul[12:16]}-{hex_seul[16:20]}-{hex_seul[20:32]}"
    return None if canon in _UUID_NULS else canon


def normaliser_nom_hote(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    brut = valeur.strip().lower().split(".", 1)[0].strip()
    return brut or None


def normaliser_cve(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    propre = valeur.strip().upper()
    return propre if _CVE_RX.match(propre) else None


def normaliser_texte_produit(valeur: str | None) -> str:
    if not valeur or not isinstance(valeur, str):
        return ""
    sans_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", valeur) if not unicodedata.combining(ch)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents.lower()).split())


def _indexer_candidats(candidats: Iterable[CandidatKikan]) -> tuple[dict, dict, dict]:
    par_serie: dict[str, list[CandidatKikan]] = {}
    par_uuid: dict[str, list[CandidatKikan]] = {}
    par_nom: dict[str, list[CandidatKikan]] = {}
    for c in candidats:
        if c.type_objet == "asset":
            sn = normaliser_numero_serie(c.numero_serie)
            if sn:
                par_serie.setdefault(sn, []).append(c)
        uu = normaliser_uuid(c.uuid_materiel)
        if uu:
            par_uuid.setdefault(uu, []).append(c)
        nom_cle = c.identifiant_interne if c.type_objet == "asset" else c.nom
        nh = normaliser_nom_hote(nom_cle)
        if nh:
            par_nom.setdefault(nh, []).append(c)
    return par_serie, par_uuid, par_nom


def _rapprocher_avec_index(
    machine: MachineEdrDonnee,
    par_serie: dict[str, list[CandidatKikan]],
    par_uuid: dict[str, list[CandidatKikan]],
    par_nom: dict[str, list[CandidatKikan]],
) -> ResultatRapprochementMachine:
    etapes = (
        ("numero_serie", normaliser_numero_serie(machine.numero_serie), par_serie),
        ("uuid_materiel", normaliser_uuid(machine.uuid_materiel), par_uuid),
        ("nom_hote", normaliser_nom_hote(machine.nom_hote), par_nom),
    )
    for nom_cle, cle_norm, index in etapes:
        if not cle_norm:
            continue
        trouves = index.get(cle_norm)
        if not trouves:
            continue
        if len(trouves) == 1:
            return ResultatRapprochementMachine(STATUT_RAPPROCHEE, trouves[0], nom_cle)
        return ResultatRapprochementMachine(STATUT_AMBIGUITE, None, nom_cle, tuple(trouves))
    return ResultatRapprochementMachine(STATUT_HORS_INVENTAIRE, None, None)


def rapprocher_machine(machine: MachineEdrDonnee, candidats: Iterable[CandidatKikan]) -> ResultatRapprochementMachine:
    """Rapproche une machine EDR de l'inventaire Kikan (serie -> UUID -> nom d'hote).

    En cas de numero de serie ambigu (plusieurs candidats Kikan), le moteur s'arrete immediatement en
    ambiguite sans essayer l'UUID ni le nom d'hote.
    """
    par_serie, par_uuid, par_nom = _indexer_candidats(candidats)
    return _rapprocher_avec_index(machine, par_serie, par_uuid, par_nom)


def rapprocher_machines(
    machines: Iterable[MachineEdrDonnee],
    candidats: Iterable[CandidatKikan],
) -> dict[str, ResultatRapprochementMachine]:
    """Rapproche un lot de machines EDR issu d'une seule source par appel.

    Si deux machines EDR distinctes (id_edr differents) visent le meme objet Kikan, elles passent en ambiguite.
    Un meme id_edr repete dans la liste d'entree ne se rend pas ambigu avec lui-meme. En cas de numero de serie
    ambigu, le moteur s'arrete immediatement en ambiguite sans essayer l'UUID ni le nom d'hote.
    """
    par_serie, par_uuid, par_nom = _indexer_candidats(candidats)
    resultats: dict[str, ResultatRapprochementMachine] = {}
    for m in machines:
        resultats[m.id_edr] = _rapprocher_avec_index(m, par_serie, par_uuid, par_nom)
    par_cible: dict[tuple[str, int], list[str]] = {}
    for id_edr, res in resultats.items():
        if res.statut == STATUT_RAPPROCHEE and res.candidat is not None:
            par_cible.setdefault((res.candidat.type_objet, res.candidat.objet_id), []).append(id_edr)
    for ids_edr in par_cible.values():
        if len(ids_edr) > 1:
            for id_edr in ids_edr:
                ancien = resultats[id_edr]
                resultats[id_edr] = ResultatRapprochementMachine(
                    STATUT_AMBIGUITE, None, ancien.cle, (ancien.candidat,) if ancien.candidat else ()
                )
    return resultats


def _contient_sequence_mots(texte: str, motif: str) -> bool:
    if len(motif) < 3 or motif.isdigit():
        return False
    mots = motif.split()
    if not any(len(mot) >= 3 and not mot.isdigit() for mot in mots):
        return False
    return f" {motif} " in f" {texte} "


def _libelle_logiciel(log: LogicielEdrDonnee) -> str:
    return f"{log.produit.strip()} {log.version.strip()}".strip() if log.version else log.produit.strip()


def rapprocher_avis(
    machine: MachineEdrDonnee,
    cves_avis: Iterable[str],
    produits_avis: Iterable[str] = (),
) -> ResultatRapprochementAvis:
    """Rapproche une machine EDR d'un avis CERT-FR : passe 1 (CVE exacte), puis passe 2 (produit/version)."""
    cves_cible = {c for raw in cves_avis if (c := normaliser_cve(raw))}
    cves_machine = {c for raw in machine.cves if (c := normaliser_cve(raw))}
    communes = tuple(sorted(cves_cible & cves_machine))
    if communes:
        return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_CVE, cves_trouvees=communes)

    produits_norm = [p for raw in produits_avis if (p := normaliser_texte_produit(raw))]
    logiciels_trouves: list[str] = []
    if produits_norm and machine.logiciels:
        for log in machine.logiciels:
            prod_norm = normaliser_texte_produit(log.produit)
            complet_norm = normaliser_texte_produit(_libelle_logiciel(log))
            if any(_contient_sequence_mots(adv, prod_norm) or _contient_sequence_mots(complet_norm, adv)
                   for adv in produits_norm):
                lib = _libelle_logiciel(log)
                if lib and lib not in logiciels_trouves:
                    logiciels_trouves.append(lib)
    if logiciels_trouves:
        return ResultatRapprochementAvis(
            machine.id_edr, machine.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(logiciels_trouves)
        )
    return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_SANS)
