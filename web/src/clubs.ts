export type Name = [id: string, name: string, club: string | null, nicknames?: string[]]

// Checked against Wikipedia's 2026/27 home kits. Body, sleeves, striped. A club that is missing gets the plain slate kit.
export const KITS: Record<string, [string, string, boolean?]> = {
  'AFC Bournemouth': ['#c8102e', '#14181a', true], Arsenal: ['#d8101f', '#fff'], 'Aston Villa': ['#74163a', '#9cc7ea'],
  Brentford: ['#cf1020', '#fff', true], 'Brighton & Hove Albion': ['#0a54b0', '#fff', true], Burnley: ['#6c1d45', '#99d6ea'], Chelsea: ['#1a3fa8', '#1a3fa8'],
  'Coventry City': ['#6cb4ee', '#6cb4ee'], 'Crystal Palace': ['#1b458f', '#c4122e', true], Everton: ['#13419b', '#13419b'], Fulham: ['#fff', '#1c1c1c'],
  'Hull City': ['#f5971d', '#1c1c1c', true], 'Ipswich Town': ['#1f4fa3', '#fff'], 'Leeds United': ['#fff', '#1d428a'], Liverpool: ['#b80f22', '#b80f22'],
  'Manchester City': ['#79b8e6', '#79b8e6'], 'Manchester United': ['#c8102e', '#c8102e'], 'Newcastle United': ['#1c1c1c', '#fff', true],
  'Nottingham Forest': ['#c8102e', '#c8102e'], Sunderland: ['#d71920', '#fff', true], 'Tottenham Hotspur': ['#fff', '#131f45'], 'West Ham United': ['#7a263a', '#8fc3e8'],
  'Wolverhampton Wanderers': ['#fdb913', '#1c1c1c'],
  Alavés: ['#1b4f9c', '#fff', true], 'Athletic Club': ['#d5202c', '#fff', true], 'Atlético Madrid': ['#c8202f', '#fff', true], Barcelona: ['#1b3f94', '#a5123f', true],
  'Celta Vigo': ['#8ac3ee', '#8ac3ee'], Deportivo: ['#1f5fb5', '#fff', true], Elche: ['#fff', '#0f7a3d'], Espanyol: ['#1f6fc0', '#fff', true], Getafe: ['#1550a3', '#1550a3'],
  Levante: ['#1c4a9c', '#b01c3c', true], Málaga: ['#2f86cf', '#fff', true], Osasuna: ['#c4122e', '#16264d'], 'Racing Santander': ['#fff', '#0c7a43'],
  'Rayo Vallecano': ['#fff', '#d8202c'], 'Real Betis': ['#0c9550', '#fff', true], 'Real Madrid': ['#fff', '#4a3a8c'], 'Real Sociedad': ['#1f5cab', '#fff', true],
  Sevilla: ['#fff', '#d0142c'], Valencia: ['#fff', '#1c1c1c'], Villarreal: ['#ffe14a', '#ffe14a'],
  '1. FC Union Berlin': ['#d4111b', '#fff'], 'Bayer Leverkusen': ['#e32219', '#1c1c1c'], 'Bayern Munich': ['#d00f2d', '#d00f2d'], 'Borussia Dortmund': ['#fde100', '#1c1c1c'],
  'Borussia Mönchengladbach': ['#fff', '#14824a'], 'Eintracht Frankfurt': ['#1c1c1c', '#d5101f'], 'FC Augsburg': ['#fff', '#b5253a'], 'FC Cologne': ['#fff', '#d8141f'],
  'Hamburg SV': ['#fff', '#0d5ca8'], Mainz: ['#c8102e', '#fff'], 'RB Leipzig': ['#fff', '#d2093c'], 'SC Freiburg': ['#c4111f', '#1c1c1c'], 'SC Paderborn 07': ['#0b4ea2', '#1c1c1c'],
  'Schalke 04': ['#0d4c9f', '#fff'], 'SV Elversberg': ['#1c1c1c', '#fff'], 'TSG Hoffenheim': ['#1c63b7', '#fff'], 'VfB Stuttgart': ['#fff', '#d8141f'], 'Werder Bremen': ['#13824a', '#fff'],
  'AC Milan': ['#c3142d', '#1c1c1c', true], 'AS Roma': ['#8e1f2f', '#f0bc42'], Atalanta: ['#1c60ad', '#1c1c1c', true], Bologna: ['#a21c30', '#1b2b55', true],
  Cagliari: ['#a5142d', '#15264d'], Como: ['#1f56a5', '#1f56a5'], Fiorentina: ['#5b2d8a', '#5b2d8a'], Frosinone: ['#ffd83a', '#1f56a5'], Genoa: ['#a3162d', '#13264d'],
  Internazionale: ['#1356a8', '#1c1c1c', true], Juventus: ['#1c1c1c', '#fff', true], Lazio: ['#8fcdf0', '#fff'], Lecce: ['#ffd400', '#c8102e', true], Monza: ['#d5101f', '#fff'],
  Napoli: ['#1794d2', '#1794d2'], Parma: ['#fff', '#1c1c1c'], Sassuolo: ['#0c7d42', '#1c1c1c', true], Torino: ['#7d1f2d', '#7d1f2d'], Udinese: ['#1c1c1c', '#fff', true], Venezia: ['#1c1c1c', '#e0702a'],
  'AJ Auxerre': ['#fff', '#1c58a5'], Angers: ['#1c1c1c', '#fff', true], 'AS Monaco': ['#d8141f', '#fff'], Brest: ['#d8202c', '#fff'], 'Le Havre AC': ['#7fb6e0', '#13264d'],
  'Le Mans': ['#c4122e', '#f5c518'], Lens: ['#e6b012', '#d5101f'], Lille: ['#c8202f', '#1d2c54'], Lorient: ['#f0791e', '#1c1c1c'], Lyon: ['#fff', '#1b3f94'], Marseille: ['#fff', '#2ba6de'],
  Nice: ['#c4122e', '#1c1c1c', true], 'Paris FC': ['#13264d', '#5fb0e0'], 'Paris Saint-Germain': ['#122f5e', '#c8102e'], 'Stade Rennais': ['#d5101f', '#1c1c1c'],
  Strasbourg: ['#1a72be', '#fff'], Toulouse: ['#5b3a8c', '#fff'], Troyes: ['#1f5cab', '#fff'],
  'AEK Athens': ['#fdd017', '#1c1c1c'], 'Ajax Amsterdam': ['#d2122e', '#fff'], Benfica: ['#d8101f', '#d8101f'], 'Bodo/Glimt': ['#fbe122', '#1c1c1c'], Celtic: ['#0a7d42', '#fff'], 'Club Brugge': ['#1c5cab', '#1c1c1c', true],
  'FC Porto': ['#1c56a5', '#fff', true], Fenerbahce: ['#13264d', '#fdd017', true], 'Feyenoord Rotterdam': ['#d5101f', '#fff'], Galatasaray: ['#a8142f', '#f8b31c'],
  'PSV Eindhoven': ['#d5101f', '#fff', true], 'Shakhtar Donetsk': ['#f0761e', '#1c1c1c'], 'Slavia Prague': ['#d5101f', '#fff'], 'Sporting CP': ['#0a7d42', '#fff', true],
  'Leicester City': ['#1546a8', '#1546a8'], 'Luton Town': ['#f0761e', '#13264d'], Southampton: ['#d5101f', '#fff', true],
  Almería: ['#d5101f', '#fff', true], Cádiz: ['#ffe100', '#1b4f9c'], Girona: ['#d5101f', '#fff', true], Granada: ['#c4122e', '#fff'], 'Las Palmas': ['#ffe100', '#1c5cab'],
  Leganés: ['#1c5cab', '#fff', true], Mallorca: ['#d5101f', '#1c1c1c'], 'Real Oviedo': ['#1546a8', '#fff'], 'Real Valladolid': ['#5b2d8a', '#fff', true],
  '1. FC Heidenheim 1846': ['#d5101f', '#1b3f94'], 'St. Pauli': ['#4a2f24', '#fff'], 'SV Darmstadt 98': ['#1c4fa5', '#fff'], 'VfL Bochum': ['#1c4fa5', '#fff'], 'VfL Wolfsburg': ['#1f7a3a', '#fff'],
  Cremonese: ['#c4122e', '#8e9296', true], Empoli: ['#1b5fc0', '#fff'], 'Hellas Verona': ['#203f8f', '#ffd83a'], Pisa: ['#1356a8', '#1c1c1c', true], Salernitana: ['#671912', '#fff'],
  'Clermont Foot': ['#b5202f', '#1c3f94'], Metz: ['#7a1f2f', '#fff'], Montpellier: ['#13264d', '#f0761e'], Nantes: ['#ffe100', '#0c8a4a'], 'Saint-Étienne': ['#0f7a45', '#fff'], 'Stade de Reims': ['#d5101f', '#fff'],
  'Dinamo Zagreb': ['#1546a8', '#1546a8'], 'F.C. København': ['#fff', '#1c5cab'], 'LASK Linz': ['#1c1c1c', '#fff', true], Olympiacos: ['#d5101f', '#fff', true], 'Red Star Belgrade': ['#d5101f', '#fff', true],
  'Slovan Bratislava': ['#6bb5e8', '#fff'], 'Viking FK': ['#13264d', '#fff'], 'Young Boys': ['#ffe100', '#1c1c1c'],
}

