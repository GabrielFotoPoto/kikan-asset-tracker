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

"""Postes (lot 0b-2) : liste fermee des postes occupes par les salaries, geree par le role informatique.

Regles :
- code : [A-Z0-9-], 30 caracteres au plus ; propose depuis le libelle, modifiable a la creation, puis changeable par le role
  informatique seulement : les salaries rattaches suivent (cle etrangere ON UPDATE CASCADE) et l'ancien code devient un alias,
  pour que les appels qui l'utilisent encore restent reconnus ;
- libelle 100 caracteres, alias 50 caracteres chacun, 20 alias au plus ; caracteres de controle refuses ;
- unicite comparee sans accents ni casse : un code n'est porte que par un poste ; un libelle, un alias ou un code n'est porte
  que par un seul poste actif ;
- on desactive, on ne supprime pas : un poste desactive reste sur les fiches qui le portent.
Aucune donnee personnelle : codes, libelles et nombres de salaries seulement.
"""
import base64
import binascii
import hashlib
import logging
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import func
from sqlmodel import Session, select

from . import journal_securise, ordre_verrous
from .accents import translitterer
from .csv_io import EncodageIllisible, decoder_csv
from .models import Poste, User, utcnow

MAX_CODE = 30
MAX_LIBELLE = 100
MAX_ALIAS = 50
MAX_NB_ALIAS = 20
MOTIF_CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,29}$")
MOTIF_INATTENDU = "Refus inattendu : consultez le journal du serveur"
MOTIF_POSTE_INCONNU = "Poste inconnu ou désactivé : choisissez un poste de la liste (Paramétrage > Postes)"

log = logging.getLogger("kikan.postes")


class RefusPrevu:
    """A melanger a une exception : refus prevu par Kikan, dont le motif (ecrit par le code, jamais le texte d'une exception
    tierce) peut etre montre tel quel a l'utilisateur."""

    def __init__(self, motif: str):
        super().__init__(motif)
        self.motif = motif


class PosteInvalide(RefusPrevu, ValueError):
    """Donnee refusee (422)."""


class PosteConflit(RefusPrevu, ValueError):
    """Valeur deja portee par un autre poste, ou etat change entre l'apercu et la confirmation (409)."""


def motif_affichable(exc: Exception) -> str:
    """Message a renvoyer pour un refus : le motif d'un refus prevu, sinon un message neutre (le detail reste au journal du
    serveur, jamais dans la reponse)."""
    if isinstance(exc, RefusPrevu):
        return exc.motif
    journal_securise.erreur(log, "postes : erreur inattendue (%s)", type(exc).__name__, exc=exc)
    return MOTIF_INATTENDU


def a_controle(texte: str) -> bool:
    return any(unicodedata.category(c).startswith("C") for c in texte)


def _sans_accents(texte: str) -> str:
    return translitterer(texte)


def cle(texte: str | None) -> str:
    """Cle de comparaison : sans accents, sans casse, espaces reduits ("Agent de Silo" = "agent de silo")."""
    return " ".join(_sans_accents(texte or "").casefold().split())


def proposer_code(libelle: str | None) -> str:
    """Code propose : majuscules sans accents, mots relies par "-", 30 caracteres au plus ("Agent de silo" -> AGENT-DE-SILO)."""
    code = re.sub(r"[^A-Z0-9]+", "-", _sans_accents(libelle or "").upper()).strip("-")
    return code[:MAX_CODE].rstrip("-")


def _texte(valeur, champ: str, maximum: int) -> str:
    if not isinstance(valeur, str):
        raise PosteInvalide(f"{champ} : texte attendu")
    if a_controle(valeur):
        raise PosteInvalide(f"{champ} : caractères de contrôle refusés")
    texte = " ".join(valeur.split())
    if not texte:
        raise PosteInvalide(f"{champ} : obligatoire")
    if len(texte) > maximum:
        raise PosteInvalide(f"{champ} : {maximum} caractères maximum")
    return texte


def nettoyer_libelle(valeur) -> str:
    return _texte(valeur, "Libellé", MAX_LIBELLE)


def nettoyer_code(valeur) -> str:
    code = _texte(valeur, "Code", MAX_CODE).upper()
    if not MOTIF_CODE.match(code):
        raise PosteInvalide("Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus")
    return code


