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
from dataclasses import dataclass, field
import ipaddress
import re
from typing import Iterable
import unicodedata

NIVEAU_CVE = "concerne_cve"
NIVEAU_PRODUIT = "a_verifier_produit"
NIVEAU_SANS = "sans_correspondance"

STATUT_RAPPROCHEE = "rapprochee"
STATUT_AMBIGUITE = "ambiguite"
STATUT_HORS_INVENTAIRE = "hors_inventaire"

# Formes alphanumeriques seules (majuscules + chiffres), independantes de la ponctuation.
_SERIES_GENERIQUES_ALNUM = frozenset({
    "TOBEFILLEDBYOEM",
    "DEFAULTSTRING",
    "NONE",
    "NULL",
    "NA",
    "NOTAPPLICABLE",
    "NOTAVAILABLE",
    "NOTSPECIFIED",
    "SERIAL",
    "SERIALNUMBER",
    "SYSTEMSERIALNUMBER",
    "CHASSISSERIALNUMBER",
    "UNKNOWN",
    "UNSPECIFIED",
    "INVALID",
    "EMPTY",
    "OEM",
    "0123456789",
    "123456789",
})
_UUID_GENERIQUES = frozenset({
    "00000000-0000-0000-0000-000000000001",
    "03000200-0400-0500-0006-000700080009",
})
_CVE_RX = re.compile(r"^CVE-[0-9]{4}-[0-9]{4,}$")
_UUID_TIRETS_RX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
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


@dataclass
class AvisPrepare:
    """Avis CERT-FR normalise une seule fois, avec index par mot et cache par logiciel distinct."""

    cves: frozenset[str]
    produits: tuple[str, ...]
    par_mot: dict[str, tuple[int, ...]]
    cache_logiciels: dict[tuple[str, str | None], tuple[bool, str]] = field(default_factory=dict)


def _nettoyer_invisibles(valeur: str) -> str:
    """Retire les caracteres de controle (Cc), bidirectionnels et de largeur nulle (Cf)."""
    sans_sauts = valeur.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "".join(ch for ch in sans_sauts if unicodedata.category(ch) not in ("Cc", "Cf"))


