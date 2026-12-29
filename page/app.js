const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const k in props) k in e ? e[k] = props[k] : e.setAttribute(k, props[k]); e.append(...kids.filter(k => k != null)); return e; };
const press = (props, ...kids) => el('button', {type: 'button', ...props}, ...kids);
const icon = d => { const n = 'http://www.w3.org/2000/svg', s = document.createElementNS(n, 'svg'), p = document.createElementNS(n, 'path'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); p.setAttribute('d', d); s.append(p); return s; };
const LEFT = 'M15 5l-7 7 7 7', RIGHT = 'M9 5l7 7-7 7', DOWN = 'M6 9l6 6 6-6', CROSS = 'M6 6l12 12M18 6L6 18', LENS = 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.3 15.3L20 20', PLUS = 'M12 5v14M5 12h14', PERSON = 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4.5 20.5c.6-4 3.5-6 7.5-6s6.9 2 7.5 6';
const say = text => { $('live').textContent = ''; requestAnimationFrame(() => { $('live').textContent = text; }); };
const narrow = matchMedia('(max-width:779px)'), still = matchMedia('(prefers-reduced-motion:reduce)');
const EASE = 'cubic-bezier(.22,1,.36,1)';
// The longest word of a name sets how big it can be written in its frame.
const label = tag => { const e = el('span', {lang: 'en'}, ...tag.split(/(?<=\w-)(?=\w)/).flatMap((x, i) => i ? [el('wbr'), x] : [x])); e.style.setProperty('--w', Math.max(5, ...tag.split(/ |(?<=\w-)(?=\w)/).map(x => x.length))); return e; };

/* ---- what is fetched: three tries, since the dataset refuses for a while whoever asks too much, and a phone loses its network ---- */
const rest = ms => new Promise(go => setTimeout(go, ms));
async function read(where, heard = () => {}, tries = 3) {
  try {
    const x = await fetch(where(), {signal: AbortSignal.timeout(30000)}); if (!x.ok) throw new Error(`${where()}: ${x.status}`);
    heard(x.headers); return await x.json();
  } catch (e) { if (tries < 2 || barred.has('connect-src')) throw e; await rest(tries > 2 ? 1000 : 4000); return read(where, heard, barred.has('connect-src') ? 1 : tries - 1); }
}
// Asks until it comes: each time it does not, says so and waits for the button.
async function insist(get, text, button) {
  const page = document.documentElement;
  for (;;) try { return await get(); } catch {
    const loading = [...$('sheet').childNodes]; page.classList.add('failed'); chat?.size(200);
    await new Promise(go => $('sheet').replaceChildren(el('div', {className: 'empty', role: 'alert'}, ...barred.has('connect-src') ? elsewhere(T('page.barred')) : [el('p', {textContent: text()}), press({className: 'slab', onclick: go}, button())])));
    waited = true; $('sheet').replaceChildren(...loading); page.classList.remove('failed'); chat?.size();
  }
}

/* ---- what the program that shows this page does not let it load: known by the kind, as the browser tells it ---- */
const barred = new Set(), chat = window.chat;
let unseen = () => {}, waited = false;
document.addEventListener('securitypolicyviolation', e => {
  if (e.disposition !== 'enforce' || !e.blockedURI.startsWith(new URL(DATA).origin)) return;
  const kind = e.effectiveDirective, known = barred.has(kind); barred.add(kind); if (kind === 'img-src' && !known) unseen();
});
// The way to the public page, at the same tags.
const elsewhere = text => {
  const url = new URL(document.querySelector('link[rel=canonical]').href); if (wanted?.length) { url.searchParams.set('tags', wanted.join()); if (idea) url.searchParams.set('for', idea); }
  return [el('p', {textContent: text}), el('a', {className: 'slab', href: url.href, target: '_blank', rel: 'noopener', textContent: T('page.elsewhere'), onclick: async e => { if (!host.links) return; e.preventDefault(); const link = e.currentTarget; await chat.link(url.href).catch(() => { if (!link.nextSibling) link.after(el('code', {textContent: url.href})); }); }})];
};
let DATA = document.querySelector('meta[name=dataset]').content, wanted, idea;

