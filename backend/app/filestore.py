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

"""Stockage des PDF scelles : volume local, partage reseau (SMB), partage web (WebDAV), SharePoint Online ou DocuWare.

Principes :
- Le PDF est TOUJOURS ecrit d'abord dans le volume local (tampon durable). Avec un backend
  distant, il est ensuite depose, relu et verifie (SHA-256), puis le tampon est purge.
- Si le partage est indisponible, la signature n'echoue pas : le document reste en local
  (reference "local:...") et sera depose plus tard (sync au demarrage ou POST /storage/sync).
- La base ne garde que la REFERENCE "<backend>:<cle>" (ex. smb:2026/2026_11_02_DUPONT_MARIE_CMA_003.pdf) et
  l'empreinte SHA-256 ; la cle est toujours rangee par annee (AAAA/...).
- Les identifiants du partage viennent de l'environnement, jamais de la base ni des journaux.
"""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import logging
import os
import re
import shutil
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import secrets
import uuid

from . import journal_securise

log = logging.getLogger("kikan.filestore")

LOCAL_ROOT = os.environ.get("KIKAN_ARCHIVE_DIR", "/archive")
ACTIVE = os.environ.get("KIKAN_STORAGE_BACKEND", "local").strip().lower()
ATTACHMENTS_BACKEND_RAW = os.environ.get("KIKAN_ATTACHMENTS_BACKEND", "inherit").strip().lower()
DELAI_DEFAUT_SEC = 15
DELAI_MAX_SEC = 3600


def _delai_stockage() -> int:
    """Delai en secondes (1 a 3600) ; toute valeur invalide replie sur le defaut, sans bloquer le demarrage."""
    brut = os.environ.get("KIKAN_STORAGE_TIMEOUT_SEC", "").strip()
    if not brut:
        return DELAI_DEFAUT_SEC
    try:
        val = int(brut)
    except ValueError:
        val = 0
    if not 1 <= val <= DELAI_MAX_SEC:
        log.warning("KIKAN_STORAGE_TIMEOUT_SEC invalide (entier de 1 a %d attendu) : repli sur %d s",
                    DELAI_MAX_SEC, DELAI_DEFAUT_SEC)
        return DELAI_DEFAUT_SEC
    return val


TIMEOUT = _delai_stockage()
BACKENDS = ("local", "smb", "webdav", "sharepoint", "docuware")
# SharePoint et DocuWare ne recoivent QUE les PDF scelles (remises et restitutions) sur le profil principal.
# Les pieces jointes disposent de leur propre profil KIKAN_ATTACHMENTS_BACKEND (Option 1).
DOCUMENT_ONLY = ("sharepoint", "docuware")
LOCAL_ONLY_PREFIXES = ("chartes/", "pieces-jointes/")

_KEY_RE = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)*$")


class StorageError(Exception):
    """Erreur de stockage (message sans secret, affichable)."""


_GENERIC_STORAGE_ERROR = "Erreur inattendue du stockage : consultez le journal du serveur"

_TYPES_JOURNAL = {
    "Remise": "remise",
    "Echange": "echange",
    "Restitution": "restitution",
    "Revue des acces": "revue",
    "PieceJointe": "pj",
}
_REF_CHARTE_RE = re.compile(r"^(?:[a-z]+:)?(?:A_PURGER/)?chartes/(\d+)/")
_REF_REVUE_RE = re.compile(r"^(?:[a-z]+:)?(?:A_PURGER/)?\d{4}/\d{4}_\d{2}_\d{2}_REVUE-ACCES_(\d+)(?:_[0-9a-f]{32})?\.pdf$")
_REF_DOCUWARE_RE = re.compile(r"^docuware:(\d+)/")
_NOM_DOC_RE = re.compile(r"[^\s/\\\"']+\.pdf\b", re.IGNORECASE)


_URL_RE = re.compile(r"\b[a-z][a-z0-9+.\-]*://\S+", re.IGNORECASE)
_CHEMIN_RE = re.compile(r"\S*[/\\]\S*")
_VALEUR_CITEE_RE = re.compile(r"(?<!\w)'[^']*'(?!\w)|\"[^\"]*\"|«[^»]*»")

# Sel de l'empreinte des journaux : propre a l'installation (derive de KIKAN_SECRET_KEY), sinon aleatoire pour le processus
# (developpement sans cle : meme comportement que la cle de session). La cle d'un document suit un format public
# (AAAA_MM_JJ_TYPE_NOM_PRENOM_...) : sans sel, 12 hex se retrouveraient par dictionnaire de noms.
_SEL_PROCESSUS = secrets.token_bytes(32)


def _sel_journal() -> bytes:
    secret = os.environ.get("KIKAN_SECRET_KEY", "").strip()
    base = secret.encode("utf-8") if len(secret) >= 32 else _SEL_PROCESSUS
    return hmac.new(base, b"kikan-journal-v1", hashlib.sha256).digest()


