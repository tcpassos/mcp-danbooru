const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const k in props) k in e ? e[k] = props[k] : e.setAttribute(k, props[k]); e.append(...kids.filter(k => k != null && k !== false)); return e; };
const press = (props, ...kids) => el('button', {type: 'button', ...props}, ...kids);
const icon = d => { const n = 'http://www.w3.org/2000/svg', s = document.createElementNS(n, 'svg'), p = document.createElementNS(n, 'path'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); s.classList.add('icon'); p.setAttribute('d', d); s.append(p); return s; };
const LEFT = 'M15 5l-7 7 7 7', RIGHT = 'M9 5l7 7-7 7', CROSS = 'M6 6l12 12M18 6L6 18', COPY = 'M8 8V4h12v12h-4M4 8h12v12H4z', CHECK = 'M5 12.5l4.5 4.5L19 7.5', DOWN = 'M5 9l7 7 7-7', TUNE = 'M4 7h9M19 7h1M4 17h1M11 17h9M16 4.5v5M8 14.5v5', AWAY = 'M9 5H5v14h14v-4M13 5h6v6M19 5l-9 9';
const say = text => { $('live').textContent = ''; requestAnimationFrame(() => { $('live').textContent = text; }); };
const read = async (where, told) => { const x = await fetch(where); if (!x.ok) throw new Error(`${where}: ${x.status}`); told?.(x.headers); return x.json(); };
const narrow = matchMedia('(max-width:899px)'), still = matchMedia('(prefers-reduced-motion:reduce)');
const color = (e, name, value) => { if (value) e.style.setProperty(name, value); return e; };

/* ---- in a chat program (page/chat.js, which open_characters puts in the page) the character goes to the chat, and there is no address ---- */
const chat = window.chat, host = await chat?.opened ?? {};
let spot = '';
const where = () => chat ? spot : location.hash;
const go = to => { if (chat) { spot = to; show(); } else location.hash = to; };
if (chat) document.addEventListener('click', e => {
  const link = e.target.closest?.('a[href]'), to = link?.getAttribute('href'); if (!link) return;
  if (to.startsWith('#')) { e.preventDefault(); go(to); } else if (host.links) { e.preventDefault(); chat.link(link.href).catch(() => { if (!link.nextSibling) link.after(el('code', {textContent: link.href})); }); }
});