/* ---- texts: a table a language in locales/, the chat's or the reader's own when there is one and English when not ---- */
const host = await chat?.opened ?? {};
// In a chat the tables come in the page itself.
const inside = JSON.parse($('texts')?.textContent ?? 'null');
const TABLES = document.querySelector('meta[name=languages]').content.split(' '), table = name => inside ? inside[name] : read(() => `locales/${name}.json`).catch(() => null);
let LANG = [host.language, ...navigator.languages].filter(Boolean).map(want => TABLES.find(x => x === want) ?? TABLES.find(x => x.split('-')[0] === want.split('-')[0])).find(Boolean) ?? 'en';
const [english, theirs] = await insist(async () => {
  const both = await Promise.all([table('en'), LANG === 'en' ? null : table(LANG)]); if (!both.some(Boolean)) throw new Error('no texts'); return both;
}, () => 'Tagbook did not load.', () => 'Try again');
if (!theirs) LANG = 'en';
// What a table lacks is said in English.
const TEXTS = {...english, ...theirs};
const T = (key, what = {}) => (TEXTS[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => what[name]);
const number = n => n.toLocaleString(LANG), plural = new Intl.PluralRules(LANG), form = (key, n) => TEXTS[`${key}.zero`] && n === 0 ? 'zero' : plural.select(n), count = (key, n) => T(TEXTS[`${key}.${form(key, n)}`] ? `${key}.${form(key, n)}` : `${key}.other`, {n: number(n)});
const listed = all => new Intl.ListFormat(LANG).format(all);
document.documentElement.lang = LANG;
for (const e of document.querySelectorAll('[data-text]')) e.textContent = T(e.dataset.text);
for (const e of document.querySelectorAll('[data-label]')) e.ariaLabel = T(e.dataset.label);
$('find').placeholder = T('search.placeholder'); document.querySelector('meta[name=description]').content = T('page.description');

/* ---- everything is in the dataset: the lists, and a file a picture ---- */
const files = {};
// All of it comes from the commit of the first file, so that an update meanwhile mixes nothing.
const pin = headers => { const at = headers.get('x-repo-commit'); if (at) DATA = DATA.replace(/\/resolve\/main\/$/, `/resolve/${at}/`); };
const load = name => files[name] ??= read(() => `${DATA}${name}`, pin).catch(e => { delete files[name]; throw e; });
const again = go => press({className: 'slab', onclick: go}, T('page.again'));
// Known before the data comes, so that the way to the public page has them even when it does not.
load('tagbook/index.json').catch(() => {});
const query = new URLSearchParams(location.search);
({tags: wanted = [], idea} = await chat?.wanted ?? {tags: query.get('tags')?.split(','), idea: query.get('for')});
const start = async () => { const index = await load('tagbook/index.json'); return [index, await load('pictures.json')]; };
const [{names: NAMES, homes: HOMES, posts: POSTS, moods: MOODS, tree: TREE, former: FORMER = {}, retired: RETIRED = {}}, LOOKS] = await insist(start, () => T('page.failed'), () => T('page.again'));
for (const [whose, tags] of Object.entries(LOOKS)) for (const a of Object.values(tags)) a.whose = whose;

/* ---- the wiki's outline, with the tags of the chat in front, or the ones of the address: ?tags=smirk,pout&for=an+idea ---- */
// A name is a number of NAMES; what a tag means and goes with comes later, 250 tags at a time.
const TAGS = Object.fromEntries(NAMES.map((tag, id) => [tag, {tag, id, posts: POSTS[id], mood: MOODS[id]}]));
// The names that are not of the wiki are the page's own, in its language.
for (const g of TREE) { g.slug = g.own ?? g.group; if (g.own) g.group = T(`group.${g.own}`); for (const s of g.sections) if (s.own) s.name = T(`group.${s.own}`); }
for (const g of TREE) for (const s of g.sections) s.tags = s.tags.map(x => x.length ? [NAMES[x[0]], x[1]] : [NAMES[x], 0]);
// A tag the wiki files nowhere is shown in the group it was placed near, in a section of its own.
{
  const loose = TREE.find(g => g.own === "no_group"), kept = [];
  for (const s of loose?.sections ?? []) {
    const group = !s.own && TREE.find(g => g.group === s.name);
    if (!group) { kept.push(s); continue; }
    group.sections.push({name: T('group.near'), own: 'near', level: 0, size: s.size, tags: s.tags});
    group.size += s.tags.length;
    for (const [tag] of s.tags) HOMES[TAGS[tag].id] = TREE.indexOf(group);
  }
  if (loose) { loose.sections = kept; loose.size = kept.reduce((n, s) => n + s.tags.length, 0); }
}
// Danbooru renames tags: an address made before still opens them.
const TODAY = Object.fromEntries(Object.entries(FORMER).flatMap(([id, names]) => names.map(([name]) => [name, NAMES[id]])));
wanted = [...new Set(wanted.map(t => t.trim().toLowerCase().replace(/_/g, ' ')).map(t => TODAY[t] ?? t))].filter(t => Object.hasOwn(TAGS, t));
const GROUPS = [...wanted.length ? [{group: T('group.suggestions'), slug: 'suggestions', own: true, sections: [{name: idea ? `“${idea}”` : T('group.from_chat'), own: true, level: 0, tags: wanted.map(t => [t, 0])}]}] : [], ...TREE];
// Where the page opens when its address says nothing.
const HOME = wanted.length ? GROUPS[0] : TREE.find(g => g.group === 'Face tags') ?? TREE[0];
TREE.forEach((g, i) => { const up = []; for (const s of g.sections) { up.length = s.level; s.up = [...up]; up.push(s); s.of = g; for (const [t] of s.tags) if (HOMES[TAGS[t].id] === i) TAGS[t].where ??= s; } });
const tongue = x => x.own ? LANG : 'en';

/* ---- pictures, cut out of their ground: big or small, fetched as they come near ---- */
const chunk = tag => `tagbook/t/${Math.floor(TAGS[tag].id / 250)}.json`;
const MORE = {}, learn = tag => load(chunk(tag)).then(part => Object.assign(MORE, part));
function learnt(tag) {
  const t = TAGS[tag], m = MORE[t.id]; if (t.goes) return true; if (!m) return false;
  t.about = m[0];
  // Related tags follow the group the page shows them in, which can differ from the one of the build.
  const goes = new Map();
  for (const [, ...ids] of m[1]) for (const i of ids) {
    const name = TREE[HOMES[i]]?.group; if (!name) continue;
    if (!goes.has(name)) goes.set(name, []);
    goes.get(name).push(NAMES[i]);
  }
  t.goes = Object.fromEntries(goes); return true;
}
// Goes on once what these tags mean is here, or without it when it takes long: it comes in later. Only the last thing asked for counts.
let asking = 0;
function when(tags, go, late = () => { if (tags.includes(one)) fresh(); }) {
  const mine = ++asking; if (tags.every(learnt)) return go();
  for (const t of tags) TAGS[t].lost = false;
  let gone = false; const on = () => { if (!gone && mine === asking) { gone = true; go(); } }, soon = setTimeout(on, 250);
  Promise.allSettled(tags.map(learn)).then(() => {
    clearTimeout(soon); for (const t of tags) TAGS[t].lost = !learnt(t);
    if (!gone) on(); else late();
  });
}
// Draws the open tag again without taking the focus from who is in it.
function fresh() { const kept = $('stage').contains(document.activeElement); stage(); if (kept) $('stage').querySelector('h1').focus({preventScroll: true}); }
// A tag shows the person in view; while that person has no picture of it, the first who has one lends it, in grey, someone of the same sex before the others. A picture of nobody is everyone's.
const shows = (p, tag) => barred.has('img-src') ? null : p.art?.[tag] ?? LOOKS.anyone?.[tag], owner = tag => shows(who(), tag) ? who() : [true, false].map(same => PEOPLE.find(p => (p.tags[0] === who().tags[0]) === same && shows(p, tag))).find(Boolean);
const art = tag => { const p = owner(tag); return p ? shows(p, tag) : null; }, lent = tag => { const p = owner(tag); return p && p !== who() ? p : null; };
const lentBy = tag => T(`person.${lent(tag).id}.picture`), lentTo = tag => lent(tag) ? el('i', {className: 'hid', textContent: `, ${lentBy(tag)}`}) : null;
// The picture of two tags together, kept under both names in order; only the person in view shows it.
const joint = (a, b) => shows(who(), [a, b].sort().join(', '));
const file = (a, big) => `${DATA}${a.whose}/${big ? '' : 'small/'}${a.file[0]}/${a.file}.avif`, got = new Set();
const fetched = src => got.has(src) ? null : new Promise((ok, no) => { const i = new Image(); i.onload = () => { got.add(src); ok(); }; i.onerror = no; i.src = src; });
const from = img => file(img.art, img.big), fill = img => { img.src = from(img); };
const put = async img => { try { const src = from(img), small = file(img.art), wait = fetched(src); if (wait) { if (img.big && got.has(small)) img.src = small; await wait; img.classList.add('late'); } fill(img); } catch { if (img.isConnected && (img.tries = (img.tries ?? 0) + 1) < 5) setTimeout(() => near.observe(img), 2000 * img.tries); } };
// A name that takes two lines or more would cover what the picture shows: the picture stops above it. Measured all together, then set.
const near = new IntersectionObserver(list => {
  const come = list.filter(x => x.isIntersecting).map(x => x.target), tall = come.map(img => { const name = img.nextElementSibling; return name?.tagName === 'SPAN' && !img.matches('.t') && name.offsetHeight > Math.max(34, img.parentElement.clientHeight / 4) ? name.offsetHeight : 0; });
  come.forEach((img, i) => { near.unobserve(img); if (tall[i]) img.style.height = `calc(100% - ${tall[i]}px)`; put(img); });
}, {rootMargin: '500px'});
const pic = (tag, big, other) => { const i = el('img', {alt: '', decoding: 'async', draggable: false}); i.art = other ?? art(tag); i.big = big; i.classList.toggle('loan', !other && !!lent(tag)); if (i.art.side) i.classList.add(...i.art.side.split(' ')); near.observe(i); return i; };

/* ---- a change of view shows at once and fades in, so that nothing pressed meanwhile is lost ---- */
function swap(change) {
  change(); if (still.matches) return;
  // Pictures already here come with it; the others fade in on their own.
  for (const i of document.querySelectorAll('main img:not([src])')) { const b = i.getBoundingClientRect(); if (b.bottom > 0 && b.top < innerHeight && got.has(from(i))) { near.unobserve(i); fill(i); } }
  $('sheet').animate({opacity: [.25, 1]}, {duration: 200, easing: EASE});
}
// Near places are scrolled to; far ones are faded to.
function glide(y) {
  if (still.matches) return scrollTo(0, y);
  if (Math.abs(y - scrollY) > innerHeight * 1.5) swap(() => scrollTo(0, y)); else scrollTo({top: y, behavior: 'smooth'});
}

/* ---- who is in the pictures: adults only, since some tags here are sexual ---- */
const PEOPLE = [
  {id: 'young-woman', tags: ['1girl'], text: 'adult woman in her twenties'}, {id: 'adult-woman', tags: ['1girl', 'mature female']}, {id: 'old-woman', tags: ['1girl', 'old woman']},
  {id: 'young-man', tags: ['1boy'], text: 'adult man in his twenties'}, {id: 'adult-man', tags: ['1boy', 'mature male']}, {id: 'old-man', tags: ['1boy', 'old man']}]
  .map(p => ({...p, name: T(`person.${p.id}`), age: T(`person.${p.id}.age`), art: LOOKS[p.id]}));
const DRAWN = PEOPLE.filter(p => Object.keys(p.art ?? {}).length);   // nobody else can be chosen
// `asked` goes to the chat, so that a pose alone can go too; until someone is, the pictures show the one drawn.
let asked = null;
const who = () => asked ?? DRAWN[0], words = p => [...p.tags, p.text].filter(Boolean).join(', ');
function person(p) {
  const old = asked, sheet = group; asked = p === asked ? null : p;
  if (group.flow) redraw(true);
  else {
    // the sheet changes height with who has pictures: the first tile in view stays where it is
    const y = scrollY, tiles = () => [...document.querySelectorAll('#sheet .tile')], n = tiles().findIndex(t => t.getBoundingClientRect().top >= shade()), at = n < 0 ? 0 : tiles()[n].getBoundingClientRect().top;
    group = null; show(sheet, null, y); stage(); if (y && n >= 0) scrollTo({top: scrollY + tiles()[n].getBoundingClientRect().top - at, behavior: 'instant'}); tray();
  }
  const gone = one && lent(one) ? `; ${lentBy(one)}` : '';
  say(T(asked ? 'picked.added' : 'picked.taken', {what: (asked ?? old).name}) + gone);
}
function ask(on) { const b = $('stage').querySelector('.who'), l = $('people'); if (l.hidden === !on) return; l.hidden = !on; b.setAttribute('aria-expanded', on); if (on) (l.querySelector('[aria-pressed=true]') ?? l.querySelector('.shown')).focus({preventScroll: true}); }
const people = () => el('div', {className: 'people', id: 'people', hidden: true}, ...[['1girl', T('person.woman')], ['1boy', T('person.man')]].map(([sex, name]) => [name, DRAWN.filter(p => p.tags[0] === sex)]).filter(([, some]) => some.length).map(([name, some]) =>
  el('div', {role: 'group', ariaLabel: name}, el('b', {ariaHidden: 'true', textContent: name}), ...some.map(p => press({className: p === who() ? 'shown' : '', ariaPressed: p === asked, onclick: () => { person(p); $('stage').querySelector('.who').focus({preventScroll: true}); }}, p.age)))));

/* ---- the open tag, alone or drawn together with one of the scene ---- */
let group, here, sent, one = (HOME.sections.flatMap(s => s.tags).find(t => art(t[0])) ?? HOME.sections.find(s => s.tags.length).tags[0])[0];
// `mate`: the tag of the scene that the picture has too. `wish`: the one asked for, or null for none. On a phone the tag opens in a panel, which `shut` hides and `large` makes tall.
let mate, wish, shut = true, large = false;
const picked = [];
const has = t => picked.includes(t);
const month = day => new Date(`${day}T12:00`).toLocaleDateString(LANG, {month: 'long', year: 'numeric'});
// What the tag was called before, for the models that learned it then, and whether Danbooru stopped using it.
function past(t) {
  const said = (FORMER[t.id] ?? []).map(([name, day]) => { const [a, z] = T('tag.former', {day: month(day), name: '\n'}).split('\n'); return el('p', {}, a, el('b', {lang: 'en', textContent: name}), z); });
  if (RETIRED[t.id]) said.push(el('p', {textContent: T('tag.retired', {day: month(RETIRED[t.id])})}));
  return said.length ? el('div', {className: 'past'}, ...said) : null;
}
function stage() {
  const t = TAGS[one], on = has(one), s = $('stage'), where = group.sections.find(s => s.of && s.tags.some(x => x[0] === one)) ?? t.where;
  // The tags of the scene it has a picture with, the last one added first: that is the one shown, until another or none is asked for.
  const mates = picked.filter(x => x !== one && joint(one, x)).reverse(); if (wish && !mates.includes(wish)) wish = undefined;
  mate = wish === undefined ? mates[0] : wish;
  // The picture comes in only when it changes.
  const key = [one, mate, who().name].join(), same = s.dataset.key === key; s.dataset.key = key;
  s.className = `${same ? 'same' : ''} ${shut ? 'shut' : ''} ${large ? 'large' : ''}`;
  const focus = kind => s.querySelector(kind)?.focus({preventScroll: true});
  s.replaceChildren(
    el('div', {className: 'view'}, el('div', {className: `scene ${t.mood ?? ''}`, ariaHidden: 'true'}, mate || art(one) ? pic(one, true, mate && joint(one, mate)) : Object.assign(label(one), {className: `none ${one.length > 19 ? 'long' : ''}`})),
      mate || art(one) ? press({className: 'zoom', ariaExpanded: large, ariaLabel: T(large ? 'tag.shrink' : 'tag.enlarge'), onclick: () => { large = !large; stage(); focus('.zoom'); }}) : null),
    press({className: `slab pick ${on ? 'on' : ''}`, title: T(on ? 'tag.unpick' : 'tag.pick'), onclick: () => { pick(one, !on); focus('.pick'); }}, T(on ? 'tag.unpick' : 'tag.pick')),
    mates.length ? el('div', {className: 'joint', role: 'group', ariaLabel: T('tag.in_picture')}, el('span', {lang: 'en', textContent: one}), el('i', {textContent: '+'}),
      ...mates.map((x, i) => press({lang: 'en', ariaPressed: x === mate, onclick: () => { const at = s.querySelector('.joint').scrollTop; wish = x === mate ? null : x; stage(); s.querySelector('.joint').scrollTop = at; s.querySelectorAll('.joint button')[i].focus({preventScroll: true}); }}, x))) : '',
    el('div', {className: 'words'},
      el('div', {className: 'path'}, press({className: 'where', onclick: () => { asking++; leave(); quit(); show(where.of, where); }}, el('span', {lang: tongue(where.of), textContent: where.of.group}), ' › ', el('span', {lang: tongue(where), textContent: where.name})),
        !mate && lent(one) ? el('span', {className: 'lender', textContent: lentBy(one).replace(/^./, x => x.toLocaleUpperCase(LANG))}) : null,
        barred.has('img-src') ? null : press({className: 'who', title: who().name, ariaExpanded: false, ariaLabel: T('person.whose', {name: who().name}), onclick: () => ask($('people').hidden)}, icon(PERSON)), people()),
      el('h1', {lang: 'en', tabIndex: -1}, one),
      t.lost ? el('div', {className: 'lost'}, el('p', {textContent: T('tag.failed')}), again(() => { when([one], stage); stage(); })) : el('p', {className: 'about', lang: 'en', textContent: t.about}),
      t.goes ? past(t) : null),
    press({className: 'close', ariaLabel: T('page.close'), onclick: () => { shut = true; large = false; stage(); [...$('sheet').querySelectorAll('.tile')].find(b => b.tag === one)?.focus({preventScroll: true}); }}, icon(CROSS)));
  beside(); framed(); measure();
}
// The other tags of the scene, in panels beside the large picture: two that have a picture together share one. Those with fewest partners choose first, so that more of them find one.
function panels() {
  const rest = picked.filter(x => x !== one && x !== mate), partners = t => rest.filter(x => x !== t && joint(t, x)), free = new Set(rest), all = [];
  for (const t of rest.map(t => [t, partners(t).length]).sort((a, b) => a[1] - b[1]).map(([t]) => t)) {
    if (!free.delete(t)) continue;
    const other = partners(t).find(x => free.has(x)); free.delete(other);
    if (other || art(t)) all.push([t, other].filter(Boolean).sort((a, b) => rest.indexOf(a) - rest.indexOf(b)));
  }
  return {rest, all: all.sort((a, b) => rest.indexOf(a[0]) - rest.indexOf(b[0]))};
}
// As many as the height has room for: the ones of two tags first, then the last added. The others are a number.
let held;
const holds = () => Math.max(0, Math.min(3, Math.floor(($('stage').querySelector('.view').clientHeight - 38) / 110)));
function beside() {
  const view = $('stage').querySelector('.view'), {rest, all} = panels(); held = holds();
  const some = new Set([...all].reverse().sort((a, b) => b.length - a.length).slice(0, held)), left = rest.filter(t => ![...some].flat().includes(t));
  view.querySelector('.beside')?.remove(); view.classList.toggle('shared', some.size > 0); if (!some.size) return;
  view.append(el('div', {className: 'beside', role: 'group', ariaLabel: T('picked.label')}, ...all.filter(x => some.has(x)).map(([t, other]) => press({className: `panel ${TAGS[t].mood ?? TAGS[other]?.mood ?? ''}`, onclick: () => open(t, null, other)}, pic(t, false, other && joint(t, other)), label(other ? `${t} + ${other}` : t), other ? null : lentTo(t))),
    left.length ? el('b', {title: listed(left), textContent: `+${number(left.length)}`}) : null));
}
// `other`: the tag to show it with, when it comes from a panel of the two.
function open(tag, tile, other) { const inside = $('stage').contains(document.activeElement); when([tag], () => { opened(tag, tile, other); if (inside) $('stage').querySelector('h1').focus({preventScroll: true}); }); }
function opened(tag, tile, other) {
  // The second press of a double one on the button that has just brought these tiles.
  if (group.flow && performance.now() - flow.since < 350) return;
  const y = tile?.getBoundingClientRect().top; document.body.classList.remove('seek'); one = tag; wish = other; shut = false; stage(); marks();
  const by = askers(tag), l = $('picked'); say([mate ? `${tag} + ${mate}` : tag, by.length ? T('scene.goes_with', {tags: listed(by)}) : ''].filter(Boolean).join(', '));
  // One of the tags that ask for it is in sight in the scene.
  const all = [...l.children].filter(li => by.includes(li.tag)); if (all.length && !all.some(li => li.offsetLeft >= l.scrollLeft && li.offsetLeft + li.offsetWidth <= l.scrollLeft + l.clientWidth)) l.scrollLeft = all[0].offsetLeft - 24;
  // The tile pressed stays where it was, in sight below the open tag.
  if (tile) { scrollBy(0, tile.getBoundingClientRect().top - y); tile.scrollIntoView({block: 'nearest'}); }
}

/* ---- what goes with the scene: a sheet of its own, with a row for each group ---- */
// `from`: the group it was opened from. `order`: the groups, which keep their places while the scene is the same or changes from here. `kept`: the tags of the rows from which one was added. `wide`: the rows shown whole. `all`: whether every group is shown.
const FIRST = 10, flow = {from: null, scene: '', order: [], kept: {}, wide: new Set(), all: false, rows: [], since: 0, pushed: false};
// One of each kind first: the first row has pants, not pants in three colours.
function varied(tags) { const kinds = new Set(), first = [], rest = []; for (const t of tags) { const kind = t.split(' ').at(-1); (kinds.has(kind) ? rest : first).push(t); kinds.add(kind); } return [...first, ...rest]; }
// By group, first what goes with most of the scene, then what goes with it best; names without a picture last.
function suits() {
  const sum = new Map();
  for (const t of picked) for (const [g, tags] of Object.entries(TAGS[t].goes ?? {})) tags.forEach((x, i) => {
    if (has(x)) return; if (!sum.has(g)) sum.set(g, new Map()); const n = sum.get(g).get(x) ?? [0, 0]; sum.get(g).set(x, [n[0] + 1, n[1] + 1 / (i + 3)]);
  });
  return new Map([...sum].map(([g, tags]) => { const all = varied([...tags].sort(([, a], [, b]) => b[0] - a[0] || b[1] - a[1]).map(([x]) => x)); return [g, [...all.filter(art), ...all.filter(x => !art(x))]]; }));
}
// The strongest groups first: those the scene has a tag of come after the others, and those outside the wiki at the end.
function ranked(found) {
  const own = new Set(TREE.filter(g => g.own).map(g => g.group)), used = new Set(picked.map(t => TREE[HOMES[TAGS[t].id]]?.group));
  const worth = g => found.get(g).slice(0, 12).filter(art).reduce((n, x) => n + picked.filter(t => TAGS[t].goes?.[g]?.includes(x)).length, 0) - (own.has(g) ? 2e4 : used.has(g) ? 1e4 : 0);
  return [...found.keys()].map(g => [g, worth(g)]).sort((a, b) => b[1] - a[1]).map(([g]) => g);
}
// Opens the sheet, or draws it again when the scene changes: `at` is the row the change came from, which keeps its tags, and the page stays where it was.
function relate(at, y) {
  if (!picked.length) return unrelate();
  if (at === undefined) flow.since = performance.now();
  when([...new Set([...picked, one])], () => related(at, y), () => { if (group.flow) related(null); });
}
function related(at, y) {
  const found = suits(), now = picked.join(), again = group.flow && y === undefined;
  if (!flow.order.length || !again && now !== flow.scene) Object.assign(flow, {order: ranked(found), kept: {}, wide: new Set(), all: false});
  flow.scene = now; if (at) flow.kept[at] ??= group.sections.find(s => s.name === at)?.tags.map(x => x[0]);
  for (const [g, tags] of Object.entries(flow.kept)) if (tags) found.set(g, tags);
  flow.order.push(...[...found.keys()].filter(g => !flow.order.includes(g)));
  flow.rows = flow.order.filter(g => found.get(g)?.length).map(g => ({name: g, own: TREE.find(x => x.group === g).own, level: 0, tags: found.get(g).map(x => [x, 0])}));
  if (!group.flow) {
    if (!before?.flow) flow.from = before ?? group;
    quit();
    // In a chat Back is the chat's.
    if (!flow.pushed && !chat) try { history.scrollRestoration = 'manual'; history.pushState(null, '', location.href); flow.pushed = true; } catch { /* a page that may not change its address */ }
  }
  redraw(again, y);
}
// The same sheet with other rows: what was in sight and what had the focus stay so.
function redraw(again, y) {
  const rows = () => [...$('sheet').children].filter(e => e.of), keys = e => [...e.querySelectorAll('.tile')].map(b => b.tag).join(), was = new Map(rows().map(e => [e.of.name, keys(e)]));
  const mark = again && rows().find(e => e.getBoundingClientRect().bottom > shade() + 40), top = mark && mark.getBoundingClientRect().top;
  const active = document.activeElement, focus = active.closest('.tile')?.tag, corner = active.matches('.pick'), off = [...$('picked').querySelectorAll('.off')].indexOf(active);
  show({group: T('scene.suits'), own: true, flow: true, sections: flow.rows.slice(0, flow.all ? undefined : FIRST)}, null, y ?? (again ? scrollY : 0));
  const rest = flow.all ? 0 : flow.rows.length - FIRST; if (rest > 0) $('sheet').append(press({className: 'groups', onclick: () => { flow.all = true; redraw(true); }}, count('scene.groups', rest), icon(DOWN)));
  const same = mark && rows().find(e => e.of.name === mark.of.name); if (same) scrollBy({top: same.getBoundingClientRect().top - top, behavior: 'instant'});
  for (const i of $('sheet').querySelectorAll('img:not([src])')) if (got.has(from(i))) { near.unobserve(i); fill(i); }
  if (!still.matches) for (const e of rows()) if (!again || was.get(e.of.name) !== keys(e)) e.animate({opacity: [.25, 1]}, {duration: 200, easing: EASE});
  stage(); marks(); tray();
  const back = focus ? [...$('sheet').querySelectorAll('.tile')].find(b => b.tag === focus) : corner ? $('stage').querySelector('.pick') : off >= 0 ? $('picked').querySelectorAll('.off')[off] : null; back?.focus({preventScroll: true});
}
// Back to the group it was opened from, by the way of the browser's Back when it is one step of it.
function unrelate() { if (flow.pushed) history.back(); else left(); }
function left() {
  const g = flow.from, last = picked.at(-1); asking++; shut = true;
  swap(() => { show(g, null, g.y); if (g.sections.some(s => s.tags.some(t => t[0] === last))) one = last; stage(); marks(); tray(); if (document.activeElement === document.body) (narrow.matches ? $('menu') : $('stage').querySelector('.pick')).focus({preventScroll: true}); });
}
// As many tiles as go in one row, and the others when asked.
const fit = () => { const n = narrow.matches ? 3 : Math.floor(($('sheet').clientWidth + 7) / 135); return n < 3 ? 4 : n; };
function shelf(e, s, tile) {
  const n = fit(), name = e.firstChild, all = flow.wide.has(s.name), rest = s.tags.length - n; $('sheet').style.setProperty('--n', n); e.classList.toggle('short', s.tags.length < 3);
  const text = all ? T('group.less') : T('group.more', {n: number(rest)}), turn = () => {
    flow.wide[all ? 'delete' : 'add'](s.name); shelf(e, s, tile); marks();
    if (all && name.getBoundingClientRect().top < shade()) scrollBy({top: name.getBoundingClientRect().top - shade(), behavior: 'instant'});
    e.querySelector('.more').focus({preventScroll: true}); };
  e.replaceChildren(name, ...rest > 0 ? [press({className: 'more', ariaExpanded: all, ariaLabel: `${text}, ${s.name}`, onclick: turn}, text, icon(DOWN))] : [], el('div', {className: 'tiles'}, ...s.tags.slice(0, all ? undefined : n).map(tile)));
}
// The tags of the scene that go with this one, which is open or pointed at: the others go dim.
const askers = x => group.flow && !has(x) ? picked.filter(t => Object.values(TAGS[t].goes ?? {}).some(tags => tags.includes(x))) : [];
function lit(x) { const by = askers(x); for (const li of $('picked').children) li.classList.toggle('dim', by.length > 0 && !!li.tag && ![...by, one, mate].includes(li.tag)); }

/* ---- the sheet of a group ---- */
function marks() {
  for (const b of $('sheet').querySelectorAll('.tile')) { const on = b.tag === one; b.classList.toggle('open', on); const got = has(b.tag); b.classList.toggle('on', got); b.querySelector('.say')?.remove(); if (got) b.append(el('i', {className: 'say', textContent: T('picked.mark')})); if (on) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); }
  // One frame of each grid takes Tab; the arrows go to the others.
  for (const g of $('sheet').querySelectorAll('.tiles')) { const all = [...g.querySelectorAll('.tile')], at = all.find(b => b.tag === one) ?? all[0]; for (const b of all) b.tabIndex = b === at ? 0 : -1; }
}
// Remembers the place in a group being left, and the tag open there if it is one of its own.
function leave() { if (!group || group.left) return; group.left = true; group.y = sent?.[2] ? sent[1] : scrollY; if (group.sections.some(s => s.tags.some(t => t[0] === one))) group.one = one; }
// Names without a picture take low frames of their own: those after the last picture, or all of them where pictures are few.
function grids(tags) {
  const has = tags.filter(t => art(t[0])), end = tags.findLastIndex(t => art(t[0])) + 1;
  const parts = has.length && has.length < 4 && tags.length > 6 ? [[...has, ...tags.filter(t => !art(t[0]))]] : has.length && has.length < end / 2 ? [has, tags.filter(t => !art(t[0]))] : end && tags.length - end > 3 ? [tags.slice(0, end), tags.slice(end)] : [tags];
  return parts.filter(x => x.length).map((x, i) => Object.assign([...x], {low: !has.length || i > 0 || has.length < 4 && tags.length > 6}));
}
// A long list of a search shows its first ones, and the rest when asked.
function some(box, all, max, made) {
  box.append(...all.slice(0, max).map(made)); if (all.length <= max) return box;
  let n = max; const rest = press({className: 'rest', onclick: () => { const at = n; n = Math.min(n + 600, all.length); rest.before(...all.slice(at, n).map((x, i) => made(x, at + i))); tally(); marks(); box.children[at].focus({preventScroll: true}); if (n === all.length) rest.remove(); }}), tally = () => { rest.textContent = T('group.more', {n: number(all.length - n)}); };
  tally(); box.append(rest); return box;
}
// A sheet of thousands comes in parts, from the top down: what is in sight at once, the others right after, or as soon as one is needed.
let coming = [], pause;
function bring(enough) {
  clearTimeout(pause); let n = 0; while (coming.length && !enough(n)) n += coming.shift()(); marks();
  if (coming.length) pause = setTimeout(() => bring(n => n >= 400), 30); return n;
}
const whole = () => { if (coming.length) bring(() => false); };
function show(to, section, y) {
  index(false); atlas(false); leave(); went(to); document.documentElement.classList.toggle('related', !!to.flow);
  if (to !== group) {
    group = to; coming = [];
    const all = [...new Set(to.sections.flatMap(s => s.tags.map(t => t[0])))].filter(art).sort((a, b) => TAGS[b].posts - TAGS[a].posts), star = new Set(to.own ? [] : all.slice(0, Math.ceil(all.length / 14)));
    $('sheet').replaceChildren();
    for (const s of to.sections) {
      const e = el('section', {className: s.tags.length ? '' : 'bare'}, el(s.level ? 'h3' : 'h2', {lang: tongue(s), textContent: s.name})); e.of = s;
      coming.push(() => { $('sheet').append(e); return 4; });
      for (const tags of grids(s.tags)) {
        const few = to.own && !to.places && s.tags.length === 9, box = el('div', {className: `tiles ${few ? 'few' : ''} ${tags.low ? 'names' : ''}`});
        // Among the suggestions a tile shows the tag as it goes in the scene, with the last one it has a picture with.
        const beside = t => to.flow && picked.filter(x => x !== t).map(x => joint(t, x)).findLast(Boolean) || null;
        const tile = ([t, deep], n) => { const img = art(t), big = img && !tags.low && (!deep && tags[n + 1]?.[1] || star.has(t));
          const b = Object.assign(press({className: `tile ${TAGS[t].mood ?? ''} ${img ? '' : 'text'}`, tabIndex: -1, onpointerenter: e => { learn(t).catch(() => {}); if (e.pointerType === 'mouse') lit(t); }, onpointerleave: () => lit(one), ondblclick: () => { if (!has(t)) into(t, s.name); }, onclick: e => e.detail || t !== one ? open(t, e.currentTarget) : $('stage').querySelector('.pick').focus()}, img ? pic(t, big || few, beside(t)) : null, label(t), lentTo(t)), {tag: t});
          // For a mouse only: on the keyboard the open tag has the same button.
          return el('div', {className: `cell ${big ? 'big' : ''}`}, b, el('i', {className: 'plus', ariaHidden: 'true', onclick: () => into(t, s.name)}, icon(PLUS))); };
        if (to.flow) { coming.push(() => { shelf(e, s, tile); return 6; }); continue; }
        if (to.places) coming.push(() => { e.append(some(box, tags, 120, tile)); return box.children.length; });
        else for (let at = 0; at < tags.length; at += 300) coming.push(() => { const part = tags.slice(at, at + 300); box.append(...part.map((x, i) => tile(x, at + i))); if (!at) e.append(box); return part.length; });
      }
    }
    bring(n => n >= 300);
    if (to.places?.length) $('sheet').prepend(el('section', {className: 'places'}, el('h2', {textContent: T('search.places')}), some(el('div', {className: 'list'}), to.places, 9, ([g, s]) => press({onclick: () => { if (s) visit(g, s); else pass(g); $('menu').focus({preventScroll: true}); }}, el('span', {lang: tongue(g), textContent: g.group}), s ? ' › ' : null, s ? el('span', {lang: tongue(s), textContent: s.name}) : null))));
    if (to.flow && !to.sections.length) { const lost = picked.some(t => TAGS[t].lost), here = picked.every(t => TAGS[t].goes); $('sheet').append(el('p', {className: 'empty', textContent: lost ? T('tag.failed') : here ? T('scene.none') : T('page.loading')}), lost ? again(() => relate(null)) : ''); }
    else if (!to.sections.length && !to.places?.length && !to.waiting) $('sheet').append(el('p', {className: 'empty'}, ...T('search.none', {text: '\n'}).split('\n').flatMap((x, i) => i ? [el('b', {textContent: `“${$('find').value.trim()}”`}), x] : [x])), lost ? el('div', {className: 'empty'}, el('p', {textContent: T('search.failed')}), again(ready)) : '');
    const g = to.flow ? flow.from : to; $('menu').replaceChildren(el('span', {lang: tongue(g), textContent: g.group}), icon(DOWN)); $('suits').ariaCurrent = !!to.flow;
    marks();
  }
  if (y) whole(); group.left = false; here = sent = null; if (section) reach(section); else scrollTo(0, y ?? 0); spy();
}
// To a section of any group, with its first picture open when the group changes.
function visit(g, s) {
  index(false); atlas(false); if (g === group) { asking++; return reach(s, true); }
  const tags = g.sections.slice(g.sections.indexOf(s)).flatMap(x => x.tags), tag = (tags.slice(0, s.tags.length || 1e4).find(t => art(t[0])) ?? tags[0])[0];
  when([tag], () => swap(() => {
    leave(); quit(); one = tag; shut = true;
    show(g, null, 0); stage(); marks(); reach(s);
  }));
}
// To another group: to where it was left, or to its first picture.
function pass(g, first) {
  if (group.flow && g === flow.from) return unrelate();
  if (g === group) { asking++; $('menu').focus({preventScroll: true}); return glide(0); }
  const all = g.sections.find(s => s.tags.length).tags.map(t => t[0]), tag = g.one ?? all.find(art) ?? all[0];
  when([tag], () => swap(() => {
    quit(); leave(); const seen = g.one, y = g.y;
    one = tag; shut = true; show(g, null, 0); stage(); marks();
    const s = g.sections.find(s => s.tags.some(t => t[0] === tag)); if (seen) { whole(); scrollTo(0, y); } else if (s && s !== g.sections.find(s => s.tags.length)) reach(s);
    if (!first) $('menu').focus({preventScroll: true});
  }));
}
// Each group has its address, so that Back returns to the one before.
const slug = g => g === HOME ? '' : plain(g.slug ?? g.group).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''), named = () => GROUPS.find(g => slug(g) === location.hash.slice(1)) ?? HOME;
let opening = true;
// From the suggestions, it takes the place of theirs.
function went(g) { if (opening || !GROUPS.includes(g)) return; const same = flow.pushed; flow.pushed = false; if (slug(g) === location.hash.slice(1)) return; try { history[same ? 'replaceState' : 'pushState'](null, '', `${location.pathname}${location.search}${slug(g) ? '#' : ''}${slug(g)}`); } catch { /* a page that may not change its address */ } }
addEventListener('popstate', () => {
  flow.pushed = false;
  // From a search begun among the suggestions, back to them.
  if (before?.flow) { try { history.pushState(null, '', location.href); flow.pushed = true; } catch { /* the same */ } $('find').value = ''; $('find').oninput(); lens(false); }
  else if (group.flow && named() === flow.from) { quit(); left(); } else if (named() !== group) pass(named());
});
// How much of the top the bars take, and of the foot the panel of a phone.
const shade = () => $('top').getBoundingClientRect().height + (getComputedStyle($('tabs')).position === 'absolute' ? $('tabs').offsetHeight : 0) + $('tray').offsetHeight;
function measure() { const css = document.documentElement.style; css.setProperty('--scene', `${$('tray').offsetHeight}px`); css.setProperty('--dock', `${narrow.matches ? $('stage').offsetHeight : 0}px`); }
function reach(s, soft) {
  if (coming.length) { const at = group.sections.indexOf(s), end = () => $('sheet').lastElementChild?.of && group.sections.indexOf($('sheet').lastElementChild.of) > at; bring(() => end() && $('sheet').scrollHeight - [...$('sheet').children].find(x => x.of === s).offsetTop > innerHeight * 2); }
  const e = [...$('sheet').children].find(x => x.of === s), y = scrollY; scrollTo(0, 0); scrollTo(0, e.getBoundingClientRect().top - shade());
  sent = [s, Math.round(scrollY)]; here = null; spy(); if (soft) { const to = scrollY; sent[2] = true;  scrollTo(0, y); glide(to); const mine = sent; setTimeout(() => { if (mine[2]) { mine[2] = false; spy(); } }, 1500); }
}

