# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Service metier des preparations d'echange et de restitution en attente de signature (#745).

Invariant : aucune mutation de Asset.statut ni de Besoin.statut avant la signature humaine sur tablette.
Ordre des verrous : User (rang 3), puis PreparationMouvement / Asset / Besoin par id croissant (rang 7).
"""
from datetime import datetime, timedelta
import hashlib
import json

from sqlmodel import Session, select

from . import durees_jetons_assistant, webhooks
from .arrivees import Refus
from .audit import audit_en_file
from .besoins_regles import OUVERTS
from .detentions import conditions_detention
from .filestore import store_document
from .models import (
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    Besoin,
    EcheanceReport,
    EchangeRetour,
    EmployeeStatus,
    Entite,
    ExternalLink,
    Policy,
    PreparationActif,
    PreparationMouvement,
    Signature,
    User,
    utcnow,
)
from .pdf_template import load_template
from .pdfgen import build_receipt
from .remise_regles import PROFILS_REMISE
from .signing import seal_pdf


def _statut_de(obj) -> str:
    v = getattr(obj, "statut", "")
    return v.value if hasattr(v, "value") else str(v)
from .scope import Scope

DESTINATIONS = ("rendu", "stock", "reforme")
SITUATION_MODIFIEE_MSG = "preparation_situation_modifiee : la situation a changé depuis la préparation"


def _detenus_map(session: Session, user_id: int) -> dict[int, tuple[Asset, list[AssignmentAsset]]]:
    rows = session.exec(
        select(AssignmentAsset, Asset, Assignment)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .where(Assignment.user_id == user_id, *conditions_detention())
    ).all()
    out: dict[int, tuple[Asset, list[AssignmentAsset]]] = {}
    for link, asset, _ in rows:
        out.setdefault(asset.id, (asset, []))[1].append(link)
    return out


def _verrouiller_user(session: Session, user_id: int, *, verrou: bool = True) -> User | None:
    stmt = select(User).where(User.id == user_id)
    if verrou:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return session.exec(stmt).first()


def _verrouiller_assets(session: Session, asset_ids: list[int], *, verrou: bool = True) -> dict[int, Asset]:
    if not asset_ids:
        return {}
    stmt = select(Asset).where(Asset.id.in_(sorted(set(asset_ids)))).order_by(Asset.id)
    if verrou:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    rows = session.exec(stmt).all()
    return {a.id: a for a in rows}


def _verrouiller_besoins(session: Session, besoin_ids: list[int], *, verrou: bool = True) -> dict[int, Besoin]:
    if not besoin_ids:
        return {}
    stmt = select(Besoin).where(Besoin.id.in_(sorted(set(besoin_ids)))).order_by(Besoin.id)
    if verrou:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    rows = session.exec(stmt).all()
    return {b.id: b for b in rows}


def _verifier_aucun_doublon_actif(session: Session, asset_ids: list[int], now: datetime) -> None:
    if not asset_ids:
        return
    conflit = session.exec(
        select(PreparationActif, PreparationMouvement)
        .join(PreparationMouvement, PreparationMouvement.id == PreparationActif.preparation_id)
        .where(
            PreparationActif.asset_id.in_(sorted(set(asset_ids))),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > now,
        )
    ).first()
    if conflit is not None:
        _, prep = conflit
        raise Refus(409, f"Un matériel sélectionné figure déjà dans la préparation #{prep.id} en attente de signature")


def _empreinte_situation(
    user: User,
    nouveaux: list[Asset],
    anciens: list[Asset],
    detenus_ids: set[int],
    besoins: list[Besoin],
    policy: Policy | None,
) -> str:
    payload = {
        "user": [user.id, _statut_de(user), user.entite_id],
        "nouveaux": [
            [a.id, _statut_de(a), a.entite_id, a.type, a.marque, a.modele, a.numero_serie, a.identifiant_interne]
            for a in sorted(nouveaux, key=lambda x: x.id)
        ],
        "anciens": [
            [
                a.id,
                _statut_de(a),
                a.entite_id,
                a.type,
                a.marque,
                a.modele,
                a.numero_serie,
                a.identifiant_interne,
                a.id in detenus_ids,
            ]
            for a in sorted(anciens, key=lambda x: x.id)
        ],
        "besoins": [
            [b.id, b.statut, b.user_id, b.type, b.gamme, b.quantite]
            for b in sorted(besoins, key=lambda x: x.id)
        ],
        "charte": [policy.id, policy.statut, policy.sha256] if policy else None,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _resoudre_policy(
    session: Session, user: User, joindre_charte: bool, policy_id: int | None, scope: Scope,
) -> Policy | None:
    if not joindre_charte:
        return None
    if policy_id is not None:
        policy = session.get(Policy, policy_id)
        hors_portee = policy is not None and policy.entite_id is not None and not scope.allows(policy.entite_id)
        if not policy or policy.statut != "active" or not policy.fichier_ref or hors_portee:
            raise Refus(422, "Charte inconnue ou archivée")
        return policy
    from .routers.assignments import resolve_policy
    policy = resolve_policy(session, user.entite_id)
    if not policy:
        raise Refus(422, "Aucune charte ne s'applique à ce salarié")
    return policy


def creer_preparation_echange(
    session: Session,
    scope: Scope,
    user: User,
    *,
    nouveaux_ids: list[int],
    anciens: list[dict],
    besoin_ids: list[int],
    joindre_charte: bool,
    policy_id: int | None,
    note: str | None,
    cree_par: str,
    profil: str = "informatique",
) -> PreparationMouvement:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    user = _verrouiller_user(session, user.id)
    if user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Salarié introuvable")
    if _statut_de(user) != EmployeeStatus.actif.value:
        raise Refus(409, "L'échange concerne un salarié en poste (statut actif)")

    nouveaux_uniq = list(dict.fromkeys(nouveaux_ids))
    if not nouveaux_uniq:
        raise Refus(422, "Au moins un nouveau matériel est requis")

    destinations: dict[int, str] = {}
    for item in anciens:
        aid = int(item["asset_id"])
        dest = item.get("destination", "rendu")
        if dest not in DESTINATIONS:
            raise Refus(422, f"Devenir invalide pour le matériel {aid}")
        if destinations.setdefault(aid, dest) != dest:
            raise Refus(422, f"Deux devenirs différents pour le matériel {aid}")
    if not destinations:
        raise Refus(422, "Au moins un ancien matériel est requis")
    if set(nouveaux_uniq) & set(destinations):
        raise Refus(422, "Un même matériel ne peut pas être remis et restitué dans le même échange")

    tous_ids = sorted(set(nouveaux_uniq) | set(destinations))
    locked_assets = _verrouiller_assets(session, tous_ids)
    for aid in tous_ids:
        asset = locked_assets.get(aid)
        if asset is None or not scope.allows(asset.entite_id):
            raise Refus(404, "Matériel introuvable")

    now = utcnow()
    _verifier_aucun_doublon_actif(session, tous_ids, now)

    nouveaux: list[Asset] = []
    for aid in nouveaux_uniq:
        asset = locked_assets[aid]
        if asset.statut == AssetStatus.affecte:
            raise Refus(409, f"Matériel {aid} déjà affecté")
        if asset.statut == AssetStatus.reforme:
            raise Refus(409, f"Matériel {aid} réformé : il ne peut pas être remis")
        if asset.statut == AssetStatus.non_restitue:
            raise Refus(409, f"Matériel {aid} non restitué : il ne peut pas être remis")
        nouveaux.append(asset)

    detenus = _detenus_map(session, user.id)
    anciens_assets: list[Asset] = []
    for aid in destinations:
        if aid not in detenus:
            raise Refus(409, f"Le matériel {aid} n'est pas détenu par ce salarié")
        anciens_assets.append(locked_assets[aid])

    besoins_uniq = list(dict.fromkeys(besoin_ids))
    locked_besoins = _verrouiller_besoins(session, besoins_uniq)
    besoins_list: list[Besoin] = []
    for bid in besoins_uniq:
        b = locked_besoins.get(bid)
        if b is None or b.user_id != user.id:
            raise Refus(422, "Besoin inconnu ou d'un autre salarié")
        if b.statut not in OUVERTS:
            raise Refus(409, f"Le besoin {bid} est déjà clos")
        besoins_list.append(b)

    policy = _resoudre_policy(session, user, joindre_charte, policy_id, scope=scope)
    empreinte = _empreinte_situation(user, nouveaux, anciens_assets, set(detenus), besoins_list, policy)
    validite_h = durees_jetons_assistant.preparation_signature_validite_heures(session)
    prep = PreparationMouvement(
        type="echange",
        statut="a_signer",
        user_id=user.id,
        nouveaux_ids_json=nouveaux_uniq,
        anciens_json=[{"asset_id": aid, "destination": destinations[aid]} for aid in destinations],
        besoin_ids_json=besoins_uniq,
        joindre_charte=joindre_charte,
        policy_id=policy.id if policy else None,
        note=(note or "").strip()[:500] or None,
        empreinte_etat=empreinte,
        cree_par=cree_par,
        cree_le=now,
        expire_le=now + timedelta(hours=validite_h),
    )
    session.add(prep)
    session.flush()
    for aid in nouveaux_uniq:
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="nouveau"))
    for aid, dest in destinations.items():
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="ancien", destination=dest))
    session.flush()
    return prep


def creer_preparation_restitution(
    session: Session,
    scope: Scope,
    user: User,
    *,
    asset_ids: list[int] | None,
    note: str | None,
    cree_par: str,
    profil: str = "informatique",
) -> PreparationMouvement:
    if profil not in PROFILS_REMISE:
        raise Refus(403, "Opération réservée au service informatique")
    user = _verrouiller_user(session, user.id)
    if user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Salarié introuvable")

    detenus = _detenus_map(session, user.id)
    if asset_ids is not None:
        cibles_ids = list(dict.fromkeys(asset_ids))
        if not cibles_ids:
            raise Refus(422, "Au moins un matériel à restituer est requis")
    else:
        cibles_ids = sorted(detenus.keys())
        if not cibles_ids:
            raise Refus(409, "Aucun matériel à restituer pour ce salarié")

    locked_assets = _verrouiller_assets(session, cibles_ids)
    for aid in cibles_ids:
        asset = locked_assets.get(aid)
        if asset is None or not scope.allows(asset.entite_id):
            raise Refus(404, "Matériel introuvable")
        if aid not in detenus:
            raise Refus(409, f"Le matériel {aid} n'est pas détenu par ce salarié")

    now = utcnow()
    _verifier_aucun_doublon_actif(session, cibles_ids, now)

    anciens_assets = [locked_assets[aid] for aid in cibles_ids]
    empreinte = _empreinte_situation(user, [], anciens_assets, set(detenus), [], None)
    validite_h = durees_jetons_assistant.preparation_signature_validite_heures(session)
    prep = PreparationMouvement(
        type="restitution",
        statut="a_signer",
        user_id=user.id,
        nouveaux_ids_json=[],
        anciens_json=[{"asset_id": aid, "destination": "rendu"} for aid in cibles_ids],
        besoin_ids_json=[],
        joindre_charte=False,
        policy_id=None,
        note=(note or "").strip()[:500] or None,
        empreinte_etat=empreinte,
        cree_par=cree_par,
        cree_le=now,
        expire_le=now + timedelta(hours=validite_h),
    )
    session.add(prep)
    session.flush()
    for aid in cibles_ids:
        session.add(PreparationActif(preparation_id=prep.id, asset_id=aid, role="ancien", destination="rendu"))
    session.flush()
    return prep


def verifier_situation_preparation(
    session: Session,
    prep: PreparationMouvement,
    *,
    now: datetime | None = None,
    verrou: bool = True,
) -> tuple[User, list[Asset], list[Asset], dict[int, tuple[Asset, list[AssignmentAsset]]], list[Besoin], Policy | None]:
    """Verifie (sous verrous par defaut) que la preparation est signable et que la situation n'a pas change."""
    maintenant = now or utcnow()
    if prep.statut != "a_signer":
        raise Refus(409, "Cette préparation a déjà été signée ou annulée")
    if prep.expire_le <= maintenant:
        raise Refus(409, "Cette préparation a expiré")

    user = _verrouiller_user(session, prep.user_id, verrou=verrou)
    if user is None:
        raise Refus(409, SITUATION_MODIFIEE_MSG)

    nouveaux_ids = list(prep.nouveaux_ids_json or [])
    anciens_ids = [int(item["asset_id"]) for item in (prep.anciens_json or [])]
    tous_ids = sorted(set(nouveaux_ids) | set(anciens_ids))
    locked_assets = _verrouiller_assets(session, tous_ids, verrou=verrou)
    if len(locked_assets) != len(tous_ids):
        raise Refus(409, SITUATION_MODIFIEE_MSG)

    nouveaux = [locked_assets[aid] for aid in nouveaux_ids]
    anciens = [locked_assets[aid] for aid in anciens_ids]
    detenus = _detenus_map(session, user.id)

    besoin_ids = list(prep.besoin_ids_json or [])
    locked_besoins = _verrouiller_besoins(session, besoin_ids, verrou=verrou)
    if len(locked_besoins) != len(set(besoin_ids)):
        raise Refus(409, SITUATION_MODIFIEE_MSG)
    besoins = [locked_besoins[bid] for bid in besoin_ids]

    policy = session.get(Policy, prep.policy_id) if prep.policy_id is not None else None
    empreinte_actuelle = _empreinte_situation(user, nouveaux, anciens, set(detenus), besoins, policy)
    if empreinte_actuelle != prep.empreinte_etat:
        raise Refus(409, SITUATION_MODIFIEE_MSG)
    return user, nouveaux, anciens, detenus, besoins, policy


