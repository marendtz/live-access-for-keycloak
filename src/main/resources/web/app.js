// Live access: sign in with Keycloak (code flow with PKCE), then poll /data and draw it.
// All text reaches the page through textContent, never through markup.
'use strict';

const CLIENT_ID = 'live-access';
const REFRESH_MS = 10000;
const CONFIRM_MS = 4000;
const SEARCH_MS = 400;
const SVG_NS = 'http://www.w3.org/2000/svg';

const page = location.origin + location.pathname;
const oidc = page.replace(/\/live-access\/?$/, '/protocol/openid-connect/');
const apiBase = page.replace(/\/$/, '') + '/';

let token = null; // {access_token, refresh_token, end}; "end" is when to refresh, in ms
let data = null; // the last answer of /data
let selected = null; // {kind: 'user' | 'client', id}
let refreshing = null; // the running token refresh, shared so that a refresh token is used only once
let searching = null; // waits for a pause in typing before asking the server
let busy = false; // true while a disconnect is being confirmed or sent: no redraws

const $ = id => document.getElementById(id);
const personById = id => data.people.find(p => p.id === id);

function element(tag, text, className) {
  const e = document.createElement(tag);
  if (text) e.textContent = text;
  if (className) e.className = className;
  return e;
}

// ---- Sign-in -------------------------------------------------------------

function base64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=/g, '');
}

function randomString() {
  return base64url(crypto.getRandomValues(new Uint8Array(32)));
}

async function signIn() {
  const verifier = randomString();
  const state = randomString();
  sessionStorage.la = JSON.stringify({verifier, state});
  const challenge = base64url(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
  location.replace(oidc + 'auth?' + new URLSearchParams({
    client_id: CLIENT_ID,
    redirect_uri: page,
    response_type: 'code',
    scope: 'openid',
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
  }));
}

async function requestToken(form) {
  const response = await fetch(oidc + 'token', {
    method: 'POST',
    body: new URLSearchParams({client_id: CLIENT_ID, ...form}),
  });
  if (!response.ok) return false;
  const t = await response.json();
  token = {...t, end: Date.now() + (t.expires_in - 15) * 1000};
  return true;
}

async function refreshToken() {
  refreshing ??= requestToken({grant_type: 'refresh_token', refresh_token: token.refresh_token})
    .finally(() => { refreshing = null; });
  return refreshing;
}

async function signOut() {
  await fetch(oidc + 'logout', {
    method: 'POST',
    body: new URLSearchParams({client_id: CLIENT_ID, refresh_token: token.refresh_token}),
  });
  return signInAndWait();
}

function signInAndWait() {
  signIn();
  return new Promise(() => {}); // the browser is leaving this page
}

// ---- Talking to the server ----------------------------------------------

async function api(path, body) {
  if (Date.now() > token.end && !await refreshToken()) return signInAndWait();
  const headers = {Authorization: 'Bearer ' + token.access_token};
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(apiBase + path, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body && JSON.stringify(body),
  });
  if (response.status === 401) return signInAndWait();
  if (!response.ok) throw Error(errorText(response.status));
  return response.json();
}

function errorText(status) {
  return status === 403 ? 'You do not have the rights for this.' : 'Keycloak answered with error ' + status + '.';
}

// The list is cut in large realms, so a search also asks the server for the people it names.
async function fetchMap() {
  const all = await api('data');
  const query = $('q').value.trim();
  if (!all.cut || !query) return all;
  const found = await api('data?' + new URLSearchParams({search: query}));
  const ids = new Set(found.people.map(p => p.id));
  return {
    ...all,
    people: [...all.people.filter(p => !ids.has(p.id)), ...found.people],
    links: [...all.links.filter(l => !ids.has(l.user)), ...found.links],
  };
}

function search() {
  if (!data) return;
  draw();
  clearTimeout(searching);
  if (data.cut) searching = setTimeout(load, SEARCH_MS);
}

async function load() {
  if (busy || document.hidden) return;
  try {
    const fresh = await fetchMap();
    if (busy) return;
    data = fresh;
    if (selected && !data.links.some(l => l[selected.kind] === selected.id)) selected = null;
    draw();
  } catch (e) {
    $('sum').textContent = e.message;
  }
}

// ---- Words ----------------------------------------------------------------

