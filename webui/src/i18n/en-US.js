// American English (en-US). Derived from the base `en` dictionary, overriding the
// few spellings that differ from British English (favorite, color, grayscale).
import { en } from './en'

export const enUS = {
  ...en,
  // Override only the spellings where US differs from the `en` base: favourite→favorite.
  // (The base happens to use American "color"/"grayscale"; en-GB.js overrides those.)
  'Zu Favoriten': 'Add to favorites',
  'Aus Favoriten entfernen': 'Remove from favorites',
  'Favorit hinzufügen': 'Add favorite',
  'Lizenz & Quelltext': 'License & source code',
  'Freie Software unter AGPL-3.0-or-later; Lizenzen der Bestandteile: THIRD_PARTY_NOTICES.md':
    'Free software under AGPL-3.0-or-later; licenses of the components: THIRD_PARTY_NOTICES.md',
}