def annuler_preparation(session: Session, scope: Scope, prep_id: int, *, acteur: str) -> PreparationMouvement:
    prep = session.exec(
        select(PreparationMouvement)
        .where(PreparationMouvement.id == prep_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    user = session.get(User, prep.user_id) if prep else None
    if prep is None or user is None or not scope.allows(user.entite_id):
        raise Refus(404, "Préparation introuvable")
    if prep.statut in ("signee", "annulee"):
        raise Refus(409, "Cette préparation est déjà close")
    prep.statut = "annulee"
    prep.traite_le = utcnow()
    prep.traite_par = acteur
    session.add(prep)
    session.flush()
    return prep


def expirer_et_purger(session: Session, maintenant: datetime | None = None) -> dict[str, int]:
    """Expire les preparations echues (avec trace au journal) et purge les preparations closes d'apres traite_le."""
    now = maintenant or utcnow()
    expirees = 0
    for prep in session.exec(
        select(PreparationMouvement)
        .where(PreparationMouvement.statut == "a_signer", PreparationMouvement.expire_le <= now)
        .order_by(PreparationMouvement.id)
        .with_for_update(skip_locked=True)
    ).all():
        prep.statut = "expiree"
        prep.traite_le = now
        session.add(prep)
        audit_en_file(session, "systeme", "preparation_expiree", target=f"preparations/{prep.id}", detail=prep.type)
        expirees += 1
    session.flush()

    conservation = timedelta(hours=durees_jetons_assistant.conservation_technique_heures(session))
    limite = now - conservation
    supprimees = 0
    for prep in session.exec(
        select(PreparationMouvement).where(
            PreparationMouvement.statut.in_(("signee", "annulee", "expiree")),
            PreparationMouvement.traite_le.is_not(None),
            PreparationMouvement.traite_le <= limite,
        )
        .order_by(PreparationMouvement.id)
        .with_for_update(skip_locked=True)
    ).all():
        for pa in session.exec(
            select(PreparationActif).where(PreparationActif.preparation_id == prep.id)
        ).all():
            session.delete(pa)
        session.flush()
        for lien in session.exec(
            select(ExternalLink).where(
                ExternalLink.objet == "preparation_mouvement",
                ExternalLink.kikan_id == prep.id,
            )
        ).all():
            session.delete(lien)
        session.delete(prep)
        supprimees += 1
    session.flush()
    return {"expirees": expirees, "supprimees": supprimees}


def actifs_dans_preparation_active(session: Session, asset_ids: list[int], now: datetime | None = None) -> set[int]:
    """Retourne les asset_id actuellement vises par une preparation active (a_signer et non expiree)."""
    if not asset_ids:
        return set()
    maintenant = now or utcnow()
    rows = session.exec(
        select(PreparationActif.asset_id)
        .join(PreparationMouvement, PreparationMouvement.id == PreparationActif.preparation_id)
        .where(
            PreparationActif.asset_id.in_(sorted(set(asset_ids))),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > maintenant,
        )
    ).all()
    return set(rows)


def actif_dans_preparation_active(session: Session, asset_id: int, now: datetime | None = None) -> bool:
    return asset_id in actifs_dans_preparation_active(session, [asset_id], now=now)


def salaries_dans_preparation_active(session: Session, user_ids: list[int], now: datetime | None = None) -> set[int]:
    """Retourne les user_id actuellement vises par une preparation active (a_signer et non expiree)."""
    if not user_ids:
        return set()
    maintenant = now or utcnow()
    rows = session.exec(
        select(PreparationMouvement.user_id).where(
            PreparationMouvement.user_id.in_(sorted(set(user_ids))),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > maintenant,
        )
    ).all()
    return set(rows)


def nb_preparations_actives_salarie(session: Session, user_id: int, now: datetime | None = None) -> int:
    """Nombre de preparations actives (a_signer et non expirees) d'un salarie."""
    maintenant = now or utcnow()
    rows = session.exec(
        select(PreparationMouvement.id).where(
            PreparationMouvement.user_id == user_id,
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > maintenant,
        )
    ).all()
    return len(rows)


def retirer_actifs_non_actifs(session: Session, asset_ids: list[int]) -> None:
    """Retire les lignes preparation_actifs d'actifs dont les preparations ne sont plus actives avant suppression."""
    if not asset_ids:
        return
    for pa in session.exec(
        select(PreparationActif).where(PreparationActif.asset_id.in_(sorted(set(asset_ids))))
    ).all():
        session.delete(pa)
    session.flush()


def supprimer_preparations_salarie(session: Session, user_id: int) -> int:
    """Effacement RGPD en cascade de toutes les preparations d'un salarie."""
    preps = session.exec(select(PreparationMouvement).where(PreparationMouvement.user_id == user_id)).all()
    for prep in preps:
        for pa in session.exec(
            select(PreparationActif).where(PreparationActif.preparation_id == prep.id)
        ).all():
            session.delete(pa)
        session.flush()
        for lien in session.exec(
            select(ExternalLink).where(
                ExternalLink.objet == "preparation_mouvement",
                ExternalLink.kikan_id == prep.id,
            )
        ).all():
            session.delete(lien)
        session.delete(prep)
    session.flush()
    return len(preps)


def sous_requete_badge(asset_id_col, now: datetime | None = None):
    """Sous-requete scalaire du type de preparation active sur un actif (sans nom de salarie, en 1 requete SQL)."""
    maintenant = now or utcnow()
    return (
        select(PreparationMouvement.type)
        .join(PreparationActif, PreparationActif.preparation_id == PreparationMouvement.id)
        .where(
            PreparationActif.asset_id == asset_id_col,
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > maintenant,
        )
        .limit(1)
        .scalar_subquery()
    )


def badges_actifs(
    session: Session,
    asset_ids: list[int],
    *,
    voir_salarie: bool,
    scope: Scope,
) -> dict[int, dict]:
    """Retourne les preparations actives par asset_id (type seul si salarie hors perimetre ou voir_salarie=False)."""
    if not asset_ids:
        return {}
    now = utcnow()
    rows = session.exec(
        select(PreparationActif, PreparationMouvement, User)
        .join(PreparationMouvement, PreparationMouvement.id == PreparationActif.preparation_id)
        .join(User, User.id == PreparationMouvement.user_id)
        .where(
            PreparationActif.asset_id.in_(asset_ids),
            PreparationMouvement.statut == "a_signer",
            PreparationMouvement.expire_le > now,
        )
    ).all()
    out: dict[int, dict] = {}
    for pa, prep, user in rows:
        info: dict = {"type": prep.type}
        if voir_salarie and scope.allows(user.entite_id):
            info["role"] = pa.role
            info["preparation_id"] = prep.id
            info["salarie"] = f"{user.prenom} {user.nom}".strip()
        out[pa.asset_id] = info
    return out


def _fiche_asset(asset: Asset) -> dict:
    return {
        "type": asset.type,
        "marque": asset.marque,
        "modele": asset.modele,
        "numero_serie": asset.numero_serie,
        "identifiant_interne": asset.identifiant_interne,
    }


def executer_echange_signe(
    session: Session,
    *,
    user: User,
    nouveaux: list[Asset],
    anciens: list[Asset],
    destinations: dict[int, str],
    detenus: dict[int, tuple[Asset, list[AssignmentAsset]]],
    besoin_ids: list[int],
    policy: Policy | None,
    acteur: str,
    note: str | None,
    signature_png: bytes | None,
    image_meta: dict | None,
    methode: str,
    strokes: int | None,
    duration_ms: int | None,
    acces_empreinte: str | None,
    ip: str | None,
    user_agent: str,
    settle_fn,
    read_pdf_fn,
    preparation: PreparationMouvement | None = None,
    now: datetime | None = None,
) -> tuple[Signature, Assignment, int, set[int]]:
    """Execution transactionnelle commune d'un echange signe (route directe et preparation)."""
    from . import acces_remise
    from .detentions import ligne_soldee
    from .docname import heure_locale, nom_document
    from .filestore import meta_for

    maintenant = now or utcnow()
    signataire = f"{user.prenom} {user.nom}".strip()
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    charte_pdf = read_pdf_fn(policy) if policy and policy.fichier_ref else None
    template = load_template(session)
    acces_items = acces_fp = None
    if acces_remise.include_access(session):
        acces_items = acces_remise.snapshot(session, user.id)
        acces_fp = acces_remise.fingerprint(acces_items)
        if acces_empreinte and acces_empreinte != acces_fp:
            raise Refus(409, "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer")

    assignment = Assignment(
        user_id=user.id, policy_id=policy.id if policy else None,
        cree_par=acteur, statut="en_cours", type="echange",
    )
    session.add(assignment)
    session.flush()

    for asset in nouveaux:
        asset.statut = AssetStatus.affecte
        asset.maj_le = maintenant
        session.add(asset)
        session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))

    ouvertes: set[int] = set()
    for asset in anciens:
        dest = destinations[asset.id]
        asset.statut = {"rendu": AssetStatus.rendu, "stock": AssetStatus.stock, "reforme": AssetStatus.reforme}[dest]
        asset.maj_le = maintenant
        if dest == "stock" and asset.echeance_renouvellement is not None:
            session.add(EcheanceReport(
                asset_id=asset.id, ancienne=asset.echeance_renouvellement, nouvelle=None,
                motif="Échange de matériel : remis en stock", par=acteur,
            ))
            asset.echeance_renouvellement = None
        session.add(asset)
        for link in detenus[asset.id][1]:
            link.date_retour = maintenant
            session.add(link)
            ouvertes.add(link.assignment_id)
        session.add(EchangeRetour(assignment_id=assignment.id, asset_id=asset.id, destination=dest))
    session.flush()

    fermees = []
    for aid in sorted(ouvertes):
        liens = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)).all()
        if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in liens):
            ancienne = session.get(Assignment, aid)
            ancienne.date_restitution = maintenant
            ancienne.statut = "restitue"
            session.add(ancienne)
            fermees.append(aid)

    settled = settle_fn(session, besoin_ids, user.id, assignment.id, acteur)
    pdf = build_receipt(
        user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
        entite_nom=entite.nom if entite else None,
        assets=[_fiche_asset(a) for a in nouveaux],
        restitues=[_fiche_asset(a) for a in anciens],
        policy_text=policy.texte if policy and not charte_pdf else None,
        charte_info={"titre": policy.titre, "version": policy.version, "sha256": policy.sha256,
                     "nb_pages": policy.nb_pages} if charte_pdf else None,
        charte_pdf=charte_pdf,
        title="Accusé d'échange de matériel", kind="echange",
        signature_png=signature_png, signataire=signataire, temoin=acteur, signed_at=maintenant,
        template=template, acces=acces_items,
    )
    sealed = seal_pdf(pdf, reason="Échange de matériel", name=signataire)
    reference = store_document(
        nom_document(session, user, maintenant), sealed,
        meta_for("Echange", heure_locale(maintenant).year, assignment.id, entite, user, maintenant),
    )
    audit_payload = {
        "type": "echange", "note": note,
        "nb_actifs": len(nouveaux), "nb_restitues": len(anciens),
        "assets_restitues": [a.id for a in anciens],
        "devenirs": {str(k): v for k, v in destinations.items()},
        "affectations_cloturees": fermees,
        "temoin": acteur, "ip": ip, "user_agent": user_agent[:200],
        "image": image_meta, "traits": strokes, "duree_ms": duration_ms,
        "acces": None if acces_items is None else {"nb": len(acces_items), "sha256": acces_fp},
        "modele_pdf": None if template["vide"] else {"sha256": template["sha256"], "logo": bool(template["logo"])},
        "charte": {"id": policy.id, "titre": policy.titre, "version": policy.version,
                   "sha256": policy.sha256, "entite_id": policy.entite_id} if charte_pdf else None,
    }
    if preparation is not None:
        audit_payload["preparation_id"] = preparation.id
    signature = Signature(
        assignment_id=assignment.id, signataire=signataire, methode=methode, horodatage=maintenant,
        empreinte_doc=hashlib.sha256(sealed).hexdigest(),
        audit_json=audit_payload, ged_reference=reference,
    )
    session.add(signature)
    if preparation is not None:
        preparation.statut = "signee"
        preparation.assignment_id = assignment.id
        preparation.traite_le = maintenant
        preparation.traite_par = acteur
        session.add(preparation)
    webhooks.declarer(session, "remise.signee", assignment.id)
    for ancienne_id in sorted(ouvertes):
        webhooks.declarer(session, "restitution.signee", ancienne_id)
    return signature, assignment, settled, ouvertes


