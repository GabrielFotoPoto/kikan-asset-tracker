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

"""Arrivee d'un salarie et correction explicite de sa fiche par l'API /v1 (lot 0d-1).

Partage par les routes /v1 (jeton outil : ecriture directe) et par le clic de confirmation (jeton assistant : Kikan ecrit au
moment du clic, confirmations.py). Une arrivee cree la fiche et ses besoins souhaites en une seule operation ; une correction
remplace les champs envoyes, et seulement eux (PUT /v1/users ne fait que completer les champs vides). Un refus est une
exception Refus(code HTTP, message neutre) ; aucun commit ici : l'appelant ecrit, ou annule une simulation.
Chaque resultat porte "etat" : l'empreinte de la situation sur laquelle l'ecriture s'appuie (statut a la creation, valeurs
de la fiche avant correction), memorisee par la confirmation et comparee au clic (confirmation_regles.verdict_execution).
"""
from datetime import date

from sqlmodel import Session, select

from . import besoins_service, integration, postes
from .catalogs import canonical_service, nom_actif
from .confirmation_regles import empreinte_etat
from .docname import acronyme_defaut, jour_local, normaliser_acronyme
from .models import Account, EmployeeStatus, Entite, ExternalLink, Service, User, utcnow
from .resultats import CREE, INCHANGE, MODIFIE
from .scope import Scope

INTROUVABLE = "Salarié introuvable"
HORS_PERIMETRE = "Entité hors périmètre du jeton"
ENTITE_REQUISE = "Une entité du périmètre du jeton est requise"
ID_EXTERNE_PRIS = "Identifiant externe déjà utilisé"
HOMONYME = ("Un salarié porte déjà ce nom et ce prénom : envoyer homonyme = creer pour créer une autre fiche, ou lier la "
            "fiche existante par PUT /v1/users/{id_externe}")
NOM_REQUIS = "Le nom et le prénom ne peuvent pas être vides"
MATRICULE_DEJA_UTILISE = "Matricule déjà utilisé"
EMAIL_DEJA_UTILISE = "E-mail déjà utilisé"
ACRONYME_INVALIDE = "L'acronyme doit comporter exactement 3 lettres"
STATUT_FIGE = "Ce statut ne se change pas ici : le départ et la sortie suivent leur propre parcours"
# Un compte (SSO, LDAP, portail) est rattache a la fiche par son e-mail ou son matricule, recopies a chaque connexion :
# les changer par machine pourrait rattacher la fiche a une autre identite. Reserve a l'interface.
IDENTIFIANT_DE_COMPTE = ("E-mail ou matricule d'un salarié qui a un compte Kikan : à modifier dans l'interface, "
                         "pas par l'API")
STATUTS_CORRIGEABLES = (EmployeeStatus.prevu, EmployeeStatus.actif)
LONGUEURS = {"matricule": 50, "nom": 200, "prenom": 200, "email": 200, "service": 100}
# Champs d'une fiche montres sur la carte d'une correction : si l'un change entre la simulation et le clic, rien n'est ecrit.
CHAMPS_DE_LA_CARTE = ("nom", "prenom", "matricule", "email", "service", "code_poste", "entite_id", "date_arrivee", "acronyme",
                      "statut")


