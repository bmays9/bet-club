// Flat Jumpers artwork: jockey silks (SVG) and the racecourse (canvas).
// Silks go by a stable's position in the game, 0 to 5: [main colour, second colour, pattern].
// These are the colours of games made before stables could choose their own.
window.FJArt = (() => {
    const SILK = [
        ['#d02732', '#ffffff', 'sash'],
        ['#1f4fa3', '#ffd23f', 'hoops'],
        ['#f3f0e6', '#16824d', 'star'],
        ['#6a2c91', '#f7b7d2', 'quarters'],
        ['#f08a1d', '#1c1c1c', 'stripe'],
        ['#18a3b0', '#ffffff', 'spots'],
    ];
    // the foreign stables' silks follow the six in the game
    if (window.HRWorld) SILK.push(...HRWorld.STABLES.map((x) => x.silks));
    const setSilks = (list) => list.forEach((x, i) => x && (SILK[i] = x));
    const silk = (n, s = 36) => {
        const [a, b, p] = SILK[n % SILK.length],
            id = 'silk' + n;
        const P = {
            sash: `<path d="M6 12 34 34v8L6 20z" fill="${b}"/>`,
            hoops: `<path d="M0 15h40v6H0zM0 28h40v6H0z" fill="${b}"/>`,
            star: `<path d="m20 16 2.6 6 6.4.5-5 4 1.700 6.500-5.700-3.500-5.700 3.500 1.700-6.500-5-4 6.400-.5z" fill="${b}"/>`,
            quarters: `<path d="M20 8h20v17H20zM0 25h20v17H0z" fill="${b}"/>`,
            stripe: `<path d="M16 8h8v34h-8z" fill="${b}"/>`,
            spots: `<g fill="${b}"><circle cx="15" cy="19" r="2.600"/><circle cx="25" cy="19" r="2.600"/><circle cx="20" cy="27" r="2.600"/><circle cx="15" cy="35" r="2.600"/><circle cx="25" cy="35" r="2.600"/><circle cx="6" cy="21" r="2"/><circle cx="34" cy="21" r="2"/></g>`,
        }[p];
        return `<svg width="${s}" height="${s}" viewBox="0 0 40 44" role="img" aria-label="Stable ${n + 1} silks"><clipPath id="${id}"><path d="M14 9q6 4 12 0l11 5 2 16-7 1-1-8v19H9V23l-1 8-7-1 2-16z"/></clipPath><g clip-path="url(#${id})"><path fill="${a}" d="M0 0h40v44H0z"/>${P}<path d="M27 8h13v36H27z" fill="#0002"/></g><path d="M13 7a7 6 0 0 1 14 0z" fill="${a}"/><path d="M12 7h17" stroke="${b}" stroke-width="2"/><path d="M14 9q6 4 12 0l11 5 2 16-7 1-1-8v19H9V23l-1 8-7-1 2-16z" fill="none" stroke="#0004"/></svg>`;
    };
    /* ---------- drawing ---------- */
    const COAT = ['#6b3d22', '#8a4a22', '#3d2a20', '#9b9a96', '#4b2c1a', '#a45f2b'];
    function horse(c, x, y, s, ph, owner, ci, num, lift = 0, tilt = 0, down = 0) {
        // down goes from 0 to 1 as a horse that has fallen ends up on the ground, without its jockey
        const [a, b] = SILK[owner % SILK.length],
            coat = COAT[ci % 6],
            dk = '#0003';
        c.save();
        c.translate(x, y);
        c.scale(s, s);
        c.fillStyle = '#0a2a1a44';
        c.beginPath();
        c.ellipse(0, 43, 46, 4, 0, 0, 7);
        c.fill();
        const bob = Math.sin(ph * 2) * 1.8;
        c.translate(0, down ? down * 24 - lift : bob - lift);
        c.rotate(tilt);
        const leg = (hx, hy, p, far, front) => {
            const sw = Math.sin(p),
                k = Math.cos(p),
                up = 1 - 0.72 * down; // legs fold under a fallen horse
            const kx = hx + sw * 14,
                ky = hy + (15 - Math.max(0, k) * 5) * up,
                fx = kx + (front ? sw * 11 - Math.max(0, k) * 9 : sw * 13 - Math.max(0, k) * 7),
                fy = ky + (15 - Math.max(0, k) * 7) * up;
            c.strokeStyle = far ? '#2b1a11' : coat;
            c.lineCap = 'round';
            c.lineJoin = 'round';
            c.lineWidth = 6.5;
            c.beginPath();
            c.moveTo(hx, hy);
            c.lineTo(kx, ky);
            c.stroke();
            c.lineWidth = 3.8;
            c.beginPath();
            c.moveTo(kx, ky);
            c.lineTo(fx, fy);
            c.stroke();
            c.lineWidth = 5;
            c.strokeStyle = '#17100c';
            c.beginPath();
            c.moveTo(fx - 1, fy);
            c.lineTo(fx + 3, fy + 1);
            c.stroke();
        };
        leg(-24, 8, ph + 0.7, 1, 0);
        leg(22, 8, ph + 3.4, 1, 1);
        c.fillStyle = ci % 6 === 3 ? '#d9d7d0' : '#1d130d';
        c.beginPath();
        c.moveTo(-36, -8);
        c.bezierCurveTo(-54, -14, -60, -2, -70, 2);
        c.bezierCurveTo(-58, 8, -46, 4, -35, 2);
        c.fill();
        c.fillStyle = coat;
        c.beginPath();
        c.moveTo(-37, -6);
        c.bezierCurveTo(-34, -18, -18, -17, -4, -13);
        c.bezierCurveTo(8, -11, 16, -15, 24, -20);
        c.bezierCurveTo(33, -30, 42, -37, 52, -40);
        c.lineTo(54, -45);
        c.lineTo(57, -40);
        c.bezierCurveTo(62, -36, 70, -29, 74, -24);
        c.bezierCurveTo(75, -19, 70, -17, 66, -20);
        c.bezierCurveTo(60, -24, 56, -25, 52, -26);
        c.bezierCurveTo(44, -19, 38, -9, 34, 3);
        c.bezierCurveTo(28, 15, 8, 12, -6, 14);
        c.bezierCurveTo(-18, 12, -26, 16, -33, 11);
        c.bezierCurveTo(-39, 6, -39, 0, -37, -6);
        c.fill();
        c.fillStyle = dk;
        c.beginPath();
        c.moveTo(-36, 3);
        c.bezierCurveTo(-18, 8, 10, 4, 33, 2);
        c.bezierCurveTo(28, 15, 8, 12, -6, 14);
        c.bezierCurveTo(-18, 12, -26, 16, -33, 11);
        c.fill();
        c.strokeStyle = ci % 6 === 3 ? '#efeee8' : '#1d130d';
        c.lineWidth = 4;
        c.beginPath();
        c.moveTo(20, -18);
        c.quadraticCurveTo(34, -33, 51, -42);
        c.stroke();
        c.fillStyle = '#111';
        c.beginPath();
        c.arc(62, -32, 1.3, 0, 7);
        c.fill();
        c.strokeStyle = '#2a1a10';
        c.lineWidth = 1.4;
        c.beginPath();
        c.moveTo(68, -20);
        c.quadraticCurveTo(44, -16, 20, -28);
        c.stroke();
        leg(-27, 8, ph, 0, 0);
        leg(26, 8, ph + 2.7, 0, 1);
        c.fillStyle = '#fff';
        c.fillRect(-17, -13, 17, 12);
        if (num) {
            c.fillStyle = '#111';
            c.font = '700 10px Barlow,sans-serif';
            c.textAlign = 'center';
            c.fillText(num, -9, -3.5);
        }
        if (down) return c.restore();
        c.strokeStyle = '#f6f4ee';
        c.lineWidth = 7;
        c.beginPath();
        c.moveTo(-5, -29);
        c.lineTo(10, -19);
        c.lineTo(3, -10);
        c.stroke();
        c.strokeStyle = '#15110f';
        c.lineWidth = 5;
        c.beginPath();
        c.moveTo(5, -13);
        c.lineTo(1, -5);
        c.lineTo(7, -4);
        c.stroke();
        c.fillStyle = a;
        c.beginPath();
        c.moveTo(-10, -31);
        c.bezierCurveTo(-8, -43, 8, -49, 19, -44);
        c.lineTo(20, -34);
        c.bezierCurveTo(10, -32, 2, -27, -5, -24);
        c.fill();
        c.fillStyle = b;
        c.beginPath();
        c.moveTo(0, -43);
        c.lineTo(8, -46);
        c.lineTo(9, -31);
        c.lineTo(2, -28);
        c.fill();
        c.strokeStyle = a;
        c.lineWidth = 5;
        c.beginPath();
        c.moveTo(16, -39);
        c.lineTo(20, -29);
        c.lineTo(29, -29);
        c.stroke();
        c.fillStyle = '#e9b48f';
        c.beginPath();
        c.arc(24, -46, 4.5, 0, 7);
        c.fill();
        c.fillStyle = a;
        c.beginPath();
        c.arc(23, -48, 6.5, 3.05, 6.35);
        c.fill();
        c.fillStyle = b;
        c.fillRect(17, -49, 15, 2.4);
        c.restore();
    }
    function fit(cv) {
        const r = cv.getBoundingClientRect(),
            d = Math.min(2, devicePixelRatio || 1);
        cv.width = r.width * d;
        cv.height = r.height * d;
        const c = cv.getContext('2d');
        c.scale(d, d);
        return [c, r.width, r.height];
    }
    // What stands behind the course when the racing is abroad
    let place = '';
    const setPlace = (country) => (place = country || '');
    function landmark(c, W, H, hz, off) {
        const s = H * 0.3,
            x = W * 0.42 - ((off * 0.02) % (W * 0.5)),
            shape = (col, ...p) => {
                c.fillStyle = col;
                c.beginPath();
                for (let i = 0; i < p.length; i += 2) c.lineTo(x + p[i] * s, hz - p[i + 1] * s);
                c.fill();
            };
        if (place === 'Japan') {
            shape('#8fa9cf', -1.5, 0, -0.28, 0.98, -0.12, 1.02, 0.1, 0.99, 0.26, 0.97, 1.5, 0);
            shape(
                '#ffffff',
                -0.56,
                0.74,
                -0.28,
                0.98,
                -0.12,
                1.02,
                0.1,
                0.99,
                0.26,
                0.97,
                0.52,
                0.76,
                0.3,
                0.68,
                0.12,
                0.8,
                -0.06,
                0.66,
                -0.26,
                0.8,
            );
        } else if (place === 'France') {
            shape(
                '#8b8fa6',
                -0.34,
                0,
                -0.1,
                0.55,
                -0.03,
                1.2,
                0.03,
                1.2,
                0.1,
                0.55,
                0.34,
                0,
                0.2,
                0,
                0.1,
                0.2,
                -0.1,
                0.2,
                -0.2,
                0,
            );
            shape('#73778f', -0.2, 0.3, 0.2, 0.3, 0.2, 0.34, -0.2, 0.34);
            shape('#73778f', -0.13, 0.55, 0.13, 0.55, 0.13, 0.59, -0.13, 0.59);
        } else if (place === 'Australia') {
            shape('#c9683f', -1.6, 0, -1.4, 0.42, -1.1, 0.55, 0.9, 0.58, 1.3, 0.44, 1.5, 0);
            shape('#b15632', -0.7, 0, -0.5, 0.5, -0.3, 0, 0.2, 0, 0.4, 0.5, 0.6, 0);
        } else if (place === 'the United States') {
            shape('#c77b4e', -1.5, 0, -1.25, 0.3, -1.18, 0.85, -0.62, 0.85, -0.55, 0.3, -0.3, 0);
            shape('#b86c42', 0.1, 0, 0.35, 0.28, 0.4, 0.98, 0.66, 0.98, 0.7, 0.28, 0.95, 0);
        }
    }
    function scene(c, W, H, off, fin) {
        const hz = H * 0.44;
        let q = c.createLinearGradient(0, 0, 0, hz);
        q.addColorStop(0, '#6fb2dc');
        q.addColorStop(1, '#d9eef3');
        c.fillStyle = q;
        c.fillRect(0, 0, W, hz + 4);
        c.fillStyle = '#ffffffb0';
        for (let i = 0; i < 5; i++) {
            const x = ((((i * 330 - off * 0.04) % (W + 360)) + W + 360) % (W + 360)) - 180,
                y = H * (0.08 + 0.05 * (i % 3));
            c.beginPath();
            c.ellipse(x, y, 70, 11, 0, 0, 7);
            c.ellipse(x + 34, y - 9, 38, 12, 0, 0, 7);
            c.fill();
        }
        landmark(c, W, H, hz, off);
        const hill = (amp, base, col, k, f) => {
            c.fillStyle = col;
            c.beginPath();
            c.moveTo(0, hz + 6);
            for (let x = 0; x <= W + 20; x += 20)
                c.lineTo(
                    x,
                    base - amp * (Math.sin((x + off * k) * f) + 0.6 * Math.sin((x + off * k) * f * 2.3 + 1)),
                );
            c.lineTo(W, hz + 6);
            c.fill();
        };
        hill(H * 0.05, hz - H * 0.09, '#a9cfc4', 0.08, 0.0052);
        hill(H * 0.03, hz - H * 0.045, '#6fae8b', 0.16, 0.0081);
        const gs = ((((W * 0.62 - off * 0.22) % (W * 2.2)) + W * 2.2) % (W * 2.2)) - W * 0.4,
            gw = Math.min(430, W * 0.46),
            gh = H * 0.23;
        c.fillStyle = '#e9ede9';
        c.fillRect(gs, hz - gh, gw, gh);
        c.fillStyle = '#b9c6c0';
        c.fillRect(gs + gw * 0.72, hz - gh, gw * 0.28, gh);
        for (let r = 0; r < 4; r++) {
            c.fillStyle = '#50685c';
            c.fillRect(gs + 8, hz - gh * (0.82 - r * 0.19), gw - 16, gh * 0.12);
            for (let i = 0; i < gw / 7 - 4; i++) {
                c.fillStyle = ['#f3d9c0', '#d02732', '#fff', '#1f4fa3', '#f0c23c', '#2c3b33'][
                    (i * 7 + r * 5) % 6
                ];
                c.fillRect(gs + 12 + i * 7, hz - gh * (0.8 - r * 0.19), 4, gh * 0.09);
            }
        }
        c.fillStyle = '#d02732';
        c.beginPath();
        c.moveTo(gs - 14, hz - gh);
        c.lineTo(gs + gw * 0.06, hz - gh * 1.22);
        c.lineTo(gs + gw * 1.03, hz - gh * 1.22);
        c.lineTo(gs + gw + 12, hz - gh);
        c.fill();
        for (let i = 0; i < W / 46 + 3; i++) {
            const x = ((((i * 46 - off * 0.3) % (W + 92)) + W + 92) % (W + 92)) - 46,
                s = 11 + ((i * 37) % 9);
            if (x > gs - 26 && x < gs + gw + 22) continue;
            c.fillStyle = '#2f7350';
            c.beginPath();
            c.ellipse(x, hz - s * 0.8, s * 1.3, s, 0, 0, 7);
            c.fill();
            c.fillStyle = '#24603f';
            c.beginPath();
            c.ellipse(x + 5, hz - s * 0.5, s, s * 0.7, 0, 0, 7);
            c.fill();
        }
        c.fillStyle = '#2f8a53';
        c.fillRect(0, hz, W, H - hz);
        const sw = 150;
        for (let x = -(off % (sw * 2)); x < W + sw * 2; x += sw * 2) {
            c.fillStyle = '#38985d';
            c.beginPath();
            c.moveTo(x, hz);
            c.lineTo(x + sw, hz);
            c.lineTo(x + sw - SLANT, H);
            c.lineTo(x - SLANT, H);
            c.fill();
        }
        const rail = (y, h, k) => {
            c.fillStyle = '#fff';
            c.fillRect(0, y, W, h);
            for (let x = -((off * k) % 90); x < W; x += 90) c.fillRect(x, y, h * 0.9, h * 5);
        };
        rail(hz + 8, 3, 1);
        if (fin !== undefined && fin > -60 && fin < W + 60) {
            c.fillStyle = '#fff';
            c.fillRect(fin - 3, hz - H * 0.1, 6, H * 0.1 + 18);
            c.fillStyle = '#d02732';
            c.beginPath();
            c.arc(fin, hz - H * 0.115, 15, 0, 7);
            c.fill();
            c.fillStyle = '#fff';
            c.beginPath();
            c.arc(fin, hz - H * 0.115, 6, 0, 7);
            c.fill();
            c.fillStyle = '#ffffffaa';
            c.beginPath();
            c.moveTo(fin - 2, hz + 12);
            c.lineTo(fin + 3, hz + 12);
            c.lineTo(fin - 56, H);
            c.lineTo(fin - 64, H);
            c.fill();
        }
        return hz;
    }
    // Lines across the track: the grass stripes, the finish and the fences all slant by SLANT pixels.
    const SLANT = 60,
        across = (f, y, hz, H) => f - ((y - hz) * SLANT) / (H - hz);
    // A fence is drawn in strips from the far side to the near side, with each horse between two strips, so
    // that horses pass in front of and behind it properly. x is its take-off side.
    function fence(c, x, y, x2, y2, h, near) {
        const w = h * 0.75,
            quad = (col, ...p) => {
                c.fillStyle = col;
                c.beginPath();
                for (let i = 0; i < 8; i += 2) c.lineTo(p[i], p[i + 1]);
                c.fill();
            };
        quad('#ff9a2e', x - 6, y, x, y, x2, y2, x2 - 6, y2); // the take-off board
        quad('#4a2f1b', x + w, y, x2 + w, y2, x2 + w, y2 - h, x + w, y - h);
        quad('#8a6038', x, y - h, x + w, y - h, x2 + w, y2 - h, x2, y2 - h);
        c.strokeStyle = '#b98c5a';
        c.lineWidth = 1.2;
        for (let k = 0; k < 4; k++) {
            const a = x + ((x2 - x) * k) / 4,
                b = y + ((y2 - y) * k) / 4 - h;
            for (const q of [0.1, 0.45, 0.8]) {
                c.beginPath();
                c.moveTo(a + w * q, b + 2);
                c.lineTo(a + w * q + 2, b - 4 - (k % 2) * 2);
                c.stroke();
            }
        }
        if (near) {
            c.fillStyle = '#7a5230';
            c.fillRect(x2, y2 - h, w, h);
            c.fillStyle = '#3f8a4f';
            c.fillRect(x2, y2 - h * 0.45, w, h * 0.45);
        }
    }
    // a jockey who has come off, curled up on the ground
    function fallen(c, x, y, s, turn, owner) {
        const [a, b] = SILK[owner % SILK.length];
        c.save();
        c.translate(x, y);
        c.scale(s, s);
        c.rotate(turn);
        c.fillStyle = '#f6f4ee';
        c.beginPath();
        c.ellipse(-9, 3, 9, 5, 0.5, 0, 7);
        c.fill();
        c.fillStyle = a;
        c.beginPath();
        c.ellipse(1, -1, 11, 8, 0, 0, 7);
        c.fill();
        c.fillStyle = b;
        c.fillRect(-2, -8, 6, 14);
        c.fillStyle = '#e9b48f';
        c.beginPath();
        c.arc(13, 1, 4.5, 0, 7);
        c.fill();
        c.fillStyle = a;
        c.beginPath();
        c.arc(14, 0, 6, -2.2, 1.2);
        c.fill();
        c.restore();
    }
    function wing(c, x, y, h) {
        const w = h * 1.4;
        c.fillStyle = '#fff';
        for (const k of [0, 0.38, 0.76]) c.fillRect(x - w, y - h * (1.5 - k), w, h * 0.13);
        c.fillRect(x - w, y - h * 1.5, h * 0.12, h * 1.5);
        c.fillRect(x - h * 0.12, y - h * 1.5, h * 0.12, h * 1.5);
    }
    function hero(cv) {
        if (!cv?.clientWidth) return; // phones leave the picture out
        const [c, W, H] = fit(cv);
        scene(c, W, H, W * (W < 600 ? 7.4 : 8.36));
        const s = Math.min(1.9, H / 185);
        [
            [0.2, 0.63, 3],
            [0.47, 0.68, 4],
            [0.77, 0.72, 0],
        ].forEach(([x, y, o], i) =>
            horse(c, W * x, H * y, s * (0.82 + i * 0.13), i * 1.7 + 0.5, o, i * 2 + o, [4, 9, 2][i]),
        );
        c.fillStyle = '#fff';
        c.fillRect(0, H - 14, W, 5);
        for (let x = 30; x < W; x += 120) c.fillRect(x, H - 14, 6, 14);
    }

    return { setSilks, silk, horse, fit, scene, fence, fallen, across, wing, hero, setPlace };
})();
