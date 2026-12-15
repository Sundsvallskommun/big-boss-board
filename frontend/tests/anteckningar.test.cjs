const test = require('node:test');
const assert = require('node:assert/strict');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const { load } = require('./load-module.cjs');

const { Dashboard } = load('components/Dashboard.tsx');
const { filfel } = load('components/AnteckningFiler.tsx');
const filregler = { max_bytes: 20_000_000, filandelser: ['txt', 'pdf'] };

function dialog(regler) {
  const areas = ['Verksamhet', 'Ekonomi'].map((namn, i) => ({
    area: { id: i + 1, key: namn.toLowerCase(), namn, ikon: 'target', questions: [] },
    measurement: null, activities: [], status_historik: [],
  }));
  return renderToStaticMarkup(React.createElement(Dashboard, {
    dialogue: {
      id: 1, organisation: { id: 3, namn: 'Testförvaltning' }, areas, filregler: regler,
      anteckningsblock: [
        { id: 2, kpi_area_id: 2, text: 'Annat område', filer: [] },
        { id: 1, kpi_area_id: 1, text: 'Följ upp målet', filer: [
          { id: 7, filnamn: 'Underlag.txt', storlek: 12 },
        ] },
      ],
    },
  }));
}

test('valt kort har ett eget block, bilaga och en väg till nästa område', () => {
  const html = dialog(filregler);
  assert.match(html, /Nästa område: Ekonomi/);
  assert.match(html, /Visa anteckningsblock för Verksamhet \(har innehåll\)/);
  assert.match(html, /Följ upp målet/);
  assert.doesNotMatch(html, /Annat område/);
  assert.match(html, /href="\/api\/filer\/7"/);
  assert.match(html, /accept=".txt,.pdf"/);
  assert.equal((html.match(/id="anteckningsblock-text"/g) || []).length, 1);
});

test('utan lagring går texten fortfarande att läsa och uppladdning döljs', () => {
  const html = dialog(null);
  assert.match(html, /Följ upp målet/);
  assert.match(html, /Fillagringen är inte tillgänglig/);
  assert.doesNotMatch(html, /Ladda upp filer/);
});

test('filvalet följer dialogens gräns och filtyper', () => {
  const regler = { ...filregler, max_bytes: 4 };
  assert.equal(filfel([{ name: 'OK.PDF', size: 4 }], regler), '');
  assert.match(filfel([{ name: 'bild.png', size: 1 }], regler), /filtypen/);
  assert.match(filfel([{ name: 'stor.txt', size: 5 }], regler), /för stor/);
  assert.match(filfel([{ name: 'tom.txt', size: 0 }], regler), /tom/);
});