function ago(seconds) {
  const minutes = Math.max(0, Math.floor((data.now - seconds) / 60));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return minutes + ' min ago';
  if (minutes < 2880) return Math.floor(minutes / 60) + ' h ago';
  return Math.floor(minutes / 1440) + ' days ago';
}

function tokenLifetime() {
  const s = data.tokenSeconds;
  return s >= 120 ? Math.round(s / 60) + ' minutes' : s + ' seconds';
}

function plural(n, one, many) {
  return n + ' ' + (n === 1 ? one : many);
}

// ---- Drawing the map ------------------------------------------------------

function isHot(link) {
  return selected && (selected.kind === 'user' ? link.user : link.client) === selected.id;
}

function visibleLinks() {
  const query = $('q').value.trim().toLowerCase();
  return data.links.filter(l =>
    !query || l.app.toLowerCase().includes(query) || personById(l.user).name.toLowerCase().includes(query));
}

function select(kind, id) {
  selected = selected && selected.id === id ? null : {kind, id};
  draw();
}

function node(kind, id, name, count, links) {
  const lit = !selected || links.some(l => isHot(l) && l[kind] === id);
  const button = element('button', name, lit ? '' : 'dim');
  button.append(element('small', count));
  button.dataset.id = id;
  button.setAttribute('aria-pressed', !!selected && selected.id === id);
  button.onclick = () => select(kind, id);
  return button;
}

function drawNodes(links) {
  const users = [...new Set(links.map(l => l.user))]
    .sort((a, b) => personById(a).name.localeCompare(personById(b).name));
  const apps = [...new Map(links.map(l => [l.client, l.app]))]
    .sort((a, b) => a[1].localeCompare(b[1]));
  $('people').replaceChildren(...users.map(id => {
    const count = plural(links.filter(l => l.user === id).length, 'app', 'apps');
    return node('user', id, personById(id).name, count, links);
  }));
  $('apps').replaceChildren(...apps.map(([id, app]) => {
    const count = plural(links.filter(l => l.client === id).length, 'person', 'people');
    return node('client', id, app, count, links);
  }));
}

function nodeBox(id) {
  return document.querySelector(`#map [data-id="${CSS.escape(id)}"]`).getBoundingClientRect();
}

function line(link, origin) {
  const from = nodeBox(link.user);
  const to = nodeBox(link.client);
  const x1 = from.right - origin.left;
  const x2 = to.left - origin.left;
  const y1 = from.top + from.height / 2 - origin.top;
  const y2 = to.top + to.height / 2 - origin.top;
  const middle = (x1 + x2) / 2;
  const path = document.createElementNS(SVG_NS, 'path');
  path.setAttribute('d', `M${x1} ${y1}C${middle} ${y1} ${middle} ${y2} ${x2} ${y2}`);
  const state = isHot(link) ? 'on ' : selected ? 'off ' : '';
  path.setAttribute('class', state + (link.permanent ? 'perm' : ''));
  return path;
}

function drawLines(links) {
  const origin = $('map').getBoundingClientRect();
  $('lines').replaceChildren(...links.map(l => line(l, origin)));
}

function drawSummary() {
  const people = new Set(data.links.map(l => l.user)).size;
  const apps = new Set(data.links.map(l => l.client)).size;
  const cut = data.cut ? '. Only the first sessions are shown.' : '';
  $('sum').textContent = `${people} people connected to ${apps} apps in ${data.realm}${cut}`;
}

function draw() {
  const focused = document.activeElement?.dataset?.id;
  const links = visibleLinks();
  drawSummary();
  drawNodes(links);
  if (focused) {
    document.querySelector(`#map [data-id="${CSS.escape(focused)}"]`)?.focus({preventScroll: true});
  }
  drawLines(links);
  drawSide(links.filter(isHot));
}

// ---- Side panel -----------------------------------------------------------

function drawSide(links) {
  const side = $('side');
  if (!selected || !links.length) {
    side.replaceChildren(
      element('h2', 'Pick a person or an app'),
      element('p', 'Lines show who is signed in right now. Dashed lines are permanent access: it survives closing the browser.'));
    return;
  }
  const byUser = selected.kind === 'user';
  const person = byUser ? personById(selected.id) : null;
  const parts = [
    element('h2', byUser ? person.name : links[0].app),
    element('p', byUser ? 'is signed in to' : 'is being used by'),
    ...links.map(l => linkBox(l, byUser)),
  ];
  if (byUser && person.canManage && !person.you) parts.push(personButtons(person));
  side.replaceChildren(...parts);
}

