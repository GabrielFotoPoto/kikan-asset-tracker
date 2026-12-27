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

"""Moteur d'integration : creation, liaison et mise a jour du materiel et des salaries venus d'un systeme externe.

Partage par l'API d'import par jetons (/v1) et par le connecteur GLPI. Regles communes :
- jamais de suppression, jamais de changement de statut d'un materiel ni de statut d'un salarie ;
- un element deja connu (meme numero de serie, meme matricule ou meme e-mail) est LIE, pas duplique, et n'est pas modifie ;
- un element lie n'est mis a jour que s'il n'a pas ete modifie a la main depuis la derniere synchronisation (empreinte) ;
- une fiche salarie n'est jamais ecrasee : seuls ses champs vides sont completes ;
- le perimetre (entites) de l'appelant est respecte : hors perimetre, l'element est refuse sans rien reveler.
"""
import hashlib
import json
import re
from datetime import date, datetime

from sqlalchemy import and_, func, or_, text, tuple_
from sqlmodel import Session, select

from . import durees_reglages, ordre_verrous, postes
from .asset_catalog import AssetCatalog
from .catalogs import canonical_service, canonical_type, valeur_active
from .docname import jour_local
from .echeance_regles import A_RENOUVELER, refus_saisie
from .models import Asset, AssetStatus, AssetType, EmployeeStatus, Entite, ExternalLink, Service, User
from .resultats import CONFLIT, CREE, INCHANGE, LIE, MODIFIE, REFUSE
from .scope import Scope

ASSET_FIELDS = ("type", "marque", "modele", "numero_serie", "identifiant_interne", "date_achat", "fin_garantie",
                "echeance_renouvellement", "notes")
USER_FIELDS = ("matricule", "nom", "prenom", "email", "service", "date_arrivee")
# Champ ecrit a la creation seulement : sur un materiel existant, l'echeance change par le report d'echeance (regles,
# historique EcheanceReport, audit api_echeance_report), jamais par une mise a jour ; la valeur proposee est signalee
# (champs_ignores), comme un e-mail deja pris d'un salarie.
CHAMPS_A_LA_CREATION = ("echeance_renouvellement",)
# Materiel rendu, reforme ou non restitue : fiche close (preuve d'un constat, d'une restitution), plus modifiee par /v1.
FICHE_CLOSE = "Matériel rendu, réformé ou non restitué : non modifié (à traiter dans Kikan)"


def clean(value, limit: int = 200) -> str | None:
    text = re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(value) if value is not None else "").strip()[:limit]
    return text or None


# Verrous consultatifs d'unicite d'un salarie (forme a deux entiers : espace distinct des verrous a une cle de db.py et
# reminders.py). Premiere valeur : la classe du champ ; seconde : hashtext de la valeur en minuscules (une collision ne fait
# qu'attendre). Ordre de prise : e-mail, puis matricule ; dans chaque champ, par cle croissante.
VERROUS_UNICITE = (("email", 276002, 200), ("matricule", 276001, 50))   # champ, classe, longueur ecrite (clean)
# Pris en partage par chaque ecriture, en exclusif par un gros lot : un verrou par valeur d'un import de 20 000 lignes
# epuiserait la table des verrous de PostgreSQL (max_locks_per_transaction), un gros lot passe donc seul.
VERROU_DES_LOTS = 276000
MAX_VERROUS_PAR_VALEUR = 256   # 2 x MAX_BATCH de /v1 : un lot /v1 garde toujours ses verrous par valeur


def identifiants_a_verrouiller(salaries) -> list[tuple[int, int, str]]:
    """(rang du champ, classe, valeur) distincts des e-mails et matricules non vides, nettoyes comme a l'ecriture."""
    cles = set()
    for salarie in salaries:
        for rang, (champ, classe, longueur) in enumerate(VERROUS_UNICITE):
            valeur = clean(salarie.get(champ), longueur)
            if valeur:
                cles.add((rang, classe, valeur))
    return sorted(cles)


