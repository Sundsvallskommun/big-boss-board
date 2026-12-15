const test = require('node:test');
const assert = require('node:assert/strict');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const { load } = require('./load-module.cjs');

const { Dashboard } = load('components/Dashboard.tsx');

function dialog() {
  const areas = ['Verksamhet', 'Ekonomi'].map((namn, i) => ({
    area: { id: i + 1, key: namn.toLowerCase(), namn, ikon: 'target', questions: [] },
    measurement: null, activities: [], status_historik: [],
  }));
  return renderToStaticMarkup(React.createElement(Dashboard, {
    dialogue: {
      id: 1, organisation: { id: 3, namn: 'Testförvaltning' }, areas,
      anteckningsblock: [
        { id: 2, kpi_area_id: 2, text: 'Annat område' },
        { id: 1, kpi_area_id: 1, text: 'Följ upp målet' },
      ],
    },
  }));
}

test('valt kort har ett eget textblock och en väg till nästa område', () => {
  const html = dialog();
  assert.match(html, /Nästa område: Ekonomi/);
  assert.match(html, /Visa anteckningsblock för Verksamhet \(har innehåll\)/);
  assert.match(html, /Följ upp målet/);
  assert.doesNotMatch(html, /Annat område/);
  assert.doesNotMatch(html, /type="file"|Ladda upp|Fillagring/);
  assert.match(html, /Alla med åtkomst till dialogen/);
  assert.equal((html.match(/id="anteckningsblock-text"/g) || []).length, 1);
});