def nettoyer_alias(valeurs) -> list[str]:
    """Alias sans doublon (sans accents ni casse), dans l'ordre saisi ; les valeurs vides sont ignorees."""
    if valeurs is None:
        return []
    if not isinstance(valeurs, list):
        raise PosteInvalide("Alias : liste attendue")
    propres, vus = [], set()
    for v in valeurs:
        if isinstance(v, str) and not v.strip():
            continue
        alias = _texte(v, "Alias", MAX_ALIAS)
        if cle(alias) not in vus:
            vus.add(cle(alias))
            propres.append(alias)
    if len(propres) > MAX_NB_ALIAS:
        raise PosteInvalide(f"Alias : {MAX_NB_ALIAS} au plus")
    return propres


def noms(code: str, libelle: str, alias: list[str] | None) -> set[str]:
    """Toutes les valeurs par lesquelles un poste est reconnu (cles de comparaison)."""
    return {cle(code), cle(libelle), *(cle(a) for a in alias or [])}


def verifier_unicite(session: Session, *, poste_id: int | None, code: str, libelle: str, alias: list[str],
                     actif: bool = True) -> None:
    """Refuse (409) un code deja pris, ou un nom (code, libelle, alias) deja porte par un autre poste actif."""
    candidats = noms(code, libelle, alias)
    autres = session.exec(select(Poste).where(Poste.id != poste_id) if poste_id else select(Poste)).all()
    for autre in autres:
        if autre.code == code:
            raise PosteConflit(f"Code déjà utilisé par le poste {autre.code}")
        if actif and autre.actif:
            communs = candidats & noms(autre.code, autre.libelle, autre.alias)
            if communs:
                raise PosteConflit(f"\"{sorted(communs)[0]}\" est déjà porté par le poste {autre.code}")


def nombre_salaries(session: Session, code: str) -> int:
    return session.exec(select(func.count()).select_from(User).where(User.code_poste == code)).one()


def salaries_par_code(session: Session) -> dict[str, int]:
    rows = session.exec(select(User.code_poste, func.count()).where(User.code_poste.is_not(None)).group_by(User.code_poste)).all()
    return {code: n for code, n in rows}


def vue(poste: Poste, salaries: int) -> dict:
    return {"id": poste.id, "code": poste.code, "libelle": poste.libelle, "alias": list(poste.alias or []),
            "actif": poste.actif, "salaries": salaries}


def creer(session: Session, libelle, code=None, alias=None) -> Poste:
    """Nouveau poste actif ; sans code, le code est propose depuis le libelle."""
    libelle = nettoyer_libelle(libelle)
    code = nettoyer_code(code) if isinstance(code, str) and code.strip() else proposer_code(libelle)
    if not MOTIF_CODE.match(code):
        raise PosteInvalide("Code impossible à proposer depuis ce libellé : saisissez-le")
    alias = nettoyer_alias(alias)
    verifier_unicite(session, poste_id=None, code=code, libelle=libelle, alias=alias)
    poste = Poste(code=code, libelle=libelle, alias=alias, actif=True)
    session.add(poste)
    session.flush()
    return poste


def modifier(session: Session, poste: Poste, libelle, alias, actif: bool) -> list[str]:
    """Libelle, alias et etat (jamais le code : voir changer_code). Renvoie les noms des champs modifies."""
    libelle, alias = nettoyer_libelle(libelle), nettoyer_alias(alias)
    verifier_unicite(session, poste_id=poste.id, code=poste.code, libelle=libelle, alias=alias, actif=actif)
    avant = {"libelle": poste.libelle, "alias": list(poste.alias or []), "actif": poste.actif}
    apres = {"libelle": libelle, "alias": alias, "actif": actif}
    poste.libelle, poste.alias, poste.actif, poste.maj_le = libelle, alias, actif, utcnow()
    session.add(poste)
    session.flush()
    return [k for k in apres if avant[k] != apres[k]]


@dataclass
class ChangementCode:
    ancien: str
    nouveau: str
    salaries: int


def alias_apres_changement(alias: list[str] | None, ancien: str, nouveau: str) -> list[str]:
    """L'ancien code rejoint les alias ; le nouveau code en sort s'il y figurait (retour a un ancien code)."""
    garde = [a for a in alias or [] if cle(a) not in (cle(nouveau), cle(ancien))]
    return garde + [ancien]