def verrouiller_identifiants(session: Session, salaries) -> None:
    """Seul verrou d'unicite des salaries, pour toute ecriture d'un e-mail ou d'un matricule (ecran, imports CSV et GLPI, /v1,
    clic de confirmation) : `salaries` est la liste des elements a ecrire (dictionnaires, cles "email" et "matricule").

    A prendre AVANT de verifier qu'une valeur est libre puis de l'ecrire, une seule fois par transaction, pour TOUT le lot, et
    avant tout verrou de ligne de salarie : deux ecritures simultanees de la meme valeur passent l'une apres l'autre et la seconde
    voit la premiere (l'e-mail n'a pas d'index unique en base : des doublons anciens peuvent exister). Les cles sont prises dans
    un ordre total (champ, puis cle calculee par la base) : deux lots qui partagent des valeurs ne s'interbloquent pas. Verrou
    de transaction, libere au commit ou a l'annulation (simulation comprise)."""
    cles = identifiants_a_verrouiller(salaries)
    if not cles:
        return
    if len(cles) > MAX_VERROUS_PAR_VALEUR:
        session.execute(text("SELECT pg_advisory_xact_lock(:classe, 0)"), {"classe": VERROU_DES_LOTS})
        return
    session.execute(text("SELECT pg_advisory_xact_lock_shared(:classe, 0)"), {"classe": VERROU_DES_LOTS})
    rangs, classes, valeurs = zip(*cles)
    ordre = session.execute(text(
        "SELECT DISTINCT r, c, hashtext(lower(v)) AS h"
        " FROM unnest(CAST(:rangs AS int[]), CAST(:classes AS int[]), CAST(:valeurs AS text[])) AS t(r, c, v) ORDER BY r, h"),
        {"rangs": list(rangs), "classes": list(classes), "valeurs": list(valeurs)}).all()
    for _, classe, cle in ordre:
        session.execute(text("SELECT pg_advisory_xact_lock(:classe, :cle)"), {"classe": classe, "cle": cle})


def verrouiller_fiches(session: Session, systeme: str, items: list[dict]) -> None:
    """Fiches existantes qu'un lot peut completer (memes criteres que upsert_user), par identifiant, apres verrouiller_identifiants :
    completees une a une, elles seraient prises dans l'ordre du lot."""
    liens = select(ExternalLink.kikan_id).where(
        ExternalLink.systeme == systeme, ExternalLink.objet == "user",
        ExternalLink.externe_id.in_({v for i in items if (v := clean(i.get("id_externe"), 100))}))
    noms = {(nom.lower(), prenom.lower()) for i in items if (nom := clean(i.get("nom"))) and (prenom := clean(i.get("prenom")))}
    ordre_verrous.verrouiller_salaries(session, or_(
        User.id.in_(liens),
        User.matricule.in_({v for i in items if (v := clean(i.get("matricule"), 50))}),
        func.lower(User.email).in_({v.lower() for i in items if (v := clean(i.get("email")))}),
        tuple_(func.lower(User.nom), func.lower(User.prenom)).in_(noms)))


def verrouiller_materiels_du_lot(session: Session, systeme: str, scope: Scope, items: list[dict]) -> None:
    """Materiels existants qu'un lot peut completer ou lier (memes criteres que upsert_asset), par identifiant : completes un a un,
    ils seraient pris dans l'ordre du lot. Hors de la portee : jamais attendu, l'attente revelerait son existence."""
    liens = select(ExternalLink.kikan_id).where(
        ExternalLink.systeme == systeme, ExternalLink.objet == "asset",
        ExternalLink.externe_id.in_({v for i in items if (v := clean(i.get("id_externe"), 100))}))
    series = {v.lower() for i in items if (v := clean(i.get("numero_serie"), 100))}
    vises = or_(Asset.id.in_(liens), func.lower(Asset.numero_serie).in_(series))
    if not scope.globale:
        vises = and_(vises, Asset.entite_id.in_(scope.ids))
    ordre_verrous.verrouiller_materiels_vises(session, vises)