export const kit = (club: string | null) => KITS[club ?? ''] ?? (['#e4e8eb', '#34495a'] as [string, string, boolean?])

function light(hex: string) {
  const [r, g, b] = hex.replace(/^#(.)(.)(.)$/, '#$1$1$2$2$3$3').match(/\w\w/g)!.map((pair) => {
    const c = parseInt(pair, 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** The page background for a club, and whether it needs dark text. A white kit uses its second colour. */
export function clubColour(club: string | null) {
  if (!club || !KITS[club]) return { colour: '#1f3a4d', darkText: false }
  const [body, sleeves] = KITS[club]
  const colour = light(body) > 0.9 ? sleeves : body
  return { colour, darkText: 1.05 / (light(colour) + 0.05) < 4.5 }
}

const FOLD: Record<string, string> = { ø: 'o', ł: 'l', đ: 'd', ı: 'i', ß: 'ss', æ: 'ae', œ: 'oe' }
const fold = (text: string) => text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[øłđıßæœ]/g, (c) => FOLD[c]).replace(/’/g, "'")

const COMMON = new Set(`a an and any are as at best better by can compare did do does doing for form from game games get goal goals assist assists
  has have he her him his how in is it last league many match matches me more most much of on or over player players premier recent score scored scorer
  scorers season show stats table team teams than that the their them they this top versus vs was were what whats who will win with about since year champions
  underrated overrated worst good all time against between clean sheets shots minutes`.split(/\s+/))

/** Each name's folded words, worked out once per list. */
const PARTS = new WeakMap<Name[], string[][]>()

/** The players and teams that the words just before the cursor could mean, and how many characters those words take up. */
export function suggest(before: string, names: Name[]) {
  // Up here so that it runs when the names arrive, not at the first letters typed.
  if (!PARTS.has(names)) PARTS.set(names, names.map(([, name]) => fold(name).split(/[\s-]+/)))
  const allParts = PARTS.get(names)!
  const words = before.split(/\s+/)
  for (let size = Math.min(3, words.length); size; size--) {
    const typed = words.slice(-size)
    const tail = typed.map((word) => fold(word).replace(/'s?$/, ''))
    if (tail.join('').replaceAll('-', '').length < 3 || tail.some((word) => !word || COMMON.has(word))) continue
    const found = names.filter(([, , , nicknames], i) => {
      const parts = allParts[i]
      return tail.every((word) => word.split('-').every((bit) => parts.some((part) => part.startsWith(bit)))) || nicknames?.some((nickname) => nickname.startsWith(tail.join(' ')))
    })
    // A club typed by its whole nickname comes first: "roma" is AS Roma before Romano.
    const nicknamed = found.findIndex((entry) => entry[3]?.includes(tail.join(' ')))
    if (nicknamed > 0) found.unshift(...found.splice(nicknamed, 1))
    if (found.length) return { found: found.slice(0, 5), length: before.match(new RegExp(`(?:\\S+\\s+){${size - 1}}\\S+$`))![0].length }
  }
  return { found: [], length: 0 }
}