def _empreinte_cle(cle_ou_ref: str) -> str:
    """Pseudonyme court (12 hex) d'une cle ou reference : HMAC-SHA-256 sale par l'installation, tronque. Sert a relier deux
    lignes de journal d'un meme document, pas a retrouver le nom du salarie."""
    return hmac.new(_sel_journal(), (cle_ou_ref or "").encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def identifiant_journal(cle_ou_ref: str | None, meta: dict | None = None) -> str:
    """Identifiant technique d'un document pour les journaux et l'audit : jamais la cle brute ni le nom d'un salarie.

    Associe, lorsqu'il est connu et purement numerique, l'identifiant metier (remise, echange, revue, charte,
    identifiant DocuWare) a une empreinte SHA-256 courte non reversible de la cle.
    """
    valeur = cle_ou_ref or ""
    empreinte = f"doc#{_empreinte_cle(valeur)}"
    if isinstance(meta, dict):
        genre = _TYPES_JOURNAL.get(str(meta.get("type") or ""))
        numero = str(meta.get("numero") or "").strip()
        if genre and numero.isdigit():
            return f"{genre}#{int(numero)} ({empreinte})"
        if genre:
            return f"{genre} ({empreinte})"
    m = _REF_CHARTE_RE.match(valeur)
    if m:
        return f"charte#{int(m.group(1))} ({empreinte})"
    m = _REF_REVUE_RE.match(valeur)
    if m:
        return f"revue#{int(m.group(1))} ({empreinte})"
    m = _REF_DOCUWARE_RE.match(valeur)
    if m:
        return f"docuware#{int(m.group(1))} ({empreinte})"
    return empreinte


def _assainir_journal(texte: str, max_len: int = 200) -> str:
    """Nettoie un texte technique (souvent celui d'un serveur distant) pour le journal serveur : une ligne, tronque, sans adresse,
    chemin, valeur entre guillemets ni nom de document PDF, ou un nom de salarie peut se trouver."""
    propre = " ".join(str(texte or "").split())
    propre = _URL_RE.sub("<url>", propre)
    propre = _NOM_DOC_RE.sub("<doc>", propre)
    propre = _CHEMIN_RE.sub("<chemin>", propre)
    propre = _VALEUR_CITEE_RE.sub("<valeur>", propre)
    return propre[:max_len]


def _cause_systeme(exc: OSError) -> str:
    """Cause d'une erreur systeme sans chemin de fichier : libelle standard du code errno (os.strerror, jamais le texte
    porte par l'exception), sinon le seul type d'erreur."""
    if isinstance(exc.errno, int):
        return os.strerror(exc.errno)
    return type(exc).__name__


def _detail_journal(exc: Exception) -> str:
    """Cause d'une erreur pour le journal applicatif du serveur, sans chemin ni URL ni nom de salarie."""
    if isinstance(exc, StorageError):
        cause = f" ({type(exc.__cause__).__name__})" if exc.__cause__ is not None else ""
        return _assainir_journal(str(exc)) + cause
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTPError (HTTP {exc.code})"
    if isinstance(exc, OSError):
        if isinstance(exc.errno, int):
            return f"{type(exc).__name__} (errno={exc.errno}, {_cause_systeme(exc)})"
        return type(exc).__name__
    return type(exc).__name__


def _journaliser_erreur_stockage(message: str, *args, exc: Exception) -> None:
    """Journal d'une erreur de stockage : une StorageError est un message ecrit par Kikan (aucune pile utile) ; toute autre
    erreur garde sa pile d'appels, sans le texte de l'exception (journal_securise)."""
    if isinstance(exc, StorageError):
        log.error(message, *args)
    else:
        journal_securise.erreur(log, message, *args, exc=exc)


def _motif_erreur(exc: Exception) -> str:
    """Message affichable pour une erreur de stockage : clair pour StorageError, generique sinon."""
    if isinstance(exc, StorageError):
        return str(exc)
    _journaliser_erreur_stockage("stockage : erreur inattendue (%s)", _detail_journal(exc), exc=exc)
    return _GENERIC_STORAGE_ERROR


def _motif_audit(exc: Exception) -> str:
    """Cause d'un echec pour le journal d'audit, sans chemin ni adresse et sans rien journaliser (l'appelant le fait) :
    message d'une StorageError, type et libelle standard d'une erreur systeme, sinon le seul type."""
    if isinstance(exc, StorageError):
        return str(exc)
    if isinstance(exc, OSError) and isinstance(exc.errno, int):
        return f"{type(exc).__name__} : {_cause_systeme(exc)}"
    return type(exc).__name__


def safe_key(key: str) -> str:
    """Cle relative sure : pas de '..', pas de chemin absolu, caracteres restreints."""
    if not _KEY_RE.match(key or "") or any(part in (".", "..") for part in key.split("/")):
        raise StorageError("Clé de stockage invalide")
    return key


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _entier_env(name: str, default: int, moteur: str) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        log.error("%s : valeur de configuration %s non numerique", moteur, name)
        raise StorageError(f"{moteur} : paramètre {name} invalide") from exc
    if val <= 0:
        log.error("%s : valeur de configuration %s <= 0", moteur, name)
        raise StorageError(f"{moteur} : paramètre {name} invalide")
    return val


def _ouvrir_contexte_tls(ca_env: str, moteur: str) -> ssl.SSLContext:
    """Construit le contexte TLS sans exposer le chemin du fichier d'autorite en cas d'erreur."""
    cafile = _env(ca_env) or None
    try:
        return ssl.create_default_context(cafile=cafile)
    except (OSError, ssl.SSLError) as exc:
        log.error("%s : chargement du fichier d'autorite TLS impossible (%s : %s)",
                  moteur, ca_env, type(exc).__name__)
        raise StorageError(f"{moteur} : certificat d'autorité invalide ou introuvable ({ca_env})") from exc


def _retry_after(headers: dict, default: int = 2, maximum: int = 10) -> int:
    raw = headers.get("Retry-After") or headers.get("retry-after") or ""
    try:
        val = int(str(raw).strip())
        return max(0, min(maximum, val))
    except (TypeError, ValueError):
        return default


# --- Backends ---

class LocalBackend:
    name = "local"

    def __init__(self, root: str = LOCAL_ROOT):
        self.root = os.path.realpath(root)

    def _path(self, key: str) -> str:
        path = os.path.realpath(os.path.join(self.root, safe_key(key)))
        if not path.startswith(self.root + os.sep):
            raise StorageError("Chemin hors du volume de stockage")
        return path

    def write(self, key: str, data: bytes, meta: dict | None = None) -> str | None:
        path = self._path(key)
        tmp = f"{path}.{uuid.uuid4().hex}.tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError as exc:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError as nettoyage:
                log.warning("stockage local : fichier temporaire non supprime (%s)", type(nettoyage).__name__)
            raise StorageError(f"Écriture locale impossible : {_cause_systeme(exc)}") from exc

    def read(self, key: str) -> bytes:
        try:
            with open(self._path(key), "rb") as f:
                return f.read()
        except FileNotFoundError as exc:
            raise StorageError("Document introuvable") from exc
        except OSError as exc:
            raise StorageError(f"Lecture locale impossible : {_cause_systeme(exc)}") from exc

    def delete(self, key: str) -> None:
        try:
            os.remove(self._path(key))
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise StorageError(f"Suppression locale impossible : {_cause_systeme(exc)}") from exc

    def _dossier_sans_lien(self, prefix: str) -> str | None:
        """Chemin du sous-dossier `prefix`, ou None s'il n'existe pas ou s'il passe par un lien symbolique.

        Les operations de purge partent de ce dossier : un lien (ex. chartes -> signatures) les ferait sortir du prefixe."""
        attendu = os.path.normpath(os.path.join(self.root, safe_key(prefix.strip("/"))))
        if not os.path.isdir(attendu) or os.path.realpath(attendu) != attendu:
            return None
        return attendu

    def list_prefix(self, prefix: str) -> list[tuple[str, datetime]]:
        """Liste les fichiers sous un sous-dossier du volume local : (cle relative, mtime UTC naive)."""
        base = self._dossier_sans_lien(prefix)
        if base is None:
            return []
        result: list[tuple[str, datetime]] = []
        for dirpath, _, filenames in os.walk(base, followlinks=False):
            for name in filenames:
                full = os.path.join(dirpath, name)
                if os.path.islink(full):
                    continue
                real = os.path.realpath(full)
                if not real.startswith(base + os.sep):
                    continue
                rel = os.path.relpath(real, self.root).replace(os.sep, "/")
                try:
                    safe_key(rel)
                    st = os.stat(real)
                except (StorageError, OSError):
                    continue
                mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).replace(tzinfo=None)
                result.append((rel, mtime))
        result.sort(key=lambda item: item[0])
        return result

    def prune_empty_dirs(self, prefix: str) -> None:
        """Supprime les sous-dossiers vides sous un prefixe, sans jamais supprimer le dossier prefixe lui-meme."""
        base = self._dossier_sans_lien(prefix)
        if base is None:
            return
        for dirpath, _, _ in os.walk(base, topdown=False, followlinks=False):
            if dirpath == base or os.path.realpath(dirpath) != dirpath:
                continue
            try:
                os.rmdir(dirpath)
            except OSError:
                pass