/* ---- the section in sight ---- */
function spy() {
  // One just gone to stays current until the page moves, even when it is too near the end to reach the top.
  if (sent && !sent[2] && sent[1] !== Math.round(scrollY)) sent = null;
  const all = [...$('sheet').children].filter(x => x.of), edge = shade() + 60, s = sent?.[0] ?? (all.findLast(x => x.getBoundingClientRect().top < edge) ?? all[0])?.of;
  if (s === here && s) return; here = s; tabs(); mark();
}
// The sections of the group stand in a line beside its name, which slides to the one in view. The button after it lists them all, with what is inside each.
let tabbed, centred;
// A name in two lines is only as wide as its longer line, which CSS alone cannot do.
function snug() {
  const all = [...$('line').children], r = document.createRange(); for (const b of all) b.style.width = '';
  const wide = all.map(b => { r.selectNodeContents(b.firstChild); return Math.ceil(r.getBoundingClientRect().width) + 1; }); all.forEach((b, i) => { b.style.width = `${wide[i] + 20}px`; });
}
function centre(b, behavior) { const l = $('line'); aim = null; l.scrollTo({left: b.offsetLeft + b.offsetWidth < l.clientWidth - 32 ? 0 : b.offsetLeft - (l.clientWidth - b.offsetWidth) / 2, behavior: still.matches ? 'instant' : behavior}); }
function tabs() {
  if (tabbed !== group) {
    tabbed = group; centred = null; $('tabs').hidden = group.sections.length < 2;
    $('line').replaceChildren(...tops(group).map(([s, ...under]) => Object.assign(press({lang: tongue(s), onpointerenter: () => warm(group, s), onclick: () => visit(group, s)}, el('span', {textContent: s.name})), {all: [s, ...under]}))); snug();
    $('line').scrollLeft = 0;
  }
  const line = $('line'), on = [...line.children].find(b => b.all.includes(here)); for (const b of line.children) b.setAttribute('aria-current', b === on);
  $('spot').hidden = false; $('spot').hidden = group.sections.length === line.children.length && fits();
  beyond(); if (on && centred !== here) { centre(on, centred ? 'smooth' : 'instant'); centred = here; }
}
// The line also slides by a mouse wheel over it and by the arrows at its ends, one screenful at a time and never past a name that was cut; a finger just drags it. The arrows are for a mouse only, as Tab goes through every section.
let aim = null, turned = 0;
const fits = () => $('line').scrollWidth <= $('line').clientWidth + $('rail').offsetWidth - $('line').offsetWidth; // the arrows would leave too
const end = () => $('line').scrollWidth - $('line').clientWidth;
function beyond() {
  $('rail').classList.toggle('over', !fits()); const at = $('line').scrollLeft; $('rail').classList.toggle('before', at > 1); $('rail').classList.toggle('after', at < end() - 1);
}
function slide(way) {
  const l = $('line'), at = aim ?? l.scrollLeft, wide = l.clientWidth, all = [...l.children], cut = way > 0 ? all.find(b => b.offsetLeft + b.offsetWidth > at + wide) : all.findLast(b => b.offsetLeft < at);
  const to = !cut ? (way > 0 ? end() : 0) : way > 0 ? cut.offsetLeft - 12 : cut.offsetLeft + cut.offsetWidth + 12 - wide;
  aim = Math.max(0, Math.min(end(), (to - at) * way > 0 ? to : at + way * wide)); l.scrollTo({left: aim, behavior: still.matches ? 'instant' : 'smooth'});
}
const arrow = (way, d) => { const b = press({tabIndex: -1, onclick: () => slide(way)}, icon(d)); b.setAttribute('aria-hidden', 'true'); return b; };
$('line').before(arrow(-1, LEFT)); $('line').after(arrow(1, RIGHT)); $('spot').append(icon(DOWN)); $('spot').title = $('spot').ariaLabel;
$('line').addEventListener('scroll', beyond, {passive: true}); for (const k of ['scrollend', 'pointerdown']) $('line').addEventListener(k, () => { aim = null; }, {passive: true}); new ResizeObserver(beyond).observe($('line'));
$('line').addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) centre(e.target, 'instant'); });
$('line').addEventListener('wheel', e => {
  const l = $('line'), more = e.deltaY > 0 ? l.scrollLeft < end() - 1 : l.scrollLeft > 0; aim = null; if (e.ctrlKey || Math.abs(e.deltaY) <= Math.abs(e.deltaX) || end() <= 0) return;
  // At an end the page scrolls again, but not in the same spin that brought the line there.
  if (!more && e.timeStamp - turned > 300) return; e.preventDefault(); e.stopPropagation(); turned = e.timeStamp; aim = null; l.scrollLeft += e.deltaY;
}, {passive: false});
const mark = () => { for (const b of document.querySelectorAll('#index button')) b.setAttribute('aria-current', b.of === here); };
// On the way to a section, that one is already the current.
addEventListener('scrollend', () => { if (sent && Math.abs(sent[1] - scrollY) < 2) sent[2] = false; spy(); });
for (const k of ['wheel', 'touchmove']) addEventListener(k, () => { if (sent?.[2]) { sent[2] = false; scrollTo({top: scrollY, behavior: 'instant'}); } }, {passive: true});
let tick; addEventListener('scroll', () => { tick ??= requestAnimationFrame(() => { tick = null; spy(); }); }, {passive: true});
// The pictures at the top of a section start to load when it is pointed at.
function warm(g, s) {
  const lead = g.sections.slice(g.sections.indexOf(s)).flatMap(x => x.tags); if (lead.length) learn((lead.slice(0, s.tags.length || 1e4).find(t => art(t[0])) ?? lead[0])[0]).catch(() => {});
  const tags = g.sections.slice(g.sections.indexOf(s)).flatMap(x => x.tags).map(t => art(t[0])).filter(Boolean).slice(0, 12);
  for (const src of new Set([...tags.map(a => file(a)), ...tags.slice(0, 4).map(a => file(a, true))])) fetched(src)?.catch(() => {});
}
// Every section in sight at once, each with its own subsections right below it.
const tops = g => g.sections.reduce((found, s) => { if (!s.level || !found.length) found.push([s]); else found.at(-1).push(s); return found; }, []);
function outline(g, go) {
  const line = s => Object.assign(press({lang: tongue(s), onpointerenter: () => warm(g, s), onclick: () => go(s)}, el('span', {textContent: s.name}), el('small', {textContent: number(s.size ?? s.tags.length)})), {of: s});
  return el('ul', {}, ...tops(g).map(([s, ...under]) => el('li', {}, line(s), under.length ? el('ul', {}, ...under.map(x => el('li', {}, line(x)))) : null)));
}
function index(on) {
  if ($('index').hidden === !on) return; if (on) { atlas(false); ask(false); }
  $('index').hidden = !on; $('spot').setAttribute('aria-expanded', on); if (!on) return $('index').replaceChildren();
  $('index').replaceChildren(outline(group.flow ? {...group, sections: flow.rows} : group, s => {
    if (group.flow && !group.sections.includes(s)) { flow.all = true; redraw(true); }
    visit(group, s); $('spot').focus({preventScroll: true}); })); mark();
  $('index').style.left = narrow.matches ? '' : `${Math.max(20, Math.min($('spot').getBoundingClientRect().left, document.documentElement.clientWidth - 20 - $('index').offsetWidth))}px`;
  const b = $('index').querySelector('[aria-current=true]'); b?.scrollIntoView({block: 'nearest'}); b?.focus({preventScroll: true});
}
$('spot').onclick = () => index($('index').hidden);

