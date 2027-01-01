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
import time
from typing import Iterable
import unicodedata

NIVEAU_CVE = "concerne_cve"
NIVEAU_PRODUIT = "a_verifier_produit"
NIVEAU_SANS = "sans_correspondance"

STATUT_RAPPROCHEE = "rapprochee"
STATUT_AMBIGUITE = "ambiguite"
STATUT_HORS_INVENTAIRE = "hors_inventaire"

# Protections techniques anti-DoS de la passe 2 (produits) : ce ne sont pas des reglages metier.
# La passe 1 (CVE) n'est jamais bornee par ces limites et accepte >= 2 000 CVE sans plafond a 200.
MAX_PRODUITS_AVIS = 200
MAX_CARACTERES_PRODUIT_AVIS = 200
MAX_LOGICIELS_DISTINCTS = 50_000
MAX_COMPARAISONS_PRODUITS = 250_000
MAX_DUREE_EVALUATION_SEC = 2.0  # filet de securite seulement ; les bornes deterministes declenchent avant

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

MAX_REGLES_CORRESPONDANCE_OU = 100
MAX_LONGUEUR_MOTIF_OU = 255
MAX_LONGUEUR_OU_EDR = 512
_OU_DN_PREFIX_RX = re.compile(r"^(?:ou|cn|dc)\s*=", re.IGNORECASE)
_OU_CONTROLE_RX = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")

COMPTES_IGNORES_DEFAUT: tuple[str, ...] = ("admin", "administrateur", "adm-*", "adm_*", "svc*")
MAX_COMPTES_IGNORES = 50
MAX_LONGUEUR_COMPTE_IGNORE = 64
MAX_LONGUEUR_IDENTIFIANT_UTILISATEUR_EDR = 256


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
    non_evaluee: bool = False


@dataclass
class AvisPrepare:
    """Avis CERT-FR normalise une seule fois, avec pre-calcul, postings, ancrage mot rare et cache."""

    cves: frozenset[str]
    produits: tuple[str, ...]
    par_mot: dict[str, tuple[int, ...]]
    produits_prepares: tuple[tuple[str, frozenset[str], int], ...] = ()
    par_mot_sets: dict[str, frozenset[int]] = field(default_factory=dict)
    par_ancre: dict[str, tuple[int, ...]] = field(default_factory=dict)
    cache_logiciels: dict[tuple[str, str | None], tuple[bool, str]] = field(default_factory=dict)
    tronque: bool = False
    motifs_troncature: list[str] = field(default_factory=list)
    comparaisons_produits: int = 0
    logiciels_distincts: int = 0

    def marquer_troncature(self, motif: str) -> None:
        self.tronque = True
        if motif not in self.motifs_troncature:
            self.motifs_troncature.append(motif)


@dataclass(frozen=True)
class ResultatEvaluationAvis:
    """Resultat d'evaluation d'un lot de machines contre un avis CERT-FR avec etat de troncature."""

    resultats: list[ResultatRapprochementAvis]
    tronque: bool
    motifs_troncature: tuple[str, ...]
    comparaisons_produits: int
    logiciels_distincts: int


@dataclass(frozen=True)
class IndexSalariesEdr:
    """Index en memoire des salaries actifs pour le rapprochement sans garder de session SQL ouverte."""

    par_matricule: dict[str, int | None]
    par_nom: dict[str, int | None]


def _normaliser_sans_accents(valeur: str) -> str:
    decomposed = unicodedata.normalize("NFKD", valeur)
    sans_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(sans_accents.split()).casefold()


def valider_motif_compte_ignore(brut: object) -> str | None:
    """Valide un motif de compte technique ignore (<= 64 car, exact ou prefixe termine par *, sans regex)."""
    if not isinstance(brut, str) or contient_caracteres_interdits_ou(brut):
        return None
    propre = brut.strip()
    if not propre or len(propre) > MAX_LONGUEUR_COMPTE_IGNORE:
        return None
    if "*" in propre:
        if propre.count("*") != 1 or not propre.endswith("*") or len(propre) == 1:
            return None
    return propre