# Messages neutres pour les erreurs SMB les plus courantes (reconnues par le nom de la classe).
_SMB_HINTS = {
    "LogonFailure": "authentification refusée par le stockage",
    "AccessDenied": "accès refusé par le stockage",
    "BadNetworkName": "stockage distant indisponible",
    "ObjectPathNotFound": "document introuvable sur le stockage",
    "ObjectNameNotFound": "document introuvable sur le stockage",
}


class SmbBackend:
    """Partage reseau Windows/Samba (SMB 2/3) en Python pur : aucun montage requis."""
    name = "smb"

    def __init__(self):
        self.server = _env("KIKAN_SMB_SERVER")
        self.share = _env("KIKAN_SMB_SHARE")
        self.base = _env("KIKAN_SMB_PATH").strip("/\\")
        self.user = _env("KIKAN_SMB_USER")
        self.password = os.environ.get("KIKAN_SMB_PASSWORD", "")
        self.domain = _env("KIKAN_SMB_DOMAIN")
        self.port = _entier_env("KIKAN_SMB_PORT", 445, "Partage SMB")
        # Chiffrement SMB 3 : active par defaut (desactiver seulement si le serveur ne le gere pas).
        self.encrypt = _env("KIKAN_SMB_ENCRYPT", "true").lower() not in ("0", "false", "non", "no")
        # La bibliotheque SMB peut attendre indefiniment (ex. partage inexistant) : delai global impose.
        self.deadline = _entier_env("KIKAN_STORAGE_DEADLINE_SEC", TIMEOUT * 2, "Partage SMB")
        if not (self.server and self.share and self.user):
            raise StorageError("Partage SMB non configuré (KIKAN_SMB_SERVER, KIKAN_SMB_SHARE, KIKAN_SMB_USER)")
        if self.base:
            safe_key(self.base.replace("\\", "/"))
        self._registered = False
        self._lock = threading.Lock()

    def _smbclient(self):
        try:
            import smbclient
        except ImportError as exc:  # pragma: no cover
            raise StorageError("Bibliothèque SMB absente") from exc
        with self._lock:
            if not self._registered:
                username = f"{self.domain}\\{self.user}" if self.domain else self.user
                smbclient.register_session(
                    self.server, username=username, password=self.password, port=self.port,
                    encrypt=self.encrypt, connection_timeout=TIMEOUT,
                )
                self._registered = True
        return smbclient

    def _unc(self, key: str) -> str:
        parts = [self.server, self.share] + ([self.base] if self.base else []) + safe_key(key).split("/")
        return "\\\\" + "\\".join(parts)

    def _reset(self) -> None:
        """Ferme les connexions SMB (debloque aussi un appel reste en attente) et force une nouvelle session."""
        self._registered = False
        try:
            import smbclient
            smbclient.reset_connection_cache()
        except Exception:  # noqa: BLE001
            pass

    def _wrap(self, action: str, exc: Exception) -> StorageError:
        self._reset()
        name = type(exc).__name__
        log.error("SMB : %s impossible (%s)", action, name)
        detail = next((text for key, text in _SMB_HINTS.items() if key in name), "stockage distant indisponible")
        return StorageError(f"Partage SMB : {detail}")

    def _run(self, action: str, op):
        """Execute op dans un fil de travail avec un delai maximal."""
        box: dict = {}

        def target():
            try:
                box["value"] = op()
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        worker = threading.Thread(target=target, daemon=True, name="kikan-smb")
        worker.start()
        worker.join(self.deadline)
        if worker.is_alive():
            self._reset()
            log.error("SMB : %s sans reponse apres %d s", action, self.deadline)
            raise StorageError("Partage SMB : stockage distant indisponible (délai dépassé)")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _guarded(self, action: str, op):
        try:
            return self._run(action, op)
        except (StorageError, FileNotFoundError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._wrap(action, exc) from exc

    def write(self, key: str, data: bytes, meta: dict | None = None) -> str | None:
        def op():
            smb = self._smbclient()
            smb.makedirs(self._unc(key).rsplit("\\", 1)[0], exist_ok=True)
            with smb.open_file(self._unc(key), mode="wb") as f:
                f.write(data)

        try:
            self._guarded("ecriture", op)
        except FileNotFoundError as exc:
            log.error("SMB : destination introuvable a l'ecriture pour %s (FileNotFoundError)",
                      identifiant_journal(key, meta))
            raise StorageError("Partage SMB : destination introuvable sur le stockage") from exc

    def read(self, key: str) -> bytes:
        def op():
            with self._smbclient().open_file(self._unc(key), mode="rb") as f:
                return f.read()

        try:
            return self._guarded("lecture", op)
        except FileNotFoundError as exc:
            log.warning("SMB : document introuvable a la lecture pour %s", identifiant_journal(key))
            raise StorageError("Partage SMB : document introuvable sur le stockage") from exc

    def delete(self, key: str) -> None:
        try:
            self._guarded("suppression", lambda: self._smbclient().remove(self._unc(key)))
        except FileNotFoundError:
            pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # jamais suivie : l'en-tete Authorization ne doit pas partir vers un autre hote
        return None


class WebDavBackend:
    """Partage de fichiers web (WebDAV, HTTPS) : MKCOL / PUT / GET / DELETE. Aucune redirection n'est suivie."""
    name = "webdav"

    def __init__(self):
        self.base_url = _env("KIKAN_WEBDAV_URL").rstrip("/")
        token = os.environ.get("KIKAN_WEBDAV_TOKEN", "")
        user = _env("KIKAN_WEBDAV_USER")
        password = os.environ.get("KIKAN_WEBDAV_PASSWORD", "")
        if not self.base_url:
            raise StorageError("Partage WebDAV non configuré (KIKAN_WEBDAV_URL)")
        scheme = urllib.parse.urlparse(self.base_url).scheme
        if scheme not in ("http", "https"):
            raise StorageError("KIKAN_WEBDAV_URL doit commencer par http:// ou https://")
        if scheme == "http" and _env("KIKAN_WEBDAV_ALLOW_HTTP", "false").lower() not in ("1", "true", "oui", "yes"):
            raise StorageError("WebDAV en HTTP refusé (identifiants en clair) : utilisez https:// "
                               "ou KIKAN_WEBDAV_ALLOW_HTTP=true sur un réseau de confiance")
        if token:
            self._auth = "Bearer " + token
        elif user:
            self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        else:
            self._auth = ""
        # La verification du certificat du serveur est TOUJOURS active. Il n'existe volontairement
        # aucune option pour la desactiver : pour une autorite interne ou un certificat auto-signe,
        # fournir l'autorite avec KIKAN_WEBDAV_CA_BUNDLE.
        if _env("KIKAN_WEBDAV_VERIFY_TLS").lower() in ("0", "false", "non", "no"):
            log.warning("KIKAN_WEBDAV_VERIFY_TLS a ete supprimee et est ignoree : la verification du "
                        "certificat reste active (utilisez KIKAN_WEBDAV_CA_BUNDLE).")
        self._ctx = _ouvrir_contexte_tls("KIKAN_WEBDAV_CA_BUNDLE", "Partage WebDAV")
        self._opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=self._ctx))

    def _url(self, key: str) -> str:
        return self.base_url + "/" + "/".join(urllib.parse.quote(p) for p in safe_key(key).split("/"))

    def _request(self, method: str, url: str, data: bytes | None = None, ok=(200, 201, 204)) -> bytes:
        headers = {"User-Agent": "Kikan"}
        if self._auth:
            headers["Authorization"] = self._auth
        if data is not None:
            headers["Content-Type"] = "application/octet-stream"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            # Faux positif B310 : l'adresse vient de KIKAN_WEBDAV_URL, dont le schema (http ou https seulement) est verifie a la creation.
            with self._opener.open(req, timeout=TIMEOUT) as resp:  # nosec B310
                if resp.status not in ok:
                    log.error("WebDAV : reponse inattendue (%s, HTTP %s)", method, resp.status)
                    raise StorageError("Partage WebDAV : stockage distant indisponible")
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in ok:
                return b""
            if exc.code == 404:
                raise FileNotFoundError() from exc
            if 300 <= exc.code < 400:
                log.error("WebDAV : %s redirige (HTTP %s)", method, exc.code)
                raise StorageError("Partage WebDAV : accès redirigé (redirection non suivie, vérifiez KIKAN_WEBDAV_URL)") from exc
            log.error("WebDAV : %s refuse (HTTP %s)", method, exc.code)
            if exc.code == 401:
                raise StorageError("Partage WebDAV : accès refusé par le stockage (HTTP 401)") from exc
            if exc.code == 403:
                raise StorageError("Partage WebDAV : accès refusé par le stockage") from exc
            if exc.code >= 500 or exc.code == 429:
                raise StorageError("Partage WebDAV : stockage distant indisponible") from exc
            raise StorageError("Partage WebDAV : opération refusée par le stockage") from exc
        except (urllib.error.URLError, OSError, ssl.SSLError) as exc:
            reason = getattr(exc, "reason", exc)
            log.error("WebDAV : %s impossible (%s)", method, type(reason).__name__)
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise StorageError("Partage WebDAV : certificat du serveur non reconnu "
                                   "(fournir l'autorité avec KIKAN_WEBDAV_CA_BUNDLE)") from exc
            raise StorageError("Partage WebDAV : stockage distant injoignable") from exc

    def _ensure_dirs(self, key: str) -> None:
        parts = safe_key(key).split("/")[:-1]
        for i in range(len(parts)):
            url = self._url("/".join(parts[: i + 1]))
            self._request("MKCOL", url, ok=(200, 201, 204, 301, 405))  # 405 = existe deja

    def write(self, key: str, data: bytes, meta: dict | None = None) -> str | None:
        try:
            self._ensure_dirs(key)
            self._request("PUT", self._url(key), data=data)
        except FileNotFoundError as exc:
            log.error("WebDAV : destination introuvable a l'ecriture pour %s (HTTP 404)",
                      identifiant_journal(key, meta))
            raise StorageError("Partage WebDAV : destination introuvable sur le stockage") from exc

    def read(self, key: str) -> bytes:
        try:
            return self._request("GET", self._url(key), ok=(200,))
        except FileNotFoundError as exc:
            log.warning("WebDAV : document introuvable a la lecture pour %s", identifiant_journal(key))
            raise StorageError("Partage WebDAV : document introuvable sur le stockage") from exc

    def delete(self, key: str) -> None:
        try:
            self._request("DELETE", self._url(key), ok=(200, 202, 204))
        except FileNotFoundError:
            pass


