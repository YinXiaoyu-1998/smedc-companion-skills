(() => {
  'use strict';
  const D = JSON.parse(document.getElementById('report-data').textContent);
  const content = JSON.parse(document.getElementById('weekly-dashboard-content').textContent);
  const X = content.details;
  const V = content.customer_voice;
  const { current: currentLabel, previous: previousLabel, next: nextLabel } = D.meta.period_labels;
  const periodKey = D.meta.report_type;
  const windowDates = D.meta.target_windows;
  const fullDate = (value) => value.replaceAll('-', '.');
  const shortDate = (value) => fullDate(value).slice(5);
  const dateRange = (period, year = false) => {
    const { start, end } = windowDates[period];
    return (
      (year ? fullDate(start) : shortDate(start)) +
      ' — ' +
      (year && start.slice(0, 4) !== end.slice(0, 4) ? fullDate(end) : shortDate(end))
    );
  };
  const STRUCTURE = JSON.parse(document.getElementById('report-structure').textContent);
  function resolveRoute(parts) {
    return STRUCTURE.routes.find((r) => {
      const p = r.pattern.split('/');
      return (
        p.length === parts.length &&
        p.every((v, i) => (v.startsWith(':') ? Boolean(parts[i]) : v === parts[i]))
      );
    });
  }
  const rows = D.comparison.filter((row) => row.current_rows);
  const app = document.createElement('main');
  app.id = 'px-app';
  document.body.prepend(app);
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
  const num = (v, d = 2) =>
    v === null || v === undefined || v === '' || !Number.isFinite(Number(v))
      ? '—'
      : Number(v).toLocaleString('zh-CN', { maximumFractionDigits: d, minimumFractionDigits: d });
  const wan = (v) => (v === null || v === undefined ? '—' : num(Number(v) / 10000, 2) + ' 万');
  const pct = (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? '—' : (v >= 0 ? '+' : '') + num(v * 100, 1) + '%');
  const short = (s) => s.match(/[（(]([^）()]+)[）)]$/)?.[1] || s;
  const route = (...xs) => {
    if (!resolveRoute(xs.map(String))) throw Error('Unregistered report route');
    return '#/alpha/' + xs.map((x) => encodeURIComponent(x)).join('/');
  };
  const link = (path, title, desc = '', icon = '↗') =>
    `<a class="px-module" href="${path}"><span class="px-icon" aria-hidden="true">${icon}</span><h3>${esc(title)}</h3><p>${esc(desc)}</p><span class="px-link">进入查看 →</span></a>`;
  const detail = (title, html) =>
    `<details class="px-detail"><summary>${esc(title)}</summary><div class="px-detail-body">${html}</div></details>`;
  const table = (heads, rs) =>
    `<div class="px-data-cards" role="list" aria-label="${esc(heads.join('、'))}">${rs
      .map((r) => {
        let delta = '';
        if (heads.length === 3 && heads[1] === currentLabel && heads[2] === previousLabel) {
          const raw = r.slice(1).map((x) => String(x).replace(/,/g, ''));
          if (raw.every((x) => /^-?\d+(\.\d+)?$/.test(x))) {
            const current = Number(raw[0]),
              previous = Number(raw[1]),
              change = current - previous;
            delta = `<p class="px-card-delta">较${previousLabel} ${change > 0 ? '+' : ''}${num(change, Number.isInteger(current) && Number.isInteger(previous) ? 0 : 2)}${previous !== 0 ? '（' + pct(change / Math.abs(previous)) + '）' : ''}</p>`;
          }
        }
        return `<article class="px-fact-card" role="listitem"><h3>${r[0]}</h3><dl>${r
          .slice(1)
          .map((c, i) => `<div><dt>${esc(heads[i + 1])}</dt><dd>${c}</dd></div>`)
          .join('')}</dl>${delta}</article>`;
      })
      .join('')}</div>`;

  function kpis(items) {
    return `<div class="px-kpis">${items.map(([label, value, note]) =>
      `<div class="px-kpi"><span class="px-kpi-label">${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note || '')}</small></div>`).join('')}</div>`;
  }
  const kpiCatalog = {
    net_revenue: { label: '订单营业收入', unit: '元', decimals: 0 },
    positive_orders: { label: '正向订单', unit: '单', decimals: 0 },
    post_discount_aov: { label: '折后单均', unit: '元', decimals: 2 },
    delivery_revenue_share: { label: '外卖收入占比', unit: '%', decimals: 1 },
    dine_in_headcount: { label: '堂食客流', unit: '人次', decimals: 0 },
    estimated_table_turnover: { label: '估算翻台率', unit: '轮/桌/天', decimals: 2 },
  };
  const kpiEntities = content.cockpitKpis?.entities || {};
  const measured = (value) => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));
  const kpiValue = ({ unit, decimals }, value, showUnit = true) => {
    if (!measured(value)) return '—';
    if (unit === '%') return num(value * 100, decimals) + '%';
    if (unit === '元' && decimals === 0 && Math.abs(value) >= 10000) return num(value / 10000, 2) + ' 万元';
    return num(value, decimals) + (showUnit ? ' ' + unit : '');
  };

  function storeRevenue(row) {
    return kpiEntities[row['门店名称']]?.metrics?.net_revenue ?? {
      value: row.current_net_revenue, yoy: row.yoy_net_revenue_pct, previous: row.wow_net_revenue_pct,
    };
  }
  function storeComparisons({yoy, previous}) {
    const change = (label, raw) => {
      const value = measured(raw) ? Number(raw) || 0 : null;
      const tone = value < 0 ? 'px-down' : value > 0 ? 'px-up' : 'px-muted';
      return `<span>${label} <b class="${tone}">${pct(value)}</b></span>`;
    };
    return `<span class="px-store-comparisons">${change('同比', yoy)} · ${change('环比', previous)}</span>`;
  }

  function legacyKpis(name) {
    const row = rows.find((item) => item['门店名称'] === name);
    const aggregate = (field) => row ? row[field] : dashSum(field);
    const revenue = name === '__all__' ? D.kpis.current_revenue : aggregate('current_net_revenue');
    const orders = aggregate('current_positive_orders');
    const delivery = aggregate('current_delivery_revenue');
    const dining = diningMetrics(name === '__all__' ? null : name)?.total;
    return {
      net_revenue: row ? storeRevenue(row) : { value: revenue, previous: D.kpis.wow_pct },
      positive_orders: { value: orders },
      post_discount_aov: { value: measured(revenue) && orders > 0 ? revenue / orders : null },
      delivery_revenue_share: { value: measured(delivery) && revenue > 0 ? delivery / revenue : null },
      dine_in_headcount: { value: dining?.dine_in_headcount },
      estimated_table_turnover: { value: dining?.estimated_table_turnover },
    };
  }
  function cockpitCards(name = '__all__') {
    const store = rows.find((row) => row['门店名称'] === name);
    const metrics = kpiEntities[name]?.metrics || legacyKpis(name);
    return `<div class="px-kpis px-kpis-six px-cockpit-kpis">${Object.entries(kpiCatalog).map(([id, metric]) => {
      const current = (store && id === 'net_revenue' ? storeRevenue(store) : metrics[id]) || {};
      const { observed, expected } = current.coverage || {};
      const comparable = ['yoy', 'previous'].map((key) => current.comparisons?.[key]);
      const partial = comparable.map((item, index) => item?.stores < item?.totalStores
        ? `${index === 0 ? '同比' : '环比'}可比 ${item.stores}/${item.totalStores} 店` : '').filter(Boolean).join(' · ');
      const coverage = measured(observed) && measured(expected) && observed < expected ? `有数据 ${observed}/${expected} 个店日` : '';
      return `<a class="px-kpi" href="${route('kpi', id, name)}">
        <span class="px-kpi-label">${metric.label} <span aria-hidden="true">↗</span></span>
        <strong>${kpiValue(metric, current.value)}</strong>
        <small>同比 <b class="${current.yoy < 0 ? 'px-down' : 'px-up'}">${pct(current.yoy)}</b> · 环比 <b class="${current.previous < 0 ? 'px-down' : 'px-up'}">${pct(current.previous)}</b></small>
        ${[coverage, partial].filter(Boolean).map((line) => `<small class="px-kpi-scope">${line}</small>`).join('')}
      </a>`;
    }).join('')}</div>`;
  }

  const defaultGrain = periodKey === 'monthly' ? 'month' : 'week';
  const kpiTrendState = { ranges: new Map() };
  const homeTrendState = { ranges: new Map() };
  const legacyTrendState = { ranges: new Map() };

  function kpiComparisonNote(card) {
    if (!card) return '';
    const notes = [];
    const partial = [];
    for (const [key, label] of [['yoy', '同比'], ['previous', '环比']]) {
      const basis = card.comparisons?.[key];
      if (!measured(card[key])) {
        notes.push(`${label}未计算，${measured(basis?.baseline) && Number(basis.baseline) === 0
          ? '基期为零' : '可比店日不足或基期无有效值'}`);
      } else if (basis?.stores < basis?.totalStores) {
        partial.push(`${label}按 ${basis.stores}/${basis.totalStores} 家数据完整的门店计算`);
      }
    }
    if (partial.length) {
      notes.unshift(`趋势按各期实绩汇总。${partial.join('，')}`);
    }
    return notes.length ? notes.join('。') + '。' : '';
  }

  function legacyTrendView(grain) {
    return D.trend_by_grain?.[grain] || (grain === defaultGrain
      ? { entities: D.trend_entities || [{key: '__all__', label: '全体门店', rows: D.trend}], note: D.trend_note } : {});
  }

  function kpiTrendRows(id, name, grain) {
    const slots = kpiEntities[name]?.history?.[grain] || [];
    const result = slots.map((slot) => ({
      week_label: slot.label,
      current_week_range: slot.currentRange,
      prior_week_range: slot.priorRange,
      current_value: slot.current?.[id],
      prior_value: slot.prior?.[id],
      coverage: { current: slot.coverage?.current?.[id], prior: slot.coverage?.prior?.[id] },
    }));
    if (id !== 'net_revenue' || result.some((row) => [row.current_value, row.prior_value].some(measured))) return result;
    const source = legacyTrendView(grain).entities;
    const legacy = source?.find((entity) => entity.key === name)?.rows;
    return legacy?.length ? legacy.map((row) => ({
      ...row,
      current_value: Object.hasOwn(row, 'current_net_revenue') ? row.current_net_revenue : row.net_revenue,
      prior_value: row.prior_net_revenue,
    })) : result;
  }

  function mountTrend({id = 'net_revenue', store, state, target = 'px-mount', changeStore}) {
    mount(trendNode, target);
    const metric = kpiCatalog[id];
    const revenue = id === 'net_revenue';
    const currentOptions = [{key: '__all__', label: '全体门店'},
      ...rows.map((row) => ({key: row['门店名称'], label: row['门店名称']}))];
    const hasKpiHistory = Object.keys(kpiEntities).length > 0;
    const views = new Map();
    configureReportTrend({
      store,
      title: revenue ? '收入' : metric.label,
      state,
      grains: ['day', 'week', 'month'].filter((grain) => hasKpiHistory || grain === defaultGrain
        || (revenue && legacyTrendView(grain).entities?.length)),
      fields: ['current_value', 'prior_value'],
      changeStore,
      note: (name) => kpiComparisonNote(kpiEntities[name]?.metrics?.[id]),
      format: revenue ? revenueTrendFormat : {
        label: metric.label,
        axisLabel: `${metric.label}（${metric.unit}）`,
        axis: (value) => kpiValue(metric, value, false),
        value: (value) => kpiValue(metric, value),
      },
      view: (grain) => {
        if (!views.has(grain)) {
          const legacy = revenue ? legacyTrendView(grain) : {};
          const options = !hasKpiHistory && legacy.entities?.length ? legacy.entities : currentOptions;
          views.set(grain, { note: legacy.note,
            entities: options.map(({key, label}) => ({key, label, rows: kpiTrendRows(id, key, grain)})) });
        }
        return views.get(grain);
      },
    });
  }

  function kpiPage(id, name) {
    if (!Object.hasOwn(kpiCatalog, id) || (name !== '__all__' && !rows.some((row) => row['门店名称'] === name))) {
      throw Error('Unknown KPI or store');
    }
    const metric = kpiCatalog[id];
    const detailStore = rows.findIndex((row) => row['门店名称'] === name);
    const path = detailStore < 0 ? crumbs([[metric.label]]) : storeCrumbs(detailStore, [metric.label]);
    const dining = id === 'dine_in_headcount' || id === 'estimated_table_turnover'
      ? diningMetrics(name === '__all__' ? null : name) : null;
    shell(`${path}${heading(metric.label, name === '__all__' ? '全体门店' : name)}
      <div class="px-trend-metric"><label>指标 <select id="px-kpi-metric" class="mini-select">${Object.entries(kpiCatalog).map(([key, item]) =>
        `<option value="${key}" ${key === id ? 'selected' : ''}>${item.label}</option>`).join('')}</select></label></div>
      <div id="px-mount" class="px-mounted-panel px-trend-host"></div>
      ${dining ? '<button type="button" class="px-inline-control" data-dining-detail aria-haspopup="dialog">查看本期逐日明细</button>' : ''}`);
    bindDiningDetail(dining);
    document.getElementById('px-kpi-metric').onchange = (event) => {
      location.hash = route('kpi', event.target.value, name);
    };
    mountTrend({id, store: name, state: kpiTrendState,
      changeStore: (store) => { location.hash = route('kpi', id, store); }});
  }

  const summary = (text, label = `${currentLabel}判断`) =>
    `<div class="px-summary"><label>${esc(label)}</label><p>${esc(text)}</p></div>`;
  const heading = (title, sub = '') =>
    `<div class="px-headline"><div><h1 tabindex="-1">${esc(title)}</h1>${sub ? `<p>${esc(sub)}</p>` : ''}</div></div>`;
  const reviews = new Map(
    [...document.querySelectorAll('.store-review-card')].map((n) => [
      n.querySelector('summary').textContent.trim(),
      n,
    ]),
  );
  const findings = content.advisory?.findings || [];
  const advice = [...document.querySelectorAll('#business-advisory>details')];
  const ptext = (node, i) =>
    node?.querySelectorAll(':scope>p')[i]?.textContent.replace(/^[^：]+：/, '') || '';
  const mealNode = (name) => reviews.get(name)?.querySelector('[data-review-section="meal_periods"]');
  const crumbs = (items) =>
    `<nav class="px-breadcrumbs" aria-label="阅读路径"><a href="${route('home')}">企业总览</a>${items.map((x) => `<span aria-hidden="true">/</span>${x[1] ? `<a href="${x[1]}">${esc(x[0])}</a>` : `<span aria-current="page">${esc(x[0])}</span>`}`).join('')}</nav>`;
  const storeCrumbs = (i, ...extra) =>
    crumbs([[short(rows[i]['门店名称']), extra.length ? route('store', i) : null], ...extra]);
  let mounted = [];
  let lastRoute = null;
  const saved = new Map();
  const listStates = new Map();
  let storeQuery = '',
    storeGroup = '全部';
  function restore() {
    if (dashboardTrendObserver) {
      dashboardTrendObserver.disconnect();
      dashboardTrendObserver = null;
    }
    document.querySelectorAll('#trend text[data-full-date]').forEach((t) => {
      t.textContent = t.dataset.fullDate;
      delete t.dataset.fullDate;
    });
    if (dashboardObserver) {
      dashboardObserver.disconnect();
      dashboardObserver = null;
    }
    for (const { node, mark } of mounted) {
      mark.before(node);
      mark.remove();
    }
    mounted = [];
  }
  function mount(node, target = 'px-mount') {
    const mark = document.createComment('panel-position');
    node.before(mark);
    mounted.push({ node, mark });
    document.getElementById(target).append(node);
    if (!['stall-mix', 'product-sales-per-10k', 'stall-drivers'].includes(node.id)) convertLegacyTables(node);
  }
  function convertLegacyTables(root) {
    for (const t of root.querySelectorAll('table')) {
      t.classList.add('px-source-table');
      let out = t.nextElementSibling;
      if (!out?.classList.contains('px-legacy-cards')) {
        out = document.createElement('div');
        out.className = 'px-legacy-cards';
        t.after(out);
      }
      const heads = [...t.querySelectorAll('thead th')].map((x) => x.textContent.trim());
      const body = [...t.querySelectorAll('tbody tr')]
        .map((tr) => [...tr.querySelectorAll(':scope>td')].map((td) => esc(td.textContent.trim())))
        .filter((r) => r.length);
      if (heads.length && body.length) out.innerHTML = table(heads, body);
      else {
        t.classList.remove('px-source-table');
        out.remove();
      }
    }
  }
  const charts = [];
  for (const id of ['summary', 'ranking', 'stores', 'channels', 'drivers', 'daypart-drivers', 'dayparts']) {
    const sec = document.getElementById(id);
    if (!sec) continue;
    const panels = [...sec.querySelectorAll(':scope>.panel,:scope>.grid-2>.panel')];
    if (panels.length)
      for (const node of panels)
        charts.push({
          section: id,
          title: node.querySelector('h3')?.textContent || sec.querySelector('h2')?.textContent,
          node,
        });
    else charts.push({ section: id, title: sec.querySelector('h2')?.textContent, node: sec });
  }
  for (const [id, title] of [
    ['stall-mix', '档口占比'],
    ['product-sales-per-10k', '产品万元销量'],
    ['stall-drivers', '档口归因'],
  ]) {
    const node = document.getElementById(id);
    if (node) charts.push({ section: id, title, node });
  }
  const trendNode = document.getElementById('trend').closest('.panel');
  const hourlyNode = document.getElementById('hourlyRevenueBar').closest('.panel');
  const mobileNavQuery = matchMedia('(max-width: 820px)');
  let sidebarCollapsed = false;
  let mobileNavOpen = false;
  let activeRouteId = 'home';
  const sidebarLinks = [
    ['总览', ['home'], '▦'],
    ['门店', ['allstores'], '▤'],
    ...(findings.length ? [['经营建议', ['priorities'], '✓']] : []),
    ...(V ? [['顾客声音', ['reviews', 'all'], '◉']] : []),
    ['跨店专题', ['topics'], '▥'],
  ];

  function sidebarActivePage(page) {
    if (page === 'unknown') return null;
    if (['review_topic', 'review_evidence', 'review_word', 'reviews_store', 'reviews_all'].includes(page)) return 'reviews';
    if (['priorities', 'advice', 'advice_detail'].includes(page)) return 'priorities';
    if (['topics', 'chart', 'benchmark', 'trends'].includes(page)) return 'topics';
    return page === 'home' || (page === 'metric_trend' && location.hash.endsWith('/__all__')) ? 'home' : 'allstores';
  }

  function syncSidebar() {
    const mobile = mobileNavQuery.matches;
    const collapsed = !mobile && sidebarCollapsed;
    const open = mobile && mobileNavOpen;
    document.body.classList.toggle('px-sidebar-collapsed', collapsed);
    document.body.classList.toggle('px-sidebar-open', open);
    const navigation = document.getElementById('px-sidebar-nav');
    navigation.inert = mobile && !open;
    document.getElementById('px-reader').inert = open;
    const toggle = document.getElementById('px-sidebar-toggle');
    toggle.title = mobile ? '关闭导航' : collapsed ? '展开侧栏' : '收起侧栏';
    toggle.setAttribute('aria-label', toggle.title);
    toggle.querySelector('path').setAttribute('d', mobile ? 'M4 4l12 12M4 16L16 4' : 'M3 5h14M3 10h14M3 15h14');
    toggle.setAttribute('aria-expanded', String(mobile ? open : !collapsed));
    document.getElementById('px-mobile-open').setAttribute('aria-expanded', String(open));
  }

  function setMobileNav(open, returnFocus = false) {
    mobileNavOpen = open;
    syncSidebar();
    if (open) document.getElementById('px-sidebar-toggle').focus();
    else if (returnFocus) document.getElementById('px-mobile-open').focus();
  }

  mobileNavQuery.addEventListener('change', () => {
    const moveFocus = document.activeElement.closest('.px-sidebar, .px-mobile-header');
    mobileNavOpen = false;
    syncSidebar();
    if (moveFocus) document.getElementById(mobileNavQuery.matches ? 'px-mobile-open' : 'px-sidebar-toggle').focus();
  });

  document.addEventListener('keydown', (event) => {
    if (!mobileNavOpen) return;
    if (event.key === 'Escape') setMobileNav(false, true);
    if (event.key !== 'Tab') return;
    const first = app.querySelector('.px-sidebar-brand');
    const last = app.querySelector('#px-sidebar-links a:last-child');
    if (document.activeElement === (event.shiftKey ? first : last)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
  });

  const menuIcon = '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M3 5h14M3 10h14M3 15h14"/></svg>';
  function shell(body) {
    const current = sidebarActivePage(activeRouteId);
    app.innerHTML = `
  <aside id="px-sidebar-nav" class="px-sidebar" aria-label="企业全景驾驶舱导航">
   <div class="px-sidebar-head">
    <a class="px-sidebar-brand" href="${route('home')}" aria-label="企业全景驾驶舱"><img class="px-sidebar-logo" src="${esc(content.brandImage)}" alt="" width="224" height="320"></a>
    <button id="px-sidebar-toggle" type="button" aria-controls="px-sidebar-links" aria-label="收起或展开侧栏" title="收起或展开侧栏">${menuIcon}</button>
   </div>
   <nav id="px-sidebar-links" aria-label="主导航">
    ${sidebarLinks.map(([label, path, icon]) => `<a href="${route(...path)}" aria-label="${label}" title="${label}" ${current === path[0] ? 'aria-current="page"' : ''}><span class="px-sidebar-icon" aria-hidden="true">${icon}</span><span class="px-sidebar-text">${label}</span></a>`).join('')}
   </nav>
  </aside>
  <button class="px-sidebar-scrim" type="button" aria-label="关闭导航" tabindex="-1"></button>
  <div id="px-reader">
  <header class="px-mobile-header">
   <button id="px-mobile-open" type="button" aria-label="打开导航" aria-controls="px-sidebar-nav">${menuIcon}</button>
   <a href="${route('home')}" aria-label="企业全景驾驶舱"><img class="px-sidebar-logo" src="${esc(content.brandImage)}" alt="" width="224" height="320"></a>
  </header>
  ${body}
  <footer class="px-footer"><span>${esc(dateRange('current', true))}</span><span><a href="${route('design')}">数据说明</a></span></footer>
  </div>`;
    document.body.classList.add('px-has-sidebar');
    mobileNavOpen = false;
    syncSidebar();
    document.getElementById('px-sidebar-toggle').onclick = () => {
      if (mobileNavQuery.matches) setMobileNav(false, true);
      else {
        sidebarCollapsed = !sidebarCollapsed;
        syncSidebar();
      }
    };
    document.getElementById('px-mobile-open').onclick = () => setMobileNav(!mobileNavOpen, mobileNavOpen);
    app.querySelector('.px-sidebar-scrim').onclick = () => setMobileNav(false, true);
    app.querySelectorAll('.px-sidebar a').forEach((link) => {
      link.addEventListener('click', () => {
        if (!mobileNavOpen) return;
        const samePage = link.hash === location.hash;
        setMobileNav(false, samePage);
      });
    });
  }
  function evidenceValue(item) {
    if (!measured(item.value)) return esc(item.value);
    const value = Number(item.value);
    return item.format === 'percent' ? num(value * 100, 2) + '%' : value.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  }
  function adviceFlow(finding, index) {
    const action = finding.action;
    const evidence = finding.evidence.filter((item) => measured(item.value));
    const arrow = '<svg class="px-flow-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    return `<article class="px-finding">
      <div class="px-advice-flow">
        <section><h2>数值依据</h2><dl class="px-evidence-values">${evidence.slice(0, 4).map((item) =>
          `<div><dt>${esc(item.label)}</dt><dd>${evidenceValue(item)}</dd></div>`).join('')}</dl>
          <a href="${route('advice', index, 'evidence')}">查看全部引用依据 →</a>
        </section>${arrow}
        <section><h2>为什么关注</h2><p>${esc(finding.interpretation)}</p>
          <a href="${route('advice', index, 'why')}">查看可能原因 →</a>
        </section>${arrow}
        <section><h2>下一步</h2><ol>${action.steps.map((step) => `<li>${esc(step)}</li>`).join('')}</ol>
          <p class="px-flow-followup">${esc(action.owner_role)} · 复盘 ${esc(action.review_after)} · 观察 ${esc(action.primary_metric)}</p>
          <a href="${route('advice', index, 'action')}">查看执行与复盘条件 →</a>
        </section>
      </div>
    </article>`;
  }
  function priorities() {
    const summaries = findings.map((finding, index) => {
      const observation = finding.observation.trim();
      const firstSentence = observation.match(/^[^。！？!?]+[。！？!?]/u)?.[0] || observation;
      return `<li><a class="px-advice-summary" href="${route('advice', index)}" aria-labelledby="px-advice-title-${index}" aria-describedby="px-advice-observation-${index}">
        <div><h2 id="px-advice-title-${index}">${esc(finding.title)}</h2>
        <p id="px-advice-observation-${index}">${esc(firstSentence)}</p></div><span aria-hidden="true">→</span>
      </a></li>`;
    }).join('');
    const list = summaries ? `<ul class="px-advice-summaries">${summaries}</ul>`
      : '<p class="px-empty">本期暂无已核验的经营建议。</p>';
    shell(`${crumbs([['经营建议']])}${heading('经营建议')}${list}`);
  }

  function cards() {
    const query = storeQuery.trim().toLowerCase();
    return (
      rows
        .map((r, i) => ({ r, i }))
        .filter(
          ({ r }) =>
            (storeGroup === '全部' || r.store_size_bucket === storeGroup) &&
            r['门店名称'].toLowerCase().includes(query),
        )
        .map(({ r, i }) => {
          const revenue = storeRevenue(r);
          const note = ptext(mealNode(r['门店名称']), 1).split('。')[0].trim();
          return `<a class="px-store" href="${route('store', i)}"><div class="px-store-top"><h3>${esc(r['门店名称'])}</h3><span class="px-chip">${esc(r.store_size_bucket)}</span></div><div class="px-store-revenue"><strong>${measured(revenue.value) ? wan(revenue.value) : '—'}</strong>${storeComparisons(revenue)}</div>${note ? `<p>${esc(note)}。</p>` : ''}<div class="px-store-foot">进入门店 →</div></a>`;
        })
        .join('') || '<p class="px-empty">未找到匹配门店</p>'
    );
  }
  function storeLinks() {
    return rows.map((row, i) => `<a href="${route('store', i)}"><b>${esc(short(row['门店名称']))}</b>${storeComparisons(storeRevenue(row))}<span aria-hidden="true">↗</span></a>`).join('');
  }
  function storeGrid() {
    const groups = [...new Set(rows.map((row) => row.store_size_bucket))];
    const filters = groups.length > 1 ? ['全部', ...groups].map((g) =>
      `<button type="button" data-group="${esc(g)}" aria-pressed="${storeGroup === g}">${esc(g)}</button>`).join('') : '';
    return `<section class="px-section"><div class="px-section-head">
      <h2 id="px-store-count" aria-live="polite"></h2>
      <div class="px-tools"><input aria-label="搜索门店" placeholder="搜索门店" value="${esc(storeQuery)}">
        ${filters}<button id="px-store-reset" type="button" hidden>清除筛选</button>
      </div></div><div class="px-stores" id="px-stores"></div></section>`;
  }
  function bindSearch() {
    const input = app.querySelector('input[aria-label="搜索门店"]');
    const reset = document.getElementById('px-store-reset');
    const stores = document.getElementById('px-stores');
    function paint() {
      storeQuery = input.value;
      reset.hidden = !storeQuery && storeGroup === '全部';
      app.querySelectorAll('[data-group]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.group === storeGroup)));
      stores.innerHTML = cards();
      const count = stores.querySelectorAll('.px-store').length;
      document.getElementById('px-store-count').textContent = reset.hidden ? `共 ${count} 家门店` : `匹配 ${count} 家门店`;
    }
    input.oninput = paint;
    reset.onclick = () => {
      storeGroup = '全部';
      input.value = '';
      paint();
      input.focus();
    };
    app.querySelectorAll('[data-group]').forEach((b) => {
      b.onclick = () => {
        storeGroup = b.dataset.group;
        paint();
      };
    });
    paint();
  }
  function topics() {
    return `<div class="px-modules">${link(route('benchmark'), '门店横向对比', '按大小店看规模、增长和变化贡献', '▥')}${link(route('trends'), '收入趋势', '企业与单店，查看最近一年的变化', '⌁')}${V ? link(route('reviews', 'all'), '顾客声音', '逐店核心判断 → 值得保持与优先核查 → 引用证据', '◎') : ''}</div>`;
  }
  let dashboardObserver = null;
  let dashboardTrendObserver = null;
  let dashboardHour = '__all__';
  const palette = {
    teal: '#087f86',
    blue: '#426eb1',
    gold: '#c39934',
    green: '#578867',
    orange: '#be7250',
    purple: '#8770ac',
    red: '#b85c56',
    ink: '#29423c',
    muted: '#64736c',
    line: '#e8ede7',
  };
  const revenueLegend = [
    ['堂食', palette.teal],
    ['外卖', palette.blue],
    ['其他', palette.gold],
  ];
  const svgText = (x, y, text, extra = '') => `<text x="${x}" y="${y}" ${extra}>${esc(text)}</text>`;
  const svgRoot = (w, h, title, body) =>
    `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>${body}</svg>`;
  const chartLink = (i, title, body) =>
    `<a href="${route('store', i)}" aria-label="${esc(title)}"><title>${esc(title)}</title>${body}</a>`;
  const dashSum = (field) =>
    rows.every((r) => Number.isFinite(r[field])) ? rows.reduce((s, r) => s + r[field], 0) : null;
  function readableTrendTicks() {
    const small = innerWidth <= 720;
    document.querySelectorAll('#dash-trend-host #trend svg text').forEach((t) => {
      const full = t.dataset.fullDate || t.textContent;
      if (/^\d{4}-\d{2}-\d{2}$/.test(full)) {
        t.dataset.fullDate = full;
        t.setAttribute('aria-label', full);
        const label = small ? full.slice(5).replace('-', '/') : full;
        if (t.textContent !== label) t.textContent = label;
      }
    });
  }
  function dashboardRank(width) {
    const left = 86;
    const right = 53;
    const rowHeight = 23;
    const barHeight = 13;
    const plotWidth = width - left - right;
    const maximum = Math.max(1, ...rows.map((row) => row.current_net_revenue));
    let body = '';
    let y = 22;

    for (const group of D.segment_groups) {
      body += svgText(3, y - 7, group.label, 'class="dash-group-label"');
      body += svgText(
        width - 3,
        y - 7,
        `中位数 ${num(group.revenue_threshold / 10000, 1)}万`,
        'text-anchor="end" class="dash-small"',
      );
      const stores = rows
        .map((row, index) => ({ row, index }))
        .filter(({ row }) => row.store_size_bucket === group.key)
        .sort((a, b) => b.row.current_net_revenue - a.row.current_net_revenue);

      for (const { row, index } of stores) {
        const total = row.current_net_revenue;
        const dineIn = row.current_dine_in_revenue;
        const delivery = row.current_delivery_revenue;
        const other = total - dineIn - delivery;
        let x = left;
        let mark = svgText(left - 8, y + 12, short(row['门店名称']), 'text-anchor="end"');
        for (const [label, value, color] of [
          ['堂食', dineIn, palette.teal],
          ['外卖', delivery, palette.blue],
          ['其他', other, palette.gold],
        ]) {
          if (!Number.isFinite(value) || value < 0.01) continue;
          const barWidth = (plotWidth * value) / maximum;
          mark += `<rect x="${x}" y="${y + 1}" width="${barWidth}" height="${barHeight}" fill="${color}"><title>${label} ${num(value)} 元</title></rect>`;
          x += barWidth;
        }
        mark += svgText(x + 5, y + 12, num(total / 10000, 1) + '万', 'class="dash-value"');
        body += chartLink(
          index,
          `${row['门店名称']}，总收入 ${num(total)} 元，堂食 ${num(dineIn)} 元，外卖 ${num(delivery)} 元`,
          mark,
        );
        y += rowHeight;
      }
      y += 24;
    }
    return svgRoot(width, y - 18, '门店收入排名及堂食／外卖结构，按大小店分组', body);
  }

  function dashboardGrowth(width) {
    const sorted = rows
      .map((row, index) => ({ row, index }))
      .sort((a, b) => b.row.wow_net_revenue_pct - a.row.wow_net_revenue_pct);
    const nameX = 76;
    const left = 124;
    const right = 48;
    const top = 7;
    const rowHeight = 26;
    const height = top + rowHeight * rows.length + 3;
    const plotWidth = width - left - right;
    const series = [
      ['wow_net_revenue_pct', 0, palette.teal],
      ['yoy_net_revenue_pct', 11, palette.blue],
    ];
    const values = rows.flatMap((row) => series.map(([key]) => row[key])).filter(Number.isFinite);
    const min = Math.min(-0.35, ...values);
    const max = Math.max(0.35, ...values);
    const scale = (number) => left + ((number - min) / (max - min)) * plotWidth;
    const zero = scale(0);
    let body = `<line x1="${zero}" x2="${zero}" y1="2" y2="${height - 4}" stroke="#bdc9c0"/>`;

    for (const [position, { row, index }] of sorted.entries()) {
      const y = top + position * rowHeight;
      let mark = svgText(nameX, y + 12, short(row['门店名称']), 'text-anchor="end"');
      for (const [key, offset, color] of series) {
        const value = row[key];
        if (!Number.isFinite(value)) {
          mark += svgText(zero + 5, y + offset + 8, '—', 'class="dash-small"');
          continue;
        }
        const end = scale(value);
        mark += `<rect x="${Math.min(zero, end)}" y="${y + offset}" width="${Math.max(Math.abs(end - zero), 0.8)}" height="7" rx="2" fill="${color}"/>`;
        mark += svgText(
          end + (value >= 0 ? 5 : -5),
          y + offset + 7,
          pct(value),
          `text-anchor="${value >= 0 ? 'start' : 'end'}" class="dash-growth-value"`,
        );
      }
      body += chartLink(
        index,
        `${row['门店名称']}，环比 ${pct(row.wow_net_revenue_pct)}，同比 ${pct(row.yoy_net_revenue_pct)}`,
        mark,
      );
    }
    return svgRoot(width, height, '门店收入环比与同比，百分比标注于各条末端', body);
  }

  function dashboardQuadrants(w) {
    const h = D.segment_groups.length * 130 + 3,
      left = 32,
      right = 12,
      plotW = w - left - right;
    let body = '';
    D.segment_groups.forEach((group, g) => {
      const top = 20 + g * 130,
        plotH = 94;
      const selected = rows
        .map((r, i) => ({ r, i }))
        .filter((x) => x.r.store_size_bucket === group.key && Number.isFinite(x.r.wow_net_revenue_pct));
      const minX = Math.min(-0.32, ...selected.map((x) => x.r.wow_net_revenue_pct - 0.04)),
        maxX = Math.max(0.36, ...selected.map((x) => x.r.wow_net_revenue_pct + 0.04));
      const yMax =
        Math.ceil(
          Math.max(1, group.revenue_threshold, ...selected.map((x) => x.r.current_net_revenue)) / 50000,
        ) * 50000;
      const sx = (v) => left + ((v - minX) / (maxX - minX)) * plotW,
        sy = (v) => top + plotH - (v / yMax) * plotH,
        midY = sy(group.revenue_threshold),
        zero = sx(0);
      body +=
        svgText(4, top - 10, group.label, `class="dash-group-label"`) +
        svgText(
          w - 7,
          top - 10,
          `收入中位数 ${num(group.revenue_threshold / 10000, 1)}万`,
          `text-anchor="end" class="dash-small"`,
        );
      body += `<rect x="${zero}" y="${top}" width="${w - right - zero}" height="${midY - top}" fill="#f1f5ef"/><line x1="${left}" x2="${w - right}" y1="${midY}" y2="${midY}" stroke="#bacbbf" stroke-dasharray="3 3"/><line x1="${zero}" x2="${zero}" y1="${top}" y2="${top + plotH}" stroke="#bacbbf" stroke-dasharray="3 3"/><path d="M${left} ${top}V${top + plotH}H${w - right}" fill="none" stroke="#cbd5cc"/>`;
      body +=
        svgText(left + 4, top + 11, '高收入·回落', `class="dash-zone"`) +
        svgText(w - right - 4, top + 11, '高收入·增长', `text-anchor="end" class="dash-zone"`) +
        svgText(left + 4, top + plotH - 5, '低收入·回落', `class="dash-zone"`) +
        svgText(w - right - 4, top + plotH - 5, '低收入·增长', `text-anchor="end" class="dash-zone"`);
      const boxes = [];
      for (const { r, i } of selected.sort((a, b) => b.r.current_net_revenue - a.r.current_net_revenue)) {
        const x = sx(r.wow_net_revenue_pct),
          y = sy(r.current_net_revenue),
          label = short(r['门店名称']),
          tw = label.length * 11;
        let chosen = null;
        for (const [dx, dy] of [
          [8, -8],
          [8, 17],
          [-tw - 8, -8],
          [-tw - 8, 17],
          [8, -23],
          [-tw - 8, 32],
          [8, 32],
        ]) {
          const bx = Math.max(left + 2, Math.min(w - right - tw - 2, x + dx)),
            by = Math.max(top + 19, Math.min(top + plotH - 11, y + dy));
          const box = { x: bx, y: by - 10, w: tw, h: 14 };
          if (
            !boxes.some(
              (b) =>
                box.x < b.x + b.w + 3 &&
                box.x + box.w + 3 > b.x &&
                box.y < b.y + b.h + 3 &&
                box.y + box.h + 3 > b.y,
            )
          ) {
            chosen = box;
            break;
          }
        }
        chosen ??= {
          x: Math.max(left + 2, Math.min(w - right - tw - 2, x + 8)),
          y: Math.min(top + plotH - 20, y + 17) - 10,
          w: tw,
          h: 14,
        };
        boxes.push(chosen);
        const color =
          r.wow_net_revenue_pct < 0
            ? palette.red
            : r.current_net_revenue >= group.revenue_threshold
              ? palette.green
              : palette.blue;
        body += chartLink(
          i,
          `${r['门店名称']}，收入${wan(r.current_net_revenue)}，环比${pct(r.wow_net_revenue_pct)}`,
          `<line x1="${x}" y1="${y}" x2="${chosen.x + tw / 2}" y2="${chosen.y + 7}" stroke="${color}" opacity=".35"/><circle cx="${x}" cy="${y}" r="5" fill="${color}" stroke="white" stroke-width="1.5"/>` +
            svgText(chosen.x, chosen.y + 10, label, `class="dash-scatter-label"`),
        );
      }
      for (const v of [-0.25, 0, 0.25])
        body += svgText(
          sx(v),
          top + plotH + 14,
          (v * 100).toFixed(0) + '%',
          `text-anchor="middle" class="dash-small"`,
        );
    });
    return svgRoot(w, h, '门店经营四象限，横轴收入环比，纵轴订单营业收入，分别使用大小店组中位数', body);
  }
  function dashboardPlatforms(width) {
    const left = 86,
      right = 53,
      plotWidth = width - left - right,
      rowHeight = 23;
    const series = [
      ['美团', 'current_meituan_delivery_revenue', palette.green],
      ['淘宝闪购', 'current_eleme_delivery_revenue', palette.purple],
      ['京东', 'current_jd_delivery_revenue', palette.orange],
    ];
    const totals = rows.map((row) => series.reduce((sum, [, key]) => sum + (row[key] ?? 0), 0));
    const maximum = Math.max(1, ...totals);
    let body = '';
    rows.forEach((row, index) => {
      const y = 6 + index * rowHeight;
      let mark = svgText(left - 8, y + 12, short(row['门店名称']), 'text-anchor="end"');
      let x = left;
      for (const [label, key, color] of series) {
        const value = row[key];
        if (!Number.isFinite(value) || value <= 0) continue;
        const barWidth = (plotWidth * value) / maximum;
        mark += `<rect x="${x}" y="${y + 1}" width="${barWidth}" height="13" fill="${color}"><title>${label} ${num(value)} 元</title></rect>`;
        x += barWidth;
      }
      mark += svgText(x + 5, y + 12, num(totals[index] / 10000, 1) + '万', 'class="dash-value"');
      body += chartLink(index, `${row['门店名称']}，外卖平台收入合计 ${num(totals[index])} 元`, mark);
    });
    return svgRoot(width, rows.length * rowHeight + 9, '外卖平台收入', body);
  }
  function rankedRevenueDetail() {
    const title = STRUCTURE.dashboard.panels.find((panel) => panel.id === 'ranking').title;
    shell(`${crumbs([['跨店经营专题', route('benchmark')], [title]])}${heading(title)}
 <section class="dash-panel"><div class="dash-legend">${chartLegend(revenueLegend)}</div><div class="dash-plot" id="dash-ranked-detail"></div></section>`);
    const plot = document.getElementById('dash-ranked-detail');
    const draw = () => {
      plot.innerHTML = dashboardRank(Math.floor(plot.clientWidth));
    };
    draw();
    dashboardObserver = new ResizeObserver(draw);
    dashboardObserver.observe(plot);
  }

  function dashboardHours(w) {
    const entity =
      D.hourly_revenue_entities.find((e) => e.key === dashboardHour) || D.hourly_revenue_entities[0];
    if (entity.rows.every((row) => row.net_revenue === 0))
      return '<p class="px-module-empty">本期有记录的时段收入均为 0 元。</p>';
    const rs = entity.rows,
      left = 45,
      right = 12,
      top = 18,
      bottom = 33,
      h = 220,
      plotH = h - top - bottom,
      span = w - left - right,
      max = Math.ceil(Math.max(1, ...rs.map((r) => r.net_revenue)) / 50000) * 50000;
    let body = '';
    for (let i = 0; i <= 4; i++) {
      const val = (max * i) / 4,
        y = top + plotH - (val / max) * plotH;
      body +=
        `<line x1="${left}" x2="${w - right}" y1="${y}" y2="${y}" stroke="${palette.line}"/>` +
        svgText(left - 7, y + 4, num(val / 10000, 1), `text-anchor="end" class="dash-small"`);
    }
    rs.forEach((r, i) => {
      const x = left + (i * span) / 24 + (span / 24) * 0.14,
        width = (span / 24) * 0.72,
        height = (r.net_revenue / max) * plotH;
      body += `<rect x="${x}" y="${top + plotH - height}" width="${width}" height="${height}" rx="2" fill="${palette.teal}"><title>${esc(entity.label)} ${Number(r.hour)}点：${num(r.net_revenue)}元</title></rect>`;
      if (w > 600 || i % 2 === 0)
        body += svgText(
          x + width / 2,
          h - 12,
          Number(r.hour) + '时',
          `text-anchor="middle" class="dash-small"`,
        );
    });
    return svgRoot(w, h, `${entity.label}${currentLabel}24小时收入，单位万元`, body);
  }
  function chartLegend(items = []) {
    return items.map(([label, color]) => `<span><i style="background:${color}"></i>${label}</span>`).join('');
  }

  function dashPanel(config) {
    const legends = {
      growth: [
        ['环比', palette.teal],
        ['同比', palette.blue],
      ],
      ranking: revenueLegend,
      platforms: [
        ['美团', palette.green],
        ['淘宝闪购', palette.purple],
        ['京东', palette.orange],
      ],
    };
    const legend = chartLegend(legends[config.id]);
    const detail = `<a class="dash-more" href="${route('chart', config.detailChart)}" aria-label="查看${esc(config.title)}详情">↗</a>`;
    const options =
      config.id === 'hourly'
        ? D.hourly_revenue_entities
            .map(
              (entity) =>
                `<option value="${esc(entity.key)}" ${entity.key === dashboardHour ? 'selected' : ''}>${esc(entity.label)}</option>`,
            )
            .join('')
        : '';
    return `<section class="dash-panel dash-${config.id}" style="--dash-span:${config.span}" data-dashboard-chart="${config.id}">
  <div class="dash-panel-head">
   <h2>${esc(config.title)}${config.id === 'hourly' ? '<small>万元</small>' : ''}</h2>
   ${options ? `<select id="dash-hour-select" aria-label="首页时段收入门店">${options}</select>` : detail}
  </div>
  ${legend ? `<div class="dash-legend">${legend}</div>` : ''}
  <div ${config.id === 'trend' ? 'id="dash-trend-host" class="dash-trend-host"' : `id="dash-plot-${config.id}" class="dash-plot"`}></div>
 </section>`;
  }
  const panels = STRUCTURE.dashboard.panels.filter(
    (panel) =>
      ({
        trend: D.availability.trend || kpiTrendRows('net_revenue', '__all__', defaultGrain)
          .some((row) => [row.current_value, row.prior_value].some(measured)),
        ranking: rows.length,
        growth: rows.some(
          (row) => Number.isFinite(row.wow_net_revenue_pct) || Number.isFinite(row.yoy_net_revenue_pct),
        ),
        quadrants: rows.some((row) => Number.isFinite(row.wow_net_revenue_pct)),
        platforms: rows.some((row) =>
          ['meituan', 'eleme', 'jd'].some((key) =>
            Number.isFinite(row['current_' + key + '_delivery_revenue']),
          ),
        ),
        hourly: D.availability.dayparts,
      })[panel.id],
  );
  function diningMetrics(store = null) {
    const matches = (row) => store ? row.scope === 'store' && row['门店名称'] === store : row.scope === 'all';
    const total = X.dining?.[periodKey]?.find(matches);
    if (!total) return null;
    const measures = [
      ['堂食客流', 'dine_in_headcount', 'traffic_days', '人次', 0],
      ['估算翻台率', 'estimated_table_turnover', 'turnover_days', '轮/桌/天', 2],
    ];
    const show = (row, field, digits) => row[field] == null ? '—' : num(row[field], digits);
    const coverage = (row, key) => Number(row[key]) < Number(row.expected_store_days)
      ? `有数据 ${row[key]}/${row.expected_store_days} 个店日` : '';
    if (total.dine_in_headcount == null && total.estimated_table_turnover == null
        && !Number(total.excluded_orders)) return null;
    return { total, daily: X.dining.daily.filter(matches), measures, show, coverage };
  }

  function bindDiningDetail(dining) {
    const trigger = app.querySelector('[data-dining-detail]');
    if (dining && trigger) trigger.onclick = () => openDiningDetail(dining);
  }

  function openDiningDetail({ total, daily, measures, show, coverage }) {
    const exceptions = Number(total.excluded_orders)
      ? `<p class="px-small-note">${currentLabel}有 ${num(total.excluded_orders, 0)} 笔订单人数异常或不可用，已从客流剔除。${Number(total.excluded_registered_headcount) ? `可核对的原登记人数合计 ${num(total.excluded_registered_headcount, 0)} 人次。` : ''}</p>`
      : '';
    const days = daily.map((row) => `<tr><th scope="row">${esc(shortDate(row.business_date))}</th>${
      measures.map(([, field, key, , digits]) => {
        const note = coverage(row, key);
        return `<td>${show(row, field, digits)}${note ? `<small class="px-muted">${esc(note)}</small>` : ''}</td>`;
      }).join('')
    }</tr>`).join('');
    const dialog = document.createElement('dialog');
    dialog.className = 'px-dining-dialog';
    dialog.setAttribute('aria-labelledby', 'px-dining-title');
    dialog.innerHTML = `<div class="px-dining-header"><h2 id="px-dining-title">堂食客流与翻台 · 逐日明细</h2><form method="dialog"><button type="submit" autofocus>关闭</button></form></div>
      <div class="px-table-wrap"><table class="px-table"><thead><tr><th scope="col">营业日</th><th scope="col">客流<small>人次</small></th><th scope="col">估算翻台<small>轮/桌/天</small></th></tr></thead><tbody>${days}</tbody></table></div>
      ${exceptions}<p class="px-small-note">客流取已结账堂食订单的登记人数。翻台按堂食桌台使用次数除以系统配置桌日，含第一轮接待。</p>`;
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    document.body.append(dialog);
    dialog.showModal();
  }

  function laborLink(name) {
    const groups = (X.labor || []).filter((g) => !name || g.stores.includes(name));
    if (!groups.length) return '';
    const hint = groups.length === 1 && (!name || groups[0].stores.length === 1)
      ? `可用 ${groups[0].totals.availableStoreDays}/${groups[0].totals.storeDays} 店日` : '查看工时、订单与覆盖';
    const target = name ? rows.findIndex((row) => row['门店名称'] === name) : 'all';
    return `<div class="px-tools"><a href="${route('labor', target)}">人效 · ${hint} · 仅本地查看 →</a></div>`;
  }

  function laborDetails(index) {
    const store = index === 'all' ? null : rows[Number(index)]['门店名称'];
    const groups = (X.labor || []).filter((g) => !store || g.stores.includes(store));
    if (!groups.length) throw Error('No workforce data for this store');
    const coverage = { complete: '完整', partial: '部分覆盖', unavailable: '不可算' };
    const warnings = {
      incomplete_punches: '缺卡', unassigned_hours: '工时待归属', unassigned_sales: '销售待归属',
      unknown_hours: '实勤时长未知', missing_order_time: '订单时段待核', missing_business: '缺营业数据',
      sales_mismatch: '销售未对平', unknown_meal_period: '餐段待核', zero_hours: '无有效工时',
      unverified_order: '订单待核', unmatched_delivery: '外卖未匹配', overlapping_meals: '餐段重叠',
      outside_business_window: '营业窗外', overlapping_window: '营业窗重叠', missing_amount: '金额缺失',
      excluded_sales: '销售已排除', pending_sales: '销售待核', unknown_order: '订单未知', missing_attendance: '考勤缺失', missing_items: '缺品项销售',
      no_located_activity: '无可定位时段', order_heads_unavailable: '无法核对订单范围',
      unknown_channel: '未知渠道', identity_pending: '员工身份待核', department_conflict: '部门冲突',
      allocation_conflict: '实际工作店待核', duration_difference: '核定与区间时长不一致',
    };
    const hours = (value) => measured(value) ? num(value / 3600) : '—';
    const issues = (items) => items.map((w) => esc(warnings[w] || w)).join('、');
    function attendanceLabel(row, flags, unit = '人') {
      if (!(row.unknownPeople > 0 || (row.unknownPeople == null && flags.includes('unknown_hours')))) return '';
      const subtotal = measured(row.seconds) ? '已核实小计 · ' : '';
      return subtotal + '工时未知' + (row.unknownPeople > 0 ? ' ' + num(row.unknownPeople, 0) + ' ' + unit : '');
    }
    const department = (r) => r.unassigned ? '待归属' :
      groups[0].byDepartment ? (r.departmentName ?? '待归属') :
      groups[0].filteredDepartments ? '所选部门小计' : '整店';
    const records = groups.flatMap((g) => g.rows.filter((r) => !store || r.store === store));
    // Only summary rows enter this local dashboard. Drill to the service
    // numerator and denominator without including an employee data cache.
    const evidence = [];
    const value = (row, field, label, text, scope) => {
      if (!measured(row[field])) return '—';
      const key = evidence.push({row, field, label, scope}) - 1;
      return `<button class="px-labor-value" data-labor="${key}">${esc(text)}</button>`;
    };
    function rateInputs(row, n, field) {
      const basis = row.rateBases?.[n];
      const inputs = basis ? {[n]:basis.numerator, seconds:basis.seconds, people:basis.people, version:row.version} : row;
      const byHour = field.endsWith('PerHour');
      const divisor = byHour ? inputs.seconds : inputs.people;
      // Older saved summaries may lack the subset used for a published rate.
      if (!measured(inputs[n]) || !(divisor > 0) ||
          Math.abs(inputs[n] * (byHour ? 3600 : 1) / divisor - row[field]) > 0.00500001) return null;
      return inputs;
    }
    function explain(entry) {
      const {row, field, label, scope} = entry;
      const dialog = document.createElement('dialog');
      dialog.className = 'px-dining-dialog';
      dialog.setAttribute('aria-label', label);
      const isHours = field === 'seconds' || field.endsWith('Seconds');
      const byHour = field.endsWith('PerHour');
      const byPerson = field.endsWith('PerPerson');
      const n = field.startsWith('sales') ? 'sales' : 'orders';
      const d = byHour ? 'seconds' : 'people';
      const basis = row.rateBases?.[n];
      const rate = byHour || byPerson;
      const inputs = rate && rateInputs(row, n, field);
      const cohort = rate && basis ? ' · 纳入 ' + basis.units + ' 项，排除 ' + basis.excludedUnits + ' 项' +
        (basis.excludedReasons?.length ? '（' + basis.excludedReasons.map(k=>warnings[k] || k).join('、') + '）' : '') : '';
      const formula = rate && !inputs ? '服务未提供可复算的纳入范围' : rate ?
        value(inputs, n, n === 'sales' ? '纳入销售额（元）' : '纳入订单', inputs[n], scope+cohort) +
        (byHour ? ' × 3,600 ÷ ' : ' ÷ ') +
        value(inputs, d, byHour ? '纳入工时（秒）' : '纳入人数或人日', inputs[d], scope+cohort) + ' = ' + esc(row[field]) :
        esc(row[field]) + (isHours ? ' 秒 ÷ 3,600 = ' + hours(row[field]) + ' 工时' : '');
      dialog.innerHTML = `<div class="px-dining-header"><h2>${esc(label)}</h2><form method="dialog"><button type="submit" autofocus>返回</button></form></div>
        <p>${esc(scope+cohort)}</p><p>${formula}</p><p class="px-small-note">${esc(row.version || '服务按完整查询单独汇总，同日跨店人次和涉及单量按原范围去重')}</p>`;
      dialog.onclick = (event) => {
        const button = event.target.closest('[data-labor]');
        if (button) explain(evidence[Number(button.dataset.labor)]);
      };
      dialog.addEventListener('close', () => dialog.remove(), {once:true});
      document.body.append(dialog);
      dialog.showModal();
    }
    const totals = groups.filter((g) => !store || g.stores.length === 1).map((g) => {
      const t = g.totals;
      const range = g.startDate ? g.startDate + ' 至 ' + g.endDate + ' · ' : '';
      const label = range + g.stores.join('、') + ' · ' + coverage[t.coverage] + ' · 可用 ' + t.availableStoreDays + '/' + t.storeDays + ' 店日';
      const note = attendanceLabel(t, g.warnings, '人日');
      const cards = [
        ['每工时销售额', 'salesPerHour', '元', 'sales'],
        ['每工时订单量', 'ordersPerHour', '单', 'orders'],
        ['人均销售额', 'salesPerPerson', '元', 'sales'],
        ['人均订单量', 'ordersPerPerson', '单', 'orders'],
      ].map(([title, field, unit, n]) => {
        const input = rateInputs(t, n, field);
        const byHour = field.endsWith('PerHour');
        const d = byHour ? 'seconds' : 'people';
        const count = byHour ? hours(input?.seconds)+' 工时' : num(input?.people,0)+' 人日';
        const base = input && measured(t[field]) ? '纳入 ' +
          value(input,n,n==='sales'?'纳入销售额（元）':'纳入订单',num(input[n],n==='sales'?2:0)+' '+unit,label) + ' ÷ ' +
          value(input,d,byHour?'纳入工时':'纳入人日',count,label) : '';
        return `<div class="px-kpi"><span class="px-kpi-label">${title}</span>
          <strong>${value(t,field,title,num(t[field])+' '+unit,label)}</strong>
          <small>${base}</small></div>`;
      });
      const raw = t.rateBases ? ['sales','orders','seconds','people'].map((field, i) => {
        const unit = ['元销售额','单','工时','人日'][i];
        const amount = field === 'seconds' ? hours(t.seconds) : num(t[field],field==='sales'?2:0);
        return value(t,field,'全日原始合计 · '+unit,amount+' '+unit,label);
      }).join(' · ') : '';
      return `<h2>${esc(label)}${note ? ' · ' + note : ''}</h2><div class="px-kpis">${cards.join('')}</div>
        ${raw ? '<p class="px-small-note">全日原始合计 · '+raw+'</p>' : ''}`;
    }).join('');
    const path = store ? storeCrumbs(Number(index), ['人效']) : crumbs([['人效']]);
    const attribution = groups[0].version === 2 ? '新版独立归属。' : '兼容版汇总，归属口径取决于服务版本，请勿跨版本比较。';
    const hint = attribution + '整店日按营业额和核定工时统计，分时只计可定位的有效区间。部门和时段销售取品项明细。跨部门同单不可相加。“—”表示缺失或不可算。明细筛选不改变全日合计。同一笔待定位销售可能涉及多个时段，提示金额与单数不可相加。';
    shell(`${path}${heading('人效 · 仅本地查看', (store || '授权门店') + ' · ' + dateRange('current', true))}
      ${totals}<p class="px-small-note">${hint}</p><div class="px-tools">
      <input id="labor-filter" aria-label="筛选人效明细" placeholder="门店、日期、部门或时段">
      <button type="button" id="labor-reset">清除筛选</button></div>
      <div id="labor-cards"></div><div class="px-tools" id="labor-pages"></div>
      ${groups.some(g=>g.warnings.length) ? detail('待核事实',issues([...new Set(groups.flatMap(g=>g.warnings))])) : ''}`);
    const fixedEntries = evidence.length;
    document.getElementById('labor-cards').parentElement.addEventListener('click', event => {
      const button = event.target.closest('[data-labor]');
      if (button) explain(evidence[Number(button.dataset.labor)]);
    });
    const memory = listStates.get(lastRoute) || { page: 0, query: '' };
    const input = document.getElementById('labor-filter');
    const pages = document.getElementById('labor-pages');
    input.value = memory.query;
    let page = memory.page;
    function paint() {
      listStates.set(lastRoute, { page, query: input.value });
      const matching = records.filter((r) => [r.store, r.day, department(r), r.bucket].some(
        (v) => String(v ?? '').includes(input.value.trim())));
      evidence.length = fixedEntries;
      const cards = matching.slice(page * 12, page * 12 + 12).map((r) => {
        const scope = [r.store, r.day, department(r), r.bucket === 'day' ? '全天' : r.bucket].join(' · ');
        const cell = (field, name, text) => value(r, field, name, text, scope);
        const gaps = ['sales', 'orders'].map(field => {
          const status = r.metricCoverage?.[field];
          if (!status || status.state === 'complete' || status.unlocated === 0) return '';
          const label = (status.reasons.includes('missing_order_time') ? '待定位' : '待核') +
            (field === 'sales' ? '销售额' : '单量');
          const amount = status.unlocated;
          if (amount == null) return label + '未知';
          const text = num(amount,field === 'sales' ? 2 : 0) + (field === 'sales' ? ' 元' : ' 单');
          return label + ' ' + value({amount,version:r.version}, 'amount', label, text, scope);
        });
        return [
        [esc(r.store), esc(r.day), esc(department(r)),
         r.bucket === 'day' ? '全天' : esc(r.bucket)].join(' · '),
        [coverage[r.coverage], attendanceLabel(r, r.warnings), ...gaps].filter(Boolean).join(' · '),
        r.source === 'native' ? '自有' : '乐才', cell('salesPerHour','元/工时',num(r.salesPerHour)), cell('ordersPerHour','单/工时',num(r.ordersPerHour)),
        cell('salesPerPerson','元/人',num(r.salesPerPerson)), cell('ordersPerPerson','单/人',num(r.ordersPerPerson)),
        cell('sales','销售额（元）',num(r.sales)), cell('orders','有效订单',num(r.orders, 0)),
        ...(r.warnings.includes('missing_attendance') ? Array(8).fill('—') : [
          cell('seconds','核实工时',hours(r.seconds)), cell('people','人数',num(r.people,0)), cell('plannedSeconds','计划工时',hours(r.plannedSeconds)),
          cell('dueSeconds','应勤工时',hours(r.dueSeconds)), cell('locatedSeconds','已定位工时',hours(r.locatedSeconds)),
          cell('unlocatedSeconds','未定位工时',hours(r.unlocatedSeconds)), cell('completePeople','完整卡对人数',num(r.completePeople,0)),
          cell('unassignedSeconds','待归属工时',hours(r.unassignedSeconds))]),
        cell('unassignedSales','待归属销售',num(r.unassignedSales)), cell('salesDifference','销售差额',num(r.salesDifference)),
        cell('orderDifference','订单差额',num(r.orderDifference,0)), cell('missingTimeOrders','缺时刻订单',num(r.missingTimeOrders,0)), esc(r.version)];
      });
      document.getElementById('labor-cards').innerHTML = !cards.length ? '<p role="status">没有匹配的明细</p>' :
        table(['营业日与范围', '覆盖', '来源', '元/工时', '单/工时', '元/人', '单/人', '销售额（元）', '有效订单',
          '工时', '人数', '计划工时', '应勤工时', '已定位工时', '未定位工时', '完整卡对人数', '待归属工时',
          '待归属销售（元）', '销售差额（元）', '订单差额', '缺时刻订单', '版本'], cards);
      pages.hidden = matching.length <= 12;
      pages.innerHTML = `<button type="button" ${page ? '' : 'disabled'}>上一页</button>
        <span role="status">${page + 1} / ${Math.ceil(matching.length / 12)}</span>
        <button type="button" ${(page + 1) * 12 < matching.length ? '' : 'disabled'}>下一页</button>`;
      pages.firstElementChild.onclick = () => { page--; paint(); input.focus(); };
      pages.lastElementChild.onclick = () => { page++; paint(); input.focus(); };
    }
    input.oninput = () => { page = 0; paint(); };
    document.getElementById('labor-reset').onclick = () => { input.value = ''; input.oninput(); input.focus(); };
    paint();
  }

  function home(onlyStores = false) {
    if (onlyStores) {
      shell(`${heading('门店概览', `${dateRange('current', true)} · 选择门店查看经营明细`)}${storeGrid()}`);
      bindSearch();
      return;
    }
    shell(
      `<div class="dash-title"><h1 tabindex="-1">企业全景驾驶舱</h1><span>${periodKey === 'monthly' ? '月度' : '周度'} · ${esc(dateRange('current', true))} · ${rows.length} 家门店</span></div>${content.headline ? `<div class="dash-verdict"><span>${currentLabel}判断</span><p>${esc(content.headline)}</p>${findings.length ? `<a href="${route('priorities')}">看依据 →</a>` : ''}</div>` : ''}${cockpitCards()}${laborLink()}<div class="dash-grid" style="--dash-columns:${STRUCTURE.dashboard.desktopColumns}">${panels.map(dashPanel).join('')}</div><section class="dash-store-section"><div class="dash-section-heading"><h2>进入门店</h2></div><div class="dash-store-links">${storeLinks()}</div></section>`,
    );
    if (document.getElementById('dash-trend-host')) {
      mountTrend({state: homeTrendState, target: 'dash-trend-host'});
      readableTrendTicks();
      dashboardTrendObserver = new MutationObserver(readableTrendTicks);
      dashboardTrendObserver.observe(document.getElementById('trend'), { childList: true, subtree: true });
    }
    const renderers = {
      ranking: dashboardRank,
      growth: dashboardGrowth,
      quadrants: dashboardQuadrants,
      platforms: dashboardPlatforms,
      hourly: dashboardHours,
    };
    function redraw(el) {
      const id = el.id.replace('dash-plot-', '');
      const w = Math.max(260, Math.floor(el.clientWidth));
      el.innerHTML = renderers[id](w);
    }
    dashboardObserver = new ResizeObserver((entries) => {
      readableTrendTicks();
      for (const e of entries) {
        const el = e.target;
        const w = Math.floor(e.contentRect.width);
        if (el.dataset.width !== String(w)) {
          el.dataset.width = w;
          redraw(el);
        }
      }
    });
    app.querySelectorAll('.dash-plot').forEach((el) => {
      redraw(el);
      dashboardObserver.observe(el);
    });
    const hourlySelect = document.getElementById('dash-hour-select');
    if (hourlySelect)
      hourlySelect.onchange = (e) => {
        dashboardHour = e.target.value;
        redraw(document.getElementById('dash-plot-hourly'));
      };
  }

  function miniBars(entries, format) {
    const data = entries.filter((entry) => measured(entry[1])).slice(0, 5);
    if (!data.length) return '<p class="px-module-empty">本期暂无可用数据</p>';
    const maximum = Math.max(0, ...data.map(([, value]) => Number(value)));
    const minimum = Math.min(0, ...data.map(([, value]) => Number(value)));
    const total = maximum - minimum || 1;
    return `<ul class="px-module-bars">${data.map(([label, amount]) => {
      const start = (Math.min(0, amount) - minimum) / total * 100;
      const width = Math.abs(amount) / total * 100;
      return `<li><span title="${esc(label)}">${esc(label)}</span><i aria-hidden="true" style="--bar-left:${start}%;--bar-width:${width}%;--bar-zero:${-minimum / total * 100}%"></i><strong>${esc(format(amount))}</strong></li>`;
    }).join('')}</ul>`;
  }

  function mealSources(name) {
    const comparisons = X.meals.filter((row) => row.store === name &&
      Object.values(row.periods).some((period) => Object.values(period).some(measured)));
    const judgment = ptext(mealNode(name), 1).trim();
    const hourly = D.hourly_revenue_entities?.some((entity) =>
      entity.key === name && entity.rows.some((row) => measured(row.net_revenue)));
    return { comparisons, judgment, hourly };
  }

  function mealSlots(name, meal) {
    return (D.daypart_attribution?.comparison || []).filter((r) =>
      r['门店名称'] === name && r['餐段'] === meal &&
      [r.current_net_revenue, r.previous_net_revenue, r.yoy_net_revenue].some(measured));
  }

  function mealComparisonChart(meals, format) {
    const entries = meals.filter((meal) => [meal.periods.current.revenue, meal.periods.previous.revenue].some(measured));
    if (!entries.length) return '';
    const amounts = entries.flatMap((meal) => [meal.periods.current.revenue, meal.periods.previous.revenue]).filter(measured).map(Number);
    const low = Math.min(0, ...amounts), span = Math.max(0, ...amounts) - low || 1;
    return `<ul class="px-module-bars">${entries.map((meal) => {
      const bars = ['current', 'previous'].map((key, index) => {
        const value = meal.periods[key].revenue;
        if (!measured(value)) return '';
        return `<rect class="px-meal-${key}" x="${100 * (Math.min(0, value) - low) / span}" y="${index * 9}" width="${100 * Math.abs(value) / span}" height="7"/>`;
      }).join('');
      const current = format(meal.periods.current.revenue), previous = format(meal.periods.previous.revenue);
      return `<li><span>${esc(meal.meal)}</span><svg viewBox="0 0 100 16" preserveAspectRatio="none" role="img" aria-label="本期 ${esc(current)}，上期 ${esc(previous)}"><title>本期 ${esc(current)} · 上期 ${esc(previous)}</title>${bars}</svg><strong>${esc(current)}</strong></li>`;
    }).join('')}</ul>`;
  }

  function storeWordCloud(voice) {
    if (!voice?.words?.length) return '<p class="px-module-empty">本期暂无可展示的评价词</p>';
    const terms = cloudLayout(voice.words, 350, 190).map(({ x, y, font, word, index }) =>
      `<text class="px-cloud-color-${index % 4}" x="${x}" y="${y}" font-size="${font}" text-anchor="middle" dominant-baseline="central"><title>${esc(word.label)} · ${word.count} 条</title>${esc(word.label)}</text>`).join('');
    return `<svg viewBox="0 0 350 190" role="img" aria-label="本店顾客评价词云">${terms}</svg>`;
  }

  function store(i) {
    const row = rows[i], name = row['门店名称'];
    const revenue = (amount) => kpiValue(kpiCatalog.net_revenue, amount);
    const counts = (amount) => num(amount, 0) + ' 单';
    const storeProducts = X.products.filter((item) => item.store === name);
    const products = storeProducts.filter((item) => !item.fee)
      .map((item) => [item.name, productValue(item, 'current', 'revenue')])
      .filter((entry) => measured(entry[1])).sort((a, b) => b[1] - a[1]);
    const { comparisons, judgment, hourly } = mealSources(name);
    const mealChart = mealComparisonChart(comparisons, revenue);
    const mealHint = mealChart ? '上条为本期收入，下条为上期收入' :
      [comparisons.length && '餐段明细', hourly && '全天时段图', judgment && '经营判断与下一步'].filter(Boolean).join(' · ');
    const currentOrders = X.orders.filter((order) => order.store === name && order.period === 'current');
    const orderRows = currentOrders.map((order) => [order.group, order.records]);
    const channelRows = [
      ['美团', 'meituan'],
      ['淘宝闪购／饿了么', 'eleme'],
      ['京东', 'jd'],
    ].map(([label, key]) => [label, row['current_' + key + '_delivery_revenue']]);
    const netHistory = kpiTrendRows('net_revenue', name, defaultGrain).slice(-9);
    const trend = renderTrendPreview(netHistory)?.outerHTML || '<p class="px-module-empty">暂无收入趋势数据</p>';
    const { observedDays, expectedDays } = currentOrders[0] || {};
    const orderCoverage = observedDays < expectedDays ? ` · 覆盖 ${observedDays}/${expectedDays} 天` : '';
    const orderHint = orderRows.length ? '按用餐人数 · 订单数' + orderCoverage : '缺少同期堂食订单明细';
    const voice = voiceStore(i);
    const previews = [
      ...(mealHint ? [['餐段经营', mealHint, route('meals', i), mealChart]] : []),
      ...(storeProducts.length ? [['菜品结构', '菜品收入前五', route('menu', i), miniBars(products, revenue)]] : []),
      ['堂食订单结构', orderHint, route('orders', i), miniBars(orderRows, counts)],
      ['外卖渠道与费用', '各平台外卖收入', route('takeaway', i), miniBars(channelRows, revenue)],
      ...(voice ? [['顾客声音', '本期评价提及的词语', route('reviews', i), storeWordCloud(voice)]] : []),
      ['收入趋势', '本期／同期', route('kpi', 'net_revenue', name), trend],
    ];
    shell(`${storeCrumbs(i)}${heading(name, `${periodKey === 'monthly' ? '月度' : '周度'} · ${dateRange('current', true)}`)}
      ${cockpitCards(name)}${laborLink(name)}
      <div class="px-store-charts">${previews.map(([label, sub, href, body]) =>
        `<a class="px-store-chart" href="${href}"><h2>${esc(label)} <span aria-hidden="true">↗</span></h2><p>${esc(sub)}</p>${body}</a>`).join('')}</div>`);
  }

  function evidenceGroups(name) {
    const n = mealNode(name),
      groups = {};
    for (const li of n?.querySelectorAll('.review-evidence li') ?? []) {
      const t = li.textContent;
      const g =
        ['早餐', '午餐', '下午餐', '晚餐', '夜餐', '未设置餐段'].find((x) => t.startsWith(x)) || '其他依据';
      (groups[g] ??= []).push(t);
    }
    return groups;
  }
  function meals(i, meal) {
    const name = rows[i]['门店名称'];
    const { comparisons, judgment, hourly } = mealSources(name);
    const adviceLink = judgment ? link(route('meal-advice', i), '经营判断与下一步', '查看本店的判断、建议和引用依据', '↗') : '';
    if (meal) {
      const r = comparisons.find((r) => r.meal === meal);
      const vals = r.periods;
      const items = evidenceGroups(name)[meal] || [];
      const slotsLink = mealSlots(name, meal).length
        ? link(route('slots', i, meal), '继续看小时分布', '查看这个餐段的分时收入', '◷') : '';
      shell(
        `${storeCrumbs(i, ['餐段经营', route('meals', i)], [meal])}${heading(meal + ' · 经营事实', name)}${kpis(
          [
            [`${currentLabel}订单营业收入`, wan(vals.current.revenue), '整餐段合计'],
            [`${previousLabel}订单营业收入`, wan(vals.previous.revenue), '同一餐段'],
            [`${currentLabel}正向订单`, num(vals.current.orders, 0) + ' 单', '整餐段合计'],
            [`${currentLabel}折后单均`, num(vals.current.aov) + ' 元', '收入 / 正向订单'],
          ],
        )}${slotsLink || adviceLink ? `<div class="px-modules">${slotsLink}${adviceLink}</div>` : ''}${detail(
          '整餐段三期数值对照',
          table(
            ['指标', currentLabel, previousLabel, '去年同期'],
            [
              [
                '订单营业收入（元）',
                num(vals.current.revenue),
                num(vals.previous.revenue),
                num(vals.yoy.revenue),
              ],
              [
                '正向订单（单）',
                num(vals.current.orders, 0),
                num(vals.previous.orders, 0),
                num(vals.yoy.orders, 0),
              ],
              ['折后单均（元）', num(vals.current.aov), num(vals.previous.aov), num(vals.yoy.aov)],
            ],
          ),
        )}${
          items.length
            ? detail(
                '原报告引用的餐段依据',
                table(
                  ['指标', '数值'],
                  items.map((t) => {
                    const at = t.lastIndexOf('：');
                    return [esc(t.slice(0, at)), esc(t.slice(at + 1))];
                  }),
                ),
              )
            : ''
        }`,
      );
      return;
    }
    const modules = comparisons.map((r) => link(route('meals', i, r.meal), r.meal,
      `${currentLabel}收入 ${wan(r.periods.current.revenue)} · ${previousLabel} ${wan(r.periods.previous.revenue)}`, '◷'));
    if (adviceLink) modules.push(adviceLink);
    if (hourly) modules.push(link(route('hourly', i), '全天时段图', '本店 24 小时收入分布', '⌁'));
    shell(`${storeCrumbs(i, ['餐段经营'])}${heading('餐段经营', name)}
      ${judgment ? summary(judgment, '经营判断') : ''}
      ${modules.length ? `<div class="px-modules">${modules.join('')}</div>` : '<p class="px-empty">本店本期暂无餐段资料。</p>'}`);
  }
  function mealAdvice(i) {
    const n = mealNode(rows[i]['门店名称']);
    shell(
      `${storeCrumbs(i, ['餐段经营', route('meals', i)], ['判断与行动'])}${heading('餐段判断与行动', '沿用原报告的完整经营建议。')}${[...(n?.querySelectorAll(':scope>p') ?? [])].map((p) => `<div class="px-summary">${p.outerHTML}</div>`).join('')}${detail('查看全部引用依据', n?.querySelector('.review-evidence ul')?.outerHTML || '')}`,
    );
  }
  function slots(i, meal) {
    const rs = mealSlots(rows[i]['门店名称'], meal)
      .sort((a, b) => a['时段'].localeCompare(b['时段']));
    shell(
      `${storeCrumbs(i, ['餐段经营', route('meals', i)], [meal, route('meals', i, meal)], ['时段明细'])}${heading(meal + ' · 时段明细', '金额单位：元。时段用于定位变化，整餐段判断见上一层。')}${table(
        ['时段', `${currentLabel}收入`, `${previousLabel}收入`, '去年同期收入'],
        rs.map((r) => [
          esc(r['时段']),
          num(r.current_net_revenue),
          num(r.previous_net_revenue),
          num(r.yoy_net_revenue),
        ]),
      )}`,
    );
  }
  function advicePage(index, leaf) {
    const finding = findings[index];
    const titles = { why: '判断与可能原因', action: '行动与验证', evidence: '数值依据' };
    if (!finding || (leaf && !Object.hasOwn(titles, leaf))) throw Error('Unknown advice route');
    const list = ['经营建议', route('priorities')];
    if (!leaf) {
      shell(`${crumbs([list])}${heading(finding.title)}${adviceFlow(finding, index)}`);
      return;
    }
    const source = advice[index];
    const paragraphs = [...source.querySelectorAll(':scope>p')];
    const body = leaf === 'why'
      ? paragraphs.slice(0, 3).map((p) => p.outerHTML).join('')
      : leaf === 'evidence'
        ? source.querySelector('ul').outerHTML
        : paragraphs.slice(3).map((p, i) => p.outerHTML + (i === 0 ? source.querySelector('ol')?.outerHTML || '' : '')).join('');
    shell(
      `${crumbs([list, [finding.title, route('advice', index)]])}${heading(titles[leaf])}<div class="px-detail-body">${body}</div>`,
    );
  }
  function productValue(p, period, key) {
    const vals = Object.values(p.periods[period] || {});
    if (!vals.length || vals.some((x) => x[key] === null || x[key] === undefined)) return null;
    return vals.reduce((s, x) => s + Number(x[key]), 0);
  }
  function menu(i, category, productId) {
    const name = rows[i]['门店名称'];
    const ps = X.products.map((p, j) => ({ ...p, id: j })).filter((p) => p.store === name);
    if (productId !== undefined) {
      const p = X.products[Number(productId)];
      if (!p || p.store !== name) throw Error('Invalid product scope');
      const c = productValue(p, 'current', 'revenue'),
        pr = productValue(p, 'previous', 'revenue');
      shell(
        `${storeCrumbs(i, ['菜品结构', route('menu', i)], [p.category, route('menu', i, p.category)], [p.name])}${heading(p.name, '原品项独立保留；不同名称和规格不合并销量。', 'PRODUCT / 菜品详情')}${kpis(
          [
            [`${currentLabel}菜品收入`, wan(c), '菜品本身收入'],
            [`${previousLabel}菜品收入`, wan(pr), '未见记录显示 —'],
            [`${currentLabel}销量`, num(productValue(p, 'current', 'quantity')), '原品项单位'],
            [`${previousLabel}销量`, num(productValue(p, 'previous', 'quantity')), '原品项单位'],
          ],
        )}${table(
          ['订单分类', `${currentLabel}销量`, `${previousLabel}销量`, `${currentLabel}收入（元）`, `${previousLabel}收入（元）`],
          [
            ...new Set([...Object.keys(p.periods.current || {}), ...Object.keys(p.periods.previous || {})]),
          ].map((ch) => [
            esc(ch),
            num(p.periods.current?.[ch]?.quantity),
            num(p.periods.previous?.[ch]?.quantity),
            num(p.periods.current?.[ch]?.revenue),
            num(p.periods.previous?.[ch]?.revenue),
          ]),
        )}<p class="px-small-note">关联菜品名称：${esc(p.linked || '未填写')}。${p.match === 'unique' ? '品类来自当前成本卡目录的唯一名称候选。' : p.match === 'ambiguous' ? '当前成本卡有多个同名候选；品类一致时仅采用共同品类，具体规格仍待确认。' : '暂无已确认的品类归属。'}${p.fee ? ' 本项为收费或餐具记录，不纳入实物动销判断。' : ''}</p>${summary('先核对本期和上期的在售名称、规格及可售情况，再解释销量变化；若只是名称或归类变化，修正比较对象后再决定动作。', '阅读与核查')}`,
      );
      return;
    }
    if (category) {
      const list = ps
        .filter((p) => p.category === category)
        .sort(
          (a, b) =>
            (productValue(b, 'current', 'revenue') ?? -Infinity) -
            (productValue(a, 'current', 'revenue') ?? -Infinity),
        );
      shell(
        `${storeCrumbs(i, ['菜品结构', route('menu', i)], [category])}${heading(category, `${list.length} 个原品项记录 · 选择一个菜品进入销量、收入与渠道明细。`)}<div class="px-tools" style="margin-bottom:16px"><input id="px-product-search" aria-label="搜索菜品" placeholder="搜索菜品名称"><button type="button" id="px-product-reset" hidden>清除搜索</button></div><div class="px-stores" id="px-products"></div><div class="px-tools" id="px-product-paging" style="margin-top:16px"></div>`,
      );
      const memory = listStates.get(lastRoute) || { page: 0, query: '' };
      let page = memory.page;
      const input = document.getElementById('px-product-search');
      const reset = document.getElementById('px-product-reset');
      const paging = document.getElementById('px-product-paging');
      input.value = memory.query;
      function paint() {
        listStates.set(lastRoute, { page, query: input.value });
        reset.hidden = !input.value;
        const query = input.value.trim().toLowerCase();
        const filtered = list.filter((p) => [p.name, p.linked].some((name) => name?.toLowerCase().includes(query)));
        const part = filtered.slice(page * 12, page * 12 + 12);
        document.getElementById('px-products').innerHTML =
          part
            .map(
              (p) =>
                `<a class="px-store" href="${route('menu', i, category, p.id)}"><h3>${esc(p.name)}</h3><div class="px-store-revenue"><strong>${wan(productValue(p, 'current', 'revenue'))}</strong><span>${currentLabel}菜品收入</span></div><p>${previousLabel} ${wan(productValue(p, 'previous', 'revenue'))}</p>${p.linked && p.linked !== p.name ? `<p>关联：${esc(p.linked)}</p>` : ''}<div class="px-store-foot">查看销量与渠道 →</div></a>`,
            )
            .join('') || '<p class="px-empty" role="status">没有匹配菜品</p>';
        paging.hidden = filtered.length <= 12;
        if (paging.hidden) return;
        paging.innerHTML =
          `<button id="px-prev" ${page === 0 ? 'disabled' : ''}>上一页</button><span class="px-muted">${page + 1} / ${Math.max(1, Math.ceil(filtered.length / 12))} · ${filtered.length} 项</span><button id="px-next" ${(page + 1) * 12 >= filtered.length ? 'disabled' : ''}>下一页</button>`;
        for (const [id, delta] of [['px-prev', -1], ['px-next', 1]]) {
          document.getElementById(id).onclick = () => {
            page += delta;
            paint();
            document.querySelector('#px-products a')?.focus();
          };
        }
      }
      reset.onclick = () => {
        input.value = '';
        page = 0;
        paint();
        input.focus();
      };
      input.oninput = () => {
        page = 0;
        paint();
      };
      paint();
      return;
    }
    const cats = [...new Set(ps.map((p) => p.category))];
    const leaders = ps
      .filter((p) => !p.fee && productValue(p, 'current', 'revenue') !== null)
      .sort((a, b) => productValue(b, 'current', 'revenue') - productValue(a, 'current', 'revenue'));
    shell(
      `${storeCrumbs(i, ['菜品结构'])}${heading('菜品结构', '按可核验品类组织，其余保留待确认。', 'MENU / 第二层')}${leaders.length ? summary(`${leaders[0].name}${currentLabel}菜品收入为 ${wan(productValue(leaders[0], 'current', 'revenue'))}元。`, '本店收入最高的实物品项') : ''}${ptext(reviews.get(name)?.querySelector('[data-review-section="dishes"]'), 1) ? summary(ptext(reviews.get(name)?.querySelector('[data-review-section="dishes"]'), 1), '经营判断') : ''}<div class="px-modules">${cats.map((c) => link(route('menu', i, c), c, `${ps.filter((p) => p.category === c).length} 个原品项记录 · ${currentLabel}收入 ${wan(ps.filter((p) => p.category === c).reduce((s, p) => s + (productValue(p, 'current', 'revenue') || 0), 0))}`, '≋')).join('')}</div><p class="px-small-note">本页为基础品类视角，不等同于厨房档口。当前目录用于导航，不回溯认定${previousLabel}所属档口。金额为菜品本身收入，不与总览订单营业收入相加。</p>`,
    );
  }
  function orders(i, group) {
    const row = rows[i],
      name = row['门店名称'];
    if (!X.orders.some((item) => item.store === name)) {
      shell(
        `${storeCrumbs(i, ['堂食订单结构'])}${heading('堂食订单结构', '营业汇总口径', 'ORDERS / 堂食')}${table(
          ['指标', currentLabel, previousLabel],
          [
            [
              '正向订单',
              num(row.current_dine_in_positive_orders, 0),
              num(row.previous_dine_in_positive_orders, 0),
            ],
            ['订单营业收入（元）', num(row.current_dine_in_revenue), num(row.previous_dine_in_revenue)],
          ],
        )}<p class="px-small-note">用餐人数分组需同期已结账订单明细。</p>`,
      );
      return;
    }
    const rs = X.orders.filter((r) => r.store === name);
    const gs = [...new Set(rs.map((r) => r.group))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
    const c = (g) => rs.find((x) => x.period === 'current' && x.group === g);
    const p = (g) => rs.find((x) => x.period === 'previous' && x.group === g);
    if (group) {
      shell(
        `${storeCrumbs(i, ['堂食订单结构', route('orders', i)], [group])}${heading(group + ' · 堂食已结账订单', '按源表用餐人数分组，保留已结账范围。')}${table(
          ['指标', currentLabel, previousLabel],
          [
            ['记录数', num(c(group)?.records, 0), num(p(group)?.records, 0)],
            ['订单收入（元）', num(c(group)?.income), num(p(group)?.income)],
            [
              '每条记录平均收入（元）',
              c(group) ? num(Number(c(group).income) / c(group).records) : '—',
              p(group) ? num(Number(p(group).income) / p(group).records) : '—',
            ],
            ['订单优惠（元）', num(c(group)?.discount), num(p(group)?.discount)],
          ],
        )}<p class="px-small-note">${currentLabel} ${esc(dateRange('current'))}，${previousLabel} ${esc(dateRange('previous'))}。订单明细与营业汇总分别呈现，不重复加总收入。</p>`,
      );
      return;
    }
    shell(
      `${storeCrumbs(i, ['堂食订单结构'])}${heading('堂食订单结构', '从总收入变化，进一步看不同用餐人数的订单。', 'ORDERS / 新增数据')}${summary(`按已结账堂食订单的用餐人数分组，比较${currentLabel}和${previousLabel}。`, '统计口径')}<div class="px-modules">${gs.map((g) => link(route('orders', i, g), g, `${currentLabel} ${num(c(g)?.records, 0)} 条 · ${previousLabel} ${num(p(g)?.records, 0)} 条；收入 ${wan(c(g)?.income)}`, '▤')).join('')}</div><p class="px-small-note">仅使用用餐方式为“堂食”的已结账记录；人数分组不等同于桌台类型，不据此推算取消率或未结账损失。</p>`,
    );
  }
  function takeaway(i, platform) {
    const row = rows[i],
      name = row['门店名称'],
      rs = X.takeaway.filter((r) => r.store === name);
    if (!rs.length) {
      const channels = [
        ['美团', 'meituan'],
        ['饿了么／淘宝闪购', 'eleme'],
        ['京东', 'jd'],
      ];
      shell(
        `${storeCrumbs(i, ['外卖渠道与费用'])}${heading('外卖渠道与费用', '营业汇总口径', 'DELIVERY / 外卖')}${table(
          ['平台收入（元）', currentLabel, previousLabel],
          channels.map(([label, key]) => [
            label,
            num(row['current_' + key + '_delivery_revenue']),
            num(row['previous_' + key + '_delivery_revenue']),
          ]),
        )}<p class="px-small-note">费用、退款与订单状态需同期平台订单明细。</p>`,
      );
      return;
    }
    const gs = [...new Set(rs.map((r) => r.group))];
    const get = (p, w) => rs.find((r) => r.group === p && r.period === w);
    if (platform) {
      const c = get(platform, 'current'),
        p = get(platform, 'previous');
      shell(
        `${storeCrumbs(i, ['外卖渠道与费用', route('takeaway', i)], [platform])}${heading(platform + ' · 收入与费用', '费用保留源表口径，可用于核查增长质量。', 'CHANNEL / 平台详情')}${table(
          ['指标', currentLabel, previousLabel],
          [
            ['订单记录数', num(c?.records, 0), num(p?.records, 0)],
            ...[
              ['income', '营业收入（元）'],
              ['platform_fee', '平台服务费（元）'],
              ['promotion', '商家活动支出（元）'],
              ['refund', '部分退款（元）'],
              ['customer_paid', '顾客实付（元）'],
            ].map(([k, l]) => [l, num(c?.[k]), num(p?.[k])]),
          ],
        )}${detail(
          '查看订单状态范围',
          `<p>${currentLabel}：${esc(
            Object.entries(c?.statuses || {})
              .map(([k, v]) => `${k} ${v} 条`)
              .join('；'),
          )}</p><p>${previousLabel}：${esc(
            Object.entries(p?.statuses || {})
              .map(([k, v]) => `${k} ${v} 条`)
              .join('；'),
          )}</p>`,
        )}<p class="px-small-note">费用、收入和顾客实付分别取自订单明细字段。统计包含源表有效订单范围内尚未完成的记录。</p>`,
      );
      return;
    }
    shell(
      `${storeCrumbs(i, ['外卖渠道与费用'])}${heading('外卖渠道与费用', '先选择平台，再查看费用、退款与订单状态。', 'DELIVERY / 新增数据')}<div class="px-modules">${gs.map((g) => link(route('takeaway', i, g), g, `${currentLabel}营业收入 ${wan(get(g, 'current')?.income)}；${num(get(g, 'current')?.records, 0)} 条订单记录`, '↗')).join('')}</div>${summary('营业收入、商家活动支出和退款按平台分别汇总。', '统计口径')}`,
    );
  }
  function voiceStore(i) {
    return V?.stores.find((s) => s.store_name === rows[i]['门店名称']);
  }
  function voiceIndex(name) {
    return rows.findIndex((r) => r['门店名称'] === name);
  }
  const voiceTone = (t) => ({ keep: '值得保持', priority: '优先核实', check: '先做核查' })[t];
  function cloudLayout(words, width, height) {
    const placed = [];
    const lobes = [[0.26, 0.60, 0.25, 0.30], [0.50, 0.48, 0.32, 0.40], [0.74, 0.58, 0.25, 0.32]];
    const inside = (x, y) => lobes.some(([cx, cy, rx, ry]) =>
      ((x / width - cx) / rx) ** 2 + ((y / height - cy) / ry) ** 2 <= 1);
    const overlap = (left, top, boxW, boxH, box) =>
      left < box.right && left + boxW > box.left && top < box.bottom && top + boxH > box.top;
    const largest = words[0].count;
    const scale = width > 400 ? 1 : 0.70;
    const candidates = [[width / 2, height * 0.53]];
    for (let ring = 1; ring <= 51; ring++) {
      const steps = Math.max(12, ring * 4);
      for (let point = 0; point < steps; point++) {
        const angle = point / steps * 2 * Math.PI + ring * 0.41;
        candidates.push([
          width / 2 + Math.cos(angle) * ring * width / 99,
          height * 0.53 + Math.sin(angle) * ring * height / 108,
        ]);
      }
    }
    for (const [index, word] of words.entries()) {
      // Rank provides a small size range when the explicitly shown counts tie.
      const fontSize = Math.round((23 + 23 * Math.sqrt(word.count / largest)
        - 10 * index / words.length) * scale);
      placeWord: for (let font = fontSize; font >= (width > 400 ? 15 : 12); font -= 2) {
        const boxW = (Array.from(word.label).length * 1.04 + 0.20) * font + 5;
        const boxH = font * 1.21 + 5;
        for (const [x, y] of candidates) {
          const left = x - boxW / 2, right = x + boxW / 2;
          const top = y - boxH / 2, bottom = y + boxH / 2;
          if (!inside(left, top) || !inside(right, top) || !inside(left, bottom) || !inside(right, bottom)) continue;
          if (placed.some((box) => overlap(left, top, boxW, boxH, box))) continue;
          placed.push({ x, y, left, right, top, bottom, font, word, index });
          break placeWord;
        }
      }
    }
    return placed;
  }

  function voiceCloud(words, scope, reviewCount) {
    if (!words?.length) return '<p class="px-empty">已同步评价中暂无可展示的主题词。</p>';
    const url = (word) => route('review-word', scope, word.id);
    const label = (word) => `${word.label} · ${word.count} 条评价`;
    const list = (items) => `<ul class="px-voice-words">${items.map((word) =>
      `<li><a href="${url(word)}">${esc(word.label)} <b>${word.count}</b><span class="px-visually-hidden"> 条评价</span></a></li>`).join('')}</ul>`;
    function graphic(width, height, size) {
      const terms = cloudLayout(words, width, height).map(({ x, y, font, word, index }) =>
        `<a href="${url(word)}" class="px-cloud-color-${index % 4}" aria-label="${esc(label(word))}"><title>${esc(label(word))}</title>
          <text x="${x}" y="${y}" font-size="${font}" text-anchor="middle" dominant-baseline="central">${esc(word.label)}</text>
        </a>`).join('');
      return `<svg class="px-cloud-${size}" viewBox="0 0 ${width} ${height}" role="group" aria-label="评价词云">${terms}</svg>`;
    }
    if (words.length < 10 || reviewCount < 3) {
      return `<div class="px-wordcloud px-wordcloud-sparse">${list(words)}</div><p class="px-small-note">纳入 ${reviewCount} 条去重评价。点击词条查看完整评价。</p>`;
    }
    return `<div class="px-wordcloud">${graphic(650, 310, 'desktop')}${graphic(350, 240, 'mobile')}</div>
      <p class="px-small-note">纳入 ${reviewCount} 条去重评价，字号随提及频次与可用空间变化。点击词条查看完整评价。</p>
      ${detail('查看全部主题词与提及次数', list(words))}`;
  }

  function customerReviews(key) {
    if (key === 'all') {
      if (!V) {
        shell(`${crumbs([['顾客声音']])}${heading('顾客声音', '本期暂无可分析的评价正文。')}`);
        return;
      }
      const themes = V.stores.flatMap((store) =>
        store.themes.map((theme) => ({ ...theme, store_name: store.store_name })),
      );
      const priorities = themes
        .filter((theme) => theme.tone === 'check')
        .slice(0, 3)
        .map((theme) => ({
          title: theme.title,
          reason: theme.judgment,
          store_name: theme.store_name,
          theme_id: theme.id,
        }));
      shell(
        `${crumbs([['顾客声音']])}${heading('顾客声音')}${V.overview ? summary(V.overview, `${currentLabel}判断`) : ''}${priorities.length ? `<section class="px-section"><div class="px-section-head"><h2>优先核查</h2></div><div class="px-priorities">${priorities.map((p) => `<a class="px-priority" href="${route('review-topic', voiceIndex(p.store_name), p.theme_id)}"><span class="px-muted">建议核查</span><h3>${esc(p.title)}</h3><p>${esc(p.reason)}</p><span class="px-link">看判断与行动 →</span></a>`).join('')}</div></section>` : ''}<section class="px-section"><h2>${currentLabel}评价主题</h2>${voiceCloud(V.words, 'all', V.review_count)}</section><section class="px-section"><div class="px-section-head"><h2>按门店查看</h2></div><div class="px-stores">${V.stores.map((s) => `<a class="px-store px-voice-store" href="${route('reviews', voiceIndex(s.store_name))}"><h3>${esc(short(s.store_name))}</h3>${s.headline ? `<p>${esc(s.headline)}</p>` : ''}<div class="px-store-foot">进入本店解读 →</div></a>`).join('')}</div></section><p class="px-small-note">只基于${currentLabel}已同步评价，保留正反反馈并合并相同正文。评价是核查线索，不直接解释营业变化。</p>`,
      );
      return;
    }
    const i = Number(key),
      s = voiceStore(i);
    if (!s) {
      shell(`${storeCrumbs(i, ['顾客声音'])}${heading('顾客声音', '本店本期暂无可分析的评价正文。')}`);
      return;
    }
    const priority =
      s.themes.find((t) => t.tone === 'priority') || s.themes.find((t) => t.tone === 'check') || s.themes[0];
    shell(
      `${storeCrumbs(i, ['顾客声音'])}${heading('顾客声音', s.store_name)}${s.headline ? summary(s.headline) : ''}${priority ? summary(priority.judgment, '怎么看') : ''}${voiceCloud(s.words, i, s.review_count)}<div class="px-voice-lanes">${[
        'keep',
        'check',
      ]
        .map(
          (lane) =>
            `<section><div class="px-section-head"><h2>${lane === 'keep' ? '值得保持' : '优先核查'}</h2></div>${s.themes
              .filter((t) => (lane === 'keep' ? t.tone === 'keep' : t.tone !== 'keep'))
              .map(
                (t) =>
                  `<a class="px-voice-theme ${t.tone}" href="${route('review-topic', i, t.id)}"><span class="px-muted">${voiceTone(t.tone)}</span><h3>${esc(t.title)}</h3><p>${esc(t.judgment)}</p><span class="px-link">看具体观察与建议 →</span></a>`,
              )
              .join('')}</section>`,
        )
        .join(
          '',
        )}</div>${priority ? summary(priority.action, `${nextLabel}先做一件事`) : ''}<p class="px-small-note">这里给出经营解读；需要核对时，进入相应主题查看证据。相同正文已合并，不将纯评分解释成具体菜品意见。</p>`,
    );
  }
  function highlightReview(text, word, pattern) {
    let markup = '', offset = 0;
    for (const match of text.matchAll(pattern)) {
      const literal = match[0];
      const kind = literal === word ? 'direct' : 'alias';
      markup += esc(text.slice(offset, match.index))
        + `<mark data-review-match="${kind}">${esc(literal)}</mark>`;
      offset = match.index + literal.length;
    }
    return markup + esc(text.slice(offset));
  }

  function voiceWord(scope, id) {
    const index = Number(scope);
    const all = scope === 'all';
    const words = all ? V?.words : voiceStore(index)?.words;
    const word = words?.find((item) => item.id === id || item.legacy_id === id);
    if (!word) throw Error('Unknown review word');
    const back = ['顾客声音', route('reviews', scope)];
    const path = all ? crumbs([back, [word.label]]) : storeCrumbs(index, back, [word.label]);
    const store = all ? null : rows[index]['门店名称'];
    const reviews = [...new Set(word.review_ids || [])].map((key) => V.reviews?.[key])
      .filter((review) => review && (all || review.store_name === store));
    if (!reviews.length) {
      shell(`${path}${heading(word.label, '此报告暂无可展示的完整评价。')}`);
      return;
    }
    const terms = [word.label, ...(word.aliases || [])].sort((a, b) => b.length - a.length);
    const pattern = new RegExp(terms.map((term) => term.replace(/[.*+?^$(){}|[\]\\]/g, '\\$&')).join('|'), 'gu');
    const aliases = word.aliases?.length ? `<p class="px-review-aliases">近义词 ${esc(word.aliases.join('、'))}</p>` : '';
    shell(`${path}${heading(word.label)}
      <section data-review-word aria-label="匹配的完整评价">
        <p data-review-count>${reviews.length} 条去重评价命中该词或近义词</p>${aliases}
        <div data-review-results></div>
        <div class="px-review-pagination">
          <p role="status" data-review-progress></p>
          <button type="button" class="px-inline-control" data-review-more>加载更多评价</button>
        </div>
      </section>`);
    const results = app.querySelector('[data-review-results]');
    const progress = app.querySelector('[data-review-progress]');
    const more = app.querySelector('[data-review-more]');
    let shown = 0;
    function showNext() {
      const previous = shown;
      const batch = reviews.slice(shown, shown + 12);
      results.insertAdjacentHTML('beforeend', batch.map((review) => {
        const match = review.text.includes(word.label) ? '直接提及' : '近义表达';
        return `<article class="px-quote-card px-review-result" tabindex="-1">
          <div class="px-review-meta"><span>${esc(review.store_name)} · ${esc(review.source)} · ${esc(review.date)}</span><b class="px-review-match">${match}</b></div>
          <blockquote class="px-review-quote">${highlightReview(review.text, word.label, pattern)}</blockquote>
        </article>`;
      }).join(''));
      shown += batch.length;
      progress.textContent = `已显示 ${shown} / ${reviews.length} 条`;
      more.hidden = shown === reviews.length;
      if (previous && more.hidden) results.children[previous]?.focus({ preventScroll: true });
    }
    more.addEventListener('click', showNext);
    showNext();
  }
  function voiceTopic(i, id, evidence = false) {
    const s = voiceStore(i),
      t = s.themes.find((t) => t.id === id);
    if (!t) throw Error('Unknown review theme');
    const path = storeCrumbs(
      i,
      ['顾客声音', route('reviews', i)],
      [t.title, evidence ? route('review-topic', i, id) : null],
      ...(evidence ? [['引用依据']] : []),
    );
    if (!evidence) {
      shell(
        `${path}${heading(t.title, voiceTone(t.tone), 'VOICE / 主题解读')}${summary(t.judgment, '经营判断')}<div class="px-voice-analysis"><article><span class="px-kicker">OBSERVATION</span><h2>顾客实际说了什么</h2><p>${esc(t.observation)}</p></article><article><span class="px-kicker">NEXT ACTION</span><h2>建议怎么处理</h2><p>${esc(t.action)}</p></article></div><a class="px-evidence-link" href="${route('review-evidence', i, id)}">需要核对？查看支持这项判断的原文片段 →</a>`,
      );
      return;
    }
    shell(`${path}${heading('这项判断的引用依据', t.title, 'EVIDENCE / 最深一层')}${summary(t.observation, '要核对的观察')}
 ${t.evidence.map((item) => `<article class="px-quote-card"><div class="px-muted">${esc(item.source)} · ${esc(item.date)}</div><blockquote class="px-review-quote">${esc(item.excerpt)}</blockquote></article>`).join('')}`);
  }

  function chartPage(kind, i) {
    const isTrend = kind === 'trend';
    const title = isTrend ? '收入趋势' : '全天时段收入';
    shell(
      `${i === 'all' ? crumbs([[title]]) : storeCrumbs(Number(i), [title])}${heading(title, '可使用图表中的门店与时间控件继续探索。')}<div id="px-mount" class="px-mounted-panel${isTrend ? ' px-trend-host' : ''}"></div>`,
    );
    const label = i === 'all' ? '全体门店' : rows[Number(i)]['门店名称'];
    if (isTrend) {
      mountTrend({state: legacyTrendState, store: i === 'all' ? '__all__' : label});
      return;
    }
    mount(hourlyNode);
    const select = document.getElementById('hourlyStoreSelect');
    const key = i === 'all' ? '__all__' : label;
    if (![...select.options].some((opt) => opt.value === key)) {
      shell(`${storeCrumbs(Number(i), [title])}${heading(title, '本店本期暂无时段收入。')}`);
      return;
    }
    select.value = key;
    select.dispatchEvent(new Event('change'));
  }
  function design() {
    shell(`${crumbs([['数据说明']])}${heading('数据说明')}
 ${table(
   ['数据', '查看位置', '口径'],
   [
     ['营业汇总', '首页、门店、跨店专题', '订单营业收入、正向订单、折后单均与外卖收入占比'],
     ['菜品销售', '门店 → 菜品结构', '保留原始品项与渠道，按可核验品类导航'],
     [
       '堂食与外卖订单',
       '门店 → 堂食订单结构或外卖渠道与费用',
       '有同域明细时展示用餐人数、平台费用和订单状态',
     ],
     ['顾客评价', '顾客声音 → 词云或主题', `${currentLabel}已同步评价，词云提供遮盖个人信息后的完整正文，主题提供核验短引用`],
   ],
 )}`);
  }
  // Two controls can open the same metric. Restore the one the reader used.
  function linksTo(hash) {
    const selector = '#px-stores a, #px-products a, .dash-store-links a, .px-store-chart, .px-cockpit-kpis .px-kpi, .px-modules a';
    return [...app.querySelectorAll(selector)].filter((link) => link.hash === hash);
  }
  function navigate() {
    document.querySelector('.px-dining-dialog[open]')?.close();
    if (lastRoute !== null) {
      const origin = document.activeElement.closest('a[href]');
      saved.set(lastRoute, {
        link: origin && { hash: origin.hash, index: linksTo(origin.hash).indexOf(origin) },
        scroll: scrollY,
        opens: [...app.querySelectorAll('details')].map((x) => x.open),
      });
    }
    restore();
    const hash = location.hash;
    lastRoute = hash;
    try {
      const path = hash.startsWith('#/alpha/') ? hash.slice(8).split('/').map(decodeURIComponent) : ['home'];
      const [page, arg, arg2, arg3] = path;
      const routeRule = resolveRoute(path);
      activeRouteId = routeRule?.id;
      if (!routeRule) throw Error('Unregistered page structure');
      if (page === 'home' || !page) home();
      else if (page === 'allstores') home(true);
      else if (page === 'priorities') priorities();
      else if (page === 'store') store(Number(arg));
      else if (page === 'kpi') kpiPage(arg, arg2);
      else if (page === 'labor') laborDetails(arg);
      else if (page === 'meals') meals(Number(arg), arg2);
      else if (page === 'meal-advice') mealAdvice(Number(arg));
      else if (page === 'slots') slots(Number(arg), arg2);
      else if (page === 'advice') advicePage(Number(arg), arg2);
      else if (page === 'menu') menu(Number(arg), arg2, arg3);
      else if (page === 'orders') orders(Number(arg), arg2);
      else if (page === 'takeaway') takeaway(Number(arg), arg2);
      else if (page === 'reviews') customerReviews(arg);
      else if (page === 'review-topic') voiceTopic(Number(arg), arg2);
      else if (page === 'review-word') voiceWord(arg, arg2);
      else if (page === 'review-evidence') voiceTopic(Number(arg), arg2, true);
      else if (page === 'trend' || page === 'hourly') chartPage(page, arg);
      else if (page === 'design') design();
      else if (page === 'topics')
        shell(`${crumbs([['经营专题']])}${heading('跨店看经营', '先选问题，再进入对应图表。')}${topics()}`);
      else if (page === 'trends')
        shell(
          `${crumbs([['收入趋势']])}${heading('看整体，或看一家门店', '进入后可缩放时间、切换日／周／月。')}<div class="px-modules">${link(route('trend', 'all'), '全体门店', '企业合计收入趋势', '⌁')}${rows.map((r, i) => link(route('trend', i), short(r['门店名称']), '本店收入趋势', '⌁')).join('')}</div>`,
        );
      else if (page === 'benchmark')
        shell(
          `${crumbs([['跨店经营专题']])}${heading('跨店经营专题', '这里只展示问题入口；选择以后再显示具体图表。')}<div class="px-modules">${charts.map((c, i) => (i === 6 || c.node.closest('section')?.hidden ? '' : link(route('chart', i), i === 1 ? STRUCTURE.dashboard.panels.find((panel) => panel.id === 'ranking').title : c.title, '', '▥'))).join('')}</div>`,
        );
      else if (page === 'chart' && ['1', '6'].includes(arg)) rankedRevenueDetail();
      else if (page === 'chart') {
        const c = charts[Number(arg)];
        shell(
          `${crumbs([['跨店经营专题', route('benchmark')], [c.title]])}${heading(c.title)}<div class="px-mounted-panel${c.node === trendNode ? ' px-trend-host' : ''}" id="px-mount"></div>`,
        );
        if (c.node === trendNode) mountTrend({state: legacyTrendState});
        else mount(c.node);
      } else home();
      app.dataset.page = routeRule.id;
      app.dataset.depth = routeRule.depth;
      app.dataset.template = routeRule.template;
      if (
        ['overview', 'store_index', 'store_overview', 'voice_overview', 'voice_store'].includes(
          routeRule.template,
        ) &&
        app.querySelector('.px-data-cards,table,.px-review-quote')
      )
        throw Error('Summary view contains deep content');
      if (
        routeRule.template === 'dashboard' &&
        (app.querySelectorAll('[data-dashboard-chart]').length !== panels.length ||
          app.querySelector('.px-priorities,.px-review-quote,.px-data-cards,table'))
      )
        throw Error('Dashboard content contract violated');
      if (routeRule.template !== 'voice_evidence' && app.querySelector('.px-review-quote'))
        throw Error('Review quotes escaped evidence view');
    } catch (e) {
      activeRouteId = 'unknown';
      app.removeAttribute('data-template');
      app.removeAttribute('data-page');
      app.removeAttribute('data-depth');
      shell(`${crumbs([['页面未找到']])}${heading('此路径不可用', '请返回总览重新选择门店或模块。')}`);
      console.error(e);
    }
    const state = saved.get(hash);
    if (state) app.querySelectorAll('details').forEach((x, i) => (x.open = Boolean(state.opens[i])));
    const backLink = state?.link && linksTo(state.link.hash)[state.link.index];
    (backLink || app.querySelector('h1'))?.focus({ preventScroll: true });
    window.scrollTo(0, state?.scroll || 0);
  }
  window.addEventListener('hashchange', navigate);
  navigate();
})();