/* ---- every group of the wiki in one sheet, under its area ---- */
const AREAS = [...Map.groupBy(GROUPS, g => g.area ?? g.group)].map(([name, groups], at) => ({name, groups, at, lone: !groups[0].area}));
const total = g => g.size ?? new Set(g.sections.flatMap(s => s.tags.map(t => t[0]))).size;
// The areas go to as many columns as fit, none broken in two, the longest placed first so that the columns end level.
const room = () => narrow.matches ? 1 : innerWidth >= 1120 ? 5 : innerWidth >= 920 ? 4 : 3;
function columns(n) {
  const cols = Array.from({length: n}, () => []), tall = c => c.reduce((sum, a) => sum + a.groups.length + (a.lone ? .6 : 1.6), 0);
  for (const a of n === 1 ? AREAS : AREAS.toSorted((a, b) => b.groups.length - a.groups.length)) cols.toSorted((a, b) => tall(a) - tall(b))[0].push(a);
  return cols.map(c => c.sort((a, b) => a.at - b.at)).sort((a, b) => a[0].at - b[0].at);
}
let drawnFor;
function lay() {
  if (drawnFor === room()) return; drawnFor = room();
  const entry = g => Object.assign(press({lang: tongue(g), onpointerdown: () => warm(g, g.sections[0]), onclick: () => { atlas(false); pass(g); }}, el('span', {textContent: g.group}), el('small', {textContent: number(total(g))})), {of: g});
  $('areas').replaceChildren(...columns(drawnFor).map(c => el('div', {className: 'column'}, ...c.map(a => {
    if (a.lone) return el('div', {className: 'area lone'}, entry(a.groups[0]));
    const items = el('ul', {id: `area-${a.at}`, hidden: narrow.matches}, ...a.groups.map(g => el('li', {}, entry(g))));
    return el('div', {className: 'area'}, el('h2', {lang: 'en'}, narrow.matches ? press({ariaExpanded: false, 'aria-controls': items.id, onclick: e => unfold(e.currentTarget, items.hidden)}, el('span', {textContent: a.name}), el('small', {textContent: a.groups.length}), icon(DOWN)) : a.name), items);
  }))));
}
// On a phone one area is unfolded at a time, and its title stays where it was pressed.
function unfold(b, on) {
  const y = b.getBoundingClientRect().top; for (const x of $('areas').querySelectorAll('h2 button')) { const open = x === b && on; x.setAttribute('aria-expanded', open); $(x.getAttribute('aria-controls')).hidden = !open; }
  $('atlas').scrollTop += b.getBoundingClientRect().top - y;
}
function atlas(on) {
  if ($('atlas').hidden === !on) return; if (on) { index(false); ask(false); lay(); }
  $('atlas').hidden = !on; for (const b of [$('menu'), $('down')]) b.setAttribute('aria-expanded', on); document.documentElement.classList.toggle('mapping', on); if (!on) return;
  const home = GROUPS.includes(group) ? group : group.flow ? flow.from : HOME;
  const b = [...$('areas').querySelectorAll('button')].find(b => b.of === home); for (const x of $('areas').querySelectorAll('button')) if (x.of) x.setAttribute('aria-current', x === b);
  if (narrow.matches) { const h = b.closest('.area').querySelector('h2 button'); if (h) unfold(h, true); }
  b.scrollIntoView({block: 'nearest'}); b.focus({preventScroll: true});
}
// Beside a scene the name of the group goes back to it, and the arrow opens the others.
$('menu').onclick = () => group.flow ? unrelate() : atlas($('atlas').hidden); $('down').onclick = () => atlas($('atlas').hidden); $('down').append(icon(DOWN));
$('suits').onclick = () => { shut = true; relate(); };
matchMedia('(min-width:780px)').addEventListener('change', () => { index(false); atlas(false); });
// Tab leaves the sheet from the group the arrows went to.
$('areas').addEventListener('focusin', e => { if (e.target.of && !narrow.matches) for (const b of $('areas').querySelectorAll('button')) b.tabIndex = b === e.target ? 0 : -1; });
$('atlas').addEventListener('focusout', e => { if (e.relatedTarget && !e.relatedTarget.closest('#atlas,#menu,#down')) atlas(false); });
$('index').addEventListener('focusout', e => { if (e.relatedTarget && !e.relatedTarget.closest('#index,#spot')) index(false); });
addEventListener('pointerdown', e => { if (!e.target.closest('#index,#spot')) index(false); if (!e.target.closest('#atlas,#menu,#down')) atlas(false); if (!e.target.closest('.who,.people')) ask(false); });
$('stage').addEventListener('focusout', e => { if (e.relatedTarget && !e.relatedTarget.closest('.who,.people')) ask(false); });