def _extraire_login_windows(valeur: object) -> str | None:
    """Nettoie un identifiant Windows (retire le prefixe DOMAINE\\ si present) ; None si vide ou invalide."""
    if not isinstance(valeur, str) or len(valeur) > 4096:
        return None
    propre = _nettoyer_invisibles(valeur).strip()
    if not propre or len(propre) > MAX_LONGUEUR_IDENTIFIANT_UTILISATEUR_EDR:
        return None
    if "\\" in propre:
        propre = propre.rsplit("\\", 1)[-1].strip()
    return propre or None


def compte_est_ignore(valeur: object, motifs: Iterable[str]) -> bool:
    """Vrai si l'identifiant (avec ou sans DOMAINE\\) correspond a un motif exact ou prefixe* (insensible a la casse)."""
    login = _extraire_login_windows(valeur)
    if not login:
        return False
    cle = login.casefold()
    for motif in motifs:
        m = motif.strip().casefold()
        if not m:
            continue
        if m.endswith("*"):
            prefixe = m[:-1]
            if prefixe and cle.startswith(prefixe):
                return True
        elif cle == m:
            return True
    return False


def construire_index_salaries_actifs(salaries: Iterable[object]) -> IndexSalariesEdr:
    """Construit l'index des salaries sur TOUS les salaries (actifs et sortis) : une cle n'est
    acceptee que si elle est unique parmi tous les salaries ET que le salarie est actif (evite
    d'attribuer a tort un homonyme sorti a un salarie actif)."""
    vus_matricule: dict[str, tuple[int, bool] | None] = {}
    vus_nom: dict[str, tuple[int, bool] | None] = {}
    for u in salaries:
        uid = getattr(u, "id", None)
        if uid is None:
            continue
        uid_int = int(uid)
        est_actif = getattr(u, "statut", None) == "actif"
        mat = getattr(u, "matricule", None)
        if isinstance(mat, str) and mat.strip():
            cle_m = mat.strip().casefold()
            if cle_m in vus_matricule:
                precedent = vus_matricule[cle_m]
                if precedent is None or precedent[0] != uid_int:
                    vus_matricule[cle_m] = None
            else:
                vus_matricule[cle_m] = (uid_int, est_actif)
        prenom = getattr(u, "prenom", None)
        nom = getattr(u, "nom", None)
        if isinstance(prenom, str) and isinstance(nom, str) and prenom.strip() and nom.strip():
            cles = {
                _normaliser_sans_accents(f"{prenom} {nom}"),
                _normaliser_sans_accents(f"{nom} {prenom}"),
            }
            for cle_n in cles:
                if not cle_n:
                    continue
                if cle_n in vus_nom:
                    precedent = vus_nom[cle_n]
                    if precedent is None or precedent[0] != uid_int:
                        vus_nom[cle_n] = None
                else:
                    vus_nom[cle_n] = (uid_int, est_actif)
    par_matricule: dict[str, int | None] = {
        cle: (val[0] if val is not None and val[1] else None)
        for cle, val in vus_matricule.items()
    }
    par_nom: dict[str, int | None] = {
        cle: (val[0] if val is not None and val[1] else None)
        for cle, val in vus_nom.items()
    }
    return IndexSalariesEdr(par_matricule=par_matricule, par_nom=par_nom)


def _analyser_identifiant_windows(valeur: object) -> tuple[str | None, bool]:
    """Analyse un identifiant Windows brut ; renvoie (login, illisible).
    None ou chaine vide -> (None, False) ; valeur non vide mais illisible (type inattendu, trop long, domaine nu) -> (None, True)."""
    if valeur is None:
        return None, False
    if not isinstance(valeur, str) or len(valeur) > 4096:
        return None, True
    propre = _nettoyer_invisibles(valeur).strip()
    if not propre:
        return None, False
    if len(propre) > MAX_LONGUEUR_IDENTIFIANT_UTILISATEUR_EDR:
        return None, True
    if "\\" in propre:
        propre = propre.rsplit("\\", 1)[-1].strip()
    if not propre:
        return None, True
    return propre, False