/* ---- texts: a table a language in locales/, the chat's or the reader's own when there is one and English when not ---- */
const inside = JSON.parse($('texts')?.textContent ?? 'null');   // in a chat they come in the page
const TABLES = document.querySelector('meta[name=languages]').content.split(' ');
const LANG = [host.language, ...navigator.languages].filter(Boolean).map(want => TABLES.find(x => x === want) ?? TABLES.find(x => x.split('-')[0] === want.split('-')[0])).find(Boolean) ?? 'en';
const TEXTS = Object.assign({}, ...await Promise.all([...new Set(['en', LANG])].map(name => inside ? inside[name] : read(`locales/${name}.json`).catch(() => ({})))));
const T = (key, what = {}) => (TEXTS[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => what[name]);
const number = n => n.toLocaleString(LANG), count = (key, n) => T(`${key}.${n === 1 ? 'one' : 'other'}`, {n: number(n)});
document.documentElement.lang = LANG; document.title = T('page.title'); document.querySelector('meta[name=description]').content = T('page.description');
for (const e of document.querySelectorAll('[data-text]')) e.textContent = T(e.dataset.text);
for (const e of document.querySelectorAll('[data-label]')) e.ariaLabel = T(e.dataset.label);
for (const e of document.querySelectorAll('[data-hint]')) e.placeholder = T(e.dataset.hint);

/* ---- the characters: one file with all of them, and what is known of the pictures there are ---- */
// On this computer, what `tagbook characters` just made; elsewhere the dataset, all of it from the commit of the first file.
let DATA = !chat && ['localhost', '127.0.0.1'].includes(location.hostname) ? 'data/' : document.querySelector('meta[name=dataset]').content;
const pin = headers => { const at = headers.get('x-repo-commit'); if (at) DATA = DATA.replace(/\/resolve\/main\/$/, `/resolve/${at}/`); };
async function insist() {
  for (;;) try { const all = await read(`${DATA}characters.json`, pin); return [all, ...await Promise.all([read(`${DATA}pictures.json`).catch(() => ({})), read(`${DATA}recent.json`).catch(() => [])])]; } catch {
    $('empty').hidden = false; await new Promise(go => $('empty').replaceChildren(el('p', {textContent: T('page.failed')}), press({className: 'slab', onclick: go}, T('page.again')), chat ? el('a', {className: 'slab', href: document.querySelector('link[rel=canonical]').href, target: '_blank', rel: 'noopener', textContent: T('page.elsewhere')}) : '')); $('empty').hidden = true;
  }
}
const [{series: SERIES, tags: TAGS, filters, posts: POSTS, rows}, PICTURES, recent] = await insist(), RECENT = new Set(recent);
const plain = text => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
// What the filters offer comes with the data. Only the shade of a color is said here: a color with none is offered by its name.
const COLORS = {black: '#2c2c35', white: '#f4f4f8', grey: '#a9adb9', blonde: '#f7d470', orange: '#f58f35', brown: '#8a5a40', red: '#d6323c', pink: '#f79bbb', purple: '#9668d0', blue: '#4a80e6', aqua: '#4ccbd0', green: '#4bab64', yellow: '#fac81e'};
const OFFER = Object.fromEntries(Object.entries(filters).map(([name, list]) => [name, list.map(t => TAGS[t])])), LENGTHS = new Set(OFFER.length);
const shade = tag => { const m = tag.match(/^(\w+) (?:hair|eyes)$/); return m && COLORS[m[1]] ? m[1] : null; };
const colorsOf = (looks, part) => looks.filter(tag => tag.endsWith(` ${part}`)).map(shade).filter(Boolean);
const WHO = ['girl', 'boy', null];   // the data does not always know
const ALL = rows.map(([name, posts, who, series, looks, clothes, main], id) => {
  looks = looks.map(t => TAGS[t]); clothes = clothes.map(t => TAGS[t]);
  return {id, name, posts, who: WHO[who], series, looks, clothes, main, tags: new Set([...looks, ...clothes]), picture: PICTURES[name], versions: [],
    hair: colorsOf(looks, 'hair'), eyes: colorsOf(looks, 'eyes'), length: looks.filter(tag => LENGTHS.has(tag)), gender: [WHO[who]].filter(Boolean), step: POSTS.filter(n => posts >= n)};
});
const seriesWords = SERIES.map(plain);
for (const one of ALL) { one.words = plain(one.name); one.text = ` ${one.words} ${one.series.map(s => seriesWords[s]).join(' ')}`; if (one.main >= 0) ALL[one.main].versions.push(one); }
const BY_NAME = new Map(ALL.map(one => [one.name, one])), main = one => one.main < 0 ? one : ALL[one.main];

// The color a character's panel has: the strongest one of the hair, the clothes and the eyes. Black, white, grey and brown say little.
const VIVID = new Set(['red', 'pink', 'purple', 'blue', 'aqua', 'green', 'yellow', 'orange']);
function accent(one) {
  const worn = one.clothes.map(tag => tag.match(/^(\w+) /)?.[1]);
  const name = [...one.hair, ...worn, ...one.eyes].find(x => VIVID.has(x)) ?? one.hair.find(x => x === 'blonde') ?? one.hair[0] ?? 'grey';
  return COLORS[name === 'black' || name === 'white' ? 'grey' : name];
}
// `saber (fate)`: what is in parentheses tells it from others, and is written smaller.
const title = name => { const [, first, rest] = name.match(/^(.+?)((?: \(.*\))?)$/); return [first, rest ? el('small', {textContent: rest.trim()}) : null]; };
const address = one => `#${encodeURIComponent(one.name.replaceAll(' ', '_'))}`;
// The figure in a panel: its picture cut out, placed by the head. With no picture, a poster of what the data says: the colors of the
// hair, the clothes and the eyes in slanted bands, the first letter, and the looks that tell the character from the others.
const HOW = new Map(); for (const one of ALL) for (const tag of one.tags) HOW.set(tag, (HOW.get(tag) ?? 0) + 1);
const TOLD = new Set([...OFFER.style, ...OFFER.feature, ...OFFER.clothes]), wornBy = one => one.clothes.map(tag => tag.match(/^(\w+) /)?.[1]).filter(x => COLORS[x]);
// Two looks that few have, and not the same one said twice, as `necktie` with `blue necktie`.
function telling(one) {
  const said = []; for (const tag of [...one.tags].filter(tag => TOLD.has(tag) && HOW.get(tag) > 20).sort((a, b) => HOW.get(a) - HOW.get(b))) { const words = tag.split(' '); if (!said.some(x => x.split(' ').some(word => words.includes(word)))) said.push(tag); if (said.length === 2) break; }
  return said;
}
const pale = hex => [1, 3, 5].reduce((sum, i, k) => sum + parseInt(hex.slice(i, i + 2), 16) * [.3, .59, .11][k], 0) > 225;
const HUES = Object.values(COLORS).slice(4), FALL = {short: -9, medium: -3, long: 5};
// The bands lie in one of four ways, and come down as far as the hair does. One of whom no color is known has the color of its series, whole.
function poster(one, tags) {
  const known = [...one.hair, ...wornBy(one), ...one.eyes].map(x => COLORS[x]), hair = known[0] ?? HUES[(one.series[0] ?? one.id) % HUES.length], worn = wornBy(one).map(x => COLORS[x]).find(x => x !== hair), eyes = one.eyes.map(x => COLORS[x]), told = tags ? telling(one) : [];
  const e = el('span', {className: `figure poster way${toss(one.id) % 4}${known.length ? '' : ' bare'}`, ariaHidden: 'true'}, el('i'), el('b', {textContent: one.name.match(/[\p{L}\p{N}]/u)?.[0] ?? '?'}), told.length > 0 && el('span', {className: 'told', lang: 'en'}, ...told.map(tag => el('span', {textContent: tag}))));
  for (const [name, value] of [['--hair', hair], ['--worn', worn ?? (one.hair[0] === 'black' && eyes[0] ? `color-mix(in oklab,${eyes[0]} 72%,#0c0c0e)` : `color-mix(in oklab,${hair} 62%,#0c0c0e)`)], ['--eye', eyes[0] ?? '#ffffff'], ['--eye2', eyes[1] ?? eyes[0] ?? '#ffffff'], ['--type', pale(hair) ? '#0c0c0e' : '#ffffff'], ['--much', pale(hair) ? '86%' : '68%'], ['--fall', `${FALL[one.length.at(-1)?.split(' ').at(-2)] ?? 0}%`]]) e.style.setProperty(name, value);
  return e;
}
function figure(one, {size = 'small', alt = '', tags = false} = {}) {
  if (!one.picture) return poster(one, tags);
  const e = el('img', {className: 'figure', src: `${DATA}${size}/${one.picture.file}.avif`, alt, loading: size === 'small' ? 'lazy' : 'eager', decoding: 'async'}); e.onerror = () => e.replaceWith(poster(one, tags)); e.style.setProperty('--head', one.picture.head); e.style.setProperty('--shape', one.picture.shape); return e;
}
const DEALT = 'done';
// A small button that copies, and says so with its picture for a moment.
const copier = (props, one, text) => press({...props, onclick: async e => { const b = e.currentTarget, done = await copy(one, text); b.replaceChildren(icon(done ? CHECK : CROSS)); b.classList.toggle(DEALT, done); say(T(done ? 'sheet.copied' : 'sheet.not_copied')); b.focus(); setTimeout(() => { b.replaceChildren(icon(COPY)); b.classList.remove(DEALT); }, 1600); }}, icon(COPY));
function card(one) {
  const more = one.versions.length, copies = copier({className: 'copy', ariaLabel: T('card.copy', {name: one.name}), title: T('sheet.copy')}, one);
  return color(el('li', {className: 'card'},
    el('a', {href: address(one)}, el('span', {className: 'panel'}, figure(one, {tags: true})), el('span', {className: 'name', lang: 'en'}, el('b', {}, ...title(one.name)), el('span', {className: 'of', textContent: one.series.length ? SERIES[one.series[0]] : ''})),
      more > 0 && el('span', {className: 'count', textContent: count('versions', more)})), !chat && copies), '--c', accent(one));
}

/* ---- the filters. Of a color, a series or a length, any of the chosen ones will do; of the other tags, all of them ---- */
const ANY_OF = ['series', 'hair', 'eyes', 'length', 'gender', 'step'];
const fresh = () => ({text: '', series: new Set(), hair: new Set(), eyes: new Set(), length: new Set(), gender: new Set(), tags: new Set(), step: new Set(), sort: 'popular'});
let want = fresh(), found = [], shown = 0, tally = {}, seed = 1;
const TRAITS = Object.values(OFFER).flat().sort((a, b) => HOW.get(b) - HOW.get(a));
const START = text => text.split(' ').filter(Boolean), holds = (words, parts) => parts.every(word => ` ${words}`.includes(` ${word}`));

function search() {
  const asked = plain(want.text), parts = START(asked), need = [...want.tags], failed = new Uint8Array(ALL.length), only = new Array(ALL.length);
  for (const one of ALL) {
    let fails = parts.every(word => one.text.includes(` ${word}`)) ? 0 : 9;
    for (const tag of need) if (!one.tags.has(tag)) fails = 9;
    for (const part of ANY_OF) if (want[part].size && !one[part].some(x => want[part].has(x))) { fails++; only[one.id] = part; }
    failed[one.id] = Math.min(fails, 9);
  }
  // How many each choice would leave. A version is only counted, as it only has a card, where its main character is not there.
  tally = {tags: new Map()}; for (const part of ANY_OF) tally[part] = new Map();
  const passes = (id, part) => failed[id] === 0 || failed[id] === 1 && only[id] === part;
  for (const one of ALL) {
    if (failed[one.id] > 1) continue;
    const above = one.main >= 0 ? main(one) : null;
    for (const part of ANY_OF) if (passes(one.id, part)) { const under = above && passes(above.id, part); for (const x of one[part]) if (!under || !above[part].includes(x)) tally[part].set(x, (tally[part].get(x) ?? 0) + 1); }
    if (!failed[one.id]) { const under = above && !failed[above.id]; for (const tag of one.tags) if (!under || !above.tags.has(tag)) tally.tags.set(tag, (tally.tags.get(tag) ?? 0) + 1); }
  }
  found = ALL.filter(one => !failed[one.id] && (one.main < 0 || failed[one.main]));
  const rank = one => !asked ? 0 : one.words === asked ? 0 : one.words.startsWith(asked) ? 1 : holds(one.words, parts) ? 2 : 3;
  const by = {popular: (a, b) => rank(a) - rank(b) || a.id - b.id, name: (a, b) => a.name.localeCompare(b.name, 'en'), versions: (a, b) => b.versions.length - a.versions.length || a.id - b.id, shuffle: (a, b) => toss(a.id) - toss(b.id)}[want.sort];
  if (asked || want.sort !== 'popular') found.sort(by);
}
const toss = id => { let x = Math.imul(id + 1, 2654435761) ^ seed; x = Math.imul(x ^ x >>> 15, 2246822519); return (x ^ x >>> 13) >>> 0; };
const STEP = 48, near = new IntersectionObserver(seen => { if (seen.at(-1).isIntersecting) more(); }, {rootMargin: '900px'});
function more() { if (shown >= found.length) return; $('grid').append(...found.slice(shown, shown + STEP).map(card)); shown += STEP; near.unobserve($('more')); near.observe($('more')); }

// What is chosen, as a list: the chips above the grid, and what is in the address.
function chosen() {
  const drop = (part, x) => () => { want[part].delete(x); change(); };
  return [...want.text ? [[`“${want.text}”`, () => { want.text = $('find').value = ''; change(); }]] : [], ...[...want.series].map(s => [SERIES[s], drop('series', s)]),
    ...[...want.hair].map(x => [`${x} hair`, drop('hair', x), COLORS[x]]), ...[...want.eyes].map(x => [`${x} eyes`, drop('eyes', x), COLORS[x]]), ...[...want.length].map(x => [x, drop('length', x)]), ...[...want.tags].map(x => [x, drop('tags', x)]),
    ...[...want.gender].map(x => [T(x === 'boy' ? 'filter.boy' : 'filter.girl'), drop('gender', x)]), ...[...want.step].map(n => [T('filter.posts_from', {n: number(n)}), drop('step', n)])];
}
const PLAIN = ['hair', 'eyes', 'length', 'gender', 'tags'];
function write() {
  if (chat) return;
  const q = new URLSearchParams(); if (want.text) q.set('q', want.text); if (want.series.size) q.set('series', [...want.series].map(s => SERIES[s]).join('|'));
  for (const part of PLAIN) if (want[part].size) q.set(part, [...want[part]].join('|')); if (want.step.size) q.set('posts', [...want.step][0]); if (want.sort !== 'popular') q.set('sort', want.sort);
  history.replaceState(null, '', `${location.pathname}${q.size ? `?${q}` : ''}${location.hash}`);
}
function recall(query) {
  const q = new URLSearchParams(query), list = part => (q.get(part) ?? '').split('|').filter(Boolean); want = fresh();
  want.text = q.get('q') ?? ''; want.series = new Set(list('series').map(name => SERIES.indexOf(name)).filter(s => s >= 0)); want.hair = new Set(list('hair').filter(x => COLORS[x])); want.eyes = new Set(list('eyes').filter(x => COLORS[x]));
  want.length = new Set(list('length').filter(x => LENGTHS.has(x))); want.gender = new Set(list('gender').filter(x => x === 'boy' || x === 'girl')); want.tags = new Set(list('tags').filter(tag => TAGS.includes(tag)));
  want.step = new Set(POSTS.filter(n => n === +q.get('posts'))); if (Object.hasOwn(SORTS, q.get('sort'))) want.sort = q.get('sort'); $('find').value = want.text;
}
function change({stay = false} = {}) {
  search(); write(); paint(); const chips = chosen();
  $('count').textContent = count('count', found.length); sorted();
  $('chosen').replaceChildren(...chips.map(([name, drop, tint]) => el('li', {}, color(press({ariaLabel: T('filter.remove', {name}), onclick: () => { drop(); ($('chosen').querySelector('button') ?? $('find')).focus(); }}, tint && el('i'), el('span', {textContent: name}), icon(CROSS)), '--c', tint))), chips.length > 1 ? el('li', {}, press({className: 'clear', onclick: clear}, T('filter.clear'))) : '');
  $('tune').replaceChildren(icon(TUNE), T('filter.open'), chips.length ? el('b', {textContent: chips.length}) : '');
  cover(); shown = 0; $('grid').replaceChildren(); more();
  $('empty').hidden = found.length > 0; if (!found.length) $('empty').replaceChildren(el('p', {textContent: T('filter.none')}), press({className: 'slab', onclick: clear}, T('filter.clear')));
  // To the first result, when the reader was further down.
  if (!stay) { const at = $('body').getBoundingClientRect().top + scrollY - $('top').offsetHeight; if (scrollY > at) scrollTo(0, at); }
}
function clear() { const {sort} = want; want = {...fresh(), sort}; $('find').value = ''; change(); $('find').focus({preventScroll: true}); }
const SORTS = {popular: T('sort.popular'), name: T('sort.name'), versions: T('sort.versions'), shuffle: T('sort.shuffle')};
// The list of orders is ours, not the one of the system: a button and a listbox, with the keys of one.
const orders = Object.entries(SORTS).map(([value, name]) => el('li', {role: 'option', id: `by-${value}`, onclick: () => order(value)}, el('span', {textContent: name}), icon(CHECK)));
$('orders').append(...orders); let point = 0;
const sorted = () => { $('sort').replaceChildren(el('span', {textContent: SORTS[want.sort]}), icon(DOWN)); orders.forEach(e => { e.ariaSelected = String(e.id === `by-${want.sort}`); }); };
const aim = i => { point = (i + orders.length) % orders.length; orders.forEach((e, k) => e.classList.toggle('at', k === point)); $('sort').setAttribute('aria-activedescendant', orders[point].id); };
const unfold = open => { $('orders').hidden = !open; $('sort').ariaExpanded = String(open); if (open) aim(Object.keys(SORTS).indexOf(want.sort)); else $('sort').removeAttribute('aria-activedescendant'); };
function order(value) { want.sort = value; seed = Math.random() * 2 ** 32 | 0; unfold(false); change(); }
$('sort').onclick = () => unfold($('orders').hidden); $('sort').onblur = () => unfold(false); $('orders').onpointerdown = e => e.preventDefault();
$('sort').onkeydown = e => {
  const shut = $('orders').hidden, go = {ArrowDown: () => shut ? unfold(true) : aim(point + 1), ArrowUp: () => shut ? unfold(true) : aim(point - 1), Home: () => shut || aim(0), End: () => shut || aim(-1), Escape: () => unfold(false), Enter: () => shut ? unfold(true) : orders[point].click(), ' ': () => shut ? unfold(true) : orders[point].click()}[e.key];
  if (go) { e.preventDefault(); go(); }
};

/* ---- the panel of the filters: beside the grid, or over it on a small screen ---- */
const painters = [];   // each brings its part of the panel up to date
const paint = () => painters.forEach(go => go());
const flip = (part, x) => { const on = want[part].has(x); if (part === 'step') want.step.clear(); on ? want[part].delete(x) : want[part].add(x); change(); };
// A part of the panel. Its title says how many of it are in use, so that a closed one hides nothing.
function group(name, open, used, ...kids) {
  const n = el('b'), e = el('details', {open}, el('summary', {}, el('h2', {textContent: name}), n), ...kids);
  painters.push(() => { const many = used(); n.hidden = !many; n.textContent = number(many); }); return e;
}
const uses = part => () => want[part].size, among = list => { const all = new Set(list); return () => [...want.tags].filter(tag => all.has(tag)).length; };
function option(part, x, text) {
  const n = el('small'), b = press({onclick: () => flip(part, x)}, el('span', {lang: part === 'gender' || part === 'step' ? LANG : 'en', textContent: text}), n);
  b.refresh = () => { const on = want[part].has(x), many = tally[part].get(x) ?? 0; b.ariaPressed = String(on); n.textContent = number(many); b.disabled = !many && !on; }; return b;
}
function swatches(part) {
  const all = Object.keys(COLORS).filter(x => ALL.some(one => one[part].includes(x))).map(x => { const b = color(press({title: x, onclick: () => flip(part, x)}, el('i'), el('span', {lang: 'en', textContent: x})), '--c', COLORS[x]); b.refresh = () => { const on = want[part].has(x), many = tally[part].get(x) ?? 0; b.ariaPressed = String(on); b.title = `${x}: ${number(many)}`; b.disabled = !many && !on; }; return b; });
  painters.push(() => all.forEach(b => b.refresh())); return el('div', {className: 'swatches'}, ...all);
}
function options(part, list) { const all = list.map(([x, text]) => option(part, x, text)); painters.push(() => all.forEach(b => b.refresh())); return el('div', {className: 'options'}, ...all); }
// The tags of a filter, however many the data has: the ones of most characters, a button for the others, which scroll in their
// place, and a field to find one by its name.
const FEW = 6, MOST = 200;
function finder(part, list, {hint, name = x => x, words = plain, few = FEW} = {}) {
  let all = false; const box = el('div', {className: 'list'}), more = press({className: 'more', onclick: () => { all = !all; fill(); if (!all) box.scrollTop = 0; }});
  const field = hint && el('input', {type: 'search', placeholder: hint, ariaLabel: hint, autocomplete: 'off', spellcheck: false, oninput: () => fill()});
  const fill = () => {
    const parts = START(plain(field?.value ?? '')), many = x => tally[part].get(x) ?? 0, on = list.filter(x => want[part].has(x)), rest = list.filter(x => !want[part].has(x) && many(x) && holds(words(x), parts)).sort((a, b) => many(b) - many(a));
    const open = all || parts.length > 0, some = [...on, ...rest.slice(0, open ? MOST : Math.max(few - on.length, 0))].map(x => option(part, x, name(x))); some.forEach(b => b.refresh());
    const left = on.length + rest.length - some.length;
    if (!some.length && field) some.push(el('p', {className: 'no', textContent: T('filter.nothing')})); if (open && left) some.push(el('p', {className: 'no', textContent: T('filter.left', {n: number(left)})}));
    box.replaceChildren(...some); box.hidden = !some.length; box.classList.toggle('open', open); more.hidden = parts.length > 0 || !all && left <= 0; more.ariaExpanded = String(all); more.textContent = all ? T('filter.less') : T('filter.more', {n: number(left)});
  };
  painters.push(fill); return [field, box, more].filter(Boolean);
}
// The colors with a shade are swatches; the others of the same group of the wiki, a list below them.
const others = part => OFFER[part].filter(tag => !shade(tag));
const colored = (part, text) => { const list = others(part); return group(text, true, () => uses(part)() + among(list)(), swatches(part), ...finder('tags', list, {few: 3})); };
const tagged = (part, text, hint) => group(text, false, among(OFFER[part]), ...finder('tags', OFFER[part], {hint}));
$('filters').append(
  el('div', {className: 'inside'},
    group(T('filter.series'), true, uses('series'), ...finder('series', SERIES.map((_, i) => i), {hint: T('filter.find_series'), name: s => SERIES[s], words: s => seriesWords[s], few: 5})),
    colored('hair', T('filter.hair')), colored('eyes', T('filter.eyes')),
    group(T('filter.length'), false, uses('length'), options('length', OFFER.length.map(x => [x, x.replace(/ hair$/, '')]))), tagged('style', T('filter.style'), T('filter.find_style')), tagged('feature', T('filter.feature'), T('filter.find_feature')), tagged('clothes', T('filter.clothes'), T('filter.find_clothes')),
    group(T('filter.gender'), false, uses('gender'), options('gender', [['girl', T('filter.girl')], ['boy', T('filter.boy')]])), group(T('filter.posts'), false, uses('step'), options('step', POSTS.map(n => [n, T('filter.posts_from', {n: number(n)})])))),
  el('div', {className: 'done'}, press({onclick: () => tune(false)}, T('filter.close')), press({className: 'slab', onclick: () => tune(false)}, T('filter.see'))));
function tune(open) { $('tune').ariaExpanded = String(open); document.documentElement.classList.toggle('tuning', open); for (const e of [$('top'), $('sheet'), document.querySelector('#body>main')]) e.inert = open; if (open) $('filters').querySelector('summary').focus(); else $('tune').focus({preventScroll: true}); }
$('tune').onclick = () => tune(true); narrow.addEventListener('change', () => { if ($('tune').ariaExpanded === 'true') tune(false); });

/* ---- the search: as it is written, the grid follows, and the names, series and traits are at hand ---- */
let wait, at = -1;
const hints = open => { $('hints').hidden = !open; $('find').ariaExpanded = String(open); at = -1; $('find').removeAttribute('aria-activedescendant'); };
const row = (go, mark, text, more) => el('div', {role: 'option', className: 'hint', onclick: go}, mark, el('span', {lang: 'en'}, ...text), el('small', {textContent: more}));
const take = (part, x) => () => { want[part].add(x); want.text = $('find').value = ''; hints(false); change(); };
const person = one => row(() => { hints(false); go(address(one)); }, color(el('span', {className: 'mark'}, figure(one)), '--c', accent(one)), title(one.name), one.series.length ? SERIES[one.series[0]] : '');
const whole = s => row(take('series', s), null, [SERIES[s]], count('count', SIZE[s]));
function offer(parted) {
  parted = parted.filter(([, list]) => list.length);
  $('hints').replaceChildren(...parted.map(([name, list, more]) => el('div', {role: 'group', ariaLabel: name}, el('header', {}, el('h2', {textContent: name}), more), ...list)));
  $('hints').querySelectorAll('.hint').forEach((e, i) => { e.id = `hint-${i}`; }); hints(parted.length > 0);
}
function suggest() {
  const parts = START(plain($('find').value)), asked = parts.join(' ');
  if (!parts.length) return offer([[T('search.seen'), seen().map(person), press({onclick: () => { keep([]); $('find').focus(); suggest(); }}, T('search.forget'))], [T('search.popular'), FAMOUS.filter(s => !want.series.has(s)).map(whole)]]);
  const first = (list, words, n) => { const hit = []; for (const x of list) if (holds(words(x), parts)) { hit.push(x); if (hit.length > 60) break; } return hit.sort((a, b) => +words(b).startsWith(asked) - +words(a).startsWith(asked)).slice(0, n); };
  offer([[T('search.characters'), first(ALL, one => one.words, 4).map(person)],
    [T('search.traits'), first(TRAITS.filter(tag => !want.tags.has(tag) && !/ (eyes)$/.test(tag) || tag === asked), plain, 5).map(tag => row(take('tags', tag), null, [tag], ''))],
    [T('search.series'), first(SERIES.map((_, i) => i).filter(s => !want.series.has(s)).sort((a, b) => SIZE[b] - SIZE[a]), s => seriesWords[s], 3).map(whole)]]);
}
// The characters of a series, and their posts, without the versions of one that is there already.
const heads = (one, s) => one.series.includes(s) && (one.main < 0 || !main(one).series.includes(s));
const SIZE = SERIES.map(() => 0), FAME = SERIES.map(() => 0); for (const one of ALL) for (const s of one.series) if (heads(one, s)) { SIZE[s]++; FAME[s] += one.posts; }
const FAMOUS = SERIES.map((_, i) => i).filter(s => SERIES[s] !== 'original').sort((a, b) => FAME[b] - FAME[a]).slice(0, 6);
// The last characters opened, kept only in this browser, and not at all where it does not allow it.
const SEEN = 'characters.seen', LAST = 5;
const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) ?? '[]').map(name => BY_NAME.get(name)).filter(Boolean); } catch { return []; } };
const keep = list => { try { localStorage.setItem(SEEN, JSON.stringify(list.map(one => one.name))); } catch { /* no memory, no list */ } };
$('find').oninput = () => { clearTimeout(wait); wait = setTimeout(() => { want.text = $('find').value.trim(); change(); suggest(); }, 130); };
// On a click or the arrow, not on focus alone: the page also gives the field the focus by itself.
$('find').onclick = () => { if ($('hints').hidden) suggest(); };
$('find').onkeydown = e => {
  const all = [...$('hints').querySelectorAll('.hint')];
  if (e.key === 'Escape' && !$('hints').hidden) { e.preventDefault(); e.stopPropagation(); hints(false); }
  else if (e.key === 'ArrowDown' && $('hints').hidden) { e.preventDefault(); suggest(); }
  else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !$('hints').hidden) { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + all.length + (at < 0 && e.key === 'ArrowUp' ? 1 : 0)) % all.length; all.forEach((x, i) => { x.ariaSelected = String(i === at); }); all[at].scrollIntoView({block: 'nearest'}); $('find').setAttribute('aria-activedescendant', all[at].id); }
  else if (e.key === 'Enter') { e.preventDefault(); if (at >= 0 && !$('hints').hidden) all[at].click(); else { const tag = TRAITS.find(x => plain(x) === plain($('find').value)); if (tag) { clearTimeout(wait); want.tags.add(tag); want.text = $('find').value = ''; change(); } hints(false); } }
};
document.addEventListener('pointerdown', e => { if (!e.target.closest('#search')) hints(false); });
$('search').addEventListener('focusout', e => { if (e.relatedTarget && !$('search').contains(e.relatedTarget)) hints(false); });
$('home').onclick = () => { clear(); scrollTo({top: 0, behavior: still.matches ? 'auto' : 'smooth'}); };