class Refus(Exception):
    """Ecriture refusee : code HTTP (403, 404, 409, 422) et message sans donnee personnelle."""

    def __init__(self, code: int, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.code, self.message, self.headers = code, message, headers


class RefusDeRole(Refus):
    """Ecriture refusee au role (ou au profil) de la personne, 403 comme a l'ecran. Au clic d'une confirmation, la simulation
    l'avait permise : c'est que le role a change entre-temps (droit retire, pas hors perimetre)."""


def lever(refus: tuple[int, str] | None) -> None:
    """Refus rendu par une regle pure ((code HTTP, message) ou None) : 403 = RefusDeRole, autre code = Refus."""
    if refus:
        code, message = refus
        raise (RefusDeRole if code == 403 else Refus)(code, message)


def statut_a_l_arrivee(date_arrivee: date | None) -> EmployeeStatus:
    """Arrivee future : prevu ; aujourd'hui ou passee : actif. Jour de l'organisation (jour_local), pas celui du conteneur en
    UTC : la carte et le clic comptent les jours de la meme facon."""
    return EmployeeStatus.prevu if date_arrivee and date_arrivee > jour_local() else EmployeeStatus.actif


def etat_arrivee(statut: EmployeeStatus) -> str:
    """Situation d'une arrivee : le statut que la fiche aura a la creation (minuit peut passer entre la carte et le clic)."""
    return empreinte_etat({"statut": statut.value})


def etat_fiche(user: User) -> str:
    """Situation d'une fiche a corriger : les valeurs montrees sur la carte (pas seulement les champs envoyes)."""
    return empreinte_etat({champ: getattr(getattr(user, champ), "value", getattr(user, champ)) for champ in CHAMPS_DE_LA_CARTE})


def _entite(session: Session, scope: Scope, code: str | None) -> int | None:
    """Entite nommee par la requete : inconnue ou hors perimetre = meme refus 403 (aucune enumeration des codes)."""
    if not code:
        if not scope.globale:
            raise Refus(403, ENTITE_REQUISE)
        return None
    entite = session.exec(select(Entite).where(Entite.code == code)).first()
    if entite is None or not scope.allows(entite.id):
        raise Refus(403, HORS_PERIMETRE)
    return entite.id


def _service(session: Session, valeur: str | None, strict: bool) -> str | None:
    """Service de la liste : strict, une valeur absente est refusee ; souple, elle est ajoutee (comme PUT /v1/users)."""
    valeur = integration.clean(valeur, LONGUEURS["service"])
    if valeur is None:
        return None
    if strict:
        actif = nom_actif(session, Service, valeur)
        if actif is None:
            raise Refus(422, integration.HORS_REFERENTIEL + "service")
        return actif
    return canonical_service(session, valeur)


def _poste(session: Session, valeur: str | None, strict: bool, actuel: str | None = None) -> tuple[str | None, list[str]]:
    """(code du poste, champs ignores). Le code actuel d'une fiche reste accepte meme si le poste a ete desactive depuis."""
    if valeur is None or not valeur.strip():
        return None, []
    if actuel and valeur == actuel:
        return actuel, []
    poste = postes.resoudre(session, valeur)
    if poste is not None:
        return poste.code, []
    if strict:
        raise Refus(422, integration.HORS_REFERENTIEL + "code_poste")
    return actuel, ["code_poste"]


def _deja_pris(session: Session, champ: str, valeur: str | None, sauf: int | None = None) -> None:
    """Unicite du matricule et de l'e-mail dans tout Kikan : meme message que la fiche soit dans le perimetre ou non."""
    if integration.identifiant_pris(session, champ, valeur, sauf=sauf):
        if champ == "matricule":
            raise Refus(409, MATRICULE_DEJA_UTILISE)
        raise Refus(409, EMAIL_DEJA_UTILISE)


def _acronyme(valeur: str | None, prenom: str, nom: str) -> str:
    try:
        return normaliser_acronyme(valeur) or acronyme_defaut(prenom, nom)
    except ValueError as exc:
        raise Refus(422, ACRONYME_INVALIDE) from exc


def _valider_besoins(session: Session, besoins: list[dict]) -> None:
    """Toutes les categories et gammes sont controlees avant d'ecrire quoi que ce soit."""
    for besoin in besoins:
        try:
            categorie = besoins_service.categorie_active(session, besoin["categorie"])
        except besoins_service.BesoinInvalide as exc:
            raise Refus(422, besoins_service.CATEGORIE_INCONNUE) from exc
        try:
            besoins_service.gamme_de(session, categorie, besoin.get("gamme"))
        except besoins_service.BesoinInvalide as exc:
            raise Refus(422, besoins_service.GAMME_INCONNUE) from exc


def creer_arrivee(session: Session, systeme: str, scope: Scope, item: dict, *, strict: bool, acteur: str) -> dict:
    """Fiche du salarie (statut prevu ou actif selon la date d'arrivee) et besoins souhaites, en une seule operation.

    Meme id_externe deja enregistre dans le perimetre : resultat inchange, rien n'est ecrit (reprise apres coupure). Une
    personne deja connue n'est jamais liee ici : matricule ou e-mail pris = 409 ; meme nom et prenom dans le perimetre = 409,
    sauf homonyme = creer."""
    ext = item["id_externe"]
    lien = integration.get_link(session, systeme, "user", ext)
    if lien is not None:
        user = session.get(User, lien.kikan_id)
        if user is None or not scope.allows(user.entite_id):
            raise Refus(409, ID_EXTERNE_PRIS)
        return {"resultat": INCHANGE, "id": user.id, "statut": user.statut.value, "besoins": []}
    nom, prenom = integration.clean(item.get("nom")), integration.clean(item.get("prenom"))
    if not nom or not prenom:
        raise Refus(422, NOM_REQUIS)
    matricule = integration.clean(item.get("matricule"), LONGUEURS["matricule"])
    email = integration.clean(item.get("email"), LONGUEURS["email"])
    entite_id = _entite(session, scope, item.get("entite_code"))
    service = _service(session, item.get("service"), strict)
    code_poste, ignores = _poste(session, item.get("code_poste"), strict)
    acronyme = _acronyme(item.get("acronyme"), prenom, nom)
    besoins = item.get("besoins") or []
    _valider_besoins(session, besoins)
    integration.verrouiller_identifiants(session, [{"email": email, "matricule": matricule}])
    _deja_pris(session, "matricule", matricule)
    _deja_pris(session, "email", email)
    homonyme, _ = integration.match_user(session, {"nom": nom, "prenom": prenom}, scope=scope)   # hors perimetre : ignore
    if homonyme is not None and item.get("homonyme") != "creer":
        raise Refus(409, HOMONYME)
    arrivee = item.get("date_arrivee")
    statut = statut_a_l_arrivee(arrivee)
    user = User(nom=nom, prenom=prenom, matricule=matricule, email=email, service=service, entite_id=entite_id,
                date_arrivee=arrivee, code_poste=code_poste, acronyme=acronyme, statut=statut)
    session.add(user)
    session.flush()
    session.add(ExternalLink(systeme=systeme, objet="user", kikan_id=user.id, externe_id=ext))
    crees = [besoins_service.creer(session, user, categorie=b["categorie"], gamme=b.get("gamme"), quantite=b.get("quantite") or 1,
                                   commentaire=integration.clean(b.get("commentaire")), date_souhaitee=b.get("date_souhaitee"),
                                   cree_par=acteur)
             for b in besoins]
    session.flush()
    resultat = {"resultat": CREE, "id": user.id, "statut": statut.value, "besoins": [b.id for b in crees],
                "etat": etat_arrivee(statut)}
    if ignores:
        resultat["champs_ignores"] = ignores
    return resultat


def salarie_lie(session: Session, systeme: str, scope: Scope, ext: str, *, verrou: bool = False,
                partage: bool = False) -> User:
    """Fiche liee a cet id_externe pour ce systeme, dans le perimetre ; sinon 404 identique (inconnu ou hors perimetre).
    verrou : FOR UPDATE ; partage : FOR KEY SHARE, pour une ecriture qui cite la fiche sans la modifier. La portee est
    controlee avant le verrou (hors portee, l'attente revelerait l'existence), puis relue apres l'attente."""
    lien = integration.get_link(session, systeme, "user", ext)
    if lien is None:
        raise Refus(404, INTROUVABLE)
    stmt = select(User).where(User.id == lien.kikan_id).execution_options(populate_existing=True)
    user = _dans_la_portee(session, scope, stmt)
    if verrou or partage:
        user = _dans_la_portee(session, scope, stmt.with_for_update(read=partage, key_share=partage))
    return user


def _dans_la_portee(session: Session, scope: Scope, stmt) -> User:
    user = session.exec(stmt).first()
    if user is None or not scope.allows(user.entite_id):
        raise Refus(404, INTROUVABLE)
    return user


def _a_un_compte(session: Session, user: User) -> bool:
    return session.exec(select(Account.id).where(Account.user_id == user.id)).first() is not None


def _nouvelles_valeurs(session: Session, scope: Scope, user: User, champs: dict, strict: bool) -> tuple[dict, list[str]]:
    """Valeur cible de chaque champ envoye (et seulement de ceux-la), controlee comme a la creation."""
    valeurs, ignores = {}, []
    for champ in ("nom", "prenom"):
        if champ in champs:
            valeurs[champ] = integration.clean(champs[champ], LONGUEURS[champ])
            if not valeurs[champ]:
                raise Refus(422, NOM_REQUIS)
    for champ in ("matricule", "email"):
        if champ in champs:
            valeurs[champ] = integration.clean(champs[champ], LONGUEURS[champ])
            # Le compte d'abord : sinon le refus dirait si la valeur est deja prise ailleurs dans Kikan (oracle d'unicite).
            if valeurs[champ] != getattr(user, champ) and _a_un_compte(session, user):
                raise Refus(409, IDENTIFIANT_DE_COMPTE)
            _deja_pris(session, champ, valeurs[champ], sauf=user.id)
    if "service" in champs:
        valeurs["service"] = _service(session, champs["service"], strict)
    if "code_poste" in champs:
        valeurs["code_poste"], ignores = _poste(session, champs["code_poste"], strict, actuel=user.code_poste)
    if "entite_code" in champs:
        valeurs["entite_id"] = _entite(session, scope, champs["entite_code"])
    if "date_arrivee" in champs:
        valeurs["date_arrivee"] = champs["date_arrivee"]
    if "acronyme" in champs:
        valeurs["acronyme"] = _acronyme(champs["acronyme"], valeurs.get("prenom", user.prenom), valeurs.get("nom", user.nom))
    if "statut" in champs:
        statut = EmployeeStatus(champs["statut"])
        if statut != user.statut and (user.statut not in STATUTS_CORRIGEABLES or statut not in STATUTS_CORRIGEABLES):
            raise Refus(409, STATUT_FIGE)
        valeurs["statut"] = statut
    return valeurs, ignores


def corriger_salarie(session: Session, systeme: str, scope: Scope, ext: str, champs: dict, *, strict: bool) -> dict:
    """Correction explicite : chaque champ envoye remplace la valeur de la fiche (null efface un champ facultatif) ; un champ
    absent n'est pas touche. Le statut ne passe qu'entre prevu et actif. Retourne les noms des champs changes (jamais les
    valeurs : donnees personnelles) et la situation de la fiche avant correction, lue sous verrou."""
    integration.verrouiller_identifiants(session, [champs])   # avant le verrou de ligne
    user = salarie_lie(session, systeme, scope, ext, verrou=True)
    etat = etat_fiche(user)
    valeurs, ignores = _nouvelles_valeurs(session, scope, user, champs, strict)
    changes = sorted(champ for champ, valeur in valeurs.items() if getattr(user, champ) != valeur)
    for champ in changes:
        setattr(user, champ, valeurs[champ])
    if changes:
        user.maj_le = utcnow()
        session.add(user)
        session.flush()
    resultat = {"resultat": MODIFIE if changes else INCHANGE, "id": user.id,
                "champs": ["entite_code" if c == "entite_id" else c for c in changes], "etat": etat}
    if ignores:
        resultat["champs_ignores"] = ignores
    return resultat