function rightsList(rights) {
  if (!rights.length) return element('p', 'No special rights in this app');
  const list = element('ul');
  rights.forEach(r => list.append(element('li', `${r.role}: ${r.from.join(', ')}`)));
  return list;
}

function linkBox(link, byUser) {
  const who = personById(link.user);
  const box = element('div', '', 'link');
  const since = `Since ${ago(link.since)}${link.permanent ? ', permanent access' : ''}`;
  box.append(element('b', byUser ? link.app : who.name), element('p', since), rightsList(link.rights),
    element('p', link.notified ? 'The app gets a logout message' : 'The app gets no logout message: no address set'));
  // Disconnecting the page's own app would only sign the admin out of this page.
  if (who.canManage && link.clientId !== CLIENT_ID) {
    const told = link.notified
      ? `Keycloak sent ${link.app} a logout message.`
      : `${link.app} has no logout address, so its own session may stay open.`;
    const done = `${who.name} is disconnected from ${link.app}, but can sign in again. ${told}`;
    const button = element('button', 'Disconnect', 'cut');
    button.onclick = () => cut(button, 'disconnect', {user: link.user, client: link.client}, done);
    box.append(button);
  }
  return box;
}

function personButtons(person) {
  const row = element('div', '', 'row link');
  const out = element('button', 'Sign out everywhere', 'cut');
  const block = element('button', 'Block this person');
  out.onclick = () => cut(out, 'disconnect', {user: person.id},
    `${person.name} is signed out everywhere, but can sign in again.`);
  block.onclick = () => cut(block, 'block', {user: person.id},
    `${person.name} is signed out and blocked. To undo this, enable the user in the Keycloak admin console.`);
  row.append(out, block);
  return row;
}

// ---- Ending access ---------------------------------------------------------

// First click asks "Tap again to confirm"; a second click within CONFIRM_MS does it.
function askToConfirm(button) {
  button.dataset.sure = 1;
  button.textContent = 'Tap again to confirm';
  busy = true;
  setTimeout(() => {
    if (!button.dataset.sure) return; // confirmed in time
    busy = false;
    if (button.isConnected) draw();
  }, CONFIRM_MS);
}

async function cut(button, path, body, done) {
  if (!button.dataset.sure) return askToConfirm(button);
  delete button.dataset.sure;
  button.disabled = true;
  try {
    const answer = await api(path, body);
    const untold = answer.untold ? ' Some apps were too slow to answer, so not all of them got a logout message.' : '';
    $('note').textContent = `${done}${untold} APIs that do not ask Keycloak may still accept the old token for up to ${tokenLifetime()}.`;
  } catch (e) {
    $('note').textContent = e.message;
  }
  busy = false;
  await load();
}

// ---- Start -----------------------------------------------------------------

// True when the page holds a token after coming back from Keycloak; otherwise it has stopped or left to sign in.
async function finishSignIn() {
  const query = new URLSearchParams(location.search);
  const saved = JSON.parse(sessionStorage.la || 'null');
  sessionStorage.removeItem('la');
  history.replaceState(null, '', location.pathname);
  if (query.get('error')) {
    $('sum').textContent = 'Sign-in failed.';
    return false;
  }
  const valid = query.get('code') && saved && saved.state === query.get('state');
  const signedIn = valid && await requestToken({
    grant_type: 'authorization_code',
    code: query.get('code'),
    redirect_uri: page,
    code_verifier: saved.verifier,
  });
  if (signedIn) return true;
  await signIn();
  return false;
}

async function start() {
  // A policy in a meta tag cannot forbid framing, and the realm's own header may be switched off.
  if (window.top !== window.self) {
    $('sum').textContent = 'This page does not work inside another page.';
    return;
  }
  if (!await finishSignIn()) return;
  $('q').oninput = search;
  $('out').onclick = signOut;
  $('out').hidden = false;
  addEventListener('resize', () => data && !busy && draw());
  await load();
  setInterval(load, REFRESH_MS);
  document.addEventListener('visibilitychange', load);
}

start();