def resoudre_salarie_edr(
    *,
    sam_account_name: object,
    last_user: object,
    display_name: object,
    index: IndexSalariesEdr | None,
    comptes_ignores: Iterable[str],
) -> int | None:
    """Rapproche le dernier utilisateur EDR d'un salarie actif unique (C20, C22, C35) sans conserver aucun texte."""
    if index is None:
        return None
    motifs = tuple(comptes_ignores)
    cles_login: list[str] = []
    for brut in (sam_account_name, last_user):
        login, illisible = _analyser_identifiant_windows(brut)
        if illisible:
            return None
        if login:
            if compte_est_ignore(login, motifs):
                return None
            cles_login.append(login.casefold())

    trouves = [index.par_matricule[cle] for cle in cles_login if cle in index.par_matricule]
    if trouves:
        if any(uid is None for uid in trouves):
            return None
        uniques = set(trouves)
        return next(iter(uniques)) if len(uniques) == 1 else None

    if isinstance(display_name, str) and len(display_name) <= 4096:
        propre = _nettoyer_invisibles(display_name).strip()
        if propre and len(propre) <= MAX_LONGUEUR_IDENTIFIANT_UTILISATEUR_EDR:
            cle_n = _normaliser_sans_accents(propre)
            if cle_n:
                trouve = index.par_nom.get(cle_n)
                if trouve is not None:
                    return trouve
    return None


def _nettoyer_invisibles(valeur: str) -> str:
    """Retire les caracteres de controle (Cc), bidirectionnels et de largeur nulle (Cf)."""
    sans_sauts = valeur.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "".join(ch for ch in sans_sauts if unicodedata.category(ch) not in ("Cc", "Cf"))


def contient_caracteres_interdits_ou(valeur: str) -> bool:
    """Vrai si une regle OU saisie contient un caractere de controle, bidirectionnel ou de largeur nulle."""
    if _OU_CONTROLE_RX.search(valeur):
        return True
    return any(unicodedata.category(ch) in ("Cc", "Cf") for ch in valeur)


def nettoyer_ou_edr(valeur: object) -> str | None:
    """Nettoie une OU recue depuis l'EDR (invisibles retires, bornee a 512 caracteres) ; None si invalide."""
    if not isinstance(valeur, str):
        return None
    if len(valeur) > 4096:
        return None
    propre = _nettoyer_invisibles(valeur).strip()
    if not propre or len(propre) > MAX_LONGUEUR_OU_EDR:
        return None
    return propre


def _decouper_dn_ou(brut: str) -> tuple[str, ...]:
    """Decoupe un DN sur les virgules non echappees (\\, reste dans le segment, \\ n'est pas un separateur)."""
    segments: list[str] = []
    courant: list[str] = []
    echappe = False
    for ch in brut:
        if echappe:
            courant.append("\\" + ch)
            echappe = False
        elif ch == "\\":
            echappe = True
        elif ch == ",":
            segments.append("".join(courant))
            courant = []
        else:
            courant.append(ch)
    if echappe:
        courant.append("\\")
    segments.append("".join(courant))
    propres: list[str] = []
    for seg in segments:
        norm = re.sub(r"\s*=\s*", "=", seg.strip(), count=1)
        norm = " ".join(norm.split()).casefold()
        if norm:
            propres.append(norm)
    return tuple(propres)


def _segments_ou(brut: str) -> tuple[str, tuple[str, ...]]:
    """Normalise une OU en (mode, segments) : 'dn' pour un DN LDAP (OU=/CN=/DC=), 'path' pour un chemin (/ ou \\)."""
    texte = brut.strip()
    if not texte:
        return "path", ()
    if _OU_DN_PREFIX_RX.match(texte):
        return "dn", _decouper_dn_ou(texte)
    unifie = texte.replace("\\", "/")
    segs = tuple(
        " ".join(s.strip().split()).casefold()
        for s in unifie.split("/")
        if s.strip()
    )
    return "path", segs


def cle_normalisee_ou(ou: str) -> str:
    """Cle canonique insensible a la casse pour detecter les doublons et construire l'empreinte de reglages."""
    mode, segs = _segments_ou(ou)
    if not segs:
        return ""
    return f"dn:{','.join(segs)}" if mode == "dn" else f"path:{'/'.join(segs)}"


