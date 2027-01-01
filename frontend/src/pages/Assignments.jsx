/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, downloadFile, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import SelectionMateriel from "../components/SelectionMateriel.jsx";
import { Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { champsCharte, documentRemise, libelleBesoin, libelleCharte, peutSigner, salariePreselectionne } from "../cycle.js";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import { cleDevenirPreparation } from "../preparationsUi.js";
import { paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Colonnes triables (salarie et remise sont calculees plus bas). Sans tri choisi : la remise la plus recente d'abord.
const COLONNES = [
  ["id", "materiel.remises.col_num"],
  ["salarie", "materiel.remises.col_salarie"],
  ["statut", "materiel.remises.col_statut"],
  ["remise", "materiel.remises.col_remise"],
];

// Remises de materiel : creation dans une feuille (informatique), liste des affectations avec signature et PDF scelle.
// Le lien ?user= (page Besoins, prochaine action d'un parcours) ouvre la feuille, le salarie deja choisi.
export default function Assignments() {
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { tri, sens, taille, page, changerTri, choisirTri, inverserSens, changerTaille, changerPage } = useTableau(params, setParams, COLONNES);
  const { user } = useAuth();
  const writable = canWrite(user.role, "remises");
  const [users, setUsers] = useState([]);
  const [stock, setStock] = useState([]);
  const [items, setItems] = useState(null);
  const [preparations, setPreparations] = useState([]);
  const [confirmAnnulerId, setConfirmAnnulerId] = useState(null);
  const [policies, setPolicies] = useState([]);
  const [charte, setCharte] = useState("auto");
  const [applicable, setApplicable] = useState(null);
  const [userId, setUserId] = useState("");
  const [besoins, setBesoins] = useState([]);
  const [besoinIds, setBesoinIds] = useState([]);
  const [picked, setPicked] = useState([]);
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const titreListe = useRef(null);

  const load = async () => {
    const [u, s, a, p, preps] = await Promise.all([
      api.get("/users"),
      api.get("/assets?statut=stock"),
      api.get("/assignments"),
      api.get("/policies"),
      writable ? api.get("/assignments/preparations") : Promise.resolve([]),
    ]);
    setUsers(u); setStock(s); setItems(a); setPolicies(p.filter((x) => x.statut === "active")); setPreparations(preps);
  };
  useEffect(() => { load().catch((e) => { setErr(errorText(e)); setItems((x) => x ?? []); }); }, []);

  const ouvrir = (id = "", initialPicked = []) => {
    setUserId(id); setPicked(initialPicked); setCharte("auto"); setErrFeuille(null); setFeuilleOuverte(true);
  };
  const fermer = () => { setFeuilleOuverte(false); setErrFeuille(null); };

  // ?user= est lu une fois les salaries charges, et une seule fois par valeur : recharger la liste apres une creation ne
  // rouvre pas la feuille. Un identifiant invalide ou hors de la portee de l'appelant est ignore sans message.
  const userParam = params.get("user");
  const paramLu = useRef(null);
  useEffect(() => {
    if (!writable || items === null || !userParam || paramLu.current === userParam) return;
    paramLu.current = userParam;
    const id = salariePreselectionne(userParam, users);
    if (id) ouvrir(id);
  }, [userParam, writable, items, users]);

  // Preremplissage depuis Changements EDR (state de navigation, aucune donnee personnelle dans l'URL, C23).
  const prefillLu = useRef(false);
  useEffect(() => {
    const pre = location.state?.prefillRemise;
    if (!writable || items === null || !pre || prefillLu.current) return;
    prefillLu.current = true;
    const id = salariePreselectionne(String(pre.userId || ""), users);
    const aid = Number(pre.assetId);
    const initPicked = Number.isInteger(aid) && stock.some((s) => s.id === aid) ? [aid] : [];
    if (id) ouvrir(id, initPicked);
  }, [location.state, writable, items, users, stock]);

  const userName = (id) => {
    const u = users.find((x) => x.id === id);
    return u ? `${u.prenom} ${u.nom}` : t("materiel.remises.salarie_id", { id });
  };

  // Date de signature, a defaut date de remise ; "recent" y ajoute l'identifiant pour departager comme avant (plus recent d'abord).
  const lignes = useMemo(() => (items || []).map((a) => {
    const remise = a.date_signature || a.date_remise || "";
    return { ...a, salarie: userName(a.user_id), remise, recent: `${remise}#${String(a.id).padStart(9, "0")}` };
  }), [items, users]);
  const triees = useMemo(() => (tri ? trier(lignes, tri, sens) : trier(lignes, "recent", "desc")), [lignes, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);

  // Charte qui sera jointe d'office pour le salarie choisi (entite, entites parentes, puis charte globale).
  useEffect(() => {
    const u = users.find((x) => String(x.id) === String(userId));
    if (!u) { setApplicable(null); return; }
    api.get("/policies/applicable" + (u.entite_id ? `?entite_id=${u.entite_id}` : ""))
      .then(setApplicable).catch(() => setApplicable(null));
  }, [userId, users, policies]);

  // Besoins ouverts du salarie choisi : proposes d'office, soldes par cette remise.
  useEffect(() => {
    if (!userId) { setBesoins([]); setBesoinIds([]); return; }
    api.get(`/besoins/ouverts/${userId}`).then((b) => { setBesoins(b); setBesoinIds(b.map((x) => x.id)); })
      .catch(() => { setBesoins([]); setBesoinIds([]); });
  }, [userId]);

  const toggle = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const basculerBesoin = (id) => setBesoinIds((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));

  const create = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    if (!userId || picked.length === 0) { setErrFeuille(t("materiel.remises.erreur_selection")); setChampErr(null); return; }
    setEnvoi(true);
    try {
      await api.post("/assignments", {
        user_id: Number(userId), asset_ids: picked, cree_par: "informatique", besoin_ids: besoinIds, ...champsCharte(charte),
      });
      setMsg(besoinIds.length ? tn("materiel.remises.creee_besoins", besoinIds.length) : t("materiel.remises.creee"));
      fermer();
      await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const colonnes = [
    { cle: "id", titre: t("materiel.remises.col_num"), triable: true, rendu: (a) => <span className="k-id">{a.id}</span> },
    { cle: "salarie", titre: t("materiel.remises.col_salarie"), triable: true },
    {
      cle: "statut", titre: t("materiel.remises.col_statut"), triable: true, rendu: (a) => (
        <>
          <span className="k-badges">
            <BadgeStatut domaine="remise" code={a.statut} />
            {a.type === "echange" && <BadgeStatut ton="info">{t("materiel.remises.badge_echange")}</BadgeStatut>}
          </span>
          {a.type === "echange" && a.restitues.length > 0 && (
            <div className="muted">
              {t("materiel.remises.restitue_prefixe")}{a.restitues.map((r, i) => (
                <span key={r.id}>{i > 0 && ", "}{r.type ? `${r.type} ` : ""}<span className="k-id">{r.identifiant_interne || r.id}</span></span>
              ))}
            </div>
          )}
        </>
      ),
    },
    {
      cle: "remise", titre: t("materiel.remises.col_remise"), triable: true, rendu: (a) => (a.date_signature
        ? <span className="chiffres">{formaterDateHeure(a.date_signature)}</span>
        : <span className="k-badges"><BadgeStatut ton="attention">{t("materiel.remises.non_signee")}</BadgeStatut><span className="muted chiffres">{formaterDateHeure(a.date_remise)}</span></span>),
    },
    {
      cle: "actions", titre: t("materiel.remises.col_document"), classe: "k-actions", rendu: (a) => {
        const doc = documentRemise(a);
        return (
          <div className="k-rangee">
            {peutSigner(a, writable) && <Bouton petit aria-label={t("materiel.remises.signer_aria", { id: a.id })} onClick={() => navigate(`/signer/remise/${a.id}`)}>{t("materiel.remises.signer")}</Bouton>}
            <Bouton petit aria-label={t("materiel.remises.pdf_scelle_aria", { id: a.id })} onClick={() => downloadFile(doc.chemin, doc.fichier).catch((e) => setErr(errorText(e)))}>{t("materiel.remises.pdf_scelle")}</Bouton>
          </div>
        );
      },
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("materiel.remises.titre")}</h1>
        {writable && <Bouton variante="principal" onClick={() => ouvrir()}>{t("materiel.remises.nouvelle_btn")}</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      {writable && preparations.length > 0 && (
        <section className="card" aria-labelledby="titre-preparations">
          <div className="k-entete-liste">
            <h2 id="titre-preparations">{t("materiel.remises.preparations_titre")}</h2>
            <BadgeStatut ton="info">{preparations.length}</BadgeStatut>
          </div>
          {confirmAnnulerId !== null && (
            <div className="k-pile" role="dialog" aria-label={t("materiel.remises.preparations_confirm_titre")}>
              <strong>{t("materiel.remises.preparations_confirm_titre")}</strong>
              <p className="muted">{t("materiel.remises.preparations_confirm_texte")}</p>
              <div className="k-rangee">
                <Bouton
                  variante="danger"
                  petit
                  onClick={async () => {
                    try {
                      await api.post(`/assignments/preparations/${confirmAnnulerId}/annuler`);
                      setConfirmAnnulerId(null);
                      setMsg(t("materiel.remises.preparations_annulee_msg"));
                      await load();
                    } catch (ex) {
                      setErr(errorText(ex));
                    }
                  }}
                >
                  {t("materiel.remises.preparations_confirm_oui")}
                </Bouton>
                <Bouton petit onClick={() => setConfirmAnnulerId(null)}>{t("materiel.remises.preparations_confirm_non")}</Bouton>
              </div>
            </div>
          )}
          <Tableau
            legende={t("materiel.remises.preparations_titre")}
            legendeMasquee
            empilable
            lignes={preparations}
            colonnes={[
              { cle: "id", titre: t("materiel.remises.col_num"), rendu: (p) => <span className="k-id">{p.id}</span> },
              {
                cle: "type", titre: t("materiel.remises.col_type"), rendu: (p) => (
                  <BadgeStatut ton={p.type === "echange" ? "info" : "neutre"}>
                    {p.type === "echange" ? t("materiel.remises.preparations_type_echange") : t("materiel.remises.preparations_type_restitution")}
                  </BadgeStatut>
                ),
              },
              {
                cle: "salarie", titre: t("materiel.remises.col_salarie"),
                rendu: (p) => <>{p.salarie} {p.matricule ? <span className="k-id muted">({p.matricule})</span> : null}</>,
              },
              {
                cle: "materiel", titre: t("materiel.remises.col_materiel"), rendu: (p) => (
                  <>
                    {p.nouveaux?.map((a) => <div key={`n-${a.id}`}>+ <span className="k-id">{a.identifiant_interne || a.numero_serie || a.id}</span></div>)}
                    {p.anciens?.map((a) => <div key={`a-${a.id}`} className="muted">- <span className="k-id">{a.identifiant_interne || a.numero_serie || a.id}</span> ({t(cleDevenirPreparation(a.destination))})</div>)}
                  </>
                ),
              },
              {
                cle: "statut", titre: t("materiel.remises.col_statut"), rendu: (p) => {
                  const expiree = p.statut === "expiree";
                  const heuresRest = Math.max(0, Math.ceil((new Date(`${p.expire_le}Z`).getTime() - Date.now()) / 3600000));
                  return expiree
                    ? <BadgeStatut ton="danger">{t("materiel.remises.preparations_expiree")}</BadgeStatut>
                    : <BadgeStatut ton="attention">{t("materiel.remises.preparations_heures_restantes", { n: heuresRest })}</BadgeStatut>;
                },
              },
              {
                cle: "actions", titre: t("materiel.remises.col_document"), classe: "k-actions", rendu: (p) => {
                  const expiree = p.statut === "expiree";
                  const cibleSign = p.type === "echange" ? `/renouveler?preparation=${p.id}` : `/signer/preparation-restitution/${p.id}`;
                  return (
                    <div className="k-rangee">
                      <Bouton variante="principal" petit disabled={expiree} onClick={() => navigate(cibleSign)}>
                        {t("materiel.remises.signer")}
                      </Bouton>
                      <Bouton petit onClick={() => setConfirmAnnulerId(p.id)}>
                        {expiree ? t("materiel.remises.preparations_retirer") : t("materiel.remises.preparations_annuler")}
                      </Bouton>
                    </div>
                  );
                },
              },
            ]}
          />
        </section>
      )}

      <section className="card" aria-labelledby="titre-affectations">
        <div className="k-entete-liste">
          <h2 id="titre-affectations" ref={titreListe} tabIndex={-1}>{t("materiel.remises.section")}</h2>
          {items && <p className="muted">{tn("materiel.nb.affectation", items.length)}</p>}
        </div>
        {items === null ? <Loading label={t("materiel.remises.chargement")} /> : (
          <>
            {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
            {lignes.length > 0 && (
              <div className="k-tri-mobile">
                <Champ libelle={t("materiel.tri.libelle")} element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                  <option value="">{t("materiel.remises.tri_defaut")}</option>
                  {COLONNES.map(([cle, cleLibelle]) => <option key={cle} value={cle}>{t(cleLibelle)}</option>)}
                </Champ>
                {tri && (
                  <Bouton onClick={inverserSens} aria-label={sens === "asc" ? t("materiel.tri.croissant_aria") : t("materiel.tri.decroissant_aria")}>
                    <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? t("materiel.tri.croissant") : t("materiel.tri.decroissant")}
                  </Bouton>
                )}
              </div>
            )}
            <Tableau legende={t("materiel.remises.legende")} legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                     tri={{ tri, sens, onTri: changerTri }} vide={t("materiel.remises.vide")} />
            {lignes.length > 0 && (
              <Pagination pag={pag} taille={taille} objet={t("materiel.pagination.affectation.one")}
                          objetPluriel={t("materiel.pagination.affectation.other")} onTaille={changerTaille} onPage={changerPage} />
            )}
          </>
        )}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre={t("materiel.remises.feuille_titre")}>
          <form className="k-formulaire" onSubmit={create}>
            <Champ libelle={t("materiel.remises.col_salarie")} element="select" value={userId} onChange={(e) => setUserId(e.target.value)} required>
              <option value="">{t("materiel.remises.choisir_salarie")}</option>
              {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
            </Champ>
            <Champ libelle={t("materiel.remises.charte_jointe")} element="select" value={charte} onChange={(e) => setCharte(e.target.value)}
                   aide={charte === "auto" && userId
                     ? (applicable ? t("materiel.remises.charte_auto_aide", { charte: libelleCharte(applicable) }) : t("materiel.remises.charte_aucune_applicable"))
                     : undefined}>
              <option value="auto">{t("materiel.remises.charte_auto")}</option>
              <option value="none">{t("materiel.remises.charte_aucune")}</option>
              {policies.map((p) => <option key={p.id} value={p.id}>{libelleCharte(p)}</option>)}
            </Champ>
            {besoins.length > 0 && (
              <fieldset className="k-groupe-cases">
                <legend>{t("materiel.remises.besoins_titre")}</legend>
                <p className="k-aide">{t("materiel.remises.besoins_aide")}</p>
                {besoins.map((b) => (
                  <label key={b.id} className="k-case">
                    <input type="checkbox" checked={besoinIds.includes(b.id)} onChange={() => basculerBesoin(b.id)} />
                    <span>{libelleBesoin(b)}</span>
                  </label>
                ))}
              </fieldset>
            )}
            <fieldset className="k-groupe-cases">
              <legend>{t("materiel.remises.stock_titre")}</legend>
              <SelectionMateriel items={stock} choisis={picked} onBasculer={toggle} onVider={() => setPicked([])} />
            </fieldset>
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer}>{t("commun.annuler")}</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{t("materiel.remises.creer_btn")}</Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