def preparer_changement_code(session: Session, poste: Poste, nouveau) -> ChangementCode:
    """Controle le nouveau code et compte les salaries concernes, sans rien modifier (apercu avant confirmation)."""
    nouveau = nettoyer_code(nouveau)
    if nouveau == poste.code:
        raise PosteInvalide("Le nouveau code est identique au code actuel")
    alias = alias_apres_changement(poste.alias, poste.code, nouveau)
    verifier_unicite(session, poste_id=poste.id, code=nouveau, libelle=poste.libelle, alias=alias, actif=poste.actif)
    return ChangementCode(ancien=poste.code, nouveau=nouveau, salaries=nombre_salaries(session, poste.code))


def verrouiller_pour_changer_code(session: Session, poste: Poste) -> list[int]:
    """Les salaries du poste (rang 3), puis le poste (rang 7) : une fiche ecrite prend son poste apres elle-meme (cle etrangere).
    Le poste tenu, personne ne peut plus le rejoindre. Rend les salaries, par identifiant."""
    tenus = ordre_verrous.verrouiller_salaries(session, User.code_poste == poste.code)
    session.refresh(poste, with_for_update=True)
    if actuels := ordre_verrous.salaries_si_ajout(session, User.code_poste == poste.code, tenus):
        raise PosteConflit(f"Le nombre de salariés concernés a changé ({actuels}) : confirmez de nouveau")
    return sorted(tenus)


def changer_code(session: Session, poste: Poste, nouveau, salaries_annonces: int | None) -> ChangementCode:
    """Change le code : les salaries rattaches suivent (cle etrangere en cascade), l'ancien code devient un alias.

    salaries_annonces : nombre montre a la personne qui confirme ; s'il a change depuis, rien n'est fait (409)."""
    changement = preparer_changement_code(session, poste, nouveau)
    if salaries_annonces is not None and salaries_annonces != changement.salaries:
        raise PosteConflit(f"Le nombre de salariés concernés a changé ({changement.salaries}) : confirmez de nouveau")
    poste.alias = alias_apres_changement(poste.alias, changement.ancien, changement.nouveau)
    poste.code, poste.maj_le = changement.nouveau, utcnow()
    session.add(poste)
    session.flush()
    return changement


def resoudre(session: Session, valeur) -> Poste | None:
    """Poste ACTIF designe par `valeur` : son code, son libelle ou un alias (autre nom, ancien code), sans accents ni casse ;
    sinon None. Sans ambiguite : ces noms sont uniques parmi les postes actifs (verifier_unicite)."""
    if not isinstance(valeur, str) or not valeur.strip() or a_controle(valeur) or len(valeur) > MAX_LIBELLE:
        return None
    voulu = cle(valeur)
    for poste in session.exec(select(Poste).where(Poste.actif == True)).all():  # noqa: E712
        if voulu in noms(poste.code, poste.libelle, poste.alias):
            return poste
    return None


def code_saisi(session: Session, valeur, actuel: str | None) -> str | None:
    """Code a enregistrer sur une fiche (interface). Vide : aucun poste. La valeur actuelle reste acceptee meme si le poste
    a ete desactive depuis ; toute autre valeur doit designer un poste actif (PosteInvalide sinon)."""
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        return None
    if actuel and valeur == actuel:
        return actuel
    poste = resoudre(session, valeur)
    if poste is None:
        raise PosteInvalide(MOTIF_POSTE_INCONNU)
    return poste.code


def actifs(session: Session) -> list[Poste]:
    """Postes actifs, dans l'ordre des menus (libelle sans accents ni casse)."""
    rows = session.exec(select(Poste).where(Poste.actif == True)).all()  # noqa: E712
    return sorted(rows, key=lambda p: (cle(p.libelle), p.code))


# --- Import d'une liste de postes (CSV), lot 0b-2 : simulation d'abord, creation seulement ---