# --- Acces aux backends ---

_instances: dict[tuple[str, str], object] = {}
_instances_lock = threading.Lock()


@contextmanager
def _attachments_env_overlay():
    """Recouvre temporairement KIKAN_<X> par KIKAN_ATTACHMENTS_<X> lors de l'instanciation du profil pieces jointes."""
    prefix = "KIKAN_ATTACHMENTS_"
    saved: dict[str, str | None] = {}
    try:
        for k, v in list(os.environ.items()):
            if k.startswith(prefix) and k not in ("KIKAN_ATTACHMENTS_BACKEND", "KIKAN_ATTACHMENTS_DIR"):
                target_key = "KIKAN_" + k[len(prefix):]
                saved[target_key] = os.environ.get(target_key)
                os.environ[target_key] = v
        yield
    finally:
        for k, old in saved.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old


def _instantiate_backend(name: str, profile: str):
    if name == "local":
        root = _env("KIKAN_ATTACHMENTS_DIR") if profile == "attachments" else ""
        return LocalBackend(root or LOCAL_ROOT)
    if name == "sharepoint":
        from .storage_sharepoint import SharePointBackend
        return SharePointBackend()
    if name == "docuware":
        from .storage_docuware import DocuWareBackend
        return DocuWareBackend()
    return {"smb": SmbBackend, "webdav": WebDavBackend}[name]()


