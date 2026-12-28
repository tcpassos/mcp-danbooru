// Runs page/chat.js with a chat program made up here: `node chat_host.mjs <chat.js> <case>` prints what it did.
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const [, , file, name] = process.argv, sent = [], hear = [];
const answers = {
  'ui/initialize': name === 'silent' ? null : {result: {hostContext: {locale: 'pt-BR', containerDimensions: {maxHeight: 500}}, hostCapabilities: {message: {}}}},
  'ui/message': name === 'refused' ? {error: {code: -1, message: 'no'}} : {result: {}},
};
const parent = {postMessage(m) { sent.push(m); if (m.id && answers[m.method]) setTimeout(() => tell({id: m.id, ...answers[m.method]})); }};
const tell = (m, source = parent) => hear.forEach(f => f({source, data: {jsonrpc: '2.0', ...m}}));
// Its long waits take a thousandth of the time.
const window = {}, setTimeout_ = (f, ms = 0) => setTimeout(f, ms / 1000);
vm.runInNewContext(readFileSync(file, 'utf8'), {window, parent, document: {title: 'Tagbook'}, screen: {height: 1080}, addEventListener: (_, f) => hear.push(f), setTimeout: setTimeout_, clearTimeout});
const {chat} = window, opened = await chat.opened;
tell({method: 'ui/notifications/tool-result', params: {structuredContent: {tags: ['forged']}}}, {});
// Later than any of its waits: a tool may take long.
if (name !== 'silent') setTimeout(() => tell(name === 'cancelled' ? {method: 'ui/notifications/tool-cancelled'} : {method: 'ui/notifications/tool-result', params: {structuredContent: {tags: ['smirk'], idea: ''}}}), 400);
const wanted = await chat.wanted, wrote = name === 'silent' ? null : await chat.write('hi').then(() => true, () => false);
tell({id: 'p', method: 'ping'}); tell({id: 'x', method: 'other'});
console.log(JSON.stringify({opened, wanted, wrote, sent}));
