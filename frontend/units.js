// Lengths in the units the site's settings chose (bm_units, as index.html keeps them; or ?units= from the apps, on
// this page or the one framing it), else as where the visitor is has them: for the pages index.html frames. Kept the
// same as index.html's own (which has them inline, as the apps keep a copy of that page to work offline).
const IMPERIAL_TZ = /^(America\/(New_York|Chicago|Denver|Los_Angeles|Phoenix|Anchorage|Juneau|Sitka|Metlakatla|Yakutat|Nome|Adak|Boise|Detroit|Menominee|Indiana\/.+|Kentucky\/.+|North_Dakota\/.+)|Pacific\/Honolulu|US\/.+|Africa\/Monrovia|Asia\/(Yangon|Rangoon))$/;
export function localImperial(){
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (tz && tz !== 'UTC' && tz !== 'Etc/UTC') return IMPERIAL_TZ.test(tz);
  } catch {}
  const region = (navigator.languages?.[0] || navigator.language || '').split(/[-_]/)[1]?.toUpperCase();
  return ['US', 'LR', 'MM'].includes(region);
}
const APP_UNITS = new URLSearchParams(location.search).get('units') || (() => { try { return new URLSearchParams(parent.location.search).get('units'); } catch { return null; } })();
export function imperial(){
  if (APP_UNITS) return APP_UNITS === 'imperial';
  let choice = 'local'; try { choice = localStorage.getItem('bm_units') || 'local'; } catch {}
  return choice === 'local' ? localImperial() : choice === 'imperial';
}
export const FT = 0.3048, INCH = 0.0254;
// a length (metres) in the chosen units: a distance in km or miles past a kilometre or 1,000 ft, under a metre
// or a foot in cm or inches. dp: decimals for metres or feet.
export function fmtLen(m, dp = 0){
  if (m == null || !isFinite(m)) return '';
  const a = Math.abs(m), r = (x, d) => (+x.toFixed(d)).toLocaleString('en');
  if (imperial()) {
    const ft = m / FT;
    return a >= 1000 * FT ? `${r(m / 1609.344, a >= 16093 ? 0 : 1)} mi` : a >= FT ? `${r(ft, dp)} ft` : `${r(m / INCH, a < .01 ? 2 : a < .1 ? 1 : 0)} in`;
  }
  return a >= 1000 ? `${r(m / 1000, 1)} km` : a >= 1 ? `${r(m, dp)} m` : a >= .01 ? `${r(m * 100, a < .1 ? 1 : 0)} cm` : `${r(m * 1000, 1)} mm`;
}
// a person's height (cm): 175 cm, or 5′9″
export function fmtHeight(cm){
  if (!imperial()) return `${Math.round(cm)} cm`;
  const i = Math.round(cm / 2.54);
  return `${Math.floor(i / 12)}′${i % 12}″`;
}
// how much longer a wingspan is than its height (cm): +5 cm, or +2″
export function fmtApe(cm){
  const v = imperial() ? Math.round(cm / 2.54) : Math.round(cm);
  return `${v > 0 ? '+' : v < 0 ? '−' : '±'}${Math.abs(v)}${imperial() ? '″' : ' cm'}`;
}
// an area (square metres): 12 m², or 129 ft²
export const fmtArea = m2 => imperial() ? `${Math.round(m2 * 10.7639).toLocaleString('en')} ft²` : `${Math.round(m2).toLocaleString('en')} m²`;
// what the server wrote with lengths in it, in the chosen units; but a hold's size in mm stays in mm ("edge, 24 mm
// deep"), as climbers everywhere give an edge's depth (holdMm())
export const unitsIn = text => imperial() ? String(text ?? '').replace(/(\d+(?:\.\d+)?) ?(cm|m)\b/g, (_, n, u) => fmtLen(n * { cm: .01, m: 1 }[u], 1)) : text;
// a hold's depth (metres), always in mm whatever the units: climbers' own convention, in the US too
export const holdMm = m => `${Math.round(m * 1000)} mm`;