def get_backend(name: str, profile: str = "default"):
    if name not in BACKENDS:
        log.error("Backend de stockage inconnu demande")
        raise StorageError("Backend de stockage inconnu")
    key = (profile, name)
    with _instances_lock:
        if key not in _instances:
            if profile == "attachments":
                with _attachments_env_overlay():
                    _instances[key] = _instantiate_backend(name, profile)
            else:
                _instances[key] = _instantiate_backend(name, profile)
        return _instances[key]


def describe_active() -> dict:
    """Reglages non secrets du moteur actif (site, bibliotheque, armoire...), pour la page Stockage."""
    try:
        backend = get_backend(active_name(), profile="default")
    except Exception as exc:  # noqa: BLE001
        return {"erreur": _motif_erreur(exc)}
    return backend.describe() if hasattr(backend, "describe") else {}


def active_name() -> str:
    if ACTIVE not in BACKENDS:
        log.error("KIKAN_STORAGE_BACKEND invalide")
        raise StorageError("Configuration du stockage invalide (KIKAN_STORAGE_BACKEND)")
    return ACTIVE


def attachments_active_name() -> str:
    raw = os.environ.get("KIKAN_ATTACHMENTS_BACKEND", ATTACHMENTS_BACKEND_RAW).strip().lower() or "inherit"
    if raw == "inherit":
        return ACTIVE if ACTIVE in ("local", "smb", "webdav") else "local"
    if raw not in BACKENDS:
        log.error("KIKAN_ATTACHMENTS_BACKEND invalide")
        raise StorageError("Configuration du stockage des pièces jointes invalide (KIKAN_ATTACHMENTS_BACKEND)")
    return raw


def describe_attachments() -> dict:
    """Reglages non secrets du moteur actif pour les pieces jointes."""
    try:
        backend = get_backend(attachments_active_name(), profile="attachments")
    except Exception as exc:  # noqa: BLE001
        return {"erreur": _motif_erreur(exc)}
    return backend.describe() if hasattr(backend, "describe") else {}


def archive_disk_free_bytes() -> int:
    """Espace libre en octets sur le volume local /archive."""
    try:
        os.makedirs(LOCAL_ROOT, exist_ok=True)
        return shutil.disk_usage(LOCAL_ROOT).free
    except OSError:
        return 0


# --- References ---

def make_reference(backend: str, key: str) -> str:
    return f"{backend}:{safe_key(key)}"


def parse_reference(ref: str) -> tuple[str, str]:
    """'smb:2026/x.pdf' -> ('smb', '2026/x.pdf'). Ancien format : chemin absolu local."""
    if not ref:
        raise StorageError("Aucune référence de document")
    head, sep, tail = ref.partition(":")
    if sep and head in BACKENDS:
        return head, safe_key(tail)
    if ref.startswith(LOCAL_ROOT.rstrip("/") + "/"):  # compatibilite avec les anciennes lignes
        return "local", safe_key(ref[len(LOCAL_ROOT.rstrip("/")) + 1:])
    raise StorageError("Référence de document non reconnue")


def target_for(key: str) -> str:
    """Moteur de destination d'une cle : le moteur actif, sauf les fichiers qui ne vont pas dans SharePoint ni DocuWare."""
    if ACTIVE in DOCUMENT_ONLY and key.startswith(LOCAL_ONLY_PREFIXES):
        return "local"
    return active_name()


def is_pending(ref: str | None) -> bool:
    """Document encore dans le tampon local alors qu'il devrait etre sur le moteur distant actif."""
    if not ref or ACTIVE == "local":
        return False
    try:
        backend, key = parse_reference(ref)
        return backend == "local" and target_for(key) != "local"
    except StorageError:
        return False


# --- API haut niveau ---

def _push_verified(backend_name: str, key: str, data: bytes, meta: dict | None = None, *, profile: str = "default") -> str:
    """Depose, relit et compare l'empreinte. Retourne la cle de stockage (celle du moteur : DocuWare y ajoute l'identifiant)."""
    remote = get_backend(backend_name, profile=profile)
    stored = remote.write(key, data, meta) or key
    if sha256_hex(remote.read(stored)) != sha256_hex(data):
        raise StorageError("Vérification du dépôt échouée (empreinte différente)")
    return stored


def store_attachment(key: str, data: bytes, meta: dict | None = None) -> str:
    """Enregistre une piece jointe via le profil dedie KIKAN_ATTACHMENTS_BACKEND (tampon durable local + SHA-256)."""
    safe_key(key)
    local = get_backend("local", profile="attachments")
    local.write(key, data)
    target = attachments_active_name()
    if target == "local":
        return make_reference("local", key)
    try:
        stored = _push_verified(target, key, data, meta, profile="attachments")
    except Exception as exc:  # noqa: BLE001
        from .audit import audit
        ident = identifiant_journal(key, meta)
        _journaliser_erreur_stockage("Depot PJ sur %s differe pour %s : %s", target, ident, _detail_journal(exc), exc=exc)
        audit("systeme", "pj_depot_differe", target=ident, detail=f"{target}: {_motif_audit(exc)}"[:500])
        return make_reference("local", key)
    local.delete(key)
    return make_reference(target, stored)


def read_attachment(reference: str) -> bytes:
    backend, key = parse_reference(reference)
    return get_backend(backend, profile="attachments").read(key)


def delete_attachment(reference: str) -> bool:
    try:
        backend, key = parse_reference(reference)
        get_backend(backend, profile="attachments").delete(key)
        return True
    except StorageError as exc:
        log.warning("Suppression de la piece jointe (%s) impossible : %s",
                    identifiant_journal(reference), _detail_journal(exc))
        return False


def is_attachment_pending(ref: str | None) -> bool:
    if not ref:
        return False
    target = attachments_active_name()
    if target == "local":
        return False
    try:
        backend, _ = parse_reference(ref)
        return backend == "local"
    except StorageError:
        return False


def mettre_en_quarantaine_attachment(reference: str) -> tuple[str, str]:
    """Deplace une piece jointe vers A_PURGER/ sur le profil pieces jointes."""
    return _deplacer(reference, lambda key: f"{QUARANTAINE}/{key}", profile="attachments")


def check_attachments() -> dict:
    """Teste ecriture, lecture et suppression sur le moteur actif des pieces jointes."""
    started = time.time()
    try:
        name = attachments_active_name()
        key = f"_kikan_test_pj/{uuid.uuid4().hex}.pdf"
        payload = _test_pdf(uuid.uuid4().hex)
        backend = get_backend(name, profile="attachments")
        stored = backend.write(key, payload, {"type": "TestPJ", "annee": "test"}) or key
        ok = backend.read(stored) == payload
        backend.delete(stored)
        return {"backend": name, "ok": ok, "latency_ms": int((time.time() - started) * 1000),
                "detail": "écriture, lecture et suppression réussies" if ok else "contenu relu différent"}
    except Exception as exc:  # noqa: BLE001
        return {"backend": ATTACHMENTS_BACKEND_RAW, "ok": False, "latency_ms": int((time.time() - started) * 1000), "detail": _motif_erreur(exc)}


