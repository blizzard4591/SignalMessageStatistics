// SPDX-License-Identifier: GPL-3.0-or-later
// Hover tooltips and drag-to-zoom for the accumulated-messages chart (see line_chart.py).
(function () {
  const svg = document.getElementById('cumulative-line-chart-svg');
  const inner = document.getElementById('chart-inner');
  const axes = document.getElementById('chart-axes');
  const config = JSON.parse(document.getElementById('line-chart-data').textContent);
  const series = config.series;
  const { left: PL, top: PT, width: PW, height: PH } = config.plot;
  const DAY_MS = 86400000;
  const RATE_WINDOW_DAYS = 14;
  const ns = 'http://www.w3.org/2000/svg';

  function create(tag, attributes) {
    const element = document.createElementNS(ns, tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    return element;
  }

  function show(element, visible) {
    element.style.display = visible ? '' : 'none';
  }

  // Mouse position in the outer SVG's coordinates, or null if it can't be computed.
  function svgPoint(event) {
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    try {
      return point.matrixTransform(svg.getScreenCTM().inverse());
    } catch (error) {
      return null;
    }
  }

  function clampX(x) {
    return Math.max(PL, Math.min(PL + PW, x));
  }

  function formatRate(perDay) {
    if (perDay >= 1) return perDay.toFixed(1) + '/d';
    if (perDay * 7 >= 1) return (perDay * 7).toFixed(1) + '/wk';
    return (perDay * 30).toFixed(1) + '/mo';
  }

  // Index of the point whose x is closest to x (points are sorted by x).
  function nearestByX(points, x) {
    let low = 0;
    let high = points.length - 1;
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      if (points[middle][0] < x) low = middle + 1;
      else high = middle;
    }
    if (low > 0 && Math.abs(points[low - 1][0] - x) < Math.abs(points[low][0] - x)) low--;
    return low;
  }

  // Running total at the last point at or before time ms, or 0 if there is none.
  function totalAtTime(points, ms) {
    let low = 0;
    let high = points.length - 1;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      if (points[middle][1] <= ms) low = middle + 1;
      else high = middle - 1;
    }
    return high >= 0 ? points[high][2] : 0;
  }

  const cursor = create('line', {
    stroke: 'rgba(0,0,0,0.2)', 'stroke-width': '1.5', 'stroke-dasharray': '4 4',
    y1: PT, y2: PT + PH,
  });
  const selection = create('rect', {
    fill: 'rgba(37, 99, 235, 0.1)', stroke: 'rgba(37, 99, 235, 0.5)', 'stroke-width': '1',
  });
  const tooltip = create('g', {});
  tooltip.style.pointerEvents = 'none';
  const tooltipBackground = create('rect', {
    fill: 'rgba(255, 252, 247, 0.95)', stroke: 'rgba(31, 41, 55, 0.12)', rx: '6',
  });
  const tooltipDate = create('text', { 'font-size': '12', 'font-weight': 'bold', fill: '#111827' });
  tooltip.append(tooltipBackground, tooltipDate);

  const tooltipLines = series.map(() => {
    const text = create('text', { 'font-size': '11', 'font-weight': '600' });
    tooltip.appendChild(text);
    return text;
  });
  const markers = series.map(line => {
    const marker = create('circle', { r: '4', fill: line.color });
    show(marker, false);
    svg.appendChild(marker);
    return marker;
  });
  for (const element of [cursor, selection, tooltip]) {
    show(element, false);
    svg.appendChild(element);
  }

  let dragStart = null;
  let view = { x: PL, w: PW }; // visible part of the inner viewBox

  function hideHover() {
    show(cursor, false);
    show(tooltip, false);
    markers.forEach(marker => show(marker, false));
  }

  function setView(x, w) {
    view = { x, w };
    inner.setAttribute('viewBox', `${x} ${PT} ${w} ${PH}`);
    // Axis labels only fit the full view, so they fade out while zoomed.
    axes.style.opacity = x === PL && w === PW ? '1.0' : '0.35';
    hideHover();
  }

  svg.addEventListener('mousedown', event => {
    const point = svgPoint(event);
    if (!point) return;
    if (point.x >= PL && point.x <= PL + PW && point.y >= PT && point.y <= PT + PH) {
      dragStart = point;
      for (const [name, value] of Object.entries({ x: point.x, y: PT, width: 0, height: PH })) {
        selection.setAttribute(name, value);
      }
      show(selection, true);
    }
    event.preventDefault();
  });

  document.addEventListener('mouseup', event => {
    if (!dragStart) return;
    const start = dragStart;
    dragStart = null;
    show(selection, false);
    const point = svgPoint(event);
    if (!point) return;
    const end = clampX(point.x);
    const selectedX = Math.min(start.x, end);
    const selectedWidth = Math.abs(end - start.x);
    if (selectedWidth > 10) {
      setView(view.x + view.w * ((selectedX - PL) / PW), view.w * (selectedWidth / PW));
    }
  });

  svg.addEventListener('dblclick', () => setView(PL, PW));
  svg.addEventListener('mouseleave', hideHover);

  svg.addEventListener('mousemove', event => {
    const point = svgPoint(event);
    if (!point) return;

    const x = clampX(point.x);
    if (dragStart) {
      selection.setAttribute('x', Math.min(dragStart.x, x));
      selection.setAttribute('width', Math.abs(x - dragStart.x));
      return;
    }

    cursor.setAttribute('x1', x);
    cursor.setAttribute('x2', x);
    show(cursor, true);
    show(tooltip, true);

    // Position in the unzoomed inner coordinates, which is what the points use.
    const dataX = view.x + view.w * ((x - PL) / PW);
    const hovered = [];
    series.forEach((line, index) => {
      const points = line.points;
      if (!points.length) return;
      const [pointX, pointMs, total] = points[nearestByX(points, dataX)];
      const firstMs = points[0][1];

      const daysSoFar = (pointMs - firstMs) / DAY_MS;
      const overallRate = daysSoFar > 0.5 && total > 0 ? formatRate(total / daysSoFar) : '-';

      let recentRate = '-';
      const windowStart = Math.max(firstMs, pointMs - RATE_WINDOW_DAYS * DAY_MS);
      const windowDays = (pointMs - windowStart) / DAY_MS;
      if (pointMs > firstMs && windowDays > 0.1) {
        recentRate = formatRate((total - totalAtTime(points, windowStart)) / windowDays);
      }

      const fraction = config.logScale
        ? (total > 0 ? Math.log10(total) : 0) / config.logMax
        : total / config.maxTotal;
      markers[index].setAttribute('cx', PL + PW * ((pointX - view.x) / view.w));
      markers[index].setAttribute('cy', PT + PH * (1 - fraction));
      show(markers[index], true);
      hovered.push({ line, total, overallRate, recentRate });
    });

    const hoveredMs = config.start + ((dataX - PL) / PW) * config.span;
    tooltipDate.textContent = new Date(hoveredMs).toLocaleDateString(undefined, {
      year: 'numeric', month: 'short', day: 'numeric',
    });
    hovered.sort((a, b) => b.total - a.total);

    const padX = 10;
    const padY = 10;
    let height = 20;
    let width = tooltipDate.getBBox().width;
    hovered.forEach((entry, index) => {
      const text = tooltipLines[index];
      text.textContent = `${entry.line.label}: ${entry.total.toLocaleString()} ` +
        `(Tot: ${entry.overallRate}, ${RATE_WINDOW_DAYS}d: ${entry.recentRate})`;
      text.setAttribute('fill', entry.line.color);
      text.setAttribute('y', height + 16);
      show(text, true);
      height += 16;
      width = Math.max(width, text.getBBox().width);
    });
    tooltipLines.slice(hovered.length).forEach(text => show(text, false));

    tooltipBackground.setAttribute('width', width + padX * 2);
    tooltipBackground.setAttribute('height', height + padY * 2 - 8);
    tooltipDate.setAttribute('x', padX);
    tooltipDate.setAttribute('y', padY + 12);
    tooltipLines.forEach(text => text.setAttribute('x', padX));

    let tooltipX = x + 15;
    if (tooltipX + width + padX * 2 > PL + PW) tooltipX = x - width - padX * 2 - 15;
    let tooltipY = Math.max(PT, point.y - (height + padY * 2) / 2);
    if (tooltipY + height + padY * 2 > PT + PH) tooltipY = PT + PH - height - padY * 2;
    tooltip.setAttribute('transform', `translate(${tooltipX}, ${tooltipY})`);
  });
})();
