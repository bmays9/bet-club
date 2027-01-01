// Places over the season: one row for each place, one line for each player.
// Pointing at a week shows everyone's points; tapping a player picks them out.
(function () {
    const data = JSON.parse(document.getElementById('history-data').textContent);
    const decimals = data.decimals ?? 2;
    const box = document.getElementById('places-chart');
    const NS = 'http://www.w3.org/2000/svg';
    const ROW = 34;       // height of a place
    const WEEK = 38;      // least width of a week
    const EDGE = { left: 26, top: 6, bottom: 26 };
    const count = data.players.length;
    let picked = null;    // the player picked out
    const nameOf = p => p.me ? 'You' : p.name;

    // A row to itself for every player each week. Players level on points keep
    // the order they were in, so lines never lie on top of each other.
    let order = [...data.players].reverse();
    const rows = new Map(data.players.map(p => [p, []]));
    data.dates.forEach((_, i) => {
        order = [...order].sort((a, b) => b.points[i] - a.points[i]);
        order.forEach((p, row) => rows.get(p).push(row));
    });

    function add(parent, tag, attributes, text) {
        const node = document.createElementNS(NS, tag);
        for (const name in attributes) node.setAttribute(name, attributes[name]);
        if (text !== undefined) node.textContent = text;
        parent.appendChild(node);
        return node;
    }

    function draw() {
        const width = box.clientWidth;
        const height = EDGE.top + count * ROW + EDGE.bottom;
        box.style.height = `${height}px`;
        box.replaceChildren();
        const svg = add(box, 'svg', {
            viewBox: `0 0 ${width} ${height}`, role: 'img', tabindex: 0,
            'aria-label': 'Each player\'s place, week by week',
        });

        // Room on the right for the longest name
        const names = data.players.map(p => {
            const name = nameOf(p);
            const text = name.length > 14 ? `${name.slice(0, 13)}\u2026` : name;
            const test = add(svg, 'text', { style: 'font: 700 14px Archivo, sans-serif' }, text);
            const size = test.getComputedTextLength();
            test.remove();
            return [text, size];
        });
        const right = Math.max(...names.map(n => n[1])) + 24;

        // Show as many weeks as fit, counting back from the latest
        const fit = Math.max(2, Math.floor((width - EDGE.left - right) / WEEK) + 1);
        const every = Math.ceil(data.dates.length / fit);
        const weeks = [];
        for (let i = data.dates.length - 1; i >= 0; i -= every) weeks.unshift(i);
        const last = weeks.length - 1;
        const x = k => EDGE.left + 10 + k / last * (width - EDGE.left - 10 - right);
        const y = row => EDGE.top + (row + 0.5) * ROW;

        for (let row = 0; row < count; row++) {
            if (row % 2 === 0) {
                add(svg, 'rect', { x: 0, y: EDGE.top + row * ROW, width, height: ROW, rx: 8, class: 'band' });
            }
            add(svg, 'text', { x: 8, y: y(row) + 4 }, row + 1);
        }
        const labels = Math.ceil(weeks.length / Math.floor((width - right) / 56));
        for (let k = last; k >= 0; k -= labels) {
            add(svg, 'text', { x: x(k), y: height - 7, 'text-anchor': 'middle' }, data.dates[weeks[k]]);
        }
        const cursor = add(svg, 'line', {
            class: 'cursor', y1: EDGE.top, y2: height - EDGE.bottom, visibility: 'hidden',
        });

        const lines = data.players.map((p, n) => {
            const line = add(svg, 'g', { class: `line player-${p.colour}${p.me ? ' own' : ''}` });
            const at = weeks.map(i => y(rows.get(p)[i]));
            // Level out at each week, so a change of place is a clean S-shape
            const path = at.map((top, k) => {
                if (!k) return `M${x(0)} ${top}`;
                const half = (x(k - 1) + x(k)) / 2;
                return `C${half} ${at[k - 1]} ${half} ${top} ${x(k)} ${top}`;
            });
            // A gap around each line keeps crossings easy to follow
            add(line, 'path', { class: 'gap', d: path.join('') });
            add(line, 'path', { d: path.join('') });
            at.forEach((top, k) => add(line, 'circle', { cx: x(k), cy: top, r: k === last || p.me ? 7 : 5 }));
            add(line, 'text', { x: x(last) + 13, y: at[last] + 4 }, names[n][0]);
            // An easier target than the name itself
            add(line, 'rect', {
                x: x(last) + 9, y: at[last] - ROW / 2, width: right, height: ROW, fill: 'transparent',
            });
            line.addEventListener('click', () => {
                picked = picked === p ? null : p;
                fade();
            });
            return [p, line];
        });
        // Your own line goes on top
        lines.filter(([p]) => p.me).forEach(([, line]) => svg.appendChild(line));
        function fade() {
            lines.forEach(([p, line]) => line.classList.toggle('faint', picked !== null && picked !== p));
        }
        fade();

        const tip = document.createElement('div');
        tip.className = 'season-tip';
        tip.hidden = true;
        box.appendChild(tip);
        let shown = null;

        function show(k) {
            shown = k;
            tip.hidden = k === null;
            cursor.setAttribute('visibility', k === null ? 'hidden' : 'visible');
            if (k === null) return;
            cursor.setAttribute('x1', x(k));
            cursor.setAttribute('x2', x(k));
            tip.replaceChildren(`Points up to ${data.dates[weeks[k]]}`);
            [...data.players].sort((a, b) => rows.get(a)[weeks[k]] - rows.get(b)[weeks[k]]).forEach(p => {
                const row = document.createElement('div');
                const points = document.createElement('span');
                row.className = `player-${p.colour}`;
                points.textContent = p.points[weeks[k]].toFixed(decimals);
                row.append(document.createElement('i'), `${p.places[weeks[k]]}. ${nameOf(p)}`, points);
                tip.appendChild(row);
            });
            // On the side of the line with more room
            const left = x(k) > width / 2 ? x(k) - tip.offsetWidth - 12 : x(k) + 12;
            tip.style.left = `${Math.max(0, left)}px`;
        }

        const point = e => {
            const at = e.clientX - box.getBoundingClientRect().left;
            // Not over the names, which are for picking a player
            if (at > x(last) + 9) return show(null);
            show(Math.min(last, Math.max(0, Math.round((at - x(0)) / (x(last) - x(0)) * last))));
        };
        svg.addEventListener('pointermove', point);
        svg.addEventListener('pointerdown', point);
        svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') show(null); });
        svg.addEventListener('blur', () => show(null));
        svg.addEventListener('keydown', e => {
            const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
            if (!move) return;
            e.preventDefault();
            show(shown === null ? last : Math.min(last, Math.max(0, shown + move)));
        });
    }

    const table = document.getElementById('points-table');
    for (let i = data.dates.length - 1; i >= 0; i--) {
        const row = table.insertRow();
        row.insertCell().textContent = data.dates[i];
        row.cells[0].className = 'text-start';
        data.players.forEach(p => { row.insertCell().textContent = p.points[i].toFixed(decimals); });
    }

    let width = 0;
    new ResizeObserver(() => {
        if (box.clientWidth !== width) {
            width = box.clientWidth;
            draw();
        }
    }).observe(box);
})();