def normaliser_numero_serie(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    norm = " ".join(_nettoyer_invisibles(valeur).strip().upper().split())
    alnum = re.sub(r"[^A-Z0-9]+", "", norm)
    if len(alnum) < 4 or len(set(alnum)) <= 1 or alnum in _SERIES_GENERIQUES_ALNUM:
        return None
    return norm


def normaliser_uuid(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    brut = _nettoyer_invisibles(valeur).strip().lower()
    if _UUID_TIRETS_RX.match(brut):
        hex_seul = brut.replace("-", "")
        canon = brut
    elif _HEX32_RX.match(brut):
        hex_seul = brut
        canon = f"{hex_seul[0:8]}-{hex_seul[8:12]}-{hex_seul[12:16]}-{hex_seul[16:20]}-{hex_seul[20:32]}"
    else:
        return None
    if len(set(hex_seul)) <= 1 or canon in _UUID_GENERIQUES:
        return None
    return canon


def _est_adresse_ip(brut: str) -> bool:
    candidat = brut.strip("[]").split("%", 1)[0]
    try:
        ipaddress.ip_address(candidat)
        return True
    except ValueError:
        return False


def _decomposer_nom_hote(valeur: str | None) -> tuple[str, str | None] | None:
    if not valeur or not isinstance(valeur, str):
        return None
    brut = _nettoyer_invisibles(valeur).strip().lower().rstrip(".")
    if not brut or _est_adresse_ip(brut):
        return None
    if "." in brut:
        court, domaine = brut.split(".", 1)
        court = court.strip()
        domaine_norm = domaine.strip() or None
        if not court:
            return None
        return court, domaine_norm
    return brut, None


def normaliser_nom_hote(valeur: str | None) -> str | None:
    decomp = _decomposer_nom_hote(valeur)
    if decomp is None:
        return None
    court, domaine = decomp
    return f"{court}.{domaine}" if domaine else court


def normaliser_cve(valeur: str | None) -> str | None:
    if not valeur or not isinstance(valeur, str):
        return None
    propre = _nettoyer_invisibles(valeur).strip().upper()
    return propre if _CVE_RX.match(propre) else None


def normaliser_texte_produit(valeur: str | None) -> str:
    if not valeur or not isinstance(valeur, str):
        return ""
    propre = _nettoyer_invisibles(valeur)
    sans_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", propre) if not unicodedata.combining(ch)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents.lower()).split())


def _indexer_candidats(
    candidats: Iterable[CandidatKikan],
) -> tuple[dict[str, list[CandidatKikan]], dict[str, list[CandidatKikan]], dict[str, list[tuple[CandidatKikan, str | None]]]]:
    par_serie: dict[str, list[CandidatKikan]] = {}
    par_uuid: dict[str, list[CandidatKikan]] = {}
    par_nom: dict[str, list[tuple[CandidatKikan, str | None]]] = {}
    vus: set[tuple[str, int]] = set()
    for c in candidats:
        cle_objet = (c.type_objet, c.objet_id)
        if cle_objet in vus:
            continue
        vus.add(cle_objet)
        if c.type_objet == "asset":
            sn = normaliser_numero_serie(c.numero_serie)
            if sn:
                par_serie.setdefault(sn, []).append(c)
        uu = normaliser_uuid(c.uuid_materiel)
        if uu:
            par_uuid.setdefault(uu, []).append(c)
        nom_cle = c.identifiant_interne if c.type_objet == "asset" else c.nom
        decomp = _decomposer_nom_hote(nom_cle)
        if decomp is not None:
            court, domaine = decomp
            par_nom.setdefault(court, []).append((c, domaine))
    return par_serie, par_uuid, par_nom


def _rapprocher_avec_index(
    machine: MachineEdrDonnee,
    par_serie: dict[str, list[CandidatKikan]],
    par_uuid: dict[str, list[CandidatKikan]],
    par_nom: dict[str, list[tuple[CandidatKikan, str | None]]],
) -> ResultatRapprochementMachine:
    for nom_cle, cle_norm, index in (
        ("numero_serie", normaliser_numero_serie(machine.numero_serie), par_serie),
        ("uuid_materiel", normaliser_uuid(machine.uuid_materiel), par_uuid),
    ):
        if not cle_norm:
            continue
        trouves = index.get(cle_norm)
        if not trouves:
            continue
        if len(trouves) == 1:
            return ResultatRapprochementMachine(STATUT_RAPPROCHEE, trouves[0], nom_cle)
        return ResultatRapprochementMachine(STATUT_AMBIGUITE, None, nom_cle, tuple(trouves))

    decomp = _decomposer_nom_hote(machine.nom_hote)
    if decomp is not None:
        court_m, domaine_m = decomp
        compatibles = [
            c
            for c, domaine_c in par_nom.get(court_m, ())
            if domaine_m is None or domaine_c is None or domaine_c == domaine_m
        ]
        if len(compatibles) == 1:
            return ResultatRapprochementMachine(STATUT_RAPPROCHEE, compatibles[0], "nom_hote")
        if len(compatibles) > 1:
            return ResultatRapprochementMachine(STATUT_AMBIGUITE, None, "nom_hote", tuple(compatibles))

    return ResultatRapprochementMachine(STATUT_HORS_INVENTAIRE, None, None)


def _candidats_du_resultat(res: ResultatRapprochementMachine) -> tuple[CandidatKikan, ...]:
    if res.candidat is not None:
        return (res.candidat,)
    return res.candidats_ambigus


def _fusionner_resultats_id_edr(
    r1: ResultatRapprochementMachine,
    r2: ResultatRapprochementMachine,
) -> ResultatRapprochementMachine:
    """Fusionne deux resultats pour un meme id_edr de facon independante de l'ordre."""
    if r1 == r2:
        return r1
    par_cle: dict[tuple[str, int], CandidatKikan] = {}
    for c in (*_candidats_du_resultat(r1), *_candidats_du_resultat(r2)):
        par_cle[(c.type_objet, c.objet_id)] = c
    tous = tuple(par_cle[k] for k in sorted(par_cle))
    if r1.statut == STATUT_RAPPROCHEE and r2.statut == STATUT_RAPPROCHEE and len(tous) == 1:
        cle = r1.cle if r1.cle == r2.cle else None
        return ResultatRapprochementMachine(STATUT_RAPPROCHEE, tous[0], cle)
    cle = r1.cle if r1.cle == r2.cle else None
    return ResultatRapprochementMachine(STATUT_AMBIGUITE, None, cle, tous)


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
    Un meme id_edr repete avec la meme cible ne se rend pas ambigu avec lui-meme ; avec deux cibles differentes,
    il passe en ambiguite avec les deux candidats, quel que soit l'ordre. En cas de numero de serie ambigu,
    le moteur s'arrete immediatement en ambiguite sans essayer l'UUID ni le nom d'hote.
    """
    par_serie, par_uuid, par_nom = _indexer_candidats(candidats)
    resultats: dict[str, ResultatRapprochementMachine] = {}
    for m in machines:
        res = _rapprocher_avec_index(m, par_serie, par_uuid, par_nom)
        if m.id_edr in resultats:
            resultats[m.id_edr] = _fusionner_resultats_id_edr(resultats[m.id_edr], res)
        else:
            resultats[m.id_edr] = res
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


def _mots_significatifs(texte: str) -> set[str]:
    return {mot for mot in texte.split() if len(mot) >= 3 and not mot.isdigit()}


def _contient_sequence_mots(texte: str, motif: str) -> bool:
    if len(motif) < 3 or motif.isdigit():
        return False
    mots = motif.split()
    if not any(len(mot) >= 3 and not mot.isdigit() for mot in mots):
        return False
    return f" {motif} " in f" {texte} "


def _libelle_logiciel(log: LogicielEdrDonnee) -> str:
    return f"{log.produit.strip()} {log.version.strip()}".strip() if log.version else log.produit.strip()


def preparer_avis(
    cves_avis: Iterable[str],
    produits_avis: Iterable[str] = (),
) -> AvisPrepare:
    """Normalise un avis CERT-FR une seule fois pour evaluer un lot de machines sans retraiter l'avis."""
    cves = frozenset(c for raw in cves_avis if (c := normaliser_cve(raw)))
    produits_vus: list[str] = []
    deja: set[str] = set()
    par_mot_listes: dict[str, list[int]] = {}
    for raw in produits_avis:
        p = normaliser_texte_produit(raw)
        if not p or p in deja:
            continue
        deja.add(p)
        idx = len(produits_vus)
        produits_vus.append(p)
        for mot in _mots_significatifs(p):
            par_mot_listes.setdefault(mot, []).append(idx)
    par_mot = {mot: tuple(indices) for mot, indices in par_mot_listes.items()}
    return AvisPrepare(cves=cves, produits=tuple(produits_vus), par_mot=par_mot)


def _evaluer_logiciel_avis(avis: AvisPrepare, log: LogicielEdrDonnee) -> tuple[bool, str]:
    lib = _libelle_logiciel(log)
    if not lib:
        return False, ""
    complet_norm = normaliser_texte_produit(lib)
    mots_log = _mots_significatifs(complet_norm)
    if not mots_log:
        return False, ""
    indices_candidats: set[int] = set()
    for mot in mots_log:
        indices = avis.par_mot.get(mot)
        if indices:
            indices_candidats.update(indices)
    if not indices_candidats:
        return False, ""
    prod_norm = normaliser_texte_produit(log.produit)
    for idx in indices_candidats:
        adv = avis.produits[idx]
        if _contient_sequence_mots(adv, prod_norm) or _contient_sequence_mots(complet_norm, adv):
            return True, lib
    return False, ""


def rapprocher_avis(
    machine: MachineEdrDonnee,
    cves_avis: Iterable[str] | AvisPrepare,
    produits_avis: Iterable[str] = (),
) -> ResultatRapprochementAvis:
    """Rapproche une machine EDR d'un avis CERT-FR : passe 1 (CVE exacte), puis passe 2 (produit/version)."""
    avis = cves_avis if isinstance(cves_avis, AvisPrepare) else preparer_avis(cves_avis, produits_avis)
    if avis.cves and machine.cves:
        cves_machine = {c for raw in machine.cves if (c := normaliser_cve(raw))}
        communes = tuple(sorted(avis.cves & cves_machine))
        if communes:
            return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_CVE, cves_trouvees=communes)

    logiciels_trouves: list[str] = []
    if avis.produits and machine.logiciels:
        cache = avis.cache_logiciels
        for log in machine.logiciels:
            cle_log = (log.produit, log.version)
            eval_res = cache.get(cle_log)
            if eval_res is None:
                eval_res = _evaluer_logiciel_avis(avis, log)
                cache[cle_log] = eval_res
            touche, lib = eval_res
            if touche and lib and lib not in logiciels_trouves:
                logiciels_trouves.append(lib)
    if logiciels_trouves:
        return ResultatRapprochementAvis(
            machine.id_edr, machine.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(logiciels_trouves)
        )
    return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_SANS)


def rapprocher_machines_avis(
    machines: Iterable[MachineEdrDonnee],
    cves_avis: Iterable[str],
    produits_avis: Iterable[str] = (),
) -> list[ResultatRapprochementAvis]:
    """Prepare l'avis une seule fois et evalue chaque logiciel distinct une seule fois sur tout le lot."""
    avis = preparer_avis(cves_avis, produits_avis)
    return [rapprocher_avis(m, avis) for m in machines]
