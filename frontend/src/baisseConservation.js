/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

// Boucle commune d'enregistrement avec controle serveur 409 de baisse concurrente de conservation
// (RGPD VM disparues, RGPD demandes de poste, veille CERT-FR, source EDR).

const MAX_REPRISES_CONSERVATION = 5;

export function estErreurBaisseConservation(ex) {
  if (!ex || ex.status !== 409) return false;
  try { return JSON.parse(ex.message).code === "baisse_conservation_confirmation_requise"; } catch { return false; }
}

// Met a jour les champs non saisis avec les valeurs fraiches du serveur tout en preservant la saisie en cours.
export function fusionnerServeurEtSaisie(enregistre, saisie, frais) {
  const res = { ...frais };
  for (const cle of Object.keys(saisie || {})) {
    const avant = enregistre?.[cle];
    const courant = saisie[cle];
    const modifie = Array.isArray(courant) || Array.isArray(avant)
      ? JSON.stringify(courant) !== JSON.stringify(avant)
      : courant !== avant;
    if (modifie) res[cle] = courant;
  }
  return res;
}

// Verrou synchrone contre les doubles clics avant le rerendu React.
export async function avecVerrouSynchrone(verrou, action) {
  if (verrou.current) return { execute: false, resultat: undefined };
  verrou.current = true;
  try {
    const resultat = await action();
    return { execute: true, resultat };
  } finally {
    verrou.current = false;
  }
}

function estBaisseNumerique(avant, apres) {
  return Number.isFinite(avant) && Number.isFinite(apres) && apres < avant;
}

// Relit, fait confirmer (en une seule fenetre si plusieurs durees baissent), envoie et reprend sur 409.
export async function enregistrerAvecBaisseConservation({
  corps,
  cle,
  cleActuelle,
  enregistreValeur,
  min = null,
  max = null,
  estValide = null,
  estBaisse = null,
  actif = null,
  messageBaisse,
  champs = null,
  enregistre = null,
  relireAvantEnvoi = false,
  lireServeur,
  confirmerBaisse,
  envoyer,
}) {
  if (!corps || Object.keys(corps).length === 0) {
    return { enregistre: false, annule: false, sansChangement: true, maj: null, corps: corps || {} };
  }
  const liste = (champs || [{
    cle,
    cleActuelle: cleActuelle || `${cle}_actuelle`,
    enregistreValeur,
    min,
    max,
    estValide,
    estBaisse,
    actif,
    messageBaisse,
  }]).map((c) => ({
    ...c,
    cleActuelle: c.cleActuelle || `${c.cle}_actuelle`,
    declencheurs: c.declencheurs || [c.cle],
    estBaisse: c.estBaisse || estBaisseNumerique,
  }));

  const presents = liste.filter((c) => c.declencheurs.some((k) => k in corps));
  if (presents.length === 0) {
    const maj = await envoyer(corps);
    return { enregistre: true, annule: false, sansChangement: false, maj, corps };
  }

  const refsLocales = Object.fromEntries(presents.map((c) => [c.cle, Number(c.enregistreValeur)]));
  let refEtat = enregistre;
  let envoi = { ...corps };
  let forcerConfirmation = Boolean(relireAvantEnvoi) || presents.some((c) => {
    if (c.evaluer) {
      const ev = c.evaluer({ corps, etat: refEtat, enregistre: refEtat });
      return Boolean(ev.dansBornes && ev.baisse);
    }
    const cible = Number(corps[c.cle]);
    const dansBornes = c.estValide
      ? c.estValide(cible)
      : Number.isFinite(cible) && (c.min == null || cible >= c.min) && (c.max == null || cible <= c.max);
    if (!dansBornes) return false;
    const estActifLocal = c.actif ? c.actif({ corps, frais: refEtat }) : true;
    return estActifLocal && c.estBaisse(refsLocales[c.cle], cible);
  });

  for (let essai = 0; essai < MAX_REPRISES_CONSERVATION; essai += 1) {
    if (forcerConfirmation) {
      const frais = await lireServeur();
      const baisses = [];
      for (const c of presents) {
        if (c.evaluer) {
          const ev = c.evaluer({ corps, etat: frais, enregistre: refEtat });
          if (ev.baisse) {
            const message = c.messageBaisse({
              avant: ev.avant,
              apres: ev.apres,
              frais,
              changeEntreTemps: ev.changeEntreTemps,
            });
            baisses.push({
              cle: c.cle,
              cleActuelle: c.cleActuelle,
              avant: ev.avant,
              apres: ev.apres,
              changeEntreTemps: ev.changeEntreTemps,
              message,
              champsConfirmation: ev.champsConfirmation || { [c.cleActuelle]: ev.avant },
            });
          }
          continue;
        }
        const cible = Number(corps[c.cle]);
        const avant = Number(frais?.[c.cle]);
        const estActif = c.actif ? c.actif({ corps, frais }) : true;
        if (estActif && c.estBaisse(avant, cible)) {
          const changeEntreTemps = avant !== refsLocales[c.cle];
          const message = c.messageBaisse({ avant, apres: cible, frais, changeEntreTemps });
          baisses.push({
            cle: c.cle,
            cleActuelle: c.cleActuelle,
            avant,
            apres: cible,
            changeEntreTemps,
            message,
            champsConfirmation: { [c.cleActuelle]: avant },
          });
        }
      }
      if (baisses.length > 0) {
        const message = baisses.map((b) => b.message).join("\n");
        const premiere = baisses[0];
        const ok = await confirmerBaisse({
          avant: premiere.avant,
          apres: premiere.apres,
          changeEntreTemps: baisses.some((b) => b.changeEntreTemps),
          message,
          baisses,
        });
        if (!ok) {
          return { enregistre: false, annule: true, sansChangement: false, maj: frais, corps };
        }
        envoi = { ...corps };
        for (const b of baisses) {
          Object.assign(envoi, b.champsConfirmation);
          if (b.cle in refsLocales) refsLocales[b.cle] = b.avant;
        }
        refEtat = frais;
      } else {
        envoi = { ...corps };
      }
      forcerConfirmation = false;
    }
    try {
      const maj = await envoyer(envoi);
      return { enregistre: true, annule: false, sansChangement: false, maj, corps };
    } catch (ex) {
      if (!estErreurBaisseConservation(ex) || essai + 1 >= MAX_REPRISES_CONSERVATION) throw ex;
      forcerConfirmation = true;
    }
  }
  return { enregistre: false, annule: false, sansChangement: false, maj: null, corps };
}