/* ---- the cover of a series, when the grid is of one alone: its most popular characters, in panels ---- */
let covered = null;
function cover() {
  const series = want.series.size === 1 ? [...want.series][0] : null; if (series === covered) return; covered = series;
  const some = series === null ? [] : ALL.filter(one => heads(one, series)).slice(0, 6); $('cover').hidden = some.length < 3; if (some.length < 3) return $('cover').replaceChildren();
  $('cover').replaceChildren(
    el('div', {className: 'pitch'}, el('h2', {id: 'whose', lang: 'en', textContent: SERIES[series]}), el('p', {textContent: T('page.top')})),
    el('div', {className: 'strip'}, ...some.map((one, i) => { const e = color(el('a', {href: address(one)}, el('span', {className: 'panel'}, figure(one)), el('b', {lang: 'en'}, title(one.name)[0])), '--c', accent(one)); e.style.setProperty('--i', i); return e; })));
}

/* ---- the prompt ---- */
const off = new Map();   // the tags left out of the prompt of each one
const outOf = one => off.get(one) ?? off.set(one, new Set()).get(one);
const promptOf = one => { const out = outOf(one); return [one.name, ...one.series.map(s => SERIES[s]), ...one.who ? [`1${one.who}`] : [], ...[...one.looks, ...one.clothes].filter(tag => !out.has(tag))].join(', '); };
// Where the browser does not lend its clipboard: a field with the text, selected and copied.
function byHand(text) { const field = el('textarea', {value: text, readOnly: true}); field.style.cssText = 'position:fixed;top:0;opacity:0'; document.body.append(field); field.select(); const done = document.execCommand('copy'); field.remove(); return done; }
async function copy(one, text = promptOf(one)) { try { await navigator.clipboard.writeText(text); return true; } catch { return byHand(text); } }