def identifiant_pris(session: Session, champ: str, valeur: str | None, sauf: int | None = None) -> bool:
    """Un autre salarie porte deja cet e-mail ou ce matricule (sans tenir compte de la casse). Sous verrouiller_identifiants."""
    if not valeur:
        return False
    colonne = User.matricule if champ == "matricule" else User.email
    stmt = select(User.id).where(func.lower(colonne) == valeur.lower())
    if sauf is not None:
        stmt = stmt.where(User.id != sauf)
    return session.exec(stmt).first() is not None


def _fp(values: dict) -> str:
    payload = json.dumps({k: (str(v) if v is not None else None) for k, v in sorted(values.items())}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def asset_fp(a: Asset) -> str:
    return _fp({**{f: getattr(a, f) for f in ASSET_FIELDS}, "entite_id": a.entite_id})


def get_link(session: Session, systeme: str, objet: str, externe_id: str) -> ExternalLink | None:
    return session.exec(select(ExternalLink).where(ExternalLink.systeme == systeme, ExternalLink.objet == objet,
                                                   ExternalLink.externe_id == externe_id)).first()


def link_of(session: Session, systeme: str, objet: str, kikan_id: int) -> ExternalLink | None:
    return session.exec(select(ExternalLink).where(ExternalLink.systeme == systeme, ExternalLink.objet == objet,
                                                   ExternalLink.kikan_id == kikan_id)).first()


def retirer_liens(session: Session, objet: str, kikan_id: int) -> None:
    """Supprime les liens avec un systeme externe (GLPI...) d'un materiel ("asset") ou d'un salarie ("user") en cours de suppression.

    Sans cela le lien survit, pointe vers une fiche disparue et l'element reste « deja lie » : impossible a reimporter."""
    for lien in session.exec(select(ExternalLink).where(ExternalLink.objet == objet, ExternalLink.kikan_id == kikan_id)).all():
        session.delete(lien)


def resolve_entite(session: Session, scope: Scope, item: dict) -> tuple[int | None, str | None]:
    """(id d'entite, motif de refus). Un jeton limite a des entites doit toujours en preciser une."""
    entite = None
    if item.get("entite_id") is not None:
        entite = session.get(Entite, item["entite_id"])
    elif item.get("entite_code"):
        entite = session.exec(select(Entite).where(Entite.code == item["entite_code"])).first()
    if (item.get("entite_id") is not None or item.get("entite_code")) and entite is None:
        return None, "Entité inconnue"
    if entite is not None:
        if not scope.allows(entite.id):
            return None, "Entité hors périmètre"
        return entite.id, None
    if not scope.globale:
        return None, "Une entité est requise"
    return None, None


def _result(externe_id, resultat, kikan_id=None, message=None, ignores=None) -> dict:
    out = {"id_externe": externe_id, "resultat": resultat, "id": kikan_id}
    if message:
        out["message"] = message
    if ignores:
        out["champs_ignores"] = ignores
    return out


def _canon_asset_values(session: Session, item: dict) -> dict:
    values = {f: item.get(f) for f in ASSET_FIELDS}
    for f in ("type", "marque", "modele", "numero_serie", "identifiant_interne", "notes"):
        values[f] = clean(values[f], 500 if f == "notes" else 100)
    if values["type"]:
        values["type"] = canonical_type(session, values["type"])
    catalog = AssetCatalog(session)
    values["marque"] = catalog.canon_marque(values["marque"])
    values["modele"] = catalog.canon_modele(values["marque"], values["modele"])
    for f in ("date_achat", "fin_garantie", "echeance_renouvellement"):
        v = values[f]
        values[f] = v if isinstance(v, date) and not isinstance(v, datetime) else None
    return values


HORS_REFERENTIEL = "Valeur hors referentiel : "
# Refus d'unicite : meme texte que la valeur soit prise dans le perimetre de l'appelant ou ailleurs, sans id ni entite de
# l'element existant ; un message different selon l'entite revelerait ou se trouve la fiche.
DEJA_UTILISE = {"numero_serie": "Numéro de série déjà utilisé", "identifiant_interne": "Identifiant interne déjà utilisé",
                "matricule": "Matricule déjà utilisé", "email": "E-mail déjà utilisé"}


def upsert_asset(session: Session, systeme: str, scope: Scope, item: dict, *, allow_update: bool = True, strict: bool = False) -> dict:
    """Cree, lie ou met a jour un materiel. Retourne le resultat de l'element (cree, lie, modifie, inchange, conflit, refuse).

    strict (jeton en mode strict) : un type absent des types actifs est refuse, la liste ne change pas."""
    ext = clean(item.get("id_externe"), 100)
    if not ext:
        return _result(None, REFUSE, message="id_externe requis")
    if not clean(item.get("type"), 100):
        return _result(ext, REFUSE, message="Type requis")
    if strict and not valeur_active(session, AssetType, item.get("type")):
        return _result(ext, REFUSE, message=HORS_REFERENTIEL + "type")
    entite_id, err = resolve_entite(session, scope, item)
    if err:
        return _result(ext, REFUSE, message=err)
    values = _canon_asset_values(session, item)
    link = get_link(session, systeme, "asset", ext)

    if link is not None:
        asset = session.get(Asset, link.kikan_id)
        if asset is None or not scope.allows(asset.entite_id):
            return _result(ext, REFUSE, message="Élément hors périmètre")
        if not allow_update:
            return _result(ext, INCHANGE, asset.id)
        if link.empreinte and link.empreinte != asset_fp(asset):
            return _result(ext, CONFLIT, asset.id, "Modifié dans Kikan depuis la dernière synchronisation : non écrasé")
        changes = {f: v for f, v in values.items() if v is not None and getattr(asset, f) != v}
        ignores = [f for f in CHAMPS_A_LA_CREATION if changes.pop(f, None) is not None]
        if entite_id is not None and asset.entite_id != entite_id:
            changes["entite_id"] = entite_id
        if changes and getattr(asset.statut, "value", asset.statut) not in A_RENOUVELER:
            return _result(ext, REFUSE, asset.id, FICHE_CLOSE)
        serial = changes.get("numero_serie")
        if serial and session.exec(select(Asset).where(func.lower(Asset.numero_serie) == serial.lower(), Asset.id != asset.id)).first():
            return _result(ext, REFUSE, asset.id, DEJA_UTILISE["numero_serie"])
        interne = changes.get("identifiant_interne")
        if interne and session.exec(select(Asset).where(func.lower(Asset.identifiant_interne) == interne.lower(), Asset.id != asset.id)).first():
            return _result(ext, REFUSE, asset.id, DEJA_UTILISE["identifiant_interne"])
        if not changes:
            return _result(ext, INCHANGE, asset.id, ignores=ignores)
        for f, v in changes.items():
            setattr(asset, f, v)
        asset.maj_le = datetime.utcnow()
        session.add(asset)
        session.flush()
        link.empreinte, link.synchro_le = asset_fp(asset), datetime.utcnow()
        session.add(link)
        return _result(ext, MODIFIE, asset.id, "champs : " + ", ".join(sorted(changes)), ignores)

    serial = values["numero_serie"]
    found = session.exec(select(Asset).where(func.lower(Asset.numero_serie) == serial.lower())).first() if serial else None
    if found is not None:
        if not scope.allows(found.entite_id):
            return _result(ext, REFUSE, message=DEJA_UTILISE["numero_serie"])
        other = link_of(session, systeme, "asset", found.id)
        if other is not None:
            return _result(ext, CONFLIT, found.id, f"Ce numéro de série est déjà lié à l'identifiant externe {other.externe_id}")
        session.add(ExternalLink(systeme=systeme, objet="asset", kikan_id=found.id, externe_id=ext, empreinte=asset_fp(found)))
        session.flush()
        return _result(ext, LIE, found.id, "Matériel existant (même numéro de série) : lié sans modification")
    interne = values["identifiant_interne"]
    if interne and session.exec(select(Asset).where(func.lower(Asset.identifiant_interne) == interne.lower())).first():
        return _result(ext, REFUSE, message=DEJA_UTILISE["identifiant_interne"])
    echeance = refus_saisie(values["echeance_renouvellement"], jour_local(),
                            durees_reglages.lire_echeance_max_mois(session))
    if echeance:
        return _result(ext, REFUSE, message=echeance[1])

    asset = Asset(**values, statut=AssetStatus.stock, source=systeme, id_externe=ext, entite_id=entite_id)
    session.add(asset)
    session.flush()
    session.add(ExternalLink(systeme=systeme, objet="asset", kikan_id=asset.id, externe_id=ext, empreinte=asset_fp(asset)))
    session.flush()
    return _result(ext, CREE, asset.id)


def _same_person(session: Session, nom: str, prenom: str, scope: Scope | None = None) -> User | None:
    stmt = select(User).where(func.lower(User.nom) == nom.lower(), func.lower(User.prenom) == prenom.lower())
    if scope is not None:
        stmt = scope.users(stmt)
    return session.exec(stmt).first()


def match_user(session: Session, item: dict, scope: Scope | None = None) -> tuple[User | None, str | None]:
    """Salarie deja connu : (fiche, critere). Matricule, puis e-mail ; le meme nom et prenom n'est qu'un doublon possible."""
    matricule = clean(item.get("matricule"), 50)
    if matricule:
        u = session.exec(select(User).where(User.matricule == matricule)).first()
        if u:
            return u, "matricule"
    email = clean(item.get("email"), 200)
    if email:
        u = session.exec(select(User).where(func.lower(User.email) == email.lower())).first()
        if u:
            return u, "email"
    nom, prenom = clean(item.get("nom")), clean(item.get("prenom"))
    if nom and prenom:
        u = _same_person(session, nom, prenom, scope=scope)
        if u:
            return u, "nom"
    return None, None


def _fill_user(session: Session, user: User, item: dict, entite_id: int | None,
               code_poste: str | None = None) -> tuple[list[str], list[str]]:
    """Complete les champs vides de la fiche. Retourne (champs completes, champs differents laisses tels quels)."""
    filled, ignored = [], []
    incoming = {f: clean(item.get(f), 200) for f in ("matricule", "nom", "prenom", "email", "service")}
    if incoming["service"]:
        incoming["service"] = canonical_service(session, incoming["service"])
    incoming["code_poste"] = code_poste
    arrivee = item.get("date_arrivee")
    incoming["date_arrivee"] = arrivee if isinstance(arrivee, date) and not isinstance(arrivee, datetime) else None
    for f, v in incoming.items():
        if v is None:
            continue
        current = getattr(user, f)
        if current in (None, ""):
            if f == "email" and identifiant_pris(session, f, v, sauf=user.id):   # jamais un doublon : laisse vide, signale
                ignored.append(f)
                continue
            setattr(user, f, v)
            filled.append(f)
        elif str(current).lower() != str(v).lower():
            ignored.append(f)
    if entite_id is not None and user.entite_id is None:
        user.entite_id = entite_id
        filled.append("entite")
    elif entite_id is not None and user.entite_id != entite_id:
        ignored.append("entite")
    if filled:
        user.maj_le = datetime.utcnow()
        session.add(user)
        session.flush()
    return filled, ignored


def upsert_user(session: Session, systeme: str, scope: Scope, item: dict, *, create: bool = True, link_by_name: bool = False,
                strict: bool = False) -> dict:
    """Cree ou lie un salarie ; ne complete que les champs vides d'une fiche existante (jamais d'ecrasement, ni d'un e-mail deja
    porte par une autre fiche). L'appelant prend verrouiller_identifiants pour tout son lot avant le premier appel.

    strict (jeton en mode strict) : un service renseigne qui n'est pas un service actif est refuse, la liste ne change pas.
    code_poste (liste fermee, lot 0b-2) : code, libelle ou alias (autre nom, ancien code) d'un poste actif, enregistre sous son code. Inconnu ou
    desactive : refuse avec un jeton strict ; ignore (champs_ignores) avec un jeton souple, car un poste n'est jamais cree."""
    ext = clean(item.get("id_externe"), 100)
    if not ext:
        return _result(None, REFUSE, message="id_externe requis")
    service_demande = item.get("service")
    if strict and isinstance(service_demande, str) and service_demande.strip() and not valeur_active(session, Service, service_demande):
        return _result(ext, REFUSE, message=HORS_REFERENTIEL + "service")
    code_poste, poste_ignore = None, []
    poste_demande = item.get("code_poste")
    if isinstance(poste_demande, str) and poste_demande.strip():
        poste = postes.resoudre(session, poste_demande)
        if poste is not None:
            code_poste = poste.code
        elif strict:
            return _result(ext, REFUSE, message=HORS_REFERENTIEL + "code_poste")
        else:
            poste_ignore = ["code_poste"]
    entite_id, err = resolve_entite(session, scope, item)
    if err:
        return _result(ext, REFUSE, message=err)
    link = get_link(session, systeme, "user", ext)
    user, how = (session.get(User, link.kikan_id), "lien") if link else match_user(session, item, scope=scope)
    if user is not None and not scope.allows(user.entite_id):
        if how == "nom":
            user = None
        else:
            return _result(ext, REFUSE, message=DEJA_UTILISE.get(how, "Élément hors périmètre"))
    if user is not None and how == "nom":
        choix = item.get("homonyme")  # decision explicite de l'appelant : "lier" a la fiche existante ou "creer" un homonyme
        if choix == "creer":
            user = None
        elif choix != "lier" and not link_by_name:
            return _result(ext, CONFLIT, user.id, "Un salarié porte déjà ce nom et ce prénom : choisissez homonyme = lier ou créer")
    if user is not None:
        if link is None:
            other = link_of(session, systeme, "user", user.id)
            if other is not None:
                return _result(ext, CONFLIT, user.id, f"Ce salarié est déjà lié à l'identifiant externe {other.externe_id}")
            session.add(ExternalLink(systeme=systeme, objet="user", kikan_id=user.id, externe_id=ext))
        filled, ignored = _fill_user(session, user, item, entite_id, code_poste)
        ignored = poste_ignore + ignored
        status = LIE if link is None else (MODIFIE if filled else INCHANGE)
        if link is None and filled:
            status = LIE
        session.flush()
        msg = ("Salarié existant (" + (how or "") + ") lié ; champs complétés : " + ", ".join(filled)) if link is None and filled else None
        return _result(ext, status, user.id, msg, ignored)
    if not create:
        return _result(ext, REFUSE, message="Création non autorisée")
    nom, prenom = clean(item.get("nom")), clean(item.get("prenom"))
    if not nom or not prenom:
        return _result(ext, REFUSE, message="Nom et prénom requis")
    arrivee = item.get("date_arrivee") if isinstance(item.get("date_arrivee"), date) else None
    service = canonical_service(session, clean(item.get("service"), 100))
    user = User(matricule=clean(item.get("matricule"), 50), nom=nom, prenom=prenom, email=clean(item.get("email")), service=service,
                entite_id=entite_id, date_arrivee=arrivee, code_poste=code_poste,
                statut=EmployeeStatus.prevu if arrivee and arrivee > jour_local() else EmployeeStatus.actif)
    session.add(user)
    session.flush()
    session.add(ExternalLink(systeme=systeme, objet="user", kikan_id=user.id, externe_id=ext))
    session.flush()
    return _result(ext, CREE, user.id, ignores=poste_ignore)