def sync_pending_attachments(session, *, acteur: str | None = None) -> dict:
    """Depose sur le moteur PJ distant les pieces jointes restees dans le tampon local."""
    from .models import Attachment

    result = {"active": attachments_active_name(), "pending": 0, "synced": 0, "failed": 0, "errors": []}
    if result["active"] == "local":
        return result
    pieces = (Attachment.storage_ref, Attachment.sha256, lambda _session, _pj: {"type": "PieceJointe"})
    result["pending"], prets, result["errors"] = _preparer_redepot(
        session, is_attachment_pending, types=(pieces,), profile="attachments",
    )
    result["synced"] = _valider_redepots(session, prets, result["errors"], acteur=acteur, action="stockage_pj_sync")
    result["failed"] = len(result["errors"])
    return result


def store_document(key: str, data: bytes, meta: dict | None = None) -> str:
    """Enregistre un document (PDF scelle) et renvoie sa reference (jamais d'echec si le local fonctionne).

    `meta` : informations d'indexation facultatives (type, annee, entite, numero...) pour les moteurs qui indexent (DocuWare)."""
    safe_key(key)
    local = get_backend("local")
    local.write(key, data)  # tampon durable : si ceci echoue, la signature doit echouer
    target = target_for(key)
    if target == "local":
        return make_reference("local", key)
    try:
        stored = _push_verified(target, key, data, meta)
    except Exception as exc:  # noqa: BLE001
        from .audit import audit
        ident = identifiant_journal(key, meta)
        _journaliser_erreur_stockage("Depot sur %s differe pour %s : %s", target, ident, _detail_journal(exc), exc=exc)
        audit("systeme", "depot_differe", target=ident, detail=f"{target}: {_motif_audit(exc)}"[:500])
        return make_reference("local", key)
    local.delete(key)  # tampon purge uniquement apres depot verifie
    return make_reference(target, stored)


def read_document(reference: str) -> bytes:
    backend, key = parse_reference(reference)
    return get_backend(backend).read(key)


def delete_document(reference: str) -> bool:
    """Supprime un document ; False si la suppression a echoue (a reessayer plus tard)."""
    try:
        backend, key = parse_reference(reference)
        get_backend(backend).delete(key)
        return True
    except StorageError as exc:
        log.warning("Suppression du document (%s) impossible : %s",
                    identifiant_journal(reference), _detail_journal(exc))
        return False


def lister_documents(prefix: str) -> list[tuple[str, datetime]]:
    """Liste les documents stockes sous un prefixe (ex. 'chartes/') sur les moteurs qui supportent le listage.

    Inspecte le volume local (et le moteur cible s'il differe et fournit `list_prefix`). Retourne [(reference, mtime_utc)]."""
    safe_key(prefix.strip("/"))
    moteurs = ["local"]
    try:
        cible = target_for(prefix)
    except StorageError:
        cible = "local"
    if cible != "local":
        moteurs.append(cible)
    result: list[tuple[str, datetime]] = []
    for nom in moteurs:
        try:
            engine = get_backend(nom)
            lister = getattr(engine, "list_prefix", None)
            if not callable(lister):
                continue
            for key, mtime in lister(prefix):
                result.append((make_reference(nom, key), mtime))
        except StorageError as exc:
            prefixe_sur = prefix if prefix in LOCAL_ONLY_PREFIXES else identifiant_journal(prefix)
            log.warning("Listage du stockage (%s, %s) impossible : %s", nom, prefixe_sur, _detail_journal(exc))
    return result


def nettoyer_dossiers_vides(prefix: str) -> None:
    """Supprime les sous-dossiers locaux laisses vides sous un prefixe apres une purge."""
    try:
        get_backend("local").prune_empty_dirs(prefix)
    except StorageError as exc:
        prefixe_sur = prefix if prefix in LOCAL_ONLY_PREFIXES else identifiant_journal(prefix)
        log.warning("Nettoyage des dossiers vides (%s) impossible : %s", prefixe_sur, _detail_journal(exc))


QUARANTAINE = "A_PURGER"


def _deplacer(reference: str, cle_cible, *, profile: str = "default") -> tuple[str, str]:
    """Copie le document sous une autre cle du meme moteur, relit et compare l'empreinte, puis supprime l'original.

    Retourne (reference de la copie, empreinte SHA-256). Les moteurs SharePoint et DocuWare sont exclus : leur suppression releve de la GED."""
    backend, key = parse_reference(reference)
    if backend in DOCUMENT_ONLY:
        raise StorageError("Document de la GED : déplacement impossible")
    engine = get_backend(backend, profile=profile)
    data = engine.read(key)
    cible = cle_cible(key)
    engine.write(cible, data)
    digest = sha256_hex(data)
    if sha256_hex(engine.read(cible)) != digest:
        engine.delete(cible)
        raise StorageError("Vérification du déplacement échouée (empreinte différente)")
    engine.delete(key)
    return make_reference(backend, cible), digest


def mettre_en_quarantaine(reference: str) -> tuple[str, str]:
    """Deplace un PDF vers le dossier A_PURGER du meme moteur (reversible jusqu'a la suppression definitive)."""
    return _deplacer(reference, lambda key: f"{QUARANTAINE}/{key}")


def sortir_de_quarantaine(reference_quarantaine: str) -> tuple[str, str]:
    """Remet un PDF a son emplacement d'origine (retire le prefixe A_PURGER/)."""
    prefix = QUARANTAINE + "/"

    def origine(key: str) -> str:
        if not key.startswith(prefix):
            raise StorageError("Ce document n'est pas en quarantaine")
        return key[len(prefix):]

    return _deplacer(reference_quarantaine, origine)


def _test_pdf(token: str) -> bytes:
    import io
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, invariant=1)
    pdf.drawString(60, 760, "Kikan - test de dépôt (à supprimer) " + token)
    pdf.save()
    return buf.getvalue()


def meta_for(kind: str, year, numero=None, entite=None, user=None, when=None) -> dict:
    """Informations d'indexation d'un PDF scelle. Le moteur n'envoie que les champs que l'administrateur a associes."""
    meta = {"type": kind, "annee": str(year)}
    if numero is not None:
        meta["numero"] = str(numero)
    if entite is not None and getattr(entite, "nom", None):
        meta["entite"] = entite.nom
    if user is not None:
        if getattr(user, "matricule", None):
            meta["matricule"] = user.matricule
        meta["salarie"] = f"{user.prenom} {user.nom}".strip()
    if when is not None:
        meta["date"] = when.date().isoformat() if hasattr(when, "date") else str(when)
    return meta


