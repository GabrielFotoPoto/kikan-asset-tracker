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

// Relit, fait confirmer, envoie et reprend sur 409 (baisse concurrente sous verrou).
export async function enregistrerAvecBaisseConservation({
  corps,
  cle,
  cleActuelle = `${cle}_actuelle`,
  enregistreValeur,
  min = null,
  max = null,
  relireAvantEnvoi = false,
  lireServeur,
  messageBaisse,
  confirmerBaisse,
  envoyer,
}) {
  if (!corps || Object.keys(corps).length === 0) {
    return { enregistre: false, annule: false, sansChangement: true, maj: null, corps: corps || {} };
  }
  if (!(cle in corps)) {
    const maj = await envoyer(corps);
    return { enregistre: true, annule: false, sansChangement: false, maj, corps };
  }

  const cible = Number(corps[cle]);
  const dansBornes = Number.isFinite(cible) && (min == null || cible >= min) && (max == null || cible <= max);
  let envoi = { ...corps };
  let refLocale = Number(enregistreValeur);
  let forcerConfirmation = Boolean(relireAvantEnvoi) || (dansBornes && Number.isFinite(refLocale) && cible < refLocale);

  for (let essai = 0; essai < MAX_REPRISES_CONSERVATION; essai += 1) {
    if (forcerConfirmation) {
      const frais = await lireServeur();
      const avant = Number(frais?.[cle]);
      if (Number.isFinite(avant) && cible < avant) {
        const changeEntreTemps = avant !== refLocale;
        const message = messageBaisse({ avant, apres: cible, frais, changeEntreTemps });
        const ok = await confirmerBaisse({ avant, apres: cible, changeEntreTemps, message });
        if (!ok) {
          return { enregistre: false, annule: true, sansChangement: false, maj: frais, corps };
        }
        envoi = { ...corps, [cleActuelle]: avant };
        refLocale = avant;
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