/* ---- search ---- */
const plain = s => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
// Names are searched at once; other names come with search.json, meanings after that with about.json.
let aliases = null, told = null;
let lost = false;
const later = () => { if (document.body.classList.contains('seek')) sought(scrollY); };
async function ready() {
  try { const also = await load('tagbook/search.json'); if (!aliases) { aliases = also.map(plain); later(); } const about = await load('tagbook/about.json'); if (!told) { told = about.map(a => plain(a ?? '')); lost = false; later(); } } catch { if (!lost) { lost = true; later(); } }
}
$('find').addEventListener('focus', ready);
const LOW = NAMES.map(plain), use = id => POSTS[id];
function found(q, words) {
  const tight = q.replace(/[\s_]/g, ''), spaced = q.replace(/_/g, ' '), res = words.map(w => new RegExp(`(^|[^a-z])${w.replace(/[^\p{L}\p{N}]/gu, '\\$&')}`));
  const rank = i => { const tag = LOW[i], also = aliases?.[i] ?? '';
    if (tag.includes(q[0]) && tag.replace(/ /g, '') === tight) return 5;
    if (tag.startsWith(spaced)) return 4;
    if (also && ` ${also} `.includes(` ${spaced} `)) return 3.5;
    if (words.every(w => tag.startsWith(w) || tag.includes(` ${w}`))) return 3;
    return q.length > 2 && res.every(x => x.test(tag) || x.test(also) || told && x.test(told[i])) ? 2 : 0; };
  const hits = []; for (let i = 0; i < LOW.length; i++) { const n = rank(i); if (n) hits.push([i, n]); }
  return hits.sort((a, b) => b[1] - a[1] || use(b[0]) - use(a[0]) || a[0] - b[0]);
}
// Groups and sections whose own name has the words.
function places(words) {
  const fits = name => { const n = ` ${plain(name).replace(/[^\p{L}\p{N}]+/gu, ' ')}`; return words.every(w => n.includes(` ${w}`)); };
  return TREE.flatMap(g => [...fits(g.group) ? [[g]] : [], ...g.sections.filter(s => g.area && s.name !== g.group && fits(s.name)).map(s => [g, s])]).sort((a, b) => a.length - b.length);
}
let before, wait;
function sought(keep = 0) {
  const text = $('find').value.trim(); if (!text || !before) return;
  const q = plain(text), words = q.split(/[\s_]+/).filter(Boolean), hits = found(q, words), named = hits.filter(x => x[1] > 2), by = new Map(), y = before.y, at = places(words);
  for (const [i, n] of hits) if (n === 2) { const w = TAGS[NAMES[i]].where.of; by.set(w, [...by.get(w) ?? [], [NAMES[i], 0]]); }
  show({group: T('search.group'), own: true, places: at, waiting: !told && !lost, sections: [...named.length ? [{name: T('search.in_name', {text}), own: true, level: 0, tags: named.map(x => [NAMES[x[0]], 0])}] : [], ...by.size ? [{name: T('search.in_meaning'), own: true, level: 0, tags: []}] : [], ...[...by].sort((a, b) => b[1].length - a[1].length).map(([g, tags]) => ({name: g.group, own: g.own, level: 1, tags}))]}, null, keep);
  before.y = y; clearTimeout(wait); wait = setTimeout(() => say(count('tags', hits.length)), 400);
}
$('find').oninput = () => {
  asking++; if (!$('find').value.trim()) { clearTimeout(wait); document.body.classList.remove('seek'); if (before) { const g = before; before = null; if (g.flow) { show(g, null, g.y); relate(null, g.y); } else show(g, null, g.y); } return; }
  if (!before) { before = group; leave(); before.left = false; } document.body.classList.add('seek'); sought(); ready();
};
// Leaves the search for good, without going back to where it began.
function quit() { clearTimeout(wait); document.body.classList.remove('seek'); $('find').value = ''; before = null; lens(false); }
function lens(on) { $('top').classList.toggle('finding', on); $('lens').setAttribute('aria-expanded', on); $('lens').ariaLabel = T(on ? 'search.close' : 'search.open'); $('lens').replaceChildren(icon(on ? CROSS : LENS)); }
$('lens').onclick = () => { const on = !$('top').classList.contains('finding'); index(false); atlas(false); lens(on); if (on) $('find').focus(); else { $('find').value = ''; $('find').oninput(); } };
$('search').prepend(icon(LENS)); lens(false);