def preparer_regles_ou(
    correspondance: Iterable[dict] | None,
) -> tuple[tuple[str, tuple[str, ...], int], ...]:
    """Normalise une seule fois les regles {ou, type_id} en tuples (mode, segments, type_id)."""
    if not correspondance:
        return ()
    preparees: list[tuple[str, tuple[str, ...], int]] = []
    for regle in correspondance:
        if not isinstance(regle, dict):
            continue
        motif = regle.get("ou")
        type_id = regle.get("type_id")
        if not isinstance(motif, str) or isinstance(type_id, bool) or not isinstance(type_id, int):
            continue
        mode_r, segs_r = _segments_ou(motif)
        if segs_r:
            preparees.append((mode_r, segs_r, type_id))
    return tuple(preparees)


def resoudre_type_propose_ou_preparees(
    ou_edr: object,
    regles_preparees: Iterable[tuple[str, tuple[str, ...], int]] | None,
) -> int | None:
    """Resout le type_id propose d'apres l'OU machine et des regles preparees par preparer_regles_ou."""
    if not regles_preparees:
        return None
    propre = nettoyer_ou_edr(ou_edr)
    if propre is None:
        return None
    mode_m, segs_m = _segments_ou(propre)
    if not segs_m:
        return None
    meilleur_score = 0
    meilleur_type: int | None = None
    for mode_r, segs_r, type_id in regles_preparees:
        if not segs_r or mode_r != mode_m or len(segs_r) > len(segs_m):
            continue
        correspond = (
            segs_m[-len(segs_r):] == segs_r
            if mode_r == "dn"
            else segs_m[:len(segs_r)] == segs_r
        )
        if correspond and len(segs_r) > meilleur_score:
            meilleur_score = len(segs_r)
            meilleur_type = type_id
    return meilleur_type


def resoudre_type_propose_ou(ou_edr: object, correspondance: Iterable[dict] | None) -> int | None:
    """Resout le type_id propose d'apres l'OU machine : exacte ou parente, la regle la plus precise l'emporte."""
    if not correspondance:
        return None
    return resoudre_type_propose_ou_preparees(ou_edr, preparer_regles_ou(correspondance))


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


def _total_depasse(total: object, nb_gardes: int) -> bool:
    """Vrai si `total` est un entier strict (ni bool, ni float, ni str) superieur au nombre garde."""
    return isinstance(total, int) and not isinstance(total, bool) and total > nb_gardes


def _extraire_liste_avis(valeur: object) -> tuple[tuple[str, ...], bool]:
    """Retourne les elements textuels d'une liste et signale une valeur ou des elements ignores."""
    if valeur is None:
        return (), False
    if not isinstance(valeur, (list, tuple)):
        return (), True
    textes = tuple(v for v in valeur if isinstance(v, str))
    return textes, len(textes) != len(valeur)


def extraire_avis_copie(copie: object) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """Extrait (cves, produits, avis_tronque) depuis un dict avis_copie JSON ou un objet avis CERT-FR.

    Prend en compte les marques explicites (tronque, avis_tronque, cves_tronquees, produits_tronques)
    ainsi que les compteurs CERT-FR `cves_total` et `produits_total` lorsqu'ils depassent le nombre
    d'elements gardes (sans dependre de certfr.py).
    """
    if copie is None:
        return (), (), False
    if isinstance(copie, dict):
        brut_cves = copie.get("cves")
        brut_prods = copie.get("produits")
        tronque = bool(
            copie.get("tronque")
            or copie.get("avis_tronque")
            or copie.get("cves_tronquees")
            or copie.get("produits_tronques")
        )
        cves_total = copie.get("cves_total")
        produits_total = copie.get("produits_total")
    else:
        brut_cves = getattr(copie, "cves", None)
        brut_prods = getattr(copie, "produits", None)
        tronque = bool(
            getattr(copie, "tronque", False)
            or getattr(copie, "avis_tronque", False)
            or getattr(copie, "cves_tronquees", False)
            or getattr(copie, "produits_tronques", False)
        )
        cves_total = getattr(copie, "cves_total", None)
        produits_total = getattr(copie, "produits_total", None)
    cves, cves_incomplet = _extraire_liste_avis(brut_cves)
    prods, prods_incomplet = _extraire_liste_avis(brut_prods)
    tronque = tronque or cves_incomplet or prods_incomplet
    if _total_depasse(cves_total, len(cves)) or _total_depasse(produits_total, len(prods)):
        tronque = True
    return cves, prods, tronque


