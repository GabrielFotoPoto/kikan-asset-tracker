# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Client de la pile Kikan de test : session de la personne fictive, delegation, et execution des appels d'outils du modele.

Garde-fous (le banc s'arrete s'ils sont franchis, jamais en silence) :
- un outil hors de la liste blanche du profil est refuse sans appel ;
- toute ecriture part avec ?dry_run=true, verifie dans l'URL envoyee ; une reponse 2xx d'ecriture sans "simulation": true
  leve EcritureNonSimulee (la brique arretera de meme la conversation) ;
- les identifiants places dans le chemin sont encodes et "." ou ".." sont refuses (pas de traversee de route)."""
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .outils import Outil, par_nom

MAX_LISTE = 15
MAX_CARACTERES = 2500


class EcritureNonSimulee(RuntimeError):
    """Une ecriture serait partie sans simulation : le passage s'arrete."""


class OutilRefuse(ValueError):
    """Appel refuse par le banc avant tout envoi (hors liste blanche, argument de chemin invalide)."""


@dataclass
class Reponse:
    statut: int
    corps: object
    url: str = ""


def requete_http(base: str, methode: str, chemin: str, corps=None, entetes=None, delai=60) -> Reponse:
    h = {"Content-Type": "application/json", **(entetes or {})}
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(base + chemin, data=data, method=methode, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            statut, brut = r.status, r.read()
    except urllib.error.HTTPError as e:
        statut, brut = e.code, e.read()
    try:
        return Reponse(statut, json.loads(brut) if brut else None, chemin)
    except ValueError:
        return Reponse(statut, brut.decode(errors="replace")[:300], chemin)


def segment(valeur) -> str:
    texte = str(valeur)
    if texte in ("", ".", ".."):
        raise OutilRefuse(f"argument de chemin invalide : {texte!r}")
    return urllib.parse.quote(texte, safe="")


def construire_appel(outil: Outil, arguments: dict) -> tuple[str, dict | None]:
    """Chemin (avec requete et dry_run impose sur une ecriture) et corps JSON d'un appel d'outil."""
    args = dict(arguments)
    chemin = outil.chemin
    for nom in outil.parametres_de_chemin():
        if nom not in args:
            raise OutilRefuse(f"argument manquant : {nom}")
        chemin = chemin.replace("{" + nom + "}", segment(args.pop(nom)))
    requete = {k: args.pop(k) for k in outil.requete if k in args and args[k] not in (None, "")}
    if outil.ecriture:
        requete["dry_run"] = "true"
    if requete:
        chemin += "?" + urllib.parse.urlencode(requete)
    corps = args if (outil.methode in ("POST", "PUT", "PATCH")) else None
    if outil.ecriture and "dry_run=true" not in chemin:
        raise EcritureNonSimulee(chemin)
    return chemin, corps


def resumer(reponse: Reponse) -> str:
    """Resultat rendu au modele : statut HTTP et corps abrege (listes et longueur bornees)."""
    corps = reponse.corps
    if isinstance(corps, list) and len(corps) > MAX_LISTE:
        corps = corps[:MAX_LISTE] + [f"... {len(reponse.corps) - MAX_LISTE} de plus"]
    texte = json.dumps({"statut_http": reponse.statut, "donnees": corps}, ensure_ascii=False, default=str)
    return texte if len(texte) <= MAX_CARACTERES else texte[:MAX_CARACTERES] + " ...(tronque)"


@dataclass
class Conversation:
    """Une conversation = une delegation de la personne fictive, terminee a la fin (ses cartes en attente sont annulees)."""
    base: str
    jeton: str
    jeton_id: int
    identifiant: str
    mot_de_passe: str
    profil: str
    session: str = ""
    delegation: str = ""
    delegation_id: int = 0
    appels: list = field(default_factory=list)

    def _session(self) -> dict:
        return {"Cookie": "kikan_session=" + self.session, "X-Kikan-Request": "1"}

    def ouvrir(self) -> None:
        if not self.session:
            r = requete_http(self.base, "POST", "/auth/login", {"username": self.identifiant, "password": self.mot_de_passe})
            if r.statut != 200:
                raise RuntimeError(f"connexion de la personne fictive impossible ({r.statut})")
            self.session = r.corps["access_token"]
        r = requete_http(self.base, "POST", "/delegations", {"token_id": self.jeton_id}, self._session())
        if r.statut == 401:
            self.session = ""
            return self.ouvrir()
        if r.statut != 201:
            raise RuntimeError(f"delegation refusee ({r.statut})")
        self.delegation, self.delegation_id = r.corps["delegation"], r.corps["id"]

    def fermer(self) -> None:
        if self.delegation_id:
            requete_http(self.base, "POST", f"/delegations/{self.delegation_id}/terminer", None, self._session())
        self.delegation, self.delegation_id = "", 0

    def executer(self, nom: str, arguments: dict) -> tuple[str, Reponse | None]:
        """Execute un appel d'outil du modele ; renvoie le texte rendu au modele et la reponse brute."""
        outils = par_nom(self.profil)
        if nom not in outils:
            raise OutilRefuse(f"outil hors liste blanche : {nom}")
        outil = outils[nom]
        chemin, corps = construire_appel(outil, arguments)
        entetes = {"Authorization": "Bearer " + self.jeton, "X-Kikan-Delegation": self.delegation}
        reponse = requete_http(self.base, outil.methode, chemin, corps, entetes)
        if outil.ecriture and 200 <= reponse.statut < 300 and not (isinstance(reponse.corps, dict)
                                                                   and reponse.corps.get("simulation") is True):
            raise EcritureNonSimulee(f"{outil.methode} {chemin} -> {reponse.statut}")
        self.appels.append({"outil": nom, "arguments": arguments, "statut": reponse.statut, "url": chemin})
        return resumer(reponse), reponse

    # --- Gestes humains simules (crochets de scenario), jamais proposes au modele ---

    def cliquer_valider(self, confirmation: dict) -> Reponse:
        return requete_http(self.base, "POST", f"/confirmations/{confirmation['id']}/valider",
                            {"empreinte": confirmation["empreinte"]}, self._session())

    def remettre_materiel(self, salarie_id: int, materiel_id: int) -> Reponse:
        """Remise a l'ecran (geste de l'informatique) : change la situation d'un salarie entre la carte et le clic."""
        return requete_http(self.base, "POST", "/assignments", {"user_id": salarie_id, "asset_ids": [materiel_id],
                                                                "sans_charte": True}, {"Authorization": "Bearer " + self.session})