IMPORT_MAX_CARACTERES = 200_000
IMPORT_MAX_OCTETS = 2 * IMPORT_MAX_CARACTERES          # fichier brut, avant decodage
IMPORT_MAX_BASE64 = 4 * ((IMPORT_MAX_OCTETS + 2) // 3)  # meme fichier transmis en base64
IMPORT_MAX_LIGNES = 1000
IMPORT_ENTETE = ("code", "libelle", "alias")


@dataclass
class LigneImport:
    numero: int          # numero de ligne dans le fichier (l'en-tete est la ligne 1)
    code: str
    libelle: str
    alias: list[str]
    erreur: str | None = None   # ligne mal formee (nombre de colonnes)


def empreinte_import(texte: str) -> str:
    """Empreinte du fichier simule : l'import reel est refuse si le fichier a change depuis la simulation."""
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def texte_du_fichier(fichier_base64: str) -> tuple[str, str]:
    """(texte, encodage) du fichier transmis tel quel (octets en base64) : decodage commun des imports CSV (csv_io), qui
    accepte l'UTF-8 avec ou sans BOM et le Windows-1252 d'Excel, et refuse un fichier illisible plutot que d'abimer les
    accents."""
    try:
        brut = base64.b64decode(fichier_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PosteInvalide("Fichier mal transmis (base64 invalide)") from exc
    if len(brut) > IMPORT_MAX_OCTETS:
        raise PosteInvalide(f"Fichier trop gros : {IMPORT_MAX_OCTETS} octets au plus")
    try:
        return decoder_csv(brut)
    except EncodageIllisible as exc:
        raise PosteInvalide(f"Fichier illisible : {exc}") from exc


def decouper_lignes_csv(texte: str) -> list[str]:
    """Decoupe un texte CSV sur CRLF, LF ou CR uniquement (jamais sur U+2028, U+2029, VT, FF ni NEL comme str.splitlines)."""
    return texte.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def lire_csv(texte) -> list[LigneImport]:
    """Texte du fichier (deja decode, voir texte_du_fichier), separateur point-virgule, en-tete code;libelle;alias ; alias separes par des virgules. Lignes vides ignorees.

    Ne valide pas les valeurs (c'est le role de creer, ligne par ligne) ; refuse un fichier mal forme (PosteInvalide)."""
    if not isinstance(texte, str) or not texte.strip():
        raise PosteInvalide("Fichier vide")
    if len(texte) > IMPORT_MAX_CARACTERES:
        raise PosteInvalide(f"Fichier trop gros : {IMPORT_MAX_CARACTERES} caractères au plus")
    lignes = decouper_lignes_csv(texte.lstrip("\ufeff"))
    entete = tuple(cle(c) for c in lignes[0].split(";"))
    if entete != IMPORT_ENTETE:
        raise PosteInvalide("En-tête attendue : code;libelle;alias")
    resultat = []
    for numero, brut in enumerate(lignes[1:], start=2):
        if not brut.strip():
            continue
        colonnes = [c.strip() for c in brut.split(";")]
        if len(colonnes) > 3:
            resultat.append(LigneImport(numero, colonnes[0], colonnes[1], [], "3 colonnes attendues (code;libelle;alias)"))
            continue
        code, libelle, alias = (colonnes + ["", ""])[:3]
        resultat.append(LigneImport(numero, code, libelle, [a.strip() for a in alias.split(",") if a.strip()]))
    if len(resultat) > IMPORT_MAX_LIGNES:
        raise PosteInvalide(f"Trop de lignes : {IMPORT_MAX_LIGNES} au plus")
    return resultat


def importer(session: Session, texte, simulation: bool) -> dict:
    """Cree les postes nouveaux ; un code deja present (poste actif ou desactive) est ignore : l'import ne modifie ni ne
    desactive jamais un poste. Chaque ligne est controlee comme une creation a la main (code, libelle, alias, unicite, y compris
    entre lignes du fichier). En simulation, rien n'est ecrit (l'appelant annule la transaction)."""
    lignes = lire_csv(texte)
    existants = set(session.exec(select(Poste.code)).all())
    rapport = []
    for ligne in lignes:
        sortie = {"ligne": ligne.numero, "code": ligne.code, "libelle": ligne.libelle}
        if ligne.erreur:
            rapport.append({**sortie, "resultat": "refuse", "message": ligne.erreur})
            continue
        code = ligne.code.upper() if ligne.code else proposer_code(ligne.libelle)
        if code in existants:
            rapport.append({**sortie, "resultat": "ignore", "message": "déjà présent, ignoré"})
            continue
        try:
            with session.begin_nested():
                poste = creer(session, ligne.libelle, ligne.code or None, ligne.alias)
            existants.add(poste.code)
            rapport.append({**sortie, "code": poste.code, "resultat": "a_creer" if simulation else "cree"})
        except ValueError as exc:
            rapport.append({**sortie, "resultat": "refuse", "message": motif_affichable(exc)})
    resume: dict[str, int] = {}
    for r in rapport:
        resume[r["resultat"]] = resume.get(r["resultat"], 0) + 1
    return {"simulation": simulation, "empreinte": empreinte_import(texte), "resume": resume, "lignes": rapport}