/* ---- the scene: the tags chosen, kept while the window is open ---- */
// `at`: the row of the suggestions it was pressed in.
function pick(tag, on, at = group.flow ? group.sections.find(s => s.tags.some(x => x[0] === tag))?.name : null) {
  if (on) picked.push(tag); else picked.splice(picked.indexOf(tag), 1);
  stage(); marks(); tray(); say(T(on ? 'picked.added' : 'picked.taken', {what: tag})); if (group.flow) relate(at ?? null);
}
// From a tile: the tag opens too.
function into(tag, at) { one = tag; wish = undefined; pick(tag, !has(tag), at); if (!group.flow) when([tag], fresh); }
// The open tag is out of sight while a phone searches.
const after = b => (b.offsetParent || !$('stage').contains(b) ? b : $('lens')).focus();
// In the scene, the open tag and the one in its picture.
function framed() { for (const li of $('picked').children) { if (li.tag === one) li.setAttribute('aria-current', 'true'); else li.removeAttribute('aria-current'); li.classList.toggle('with', !!mate && li.tag === mate); } lit(one); }
function edges() { const l = $('picked'); l.classList.toggle('before', l.scrollLeft > 1); l.classList.toggle('after', l.scrollLeft + l.clientWidth < l.scrollWidth - 1); }
$('picked').addEventListener('scroll', edges, {passive: true});
function tray() {
  const n = picked.length + !!asked, l = $('picked'), first = $('tray').hidden, more = l.children.length < n, at = l.scrollLeft, top = e => e.getBoundingClientRect().top, below = [$('top'), $('sheet')], tops = below.map(top), was = new Map([...l.children].map(e => [e.tag, e.getBoundingClientRect().left]));
  $('tray').hidden = !n; if (state === 'wait') changed = true; else button('');
  document.documentElement.classList.toggle('scened', picked.length > 0); $('suits').hidden = $('down').hidden = !picked.length;
  $('scenes').replaceChildren(T('scene.title'), ...n > 1 ? [' ', el('i', {textContent: number(n)})] : []);
  const item = (tag, name, see, take) => Object.assign(el('li', {}, see, press({className: 'off', ariaLabel: T('picked.take', {what: name}), onclick: take}, icon(CROSS))), {tag});
  l.replaceChildren(...asked ? [item(undefined, asked.name, el('span', {className: 'see', lang: 'en'}, el('span', {textContent: words(asked)})), () => { person(asked); after(l.querySelector('.off') ?? $('stage').querySelector('.who')); })] : [],
    ...picked.map((t, i) => item(t, t, press({className: 'see', onclick: () => open(t)}, art(t) ? pic(t) : null, label(t)), () => { pick(t, false); after(l.querySelectorAll('.off')[Math.min(i + !!asked, l.children.length - 1)] ?? $('stage').querySelector('.pick')); })));
  l.classList.remove('small'); l.classList.toggle('small', l.scrollWidth > l.clientWidth + 1); l.scrollLeft = more ? l.scrollWidth : at;
  measure(); framed(); edges(); if (!chat) try { sessionStorage.setItem('scene', JSON.stringify(picked)); } catch { /* a page that may not keep anything */ }
  if (still.matches) return; const go = {duration: 200, easing: EASE};
  if (first !== $('tray').hidden) { below.forEach((e, i) => { const d = tops[i] - top(e); if (d && Math.abs(d) < 200) e.animate({transform: [`translateY(${d}px)`, 'none']}, go); }); if (first) $('tray').animate({transform: ['translateY(-100%)', 'none']}, go); return; }
  for (const e of l.children) { const d = was.get(e.tag) - e.getBoundingClientRect().left; if (!was.has(e.tag)) e.animate({opacity: [0, 1], transform: ['translateY(10px)', 'none']}, go); else if (d) e.animate({transform: [`translateX(${d}px)`, 'none']}, go); }
}
let state = '', changed = false, reset;
// In a chat that takes messages they go to it, as said by the person; elsewhere they are copied.
// Once sent, the button waits for another choice, so that the same one does not go twice.
function button(now) {
  clearTimeout(reset); state = now; $('send').dataset.is = now; $('send').ariaDisabled = now === 'wait' || now === 'done' && !!host.writes;
  $('send').textContent = (host.writes ? {'': T('use.button'), wait: T('use.wait'), done: T('use.done'), failed: T('use.failed')} : {'': T('copy.button'), done: T('copy.done'), failed: T('copy.failed')})[now] ?? T('copy.button');
}
$('send').onclick = async () => {
  if ($('send').ariaDisabled === 'true') return; const text = [...asked ? [words(asked)] : [], ...picked].join(', '), writes = host.writes; button('wait'); changed = false;
  try {
    if (writes) { say(T('use.wait')); await chat.write(T('use.message', {text})); } else await navigator.clipboard.writeText(text);
    button('done'); say(writes ? T('use.done_what', {text}) : T('copy.done_what', {text}));
  } catch {
    button('failed'); say(T(writes ? 'use.failed_why' : 'copy.failed_why'));
    // A chat that takes no message may still let the page copy.
    if (writes && host.copies) host.writes = false;
  }
  if (changed) button(''); else if (state !== 'done' || !writes) reset = setTimeout(() => button(''), 2500);
};