def _tronquer_produit_avis(texte: str, limite: int) -> tuple[str, bool]:
    if len(texte) <= limite:
        return texte, False
    coupe = texte[:limite]
    if " " in coupe and texte[limite : limite + 1] not in ("", " "):
        coupe = coupe.rsplit(" ", 1)[0]
    return coupe.strip(), True


def preparer_avis(
    cves_avis: Iterable[str],
    produits_avis: Iterable[str] = (),
    *,
    avis_tronque: bool = False,
    max_produits_avis: int = MAX_PRODUITS_AVIS,
    max_caracteres_produit: int = MAX_CARACTERES_PRODUIT_AVIS,
) -> AvisPrepare:
    """Normalise un avis CERT-FR une seule fois pour evaluer un lot de machines sans retraiter l'avis.

    Pre-calcule (adv_pad, adv_mots, adv_len), l'index inverse par mot significatif et l'ancrage par mot
    le plus rare. Ne borne jamais le nombre de CVE (accepte >= 2 000 CVE).
    """
    cves = frozenset(c for raw in cves_avis if (c := normaliser_cve(raw)))
    produits_vus: list[str] = []
    produits_prepares: list[tuple[str, frozenset[str], int]] = []
    deja: set[str] = set()
    par_mot_listes: dict[str, list[int]] = {}
    motifs: list[str] = []
    if avis_tronque:
        motifs.append("avis_certfr_tronque")

    for raw in produits_avis:
        p = normaliser_texte_produit(raw)
        if not p:
            continue
        p, coupe = _tronquer_produit_avis(p, max_caracteres_produit)
        if coupe and "caracteres_produit_avis" not in motifs:
            motifs.append("caracteres_produit_avis")
        if not p or p in deja:
            continue
        if len(produits_vus) >= max_produits_avis:
            if "produits_avis" not in motifs:
                motifs.append("produits_avis")
            break
        deja.add(p)
        idx = len(produits_vus)
        adv_mots = frozenset(_mots_significatifs(p))
        produits_vus.append(p)
        produits_prepares.append((f" {p} ", adv_mots, len(p)))
        for mot in adv_mots:
            par_mot_listes.setdefault(mot, []).append(idx)

    par_mot = {mot: tuple(indices) for mot, indices in par_mot_listes.items()}
    par_mot_sets = {mot: frozenset(indices) for mot, indices in par_mot_listes.items()}
    par_ancre_listes: dict[str, list[int]] = {}
    for idx, (_adv_pad, adv_mots, _adv_len) in enumerate(produits_prepares):
        if not adv_mots:
            continue
        ancre = min(adv_mots, key=lambda m: (len(par_mot_listes[m]), m))
        par_ancre_listes.setdefault(ancre, []).append(idx)
    par_ancre = {mot: tuple(indices) for mot, indices in par_ancre_listes.items()}

    return AvisPrepare(
        cves=cves,
        produits=tuple(produits_vus),
        par_mot=par_mot,
        produits_prepares=tuple(produits_prepares),
        par_mot_sets=par_mot_sets,
        par_ancre=par_ancre,
        tronque=bool(motifs),
        motifs_troncature=motifs,
    )