def signature_meta(session, sig) -> dict:
    """Informations d'indexation reconstituees depuis la base (synchronisation, copie vers un autre moteur)."""
    from .models import Assignment, Entite, User

    try:
        _, key = parse_reference(sig.ged_reference or "")
    except StorageError:
        key = ""
    name = key.rsplit("/", 1)[-1]
    known = (sig.audit_json or {}).get("type")   # le type est dans le faisceau de preuves ; le nom de fichier ne sert que de repli
    kind = {"restitution": "Restitution", "echange": "Echange", "remise": "Remise"}.get(known) or ("Restitution" if name.startswith("restitution") else "Remise")
    year = key.split("/")[0] if "/" in key else ""
    user = None
    numero = None
    if kind != "Restitution":
        assignment = session.get(Assignment, sig.assignment_id)
        numero = sig.assignment_id
        user = session.get(User, assignment.user_id) if assignment else None
    entite = session.get(Entite, user.entite_id) if user and user.entite_id else None
    return meta_for(kind, year, numero, entite, user, sig.horodatage)


def revue_meta(session, revue) -> dict:
    """Memes informations d'indexation qu'a la cloture (revue_acces.cloturer)."""
    return meta_for("Revue des acces", revue.cloture_le.year, numero=revue.id, when=revue.cloture_le)


def documents_scelles() -> tuple:
    """Une ligne par type de PDF scelle suivi en base : reference, empreinte, informations d'indexation. La reprise du tampon,
    la copie vers le moteur actif et les compteurs de la page Stockage parcourent cette liste."""
    from .models import RevueAcces, Signature
    return (
        (Signature.ged_reference, Signature.empreinte_doc, signature_meta),
        (RevueAcces.rapport_ref, RevueAcces.rapport_empreinte, revue_meta),
    )


def check_active() -> dict:
    """Ecrit, relit et supprime un petit fichier de test sur le backend actif."""
    name = active_name()
    started = time.time()
    key = f"_kikan_test/{uuid.uuid4().hex}.pdf"
    payload = _test_pdf(uuid.uuid4().hex)   # un vrai PDF : certains moteurs (DocuWare) refusent un fichier qui n'en est pas un
    stored = key
    try:
        backend = get_backend(name)
        stored = backend.write(key, payload, {"type": "Test", "annee": "test"}) or key
        ok = backend.read(stored) == payload
        backend.delete(stored)
        return {"backend": name, "ok": ok, "latency_ms": int((time.time() - started) * 1000),
                "detail": "écriture, lecture et suppression réussies" if ok else "contenu relu différent"}
    except Exception as exc:  # noqa: BLE001
        return {"backend": name, "ok": False, "latency_ms": int((time.time() - started) * 1000), "detail": _motif_erreur(exc)}


def refs_charte_en_base(session, refs: list[str]) -> set[str] | None:
    """Relit dans une session neuve les references encore portees par une charte. None si la relecture echoue
    (les fichiers sont alors conserves ; purger_chartes_orphelines retirera les orphelins apres 24 h)."""
    cibles = [r for r in refs if r]
    if not cibles:
        return set()
    from sqlalchemy import or_
    from sqlmodel import Session, select
    from .models import Policy

    try:
        bind = session.get_bind()
        moteur = getattr(bind, "engine", None) or bind
        with Session(moteur) as neuve:
            rows = neuve.exec(
                select(Policy.fichier_ref, Policy.source_ref).where(
                    or_(Policy.fichier_ref.in_(cibles), Policy.source_ref.in_(cibles))
                )
            ).all()
    except Exception as exc:  # noqa: BLE001
        log.warning("Verification en base impossible avant nettoyage de charte (%s) : fichiers conserves",
                    type(exc).__name__)
        return None
    return {r for row in rows for r in row if r}


def ecarter_copie_inutile(session, ref_col, reference: str, copie: str, empreinte: str | None, profile: str) -> None:
    """Un document purge pendant sa reprise, ou le rapport d'une cloture de revue refusee (revue_acces.cloturer), ne doit pas rester
    sur le stockage. La copie est gardee si la base designe encore l'original (la prochaine reprise la remplacera), si une autre
    reprise l'a deposee sous la meme cle, ou si la purge la suit deja."""
    from sqlmodel import select
    from .audit import audit
    from .docname import jour_local
    from .models import PurgeDocument

    session.rollback()
    en_base = session.exec(select(ref_col).where(ref_col.in_((reference, copie)))).first()
    a_purger = session.exec(select(PurgeDocument.id).where(PurgeDocument.reference == copie,
                                                           PurgeDocument.statut != "quarantaine")).first()
    if en_base or a_purger:
        return
    cible = parse_reference(copie)[0]
    supprimer, type_doc = (delete_attachment, "piece_jointe") if profile == "attachments" else (delete_document, "pdf_scelle")
    if cible not in DOCUMENT_ONLY and supprimer(copie):
        audit("systeme", "rgpd_document_supprime", target=empreinte, detail=f"{cible} : copie sans reference en base")
        return
    # Suivie comme un PDF purge : la GED supprime elle-meme ses documents, ou le partage est en panne. Apres un depot en echec,
    # rien ne dit si le document est arrive : un suivi en trop vaut mieux qu'un PDF oublie.
    session.add(PurgeDocument(reference=copie, moteur=cible, type_doc=type_doc, empreinte=empreinte, echeance=jour_local(),
                              statut="ged_a_supprimer" if cible in DOCUMENT_ONLY else "a_deplacer"))
    session.commit()


