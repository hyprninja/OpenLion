// Map

const PLACES = [['Tarneit', 'Tarneit', 'Vic'], ['Marsden_Park', 'Marsden Park', 'NSW'], ['Ripley', 'Ripley', 'Qld'],
  ['Alkimos', 'Alkimos', 'WA'], ['Mount_Barker', 'Mount Barker', 'SA'], ['Denman_Prospect', 'Denman Prospect', 'ACT'], ['Rolleston', 'Rolleston', 'NZ']];
// [layer, outline width, fill width], drawn smallest first
const ROADS = [['street', 11, 7], ['link', 13, 9], ['mid', 17, 12], ['main', 22, 16], ['major', 28, 21]];
const sheet = document.getElementById('sheet'), tabs = document.getElementById('tabs');
const GROW_MS = 2500;
let current = 0, grown;

const fill = (selector, labels) => document.querySelector(selector).innerHTML = labels.map(l => `<span>${l}</span>`).join('');
fill('.ref.top', innerWidth < 900 ? [...'ABCDEF'] : [...'ABCDEFGHJKLM']);
fill('.ref.side', innerWidth < 900 ? [1, 2, 3, 4, 5, 6] : [1, 2, 3, 4, 5, 6, 7, 8]);

function draw() {
  const { layers, labels } = SUBURBS[PLACES[current][0]];
  const path = (d, cls, width) => d ? `<path class="${cls}" d="${d}"${width ? ` stroke-width="${width}"` : ''}/>` : '';
  let out = ['park', 'school', 'creek', 'water'].map(l => path(layers[l], `l-${l}`)).join('');
  for (const [name, edge] of ROADS) {
    const yellow = name === 'street' || name === 'mid' ? '' : 'y ';
    out += path(layers[name + '_old'], yellow + 'edge', edge) + path(layers[name + '_new'], 'new casing', edge + 3);
  }
  for (const [name, , inner] of ROADS) {
    const yellow = name === 'street' || name === 'mid' ? '' : 'y ';
    out += path(layers[name + '_old'], yellow + 'fill', inner) + path(layers[name + '_new'], 'new', inner);
  }
  out += path(layers.rail, 'l-rail') + path(layers.rail, 'l-rail dash');
  for (let x = 250; x < 3000; x += 250) out += `<path class="grid" d="M${x} 0V2000"/>`;
  for (let y = 250; y < 2000; y += 250) out += `<path class="grid" d="M0 ${y}H3000"/>`;
  out += labels.map(([t, x, y, a]) => `<text transform="translate(${x} ${y}) rotate(${a})">${t}</text>`).join('');
  sheet.innerHTML = out;
}

function show() {
  draw();
  const [key, name] = PLACES[current], s = SUBURBS[key];
  document.getElementById('count').innerHTML = `<b>${s.kmNew} km of road</b> and ${s.streetsNew} street names drawn in OpenStreetMap since 2016, in this part of ${name}.`;
  sheet.setAttribute('class', 'growing');
  clearTimeout(grown);
  grown = setTimeout(() => sheet.classList.remove('growing'), GROW_MS);
}

tabs.innerHTML = PLACES.map(([, name, state], i) => `<button aria-pressed="${!i}"><b>${name}</b><span>${state}</span></button>`).join('');
[...tabs.children].forEach((tab, i) => tab.addEventListener('click', () => {
  current = i;
  [...tabs.children].forEach((t, j) => t.setAttribute('aria-pressed', i === j));
  show();
}));
show();

// Voices and the drag-to-compare photo

let playing = null;

function stopVoice() {
  if (!playing) return;
  playing.audio.pause();
  playing.button.setAttribute('aria-pressed', 'false');
  playing = null;
}

document.querySelectorAll('[data-voice]').forEach(button => {
  const audio = new Audio(`assets/${button.dataset.voice}.mp3`);
  audio.preload = 'none';
  audio.addEventListener('ended', stopVoice);
  button.setAttribute('aria-pressed', 'false');
  button.addEventListener('click', () => {
    const wasPlaying = playing && playing.button === button;
    stopVoice();
    if (wasPlaying) return;
    audio.currentTime = 0;
    audio.play();
    button.setAttribute('aria-pressed', 'true');
    playing = { audio, button };
  });
});

document.querySelectorAll('.wipe').forEach(wipe => {
  const range = wipe.querySelector('input');
  const update = () => wipe.style.setProperty('--at', `${range.value}%`);
  range.addEventListener('input', update);
  update();
});

// Downloads

// The page is written with direct links to a real release, so it works without this. When GitHub
// answers, point each button at the newest release that has its file.
const RELEASE_API = 'https://api.github.com/repos/hyprninja/OpenLion/releases/latest';
const RELEASE_FILES = 'https://github.com/hyprninja/OpenLion/releases/download/';

async function useNewestRelease() {
  const response = await fetch(RELEASE_API);
  if (!response.ok) return;
  const release = await response.json();
  const urls = release.assets.map(a => a.browser_download_url).filter(u => u.startsWith(RELEASE_FILES));
  const windows = urls.find(u => u.endsWith('.msi')), mac = urls.find(u => u.endsWith('.dmg'));
  // A release gets its two installers at different times. Keep the working links until both are there.
  if (!windows || !mac) return;
  document.querySelectorAll('[data-download=windows]').forEach(a => a.href = windows);
  document.querySelectorAll('[data-download=mac]').forEach(a => a.href = mac);
  document.getElementById('version').textContent = release.tag_name.replace(/^v/, '');
}
useNewestRelease().catch(() => {});