/* ---- keys ---- */
addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    if (!$('atlas').hidden) { atlas(false); $('menu').focus(); }
    else if (!$('index').hidden) { index(false); $('spot').focus(); }
    else if (!$('people').hidden) { ask(false); $('stage').querySelector('.who').focus(); }
    else if (e.target === $('find')) { if (!$('find').value && $('top').classList.contains('finding')) { lens(false); $('lens').focus(); } }
    else if (e.target.matches('.pick')) $('sheet').querySelector('.tile.open')?.focus();
    else if (narrow.matches && !shut) $('stage').querySelector('.close').click();
    return;
  }
  if (!$('atlas').hidden && $('atlas').contains(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const all = [...$('areas').querySelectorAll('button')].filter(b => b.offsetParent), i = all.indexOf(e.target), cols = [...$('areas').children], c = cols.indexOf(e.target.closest('.column')), top = e.target.getBoundingClientRect().top;
    // Sideways: the entry at the same height of the next column.
    const beside = d => cols[c + d] && [...cols[c + d].querySelectorAll('button')].sort((a, b) => Math.abs(a.getBoundingClientRect().top - top) - Math.abs(b.getBoundingClientRect().top - top))[0];
    const to = {ArrowDown: () => all[i + 1], ArrowUp: () => all[i - 1], ArrowRight: () => !narrow.matches && beside(1), ArrowLeft: () => !narrow.matches && beside(-1), Home: () => all[0], End: () => all.at(-1)}[e.key]; if (!to) return;
    e.preventDefault(); const next = to(); if (next) next.focus(); return;
  }
  const b = e.target; if (!b.classList?.contains('tile') || e.ctrlKey || e.metaKey || e.altKey) return;
  const all = [...b.closest('.tiles').querySelectorAll('.tile')], i = all.indexOf(b), r = b.getBoundingClientRect(); let to;
  const next = gap => all.map(x => [x, x.getBoundingClientRect()]).filter(([, q]) => gap(q) > -2 && q.left < r.right - 2 && q.right > r.left + 2).sort((a, b) => gap(a[1]) - gap(b[1]) || a[1].left - b[1].left)[0]?.[0];
  if (e.key === 'ArrowRight') to = all[i + 1]; else if (e.key === 'ArrowLeft') to = all[i - 1]; else if (e.key === 'Home') to = all[0]; else if (e.key === 'End') to = all.at(-1);
  else if (e.key === 'ArrowDown') to = next(q => q.top - r.bottom);
  else if (e.key === 'ArrowUp') to = next(q => r.top - q.bottom);
  else return;
  e.preventDefault(); if (to) { open(to.tag, to); for (const x of all) x.tabIndex = x === to ? 0 : -1; to.focus({preventScroll: true}); }
});
new ResizeObserver(() => { measure(); if ($('stage').querySelector('.view') && holds() !== held) beside(); }).observe($('stage'));
new ResizeObserver(() => document.documentElement.style.setProperty('--bar', $('barred').hidden ? '0px' : `${$('barred').offsetHeight + 12}px`)).observe($('barred'));
new ResizeObserver(measure).observe($('tray'));
narrow.addEventListener('change', () => { const on = !$('people').hidden; stage(); ask(on); lens(narrow.matches && $('find').value !== ''); if (group) { snug(); centred = null; tabs(); } });
let across = innerWidth; addEventListener('resize', () => { if (!$('atlas').hidden && drawnFor !== room()) atlas(false); if (across !== innerWidth) { if (group.flow) redraw(true); across = innerWidth; centred = null; index(false); } here = null; spy(); });
document.fonts?.addEventListener('loadingdone', () => { if (group) { snug(); tabs(); } });
// The scene stays while the window is open; each time a chat opens the page is another.
if (!chat) try { picked.push(...JSON.parse(sessionStorage.getItem('scene') ?? '[]').filter(t => Object.hasOwn(TAGS, t))); } catch { /* a page that may not keep anything */ }
show(HOME); stage(); tray(); for (const t of picked) learn(t).then(() => learnt(t), () => {}); opening = false; if (named() !== group) pass(named(), true); else when([one], stage);
if (waited) $('stage').querySelector('h1').focus({preventScroll: true});
if ($('find').value.trim()) $('find').oninput();   // typed while this loaded
// Without its pictures the page goes on with the names, and says where they are.
unseen = () => { const sheet = group, y = scrollY; $('barred').replaceChildren(...elsewhere(T('page.no_pictures'))); $('barred').hidden = false; if (group.flow) return redraw(true); leave(); group = null; show(sheet, null, y); stage(); tray(); };
if (barred.has('img-src')) unseen();
