// The page inside a chat program: the messages of the MCP Apps standard, written out here because
// its library is many times their size. The server puts this file in the page it gives to a chat;
// the public page does not load it, and app.js asks for `window.chat` to know which one it is.
window.chat = (() => {
  // As tall as fits between a chat's bars on this screen, so that the button at the foot stays in sight.
  const HEIGHT = Math.round(Math.min(640, Math.max(440, screen.height * .62))), waiting = new Map(); let last = 0;
  const send = message => parent.postMessage({jsonrpc: '2.0', ...message}, '*');
  const ask = (method, params, wait) => new Promise((ok, no) => {
    const id = ++last, end = setTimeout(() => { waiting.delete(id); no(new Error(`${method}: no answer`)); }, wait);
    waiting.set(id, ({result, error}) => { clearTimeout(end); waiting.delete(id); if (error || result?.isError) no(new Error(error?.message ?? method)); else ok(result ?? {}); });
    send({id, method, params});
  });
  let fixed = true, most;
  const size = (height = HEIGHT) => { if (!fixed) send({method: 'ui/notifications/size-changed', params: {height: Math.min(height, most)}}); };
  let came; const result = new Promise(ok => { came = ok; });
  addEventListener('message', ({source, data}) => {
    if (source !== parent || data?.jsonrpc !== '2.0') return;
    if (!data.method) return waiting.get(data.id)?.(data);
    if (data.method === 'ui/notifications/tool-result') came(data.params?.structuredContent ?? {});
    if (data.method === 'ui/notifications/tool-cancelled') came({});
    if (data.id === undefined) return;
    if (['ping', 'ui/resource-teardown'].includes(data.method)) send({id: data.id, result: {}});
    else send({id: data.id, error: {code: -32601, message: 'Method not found'}});
  });
  const opened = ask('ui/initialize', {protocolVersion: '2026-01-26', appInfo: {name: document.title, version: '1'}, appCapabilities: {}}, 10000).then(({hostContext = {}, hostCapabilities = {}}) => {
    send({method: 'ui/notifications/initialized'});
    const {height, maxHeight} = hostContext.containerDimensions ?? {}; fixed = !!height; most = maxHeight || HEIGHT; size();
    return {language: hostContext.locale, writes: !!hostCapabilities.message, links: !!hostCapabilities.openLinks, copies: !!hostCapabilities.sandbox?.permissions?.clipboardWrite};
  }).catch(() => null);
  return {
    // What the chat program says of itself, or nothing when it does not answer.
    opened,
    // What the tool answered: {tags, idea}, or {query} for the characters. The page may be shown before the tool ends.
    wanted: opened.then(there => there ? result : {}),
    // How tall the frame is: the usual, or less for a page with little to show.
    size,
    // Puts a message of the person in the chat. The person may be asked first, so it waits long.
    write: text => ask('ui/message', {role: 'user', content: [{type: 'text', text}]}, 300000),
    link: url => ask('ui/open-link', {url}, 10000),
  };
})();