def executer_restitution_signee(
    session: Session,
    *,
    user: User,
    held: list[tuple[Asset, int]],
    acteur: str,
    signature_png: bytes | None,
    image_meta: dict | None,
    methode: str,
    strokes: int | None,
    duration_ms: int | None,
    ip: str | None,
    user_agent: str,
    preparation: PreparationMouvement | None = None,
    now: datetime | None = None,
) -> tuple[Signature, int, set[int]]:
    """Execution transactionnelle commune d'une restitution signee (route directe et preparation)."""
    from .depart_service import cloturer_si_vide
    from .detentions import ligne_soldee
    from .docname import heure_locale, nom_document
    from .filestore import meta_for

    maintenant = now or utcnow()
    signataire = f"{user.prenom} {user.nom}".strip()
    entite = session.get(Entite, user.entite_id) if user.entite_id else None
    assets = [a for a, _ in held]
    assignment_ids = {aid for _, aid in held}
    template = load_template(session)

    pdf = build_receipt(
        user={"nom": user.nom, "prenom": user.prenom, "matricule": user.matricule},
        entite_nom=entite.nom if entite else None,
        assets=[_fiche_asset(a) for a in assets],
        title="Accusé de restitution de matériel", kind="restitution",
        signature_png=signature_png, signataire=signataire, temoin=acteur, signed_at=maintenant,
        template=template,
    )
    sealed = seal_pdf(pdf, reason="Restitution de matériel", name=signataire)
    reference = store_document(
        nom_document(session, user, maintenant), sealed,
        meta_for("Restitution", heure_locale(maintenant).year, None, entite, user, maintenant),
    )

    for asset, aid in held:
        asset.statut = AssetStatus.rendu
        asset.maj_le = maintenant
        session.add(asset)
        link = session.get(AssignmentAsset, (aid, asset.id))
        if link is not None:
            link.date_retour = maintenant
            session.add(link)

    for aid in sorted(assignment_ids):
        links = session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == aid)).all()
        if all(ligne_soldee(l, session.get(Asset, l.asset_id)) for l in links):
            ancienne = session.get(Assignment, aid)
            ancienne.date_restitution = maintenant
            ancienne.statut = "restitue"
            session.add(ancienne)

    cible_aid = sorted(assignment_ids)[0]
    audit_payload = {
        "type": "restitution", "assignments": sorted(assignment_ids),
        "assets": [a.id for a in assets], "temoin": acteur,
        "ip": ip, "user_agent": user_agent[:200],
        "image": image_meta, "traits": strokes, "duree_ms": duration_ms,
    }
    if preparation is not None:
        audit_payload["preparation_id"] = preparation.id
    signature = Signature(
        assignment_id=cible_aid, signataire=signataire, methode=methode, horodatage=maintenant,
        empreinte_doc=hashlib.sha256(sealed).hexdigest(),
        audit_json=audit_payload, ged_reference=reference,
    )
    session.add(signature)
    if preparation is not None:
        preparation.statut = "signee"
        preparation.assignment_id = cible_aid
        preparation.traite_le = maintenant
        preparation.traite_par = acteur
        session.add(preparation)
    session.flush()
    cloturer_si_vide(session, user)
    for ancienne_id in sorted(assignment_ids):
        webhooks.declarer(session, "restitution.signee", ancienne_id)
    return signature, cible_aid, assignment_ids