def _evaluer_logiciel_avis(
    avis: AvisPrepare,
    log: LogicielEdrDonnee,
    *,
    max_comparaisons: int | None = None,
) -> tuple[bool, str, bool]:
    """Evalue un logiciel distinct contre un avis prepare.

    Retourne (correspond, libelle, budget_depasse).
    Sens 1 (prod_norm dans adv) : intersection des posting lists en commencant par le mot le plus rare.
    Sens 2 (adv dans complet_norm) : parcours uniquement des produits ancres sur leur mot le plus rare.
    """
    lib = _libelle_logiciel(log)
    if not lib:
        return False, "", False
    complet_norm = normaliser_texte_produit(lib)
    mots_complet = _mots_significatifs(complet_norm)
    if not mots_complet:
        return False, "", False

    # Sens 1 : prod_norm contenu dans adv
    prod_norm = normaliser_texte_produit(log.produit)
    mots_prod = _mots_significatifs(prod_norm)
    if mots_prod and all(m in avis.par_mot_sets for m in mots_prod):
        mots_tries = sorted(mots_prod, key=lambda m: (len(avis.par_mot_sets[m]), m))
        candidats: set[int] = set(avis.par_mot_sets[mots_tries[0]])
        for mot in mots_tries[1:]:
            candidats &= avis.par_mot_sets[mot]
            if not candidats:
                break
        if candidats:
            prod_pad = f" {prod_norm} "
            prod_len = len(prod_norm)
            for idx in sorted(candidats):
                if max_comparaisons is not None and avis.comparaisons_produits >= max_comparaisons:
                    return False, "", True
                avis.comparaisons_produits += 1
                adv_pad, _adv_mots, adv_len = avis.produits_prepares[idx]
                if prod_len <= adv_len and prod_pad in adv_pad:
                    return True, lib, False

    # Sens 2 : adv contenu dans complet_norm (ancrage par mot le plus rare)
    complet_pad = f" {complet_norm} "
    complet_len = len(complet_norm)
    for mot in sorted(mots_complet):
        ancres = avis.par_ancre.get(mot)
        if not ancres:
            continue
        for idx in ancres:
            if max_comparaisons is not None and avis.comparaisons_produits >= max_comparaisons:
                return False, "", True
            avis.comparaisons_produits += 1
            adv_pad, adv_mots, adv_len = avis.produits_prepares[idx]
            if adv_len <= complet_len and adv_mots <= mots_complet and adv_pad in complet_pad:
                return True, lib, False

    return False, "", False


def _evaluer_passe_cve(machine: MachineEdrDonnee, avis: AvisPrepare) -> ResultatRapprochementAvis | None:
    if avis.cves and machine.cves:
        cves_machine = {c for raw in machine.cves if (c := normaliser_cve(raw))}
        communes = tuple(sorted(avis.cves & cves_machine))
        if communes:
            return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_CVE, cves_trouvees=communes)
    return None


def rapprocher_avis(
    machine: MachineEdrDonnee,
    cves_avis: Iterable[str] | AvisPrepare,
    produits_avis: Iterable[str] = (),
) -> ResultatRapprochementAvis:
    """Rapproche une machine EDR d'un avis CERT-FR : passe 1 (CVE exacte), puis passe 2 (produit/version)."""
    avis = cves_avis if isinstance(cves_avis, AvisPrepare) else preparer_avis(cves_avis, produits_avis)
    res_cve = _evaluer_passe_cve(machine, avis)
    if res_cve is not None:
        return res_cve

    logiciels_trouves: list[str] = []
    if avis.produits and machine.logiciels:
        cache = avis.cache_logiciels
        for log in machine.logiciels:
            cle_log = (log.produit, log.version)
            eval_res = cache.get(cle_log)
            if eval_res is None:
                touche, lib, _ = _evaluer_logiciel_avis(avis, log)
                eval_res = (touche, lib)
                cache[cle_log] = eval_res
                avis.logiciels_distincts += 1
            touche, lib = eval_res
            if touche and lib and lib not in logiciels_trouves:
                logiciels_trouves.append(lib)
    if logiciels_trouves:
        return ResultatRapprochementAvis(
            machine.id_edr, machine.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(logiciels_trouves)
        )
    return ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_SANS)