def _preparer_redepot(session, concerne, simulation: bool = False, *, types: tuple | None = None,
                      profile: str = "default") -> tuple[int, list[dict], list[dict]]:
    """Phase 1 (sans verrou ni ecriture en base) : depose vers le moteur actif les documents dont la reference verifie
    `concerne`, relit et controle l'empreinte. Les tampons locaux ne sont jamais supprimes avant le commit (Phase 3).
    Renvoie (concernes, prets, erreurs)."""
    from sqlalchemy.orm.exc import ObjectDeletedError
    from sqlmodel import select

    concernes, prets, erreurs = 0, [], []
    for type_scelle in types or documents_scelles():
        ref_col, empreinte_col, indexation = type_scelle
        modele = ref_col.class_
        for doc in session.exec(select(modele).order_by(modele.id)).all():
            try:
                if hasattr(session, "expire") and hasattr(doc, "_sa_instance_state"):
                    session.expire(doc)
                document, reference = f"{modele.__tablename__}#{doc.id}", getattr(doc, ref_col.key)
            except ObjectDeletedError:   # purge pendant la reprise d'un document precedent
                continue
            if not concerne(reference):
                continue
            concernes += 1
            if simulation:
                continue
            doc_id, empreinte = doc.id, getattr(doc, empreinte_col.key)
            copie = None
            try:
                moteur, key = parse_reference(reference)
                data = get_backend(moteur, profile=profile).read(key)
                if empreinte and sha256_hex(data) != empreinte:
                    raise StorageError("Empreinte du document différente de celle enregistrée")
                cible = attachments_active_name() if profile == "attachments" else target_for(key)
                copie = make_reference(cible, key)
                copie = make_reference(cible, _push_verified(cible, key, data, indexation(session, doc), profile=profile))
            except Exception as exc:  # noqa: BLE001
                if copie is not None:
                    ecarter_copie_inutile(session, ref_col, reference, copie, empreinte, profile)
                else:
                    session.rollback()
                log.error("Reprise du depot impossible pour %s : %s", document, _detail_journal(exc))
                erreurs.append({"document": document, "detail": _motif_erreur(exc)[:200]})
                continue
            prets.append({
                "modele": modele, "ref_col": ref_col, "doc_id": doc_id, "document": document,
                "reference": reference, "copie": copie, "empreinte": empreinte,
                "moteur": moteur, "key": key, "profile": profile,
            })
    return concernes, prets, erreurs


def _valider_redepots(session, prets: list[dict], erreurs: list[dict], *,
                      acteur: str | None = None, action: str | None = None) -> int:
    """Phase 2 (transaction unique : mises a jour CAS des references + trace d'audit scellee + commit) puis
    Phase 3 (copies inutiles ecartees et suppression des tampons locaux, uniquement apres commit reussi).

    Journal occupe (`JournalOccupe`) : rollback complet, aucune reference modifiee, tampons locaux preserves, 503 propage."""
    if not prets:
        return 0
    from sqlalchemy import update
    from .audit import JournalOccupe, audit_scelle

    appliques: list[dict] = []
    inutiles: list[dict] = []
    try:
        for item in prets:
            change = session.exec(
                update(item["modele"])
                .where(item["modele"].id == item["doc_id"], item["ref_col"] == item["reference"])
                .values({item["ref_col"]: item["copie"]})
                .execution_options(synchronize_session=False)
            ).rowcount
            if change:
                appliques.append(item)
            else:
                inutiles.append(item)
        if appliques and acteur and action:
            audit_scelle(session, acteur, action, detail=f"{len(appliques)} deplace(s), {len(erreurs)} echec(s)")
        session.commit()
    except JournalOccupe:
        session.rollback()
        for item in prets:
            ecarter_copie_inutile(session, item["ref_col"], item["reference"], item["copie"], item["empreinte"], item["profile"])
        raise
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        for item in prets:
            ecarter_copie_inutile(session, item["ref_col"], item["reference"], item["copie"], item["empreinte"], item["profile"])
            log.error("Reprise du depot impossible pour %s : %s", item["document"], _detail_journal(exc))
            erreurs.append({"document": item["document"], "detail": _motif_erreur(exc)[:200]})
        return 0

    for item in inutiles:
        ecarter_copie_inutile(session, item["ref_col"], item["reference"], item["copie"], item["empreinte"], item["profile"])
    for item in appliques:
        if item["moteur"] == "local":
            try:
                get_backend("local", profile=item["profile"]).delete(item["key"])
            except Exception as exc:  # noqa: BLE001
                log.error("Reprise du depot impossible pour %s : %s", item["document"], _detail_journal(exc))
                erreurs.append({"document": item["document"], "detail": _motif_erreur(exc)[:200]})
    return len(appliques)


def _redeposer_tous(session, concerne, simulation: bool = False, *, types: tuple | None = None,
                    profile: str = "default") -> tuple[int, int, list[dict]]:
    """Redepose les documents (par defaut les PDF scelles) dont la reference verifie `concerne`.
    Renvoie (concernes, deposes, erreurs)."""
    concernes, prets, erreurs = _preparer_redepot(session, concerne, simulation=simulation, types=types, profile=profile)
    deposes = _valider_redepots(session, prets, erreurs)
    return concernes, deposes, erreurs


def _sur_ancien_moteur(ref: str | None) -> bool:
    """Document range sur un moteur distant qui n'est plus l'actif (le tampon local est repris par sync_pending)."""
    try:
        return parse_reference(ref)[0] not in ("local", ACTIVE)
    except StorageError:
        return False


def migrate_to_active(session, dry_run: bool = True) -> dict:
    """Copie vers le moteur actif les documents rangés sur un AUTRE moteur distant (SMB, WebDAV...). Rien n'est supprime
    de l'ancien emplacement ; chaque copie est relue et comparee a l'empreinte enregistree avant que la reference change."""
    result = {"active": ACTIVE, "a_copier": 0, "copies": 0, "echecs": 0, "erreurs": [], "simulation": dry_run}
    if ACTIVE == "local":
        result["erreurs"].append({"detail": "Choisissez d'abord un moteur distant (KIKAN_STORAGE_BACKEND)"})
        return result
    result["a_copier"], result["copies"], result["erreurs"] = _redeposer_tous(session, _sur_ancien_moteur, simulation=dry_run)
    result["echecs"] = len(result["erreurs"])
    return result


def sync_pending(session, *, acteur: str | None = None) -> dict:
    """Depose sur le partage distant les documents (et pieces jointes si profil PJ distant) restes dans le tampon local."""
    from .models import Attachment

    result = {"active": ACTIVE, "pending": 0, "synced": 0, "failed": 0, "errors": []}
    if ACTIVE == "local":
        return result
    pending, prets, errors = _preparer_redepot(session, is_pending)
    if attachments_active_name() != "local":
        pieces = (Attachment.storage_ref, Attachment.sha256, lambda _session, _pj: {"type": "PieceJointe"})
        pj_pending, pj_prets, pj_errors = _preparer_redepot(
            session, is_attachment_pending, types=(pieces,), profile="attachments",
        )
        pending += pj_pending
        prets.extend(pj_prets)
        errors.extend(pj_errors)
    result["pending"] = pending
    result["errors"] = errors
    result["synced"] = _valider_redepots(session, prets, result["errors"], acteur=acteur, action="stockage_sync")
    result["failed"] = len(result["errors"])
    return result
