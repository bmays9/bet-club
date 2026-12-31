// Points over the season: one line per player, with the numbers for a week
// shown when it is pointed at, tapped, or reached with the arrow keys.
(function () {
    const data = JSON.parse(document.getElementById('points-data').textContent);
    const box = document.getElementById('points-chart');
    const buttons = document.querySelectorAll('[data-view]');
    const NS = 'http://www.w3.org/2000/svg';
    const EDGE = { left: 38, right: 10, top: 10, bottom: 24 };
    const last = data.dates.length - 1;
    let view = 'points';
    let week = null;

    // The most points anyone had in each week
    const best = data.dates.map((_, i) => Math.max(...data.players.map(p => p.points[i])));
    const values = p => (view === 'gap' ? p.points.map((v, i) => v - best[i]) : p.points);

    function add(parent, tag, attributes, text) {
        const node = document.createElementNS(NS, tag);
        for (const name in attributes) node.setAttribute(name, attributes[name]);
        if (text !== undefined) node.textContent = text;
        parent.appendChild(node);
        return node;
    }

    function step(range) {
        const rough = range / 5;
        const size = Math.pow(10, Math.floor(Math.log10(rough)));
        return [1, 2, 5, 10].map(n => n * size).find(n => n >= rough);
    }

    function draw() {
        const width = box.clientWidth;
        const height = box.clientHeight;
        const all = data.players.flatMap(values);
        const gap = step(Math.max(...all) - Math.min(...all, 0) || 1);
        const low = Math.floor(Math.min(...all, 0) / gap) * gap;
        const high = Math.max(Math.ceil(Math.max(...all) / gap) * gap, low + gap);
        const x = i => EDGE.left + i / last * (width - EDGE.left - EDGE.right);
        const y = v => EDGE.top + (high - v) / (high - low) * (height - EDGE.top - EDGE.bottom);

        box.replaceChildren();
        const svg = add(box, 'svg', {
            viewBox: `0 0 ${width} ${height}`, role: 'img', tabindex: 0,
            'aria-label': view === 'gap' ? 'Points behind the leader, by week' : 'Points by week',
        });
        for (let v = low; v <= high + gap / 2; v += gap) {
            add(svg, 'line', { class: 'grid', x1: EDGE.left, x2: width - EDGE.right, y1: y(v), y2: y(v) });
            add(svg, 'text', { x: EDGE.left - 6, y: y(v) + 4, 'text-anchor': 'end' }, +v.toFixed(2));
        }
        // As many dates as fit, always with the latest
        const every = Math.ceil(data.dates.length / Math.max(2, Math.floor(width / 80)));
        for (let i = last; i >= 0; i -= every) {
            add(svg, 'text', {
                x: x(i), y: height - 6, 'text-anchor': i === last ? 'end' : i === 0 ? 'start' : 'middle',
            }, data.dates[i]);
        }
        // Your own line last, so it's on top
        [...data.players].sort((a, b) => a.me - b.me).forEach(p => {
            const points = values(p).map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`);
            add(svg, 'path', { d: points.join(''), class: `player-${p.colour}${p.me ? ' me' : ''}` });
        });

        const cursor = add(svg, 'line', { class: 'cursor', y1: EDGE.top, y2: height - EDGE.bottom, visibility: 'hidden' });
        const tip = document.createElement('div');
        tip.className = 'season-tip';
        tip.hidden = true;
        box.appendChild(tip);

        function show(i) {
            week = i;
            cursor.setAttribute('visibility', i === null ? 'hidden' : 'visible');
            tip.hidden = i === null;
            if (i === null) return;
            cursor.setAttribute('x1', x(i));
            cursor.setAttribute('x2', x(i));
            tip.replaceChildren();
            const date = document.createElement('div');
            date.textContent = `Up to ${data.dates[i]}`;
            tip.appendChild(date);
            data.players.map(p => [p, values(p)[i]]).sort((a, b) => b[1] - a[1]).forEach(([p, v]) => {
                const row = document.createElement('div');
                const value = document.createElement('strong');
                row.className = `season-key player-${p.colour}`;
                value.textContent = v.toFixed(2);
                const name = document.createElement('span');
                name.append(document.createElement('i'), value, p.name);
                row.appendChild(name);
                tip.appendChild(row);
            });
            // On the side of the line with more room
            const left = x(i) > width / 2 ? x(i) - tip.offsetWidth - 10 : x(i) + 10;
            tip.style.left = `${Math.max(0, left)}px`;
        }

        const point = e => {
            const at = (e.clientX - box.getBoundingClientRect().left - EDGE.left) / (width - EDGE.left - EDGE.right);
            show(Math.min(last, Math.max(0, Math.round(at * last))));
        };
        svg.addEventListener('pointermove', point);
        svg.addEventListener('pointerdown', point);
        svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') show(null); });
        svg.addEventListener('blur', () => show(null));
        svg.addEventListener('keydown', e => {
            const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
            if (!move) return;
            e.preventDefault();
            show(week === null ? last : Math.min(last, Math.max(0, week + move)));
        });
    }

    buttons.forEach(button => button.addEventListener('click', () => {
        view = button.dataset.view;
        buttons.forEach(b => {
            b.classList.toggle('active', b === button);
            b.setAttribute('aria-pressed', b === button);
        });
        draw();
    }));

    const table = document.getElementById('points-table');
    for (let i = last; i >= 0; i--) {
        const row = table.insertRow();
        row.insertCell().textContent = data.dates[i];
        row.cells[0].className = 'text-start';
        data.players.forEach(p => { row.insertCell().textContent = p.points[i].toFixed(2); });
    }

    let width = 0;
    new ResizeObserver(() => {
        if (box.clientWidth !== width) {
            width = box.clientWidth;
            draw();
        }
    }).observe(box);
})();
