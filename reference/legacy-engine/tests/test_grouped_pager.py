"""Issue #12: every case in every per-person group is collected.

Runs the real Scraper against a headless Chromium page that mimics the portal's
per-person grids. Markup (ids, classes, link titles) is copied from the saved
SmartSearchResults source in reference/portal; paging behaviour is simulated in JS.
"""
from __future__ import annotations

import pytest

from app.models import Settings
from app.scraper import Scraper

sync_api = pytest.importorskip("playwright.sync_api")

PAGE = """
<html><body><div id="Grid">
<script>
function mount(id, cases) {
  const div = document.createElement('div');
  div.id = 'CaseResultsGrid_' + id;
  div.className = 'k-widget k-grid';
  div.innerHTML = '<table><tbody></tbody></table><div class="k-pager-wrap k-grid-pager k-widget">' +
    '<a class="k-link k-state-disabled" data-page="1" href="#" title="Go to the previous page"></a>' +
    '<a class="k-link" data-page="2" href="#" title="Go to the next page"></a>' +
    '<span class="k-pager-info k-label"></span></div>';
  document.getElementById('Grid').appendChild(div);
  let page = 1;
  const tbody = div.querySelector('tbody'), info = div.querySelector('.k-pager-info');
  const next = div.querySelector('a[title="Go to the next page"]');
  function render() {
    const slice = cases.slice((page - 1) * 10, page * 10);
    tbody.innerHTML = slice.map(c =>
      '<tr><td><a href="" class="caseLink" data-url="/app/RegisterOfActions/?id=' + c + '">' + c + '</a></td>' +
      '<td><div class="big-search-type" title="A VS B">A VS B</div></td></tr>').join('');
    const last = Math.min(page * 10, cases.length);
    info.textContent = ((page - 1) * 10 + 1) + ' - ' + last + ' of ' + cases.length + ' items';
    next.classList.toggle('k-state-disabled', last >= cases.length);
  }
  next.addEventListener('click', e => {
    e.preventDefault();
    if (next.classList.contains('k-state-disabled')) return;
    page++; setTimeout(render, 30);
  });
  render();
}
const mk = (p, n) => Array.from({length: n}, (_, i) => p + String(i + 1).padStart(3, '0'));
mount('AAA', mk('26CV1-', 15));    // the 10-of-15 group from run #54
mount('BBB', mk('26CV2-', 3));
mount('CCC', mk('26CV3-', 1));
</script></div></body></html>
"""


@pytest.fixture(scope="module")
def browser_page():
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:                      # browser not installed
            pytest.skip(f"chromium unavailable: {exc}")
        yield browser.new_page()
        browser.close()


def test_collects_every_case_in_every_group(browser_page):
    browser_page.set_content(PAGE)
    log = []
    scraper = Scraper(Settings(), log_cb=log.append)
    scraper._page = browser_page          # the captcha check reads self._page
    rows = scraper._collect_all_rows(browser_page)

    numbers = [r.case_number for r in rows]
    assert len(numbers) == 19 and len(set(numbers)) == 19       # 15 + 3 + 1, none missed
    assert "26CV1-015" in numbers                               # the page-2 case that was lost
    assert not any("WARNING" in m for m in log)


def test_falls_back_when_no_per_person_grids(browser_page):
    browser_page.set_content('<table><tr><td><a class="caseLink" data-url="/x">26CV9-001</a></td></tr></table>'
                             '<span class="k-pager-info">1 - 1 of 1 items</span>')
    log = []
    scraper = Scraper(Settings(), log_cb=log.append)
    scraper._page = browser_page
    rows = scraper._collect_all_rows(browser_page)
    assert [r.case_number for r in rows] == ["26CV9-001"]
    assert any("fallback" in m for m in log)