def evaluer_machines_avis(
    machines: Iterable[MachineEdrDonnee],
    cves_avis: Iterable[str] | AvisPrepare,
    produits_avis: Iterable[str] = (),
    *,
    avis_tronque: bool = False,
    max_comparaisons: int | None = None,
    max_logiciels_distincts: int | None = None,
    max_duree_sec: float | None = None,
) -> ResultatEvaluationAvis:
    """Evalue un lot de machines en deux passes strictes :

    1. Passe CVE d'abord, toujours complete, jamais tronquee par le budget produits.
    2. Passe produits sur les seules machines restantes, protegee par des bornes deterministes
       (logiciels distincts, comparaisons) puis le filet de securite temporel (2.0 s).
    """
    plafond_comparaisons = MAX_COMPARAISONS_PRODUITS if max_comparaisons is None else max_comparaisons
    plafond_logiciels = MAX_LOGICIELS_DISTINCTS if max_logiciels_distincts is None else max_logiciels_distincts
    plafond_duree = MAX_DUREE_EVALUATION_SEC if max_duree_sec is None else max_duree_sec
    liste_machines = list(machines)
    avis = (
        cves_avis
        if isinstance(cves_avis, AvisPrepare)
        else preparer_avis(cves_avis, produits_avis, avis_tronque=avis_tronque)
    )

    resultats: list[ResultatRapprochementAvis | None] = [None] * len(liste_machines)
    indices_passe2: list[int] = []

    # Passe 1 : CVE d'abord, toujours complete
    for i, m in enumerate(liste_machines):
        res_cve = _evaluer_passe_cve(m, avis)
        if res_cve is not None:
            resultats[i] = res_cve
        else:
            indices_passe2.append(i)

    # Passe 2 : produits sur les machines restantes, avec bornes deterministes
    budget_depasse = False
    debut = time.monotonic()
    if avis.produits and indices_passe2:
        cache = avis.cache_logiciels
        for i in indices_passe2:
            m = liste_machines[i]
            if not m.logiciels:
                resultats[i] = ResultatRapprochementAvis(m.id_edr, m.nom_hote, NIVEAU_SANS)
                continue
            logiciels_trouves: list[str] = []
            machine_non_evaluee = False
            for log in m.logiciels:
                cle_log = (log.produit, log.version)
                eval_res = cache.get(cle_log)
                if eval_res is None:
                    if budget_depasse:
                        machine_non_evaluee = True
                        break
                    if avis.logiciels_distincts >= plafond_logiciels:
                        avis.marquer_troncature("logiciels_distincts")
                        budget_depasse = True
                        machine_non_evaluee = True
                        break
                    if (avis.logiciels_distincts & 63) == 63 and (time.monotonic() - debut) >= plafond_duree:
                        avis.marquer_troncature("duree_evaluation")
                        budget_depasse = True
                        machine_non_evaluee = True
                        break
                    touche, lib, depasse_cmp = _evaluer_logiciel_avis(
                        avis, log, max_comparaisons=plafond_comparaisons
                    )
                    if depasse_cmp:
                        avis.marquer_troncature("comparaisons_produits")
                        budget_depasse = True
                        machine_non_evaluee = True
                        break
                    eval_res = (touche, lib)
                    cache[cle_log] = eval_res
                    avis.logiciels_distincts += 1
                touche, lib = eval_res
                if touche and lib and lib not in logiciels_trouves:
                    logiciels_trouves.append(lib)
            if logiciels_trouves:
                resultats[i] = ResultatRapprochementAvis(
                    m.id_edr, m.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(logiciels_trouves)
                )
            else:
                resultats[i] = ResultatRapprochementAvis(
                    m.id_edr, m.nom_hote, NIVEAU_SANS, non_evaluee=machine_non_evaluee
                )
    else:
        for i in indices_passe2:
            m = liste_machines[i]
            resultats[i] = ResultatRapprochementAvis(m.id_edr, m.nom_hote, NIVEAU_SANS)

    return ResultatEvaluationAvis(
        resultats=[r for r in resultats if r is not None],
        tronque=avis.tronque,
        motifs_troncature=tuple(avis.motifs_troncature),
        comparaisons_produits=avis.comparaisons_produits,
        logiciels_distincts=avis.logiciels_distincts,
    )


def rapprocher_machines_avis(
    machines: Iterable[MachineEdrDonnee],
    cves_avis: Iterable[str],
    produits_avis: Iterable[str] = (),
) -> list[ResultatRapprochementAvis]:
    """Prepare l'avis une seule fois et evalue chaque logiciel distinct une seule fois sur tout le lot."""
    return evaluer_machines_avis(machines, cves_avis, produits_avis).resultats