/* ---- the reference sheet: a character with all its versions, one of them on the stage ---- */
const VERSIONS = 11;
let current = null, from = 0;
// The others of its series, the most used first. The characters of `original` have nothing else in common.
function cast(one, n = 8) {
  const mine = new Set(one.series.filter(s => SERIES[s] !== 'original')), some = [];
  if (mine.size) for (const x of ALL) if (x.main < 0 && x !== main(one) && x.series.some(s => mine.has(s)) && some.push(x) === n) break;
  return some;
}
const danbooru = (one, more = '') => `https://danbooru.donmai.us/posts?tags=${encodeURIComponent(`${one.name.replaceAll(' ', '_')}${more} rating:general`)}`;
// Who a character is, from the Danbooru wiki: in files apart, each with some of them, by the same sum as in about.py. Many have none.
const ABOUT = new Map(), PARTS = 128;
function about(one) {
  const part = [...one.name].reduce((sum, x) => sum + x.codePointAt(0), 0) % PARTS, e = el('p', {className: 'about', hidden: true});
  if (!ABOUT.has(part)) ABOUT.set(part, read(`${DATA}about/${part}.json`).catch(() => { ABOUT.delete(part); return {}; }));
  ABOUT.get(part).then(texts => {
    if (!Object.hasOwn(texts, one.name)) return;
    // Its mirror for everyone: the page of the wiki has pictures.
    const link = el('a', {href: `https://safebooru.donmai.us/wiki_pages/${encodeURIComponent(one.name.replaceAll(' ', '_'))}`, target: '_blank', rel: 'noopener'}, T('sheet.wiki'), icon(AWAY));
    e.append(el('span', {lang: 'en', textContent: texts[one.name]}), ' ', link); e.hidden = false;
  });
  return e;
}
let unrolled = false;   // the prompt of the bar, from one character to the next
// The views of a character: the one chosen stands large over the panels, and the others are buttons in them. `seen` is told which.
function views(one, seen) {
  const {file, wide, back} = one.picture, name = {name: one.name}, page = el('div', {className: 'views', role: 'group', ariaLabel: T('sheet.views'), tabIndex: -1});
  const src = {front: `${DATA}large/${file}.avif`, face: `${DATA}face/${file}.avif`, back: `${DATA}back/${file}.avif`}, named = {front: T('sheet.front', name), face: T('sheet.face', name), back: T('sheet.behind', name)};
  const ground = (where, view) => el('div', {className: `zone ${where}`}, view && el('img', {src: src[view], alt: named[view]}));
  const other = (where, view) => press({className: `zone ${where}`, ariaLabel: named[view], onclick: () => { show(view); page.focus({preventScroll: true}); say(named[view]); }}, el('img', {src: src[view], alt: ''}));
  const hero = view => color(el('img', {className: 'hero', src: src[view], alt: named[view]}), '--wide', String(view === 'back' ? back : wide));
  // With no picture of the back, the name takes its place.
  const shout = () => { const word = title(one.name)[0].split(' ').at(-1); return color(el('span', {className: 'shout', lang: 'en', ariaHidden: 'true', textContent: word}), '--n', String(Math.max(4, word.length))); };
  const show = view => {
    page.dataset.view = view;
    page.replaceChildren(...view === 'face' ? [ground('at-face', 'face'), ...back ? [other('at-low', 'front'), other('at-side', 'back')] : [other('at-floor', 'front')]]
      : [other('at-face', 'face'), ...back ? [ground('at-low'), other('at-side', view === 'front' ? 'back' : 'front')] : [ground('at-floor'), shout()], hero(view)]);
    seen(view);
  };
  show('front'); return page;
}
function sheet(one) {
  const family = [main(one), ...main(one).versions], place = found.includes(one) ? found.indexOf(one) : found.indexOf(main(one)), out = outOf(one);
  const way = (by, d, text) => { const to = place >= 0 && found[place + by]; return to ? el('a', {className: 'way', href: address(to), ariaLabel: T(text), title: to.name}, icon(d)) : el('span', {className: 'way'}, icon(d)); };
  const said = el('p', {lang: 'en', className: 'said'}), prompt = () => { said.textContent = promptOf(one); if (clip.textContent === T('use.done')) { clip.ariaDisabled = 'false'; clip.textContent = usual(); } };
  // On a narrow screen the prompt is a bar at the bottom, and this shows its words over the button.
  let bar;
  const roll = press({className: 'roll', ariaLabel: T('sheet.prompt'), title: T('sheet.prompt'), onclick: () => { unrolled = !unrolled; rolled(); }}, icon(DOWN));
  const rolled = () => { bar.classList.toggle('open', unrolled); roll.ariaExpanded = String(unrolled); };
  const usual = () => T(host.writes ? 'use.button' : 'sheet.copy'), told = key => { clip.textContent = T(key); say(clip.textContent); };
  const clip = press({className: 'slab', onclick: () => clip.ariaDisabled === 'true' ? null : host.writes ? send() : copied()}, usual());
  const copied = async () => { told(await copy(one) ? 'sheet.copied' : 'sheet.not_copied'); clip.focus(); setTimeout(() => { clip.textContent = usual(); }, 1600); };
  // Once sent, the button waits for another prompt, so that the same one does not go twice.
  const send = async () => {
    const text = promptOf(one); clip.ariaDisabled = 'true'; told('use.wait');
    try { await chat.write(T('use.message', {text})); told('use.done'); if (promptOf(one) !== text) prompt(); } catch {
      told('use.failed'); if (host.copies) host.writes = false; setTimeout(() => { clip.ariaDisabled = 'false'; clip.textContent = usual(); }, 2500);
    }
  };
  const tags = (name, list, none, note) => {
    const all = list.map(tag => { const m = tag.match(/^(\w+) (?:hair|eyes)$/), b = color(press({onclick: () => { out.has(tag) ? out.delete(tag) : out.add(tag); refresh(); }}, m && COLORS[m[1]] && el('i'), tag), '--c', m && COLORS[m[1]]); b.tag = tag; return b; });
    const whole = press({className: 'whole', onclick: () => { const some = list.some(tag => !out.has(tag)); for (const tag of list) some ? out.add(tag) : out.delete(tag); refresh(); }});
    const refresh = () => { for (const b of all) b.ariaPressed = String(!out.has(b.tag)); whole.textContent = T(list.some(tag => !out.has(tag)) ? 'sheet.nothing' : 'sheet.all'); prompt(); }; refresh();
    return el('section', {}, el('header', {}, el('h2', {textContent: name}), list.length ? whole : null), list.length ? el('div', {className: 'tags', lang: 'en'}, ...all) : el('p', {className: 'no', textContent: none}), list.length && note ? el('p', {className: 'no', textContent: note}) : null);
  };
  const face = x => el('li', {}, color(el('a', {href: address(x), ...x === one ? {'aria-current': 'true'} : {}}, el('span', {className: 'panel'}, figure(x)), el('span', {className: 'name', lang: 'en', textContent: x.name})), '--c', accent(x)));
  let versions = null;
  if (family.length > 1) {
    const fold = family.length > VERSIONS + 1 && family.indexOf(one) < VERSIONS, list = el('ul', {className: 'faces'}, ...(fold ? family.slice(0, VERSIONS) : family).map(face));
    if (fold) list.append(el('li', {}, press({className: 'rest', onclick: () => { const rest = family.slice(VERSIONS).map(face); list.lastChild.replaceWith(...rest); rest[0].firstChild.focus(); }}, T('sheet.more', {n: number(family.length - VERSIONS)}))));
    versions = el('section', {}, el('header', {}, el('h2', {}, T('sheet.versions'), ' ', el('small', {textContent: number(family.length - 1)}))), list);
  }
  // Below the picture: where it comes from.
  const note = el('div', {className: 'note'}), seen = view => {
    const text = T(!one.picture ? 'sheet.no_picture' : !one.picture.back ? 'sheet.only_front' : view === 'back' ? 'sheet.guess' : 'sheet.made');
    const link = one.picture && (view === 'back' || !one.picture.back) && el('a', {href: danbooru(one, ' from_behind'), target: '_blank', rel: 'noopener'}, T('sheet.see_back'), icon(AWAY));
    note.replaceChildren(el('p', {}, text, ' ', one.picture && RECENT.has(one.name) ? `${T('sheet.recent')} ` : '', link || ''));
  };
  const stage = () => { seen('front'); return el('div', {className: 'stage'}, color(el('span', {className: 'cry', ariaHidden: 'true', textContent: title(one.name)[0]}), '--n', String(Math.max(5, title(one.name)[0].length))), figure(one, {size: 'large', alt: T('sheet.front', {name: one.name}), tags: true})); };
  const others = cast(one);
  $('sheet').replaceChildren(
    el('nav', {}, press({className: 'back', onclick: leave}, icon(LEFT), T('sheet.back')), way(-1, LEFT, 'sheet.before'), way(1, RIGHT, 'sheet.after')),
    el('main', {},
      el('div', {className: 'left'}, one.picture?.face ? views(one, seen) : stage(), note),
      el('div', {className: 'facts'},
        el('header', {className: 'head'}, main(one) !== one && el('a', {className: 'root', href: address(main(one)), textContent: T('sheet.version_of', {name: main(one).name})}), el('div', {className: 'titled'}, el('h1', {lang: 'en', tabIndex: -1}, ...title(one.name)), copier({className: 'take', ariaLabel: T('sheet.copy_name'), title: T('sheet.copy_name')}, one, one.name)),
          el('p', {className: 'from'}, ...one.series.map(s => press({lang: 'en', onclick: () => ofSeries(s)}, SERIES[s])), el('span', {textContent: count('posts', one.posts)}), el('span', {textContent: T('sheet.rank', {n: number(one.id + 1)})})), about(one)),
        versions, tags(T('sheet.looks'), one.looks, T('sheet.no_looks')), tags(T('sheet.clothes'), one.clothes, T('sheet.no_clothes'), T('sheet.mixed')),
        bar = el('section', {className: 'prompt'}, el('h2', {textContent: T('sheet.prompt')}), said, el('div', {}, roll, clip, el('a', {href: danbooru(one), target: '_blank', rel: 'noopener'}, T('sheet.danbooru'), icon(AWAY)))))),
    others.length ? el('section', {className: 'cast'}, el('h2', {textContent: T('sheet.cast')}), el('ul', {}, ...others.map(card))) : '');
  color($('sheet'), '--c', accent(one)); prompt(); rolled();
}
function ofSeries(series) { const {sort} = want; want = {...fresh(), sort}; want.series.add(series); $('find').value = ''; from = null; change({stay: true}); leave(); }
function leave() { if (where()) go(''); }
function show() {
  let name; try { name = decodeURIComponent(where().slice(1)).replaceAll('_', ' '); } catch { name = ''; }
  const before = current, one = BY_NAME.get(name) ?? null; if (one === before) return;
  const swap = () => {
    current = one; $('browse').hidden = !!one; $('sheet').hidden = !one; document.title = one ? `${one.name} · ${T('page.title')}` : T('page.title');
    if (one) { const y = scrollY; sheet(one); scrollTo(0, before && main(before) === main(one) && !narrow.matches ? y : 0); $('sheet').querySelector('h1').focus({preventScroll: true}); return; }
    $('sheet').replaceChildren(); const to = [before, main(before)].map(x => $('grid').querySelector(`a[href="${CSS.escape(address(x))}"]`)).find(Boolean);
    scrollTo(0, from ?? Math.max(0, $('body').offsetTop - $('top').offsetHeight)); to?.focus({preventScroll: true});
  };
  if (one) keep([one, ...seen().filter(x => x !== one)].slice(0, LAST));
  if (one && !before) { from = scrollY; hints(false); }
  // The figure goes from its card to the stage and back.
  const there = () => { const x = current ?? before, e = current ? $('sheet').querySelector('.stage, .views') : $('grid').querySelector(`a[href="${CSS.escape(address(x))}"] .panel`); return e; };
  if (!document.startViewTransition || still.matches || document.hidden) return swap();
  const old = before ? $('sheet').querySelector('.stage, .views') : one && $('grid').querySelector(`a[href="${CSS.escape(address(one))}"] .panel`); if (old) old.style.viewTransitionName = 'figure'; let next;
  const move = document.startViewTransition(() => { if (old) old.style.viewTransitionName = ''; swap(); next = there(); if (next) next.style.viewTransitionName = 'figure'; }); move.finished.finally(() => { if (next) next.style.viewTransitionName = ''; });
}
addEventListener('hashchange', show);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { if ($('tune').ariaExpanded === 'true') tune(false); else if (current) leave(); return; }
  if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || e.target.closest?.('input,select,textarea')) return;
  if (e.key === '/' && !current) { e.preventDefault(); $('find').focus(); suggest(); }
  if (current && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) $('sheet').querySelectorAll('.way')[+(e.key === 'ArrowRight')].click();
});
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
// `?name=` opens a sheet, and the other words are the filters. In a chat, the tool that opened the page says them.
const asked = chat ? (await chat.wanted).query ?? '' : location.search, first = BY_NAME.get(new URLSearchParams(asked).get('name')?.replaceAll('_', ' '));
if (first) { if (chat) spot = address(first); else history.replaceState(null, '', `${location.pathname}${asked}${address(first)}`); }
recall(asked); change({stay: true}); show();
