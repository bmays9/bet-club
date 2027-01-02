// Flat Jumpers rules. No page code in here, so the rules can be run and tested on their own.
//
// Ratings: a typical horse is worth 80 to 115. Everything that slows a horse is taken off
// its ability in the same rating points (see trueRating).
// Players only ever see publicEst, h.or and the condition. h.ability, h.best, h.lo, h.hi and
// h.going are hidden and must not be shown or used by the computer stables.
(function (root) {
    const DIST = ['5f', '1m', '1m2f', '1m4f', '2m', '2m4f', '3m', '4m'],
        FUR = [5, 8, 10, 12, 16, 20, 24, 32];
    const GOING = ['Heavy', 'Soft', 'Good-Soft', 'Good', 'Good-Firm'];
    const LADDER = [
        [1, 4],
        [1, 3],
        [2, 5],
        [1, 2],
        [4, 7],
        [4, 6],
        [4, 5],
        [10, 11],
        [1, 1],
        [11, 10],
        [5, 4],
        [11, 8],
        [6, 4],
        [13, 8],
        [7, 4],
        [2, 1],
        [9, 4],
        [5, 2],
        [11, 4],
        [3, 1],
        [10, 3],
        [7, 2],
        [4, 1],
        [9, 2],
        [5, 1],
        [11, 2],
        [6, 1],
        [13, 2],
        [7, 1],
        [15, 2],
        [8, 1],
        [9, 1],
        [10, 1],
        [11, 1],
        [12, 1],
        [14, 1],
        [16, 1],
        [20, 1],
        [25, 1],
        [33, 1],
        [40, 1],
        [50, 1],
        [66, 1],
        [100, 1],
    ];
    const SPLIT = [0.5, 0.22, 0.12, 0.08, 0.05, 0.03],
        FEE = 0.05,
        TOP = 100000, // the most a forecast or a multiple can return
        EARLYOVER = 1.25, // the bookmaker's margin on them, higher because so much can change
        WIDE = 1.5, // and how much less sure the form is that far ahead
        EARLY = 4, // early prices open this many meetings before a Class 1 or 2 race
        MOVE = 0.5, // how far the biggest bet allowed moves the odds
        CLASS_MAX = { 4: 104, 3: 999, 2: 999, 1: 999 },
        CLASS_MIN = { 1: 84, 2: 82 },
        KEEP_RUNS = 14,
        JUMPS = 4; // races from this distance up (2m) are over fences
    const STAKE = { 4: 250, 3: 500, 2: 1000, 1: 2500, 0: 5000 }; // class 0 is an international race
    const ABROAD = 1000000, // prizes in each international race
        RIVALS = 7, // foreign horses in each one
        LEVEL = 112; // what they are usually worth on the day, in rating points
    function rng(seed) {
        let s = seed | 0;
        const u = () => {
            s = (s + 0x6d2b79f5) | 0;
            let t = Math.imul(s ^ (s >>> 15), 1 | s);
            t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
            return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
        u.n = (m = 0, d = 1) => m + d * Math.sqrt(-2 * Math.log(1 - u())) * Math.cos(2 * Math.PI * u());
        u.get = () => s;
        u.i = (n) => Math.floor(u() * n);
        u.shuffle = (a) => {
            for (let i = a.length - 1; i > 0; i--) {
                const j = u.i(i + 1);
                [a[i], a[j]] = [a[j], a[i]];
            }
            return a;
        };
        return u;
    }
    const AGE = { 3: -11, 4: -7, 5: -3, 6: 0, 7: 0, 8: 0, 9: -4, 10: -9 };
    function makeHorse(R, name, owner, age, id) {
        const ability = Math.max(68, Math.min(134, R.n(100, 11)));
        let n = 1;
        const x = R();
        if (ability >= 118) n = x < 0.45 ? 3 : 2;
        else if (ability >= 108) n = x < 0.45 ? 2 : 1;
        else n = x < 0.08 ? 2 : 1;
        const best = R.i(8);
        let lo = best,
            hi = best;
        while (hi - lo + 1 < n) {
            if ((R() < 0.5 && lo > 0) || hi === 7) lo--;
            else hi++;
        }
        const h = {
            id,
            name,
            owner,
            age,
            ability,
            best,
            lo,
            hi,
            going: [0, 1, 1, 2, 2, 2, 3, 3, 4][R.i(9)],
            or: 0, // the public rating: nothing is known until a horse has raced
            rest: 0,
            fatigue: 0,
            wear: 0,
            seasonRuns: 0,
            runs: 0,
            wins: 0,
            seasonWins: 0,
            money: 0,
            seasonMoney: 0,
            big: 0,
            figs: Array(8).fill(null),
            hist: [],
            jump: R.n(), // jumping skill, hidden. 1 is a good jumper, -1 a poor one
            jumped: 0, // jump races run, the total of the marks earned in them, and falls
            jmarks: 0,
            falls: 0,
        };
        return h;
    }
    const tripPen = (h, d) =>
        d >= h.lo && d <= h.hi
            ? d === h.best
                ? 0
                : 1.5
            : [0, 12, 22, 32][Math.min(3, d < h.lo ? h.lo - d : d - h.hi)];
    const fatigueTotal = (h) => h.fatigue + h.wear;
    // Fitness is mostly about rest. h.rest counts the meetings since a horse last ran, so 1 means it ran
    // at the previous meeting. Tiredness from a race fades over about three meetings, when the horse is
    // at its peak for two meetings. Left longer it goes off its peak and then rusty.
    // Running again too soon piles tiredness on tiredness, and running often adds wear for the season.
    const RUSTY = 8.5,
        IDLE = [0, 0, 0, 0, 0.5, 3.5, 6];
    const idlePen = (h) => (h.seasonRuns ? (IDLE[h.rest] ?? RUSTY) : RUSTY);
    const condPen = (h) => idlePen(h) + fatigueTotal(h) * 0.5;
    function condition(h) {
        const f = fatigueTotal(h);
        if (!h.seasonRuns) return 'Rusty'; // no horse is fit until it has run this season
        if (f >= 32) return 'Overraced';
        if (f >= 13) return 'Tired';
        if (f >= 7) return 'Building';
        return h.rest < 5 ? 'Peak' : h.rest < 7 ? 'Off peak' : 'Rusty';
    }
    const conditionPct = (h) => Math.max(4, Math.round(100 - condPen(h) * 5.5));
    const goingPen = (h, g) => Math.min(9, 3 * Math.abs(h.going - g));
    const trueRating = (h, d, g) => h.ability + AGE[h.age] - tripPen(h, d) - goingPen(h, g) - condPen(h);
    /* Jumping. A good jumper gains a few rating points in every jump race. Every horse can make a mistake
       or fall, but a poor jumper does so more often, and there are more falls over longer distances.
       Each jump race gives a horse a mark near its real skill, and jumpEst is all that anyone knows. */
    const FENCES = [5, 6, 7, 9],
        FALL = [0.012, 0.015, 0.018, 0.024];
    const jumpEst = (h) => h.jmarks / (h.jumped + 1);
    const fallRisk = (skill, d) => (d < JUMPS ? 0 : FALL[d - JUMPS] * Math.exp(-0.5 * skill));
    const jumping = (h) => {
        const e = jumpEst(h);
        return !h.jumped ? '' : e > 0.45 ? 'Good jumper' : e < -0.45 ? 'Poor jumper' : 'Fair jumper';
    };
    /* What anyone can work out from the form book. It reads results and ages, never ability, trip or going.
       Most horses have one distance, and lose more the further they race from it. So for each possible best
       distance and level it asks how well that explains the horse's results, then averages over them.
       A horse that has shone at 5f is therefore expected to do worse at 1m4f until it has shown otherwise. */
    const AWAY = [0, 10, 20, 30],
        LEVELS = Array.from({ length: 17 }, (_, i) => 66 + i * 4),
        LUCK = 9.5; // how much a run can differ from what a horse is worth
    const books = new WeakMap();
    function formBook(h, d) {
        let b = books.get(h);
        if (!b || b.runs !== h.runs || b.age !== h.age) {
            const runs = h.hist.filter((r) => r.fig !== null).slice(-KEEP_RUNS),
                grid = [];
            for (let best = 0; best < 8; best++)
                for (const level of LEVELS) {
                    let w = -((level - 99) ** 2) / (2 * 11 ** 2);
                    for (const r of runs) {
                        const age = AGE[r.a ?? h.age],
                            due = level + age - 6 - AWAY[Math.min(3, Math.abs(best - r.d))];
                        w -= (r.fig - due) ** 2 / (2 * LUCK ** 2);
                    }
                    grid.push([best, level, w]);
                }
            const top = Math.max(...grid.map((x) => x[2]));
            b = { runs: h.runs, age: h.age, at: [] };
            for (let at = 0; at < 8; at++) {
                let t = 0,
                    m = 0,
                    q = 0;
                for (const [best, level, w] of grid) {
                    const k = Math.exp(w - top),
                        v = level + AGE[h.age] - 4 - AWAY[Math.min(3, Math.abs(best - at))];
                    t += k;
                    m += k * v;
                    q += k * v * v;
                }
                m /= t;
                b.at.push({ est: m, doubt: Math.sqrt(Math.max(0, q / t - m * m) * 0.8 + 62) });
            }
            books.set(h, b);
        }
        return b.at[d];
    }
    const publicEst = (h, d) => formBook(h, d).est;
    // The less a horse has shown at a distance, the more it might surprise there
    const doubt = (h, d) => formBook(h, d).doubt + (d >= JUMPS && !h.jumped ? 1 : 0);
    function racePrep(h) {
        h.rest++;
        h.fatigue *= 0.55;
    }
    function afterRace(h, d) {
        h.rest = 0;
        h.fatigue += 24 + FUR[d] * 0.45;
        h.seasonRuns++;
        h.runs++;
        if (h.seasonRuns > 6) h.wear += 4;
    }
    // Each runner's chance of winning, from the form book. They add up to 1
    function chances(R, ests, spreads, falls) {
        const N = 600,
            w = ests.map(() => 0.25);
        for (let k = 0; k < N; k++) {
            let b = -1e9,
                bi = 0;
            ests.forEach((e, i) => {
                const v = R.n(e, spreads[i]) - (falls[i] && R() < falls[i] ? 500 : 0);
                if (v > b) {
                    b = v;
                    bi = i;
                }
            });
            w[bi]++;
        }
        const t = w.reduce((a, b) => a + b);
        return w.map((x) => x / t);
    }
    // The odds for those chances, with the bookmaker's margin added
    function quote(book, over = 1.08 + 0.008 * book.length) {
        return book.map((x) => {
            const p = Math.min(0.85, Math.pow(x, 0.96) * over);
            return LADDER.reduce((c, o) =>
                Math.abs(Math.log(o[1] / (o[0] + o[1]) / p)) < Math.abs(Math.log(c[1] / (c[0] + c[1]) / p))
                    ? o
                    : c,
            );
        });
    }
    // what a multiple returns if every horse in it wins
    const multiple = (stake, legs) =>
        Math.round(
            Math.min(
                TOP,
                legs.reduce((a, x) => a * (x.o[0] / x.o[1] + 1), stake),
            ),
        );
    const places = (n) => (n >= 12 ? [4, 4] : n >= 8 ? [3, 5] : n >= 5 ? [2, 4] : [1, 1]);
    function runRace(R, field, race, g) {
        // field: horses
        const res = field
            .map((h) => {
                let v = trueRating(h, race.d, g) + R.n(0, 8),
                    note = '';
                const x = R();
                if (x < 0.03) {
                    v -= 8;
                    note = 'Hampered';
                } else if (x > 0.985) {
                    v += 8;
                    note = 'Flew home';
                }
                // `at` is the fence where it fell or made a mistake
                let at = 0,
                    fell = false;
                if (race.d >= JUMPS) {
                    const risk = fallRisk(h.jump, race.d),
                        y = R();
                    v += 3 * h.jump;
                    if (y < risk * 6) at = 1 + R.i(FENCES[race.d - JUMPS]);
                    if (y < risk) {
                        fell = true;
                        note = 'Fell at fence ' + at;
                    } else if (at) {
                        v -= 7;
                        note = 'Mistake at fence ' + at;
                    }
                }
                return { h, v, note, at, fell };
            })
            .sort((a, b) => a.fell - b.fell || b.v - a.v);
        if (res[0].fell) Object.assign(res[0], { fell: false, at: 0, note: 'Only finisher' });
        return res;
    }
    // a run is saved as a short list in this order, which keeps saved games small
    const RUN = ['s', 'm', 'd', 'g', 'pos', 'n', 'fig', 'z', 'c', 'a'];
    // Computer stables. `tol` is how much tiredness they accept, `vol` how many extra runners they like, and
    // `plan` is a place in PLANS: how many meetings before a Class 1 race they stop running horses that
    // suit it, and how many horses they do that for.
    const STYLES = [
        { tol: 5, vol: 1, plan: 1 },
        { tol: 6, vol: 1.2, plan: 0 },
        { tol: 6, vol: 1.1, plan: 1 },
        { tol: 5, vol: 0.9, plan: 2 },
        { tol: 6, vol: 1.2, plan: 0 },
        { tol: 5, vol: 1, plan: 2 },
    ];
    const PLANS = [
        [2, 1],
        [2, 3],
        [2, 5],
    ];
    const PROFILES = [
        ['Busy', 'Runs its horses often, so they can reach the big races below their peak.'],
        ['Balanced', 'Rests some of its best horses before each big race.'],
        ['Patient', 'Rests its best horses so that they reach the big races at their peak.'],
    ];
    // How each stable bets. They know no more than the form book shows
    const BETTORS = {
        favourites: 'Bets often and in small amounts, on one of the two shortest prices.',
        own: 'Backs its own runners, and bets more when it likes the chance.',
        value: 'Forms its own view of the race, and bets only when the odds look too big.',
        outsiders: 'Likes a long price, usually each way.',
    };
    const bettorOf = (p) => ['favourites', 'own', 'value', 'favourites', 'outsiders', 'own'][p.silk % 6];
    const HUNCH = 14; // how far out a stable can be about its own horses, in rating points
    const styleOf = (p) => STYLES[p.silk % 6];
    // Foreign stables own horses at the international meeting. They have no bank and are not in the standings
    const guests = {};
    const guest = (name) => {
        const i = root.HRWorld.STABLES.findIndex((s) => s.name === name);
        if (i < 0) return undefined;
        return (guests[name] ??= {
            name,
            silk: 6 + i,
            country: root.HRWorld.STABLES[i].country,
            human: false,
            balance: 0,
            s: {},
        });
    };
    const pack = (h) => ({ ...h, hist: h.hist.map((r) => RUN.map((k) => r[k])) }),
        unpack = (h) => ({
            ...h,
            hist: h.hist.map((a) => Object.fromEntries(RUN.map((k, i) => [k, a[i]]))),
        });
    class Game {
        constructor(seed, data, players) {
            this.R = rng(seed);
            this.data = data;
            this.season = 1;
            this.m = 0;
            this.names = this.R.shuffle([...data.names]);
            this.players = players.map((p, i) => ({
                name: p.name,
                human: !!p.human,
                balance: 50000,
                silk: i,
                s: this.blank(),
                past: [],
            }));
            this.fresh = [];
            this.nextId = 1;
            this.retired = [];
            this.early = []; // early bets on big races still to come
            this.world = []; // foreign horses, kept while they still come back
            this.honours = []; // each season's horse of the year and international winners
            this.tour = null; // the international meeting, from the end of the last meeting until it is over
            this.winners = []; // every Class 1 and 2 winner: season, meeting, distance, horse id, name, stable
            this.horses = [];
            for (const p of this.players)
                for (let k = 0; k < 24; k++) this.horses.push(this.newHorse(p.name, 3 + (k % 8)));
            this.newGoing();
        }
        toJSON() {
            return {
                v: 1,
                rng: this.R.get(),
                season: this.season,
                m: Math.min(15, this.m), // the server knows 16 meetings. `over` says that all have been run
                over: this.m > 15,
                names: this.names,
                listed: this.data.names.length,
                players: this.players,
                nextId: this.nextId,
                horses: this.horses.map(pack),
                world: this.world.map(pack),
                honours: this.honours,
                tour: this.tour,
                retired: this.retired,
                winners: this.winners,
                early: this.early,
                goings: this.goings,
                purses: this.purses,
            };
        }
        static load(j, data) {
            const g = Object.create(Game.prototype);
            g.R = rng(j.rng);
            g.data = data;
            for (const k of ['season', 'm', 'names', 'players', 'nextId', 'retired', 'goings', 'purses'])
                g[k] = j[k];
            g.horses = j.horses.map((h) => ({
                ...h,
                or: h.runs ? h.or : 0, // the first games gave unraced horses a rating
                // they also kept fitness another way, so the rest is worked out from the last run
                rest: h.rest ?? (h.seasonRuns && h.hist.length ? j.m - h.hist.at(-1)[1] : 0),
                // horses from before jumping was added
                ...(h.jump === undefined && { jump: g.R.n(), jumped: 0, jmarks: 0, falls: 0 }),
                hist: h.hist.map((a) => Object.fromEntries(RUN.map((k, i) => [k, a[i]]))),
            }));
            // names added to the list since the game began join those still to be used
            const more = data.names.slice(j.listed ?? 650);
            if (more.length) g.names = g.R.shuffle([...g.names, ...more]);
            if (j.over) g.m = 16;
            g.early = j.early || [];
            g.world = (j.world || []).map(unpack);
            g.honours = j.honours || [];
            g.tour = j.tour || null;
            // older games kept no list, so it starts with the wins still in the horses' own records
            g.winners =
                j.winners ||
                g.horses
                    .flatMap((h) =>
                        h.hist
                            .filter((r) => r.pos === 1 && r.c < 3)
                            .map((r) => [r.s, r.m, r.d, h.id, h.name, h.owner]),
                    )
                    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
            return g;
        }
        // Past winners of a race, latest first. A meeting never has two races at one distance.
        pastWinners(m, r) {
            if (!r.cls)
                return this.honours
                    .filter((x) => x.wins[r.d])
                    .map((x) => ({ season: x.season, ...x.wins[r.d] }))
                    .reverse();
            return this.winners
                .filter((w) => w[0] < this.season && w[1] === m && w[2] === r.d)
                .map(([season, , , id, name, owner]) => ({ season, id, name, owner }))
                .reverse();
        }
        // once every name has been used, a new horse is named after one that has retired
        newHorse(owner, age) {
            let name = this.names.pop();
            if (!name) {
                const used = new Set([...this.horses, ...this.retired, ...this.fresh].map((h) => h.name)),
                    root = this.retired[this.R.i(this.retired.length)].name.replace(/ [IVX]+$/, '');
                for (const n of ['II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'])
                    if (!used.has((name = root + ' ' + n))) break;
                if (used.has(name)) name = root + ' ' + this.nextId;
            }
            const h = makeHorse(this.R, name, owner, age, this.nextId++);
            this.fresh.push(h);
            return h;
        }
        blank() {
            return { wins: 0, prize: 0, fees: 0, staked: 0, back: 0 };
        }
        newGoing() {
            // Each season the big prizes move by up to 15% either way, one number for each race in the list
            this.purses = this.data.raceclass.map((c) => (c < 3 ? 0.85 + this.R() * 0.3 : 1));
            this.goings = Array.from({ length: 16 }, () => [0, 1, 1, 2, 2, 2, 2, 3, 3, 3, 4][this.R.i(11)]);
        }
        stable(name) {
            return this.players.find((p) => p.name === name) || guest(name);
        }
        horse(id) {
            return this.horses.find((h) => h.id === id) || this.world.find((h) => h.id === id);
        }
        prize(k) {
            const now = this.data.prizemoney[k] * (this.purses?.[k] ?? 1);
            return this.data.raceclass[k] < 3 ? Math.round(now / 1000) * 1000 : now;
        }
        races(m = this.m) {
            if (m > 15)
                return root.HRWorld.host(this.season).races.map((name, i) => ({
                    i,
                    d: i,
                    young: false,
                    cls: 0,
                    prize: ABROAD,
                    name,
                }));
            return [0, 1, 2, 3, 4, 5].map((i) => {
                const k = m * 6 + i;
                return {
                    i,
                    d: DIST.indexOf(this.data.distances[k]),
                    // the first race of the season at each distance is for young horses
                    young: this.data.distances.indexOf(this.data.distances[k]) === k,
                    cls: +this.data.raceclass[k],
                    prize: this.prize(k),
                    name: this.data.racenames[k],
                };
            });
        }
        // Three ways into a big race: the rating, a run that good at the distance this season or last, or a
        // win at the distance this season in a race one or two classes lower
        goodEnough(h, r) {
            const min = CLASS_MIN[r.cls] || 0;
            return (
                h.or >= min ||
                h.hist.some(
                    (x) =>
                        x.d === r.d &&
                        x.fig !== null &&
                        ((x.fig >= min && x.s >= this.season - 1) ||
                            (x.pos === 1 && x.s === this.season && x.c > r.cls && x.c <= r.cls + 2)),
                )
            );
        }
        eligible(h, r) {
            return (!r.young || h.age <= 4) && h.or <= CLASS_MAX[r.cls] && this.goodEnough(h, r);
        }
        // The horses a stable is keeping fresh, with the prize each is waiting for
        saving(p, { plan } = styleOf(p)) {
            const [ahead, count] = PLANS[plan],
                saved = new Map(),
                mine = this.horses.filter((h) => h.owner === p.name);
            for (let k = 1; k <= ahead && this.m + k < 16; k++)
                for (const r of this.races(this.m + k).filter((r) => r.cls === 1 || (r.cls === 2 && k === 1)))
                    mine.filter((h) => this.eligible(h, r))
                        .sort((a, b) => publicEst(b, r.d) - publicEst(a, r.d))
                        .slice(0, r.cls === 1 ? count : 1)
                        .forEach((h) => saved.set(h, Math.max(saved.get(h) || 0, r.prize)));
            return saved;
        }
        aiEntries(p, style = styleOf(p)) {
            const { tol, vol, plan } = style,
                mine = this.horses.filter((h) => h.owner === p.name),
                used = new Set(),
                out = [[], [], [], [], [], []];
            const rs = this.races().sort((a, b) => b.prize - a.prize);
            const saved = this.saving(p, style);
            for (let pass = 0; pass < 3; pass++)
                for (const r of rs) {
                    if (pass && this.R() > [1, 0.8, 0.35][pass] * vol) continue;
                    if (p.balance < r.prize * FEE) continue;
                    const c = mine
                        .filter(
                            (h) =>
                                !used.has(h) &&
                                // a careful stable keeps the last runs of a good horse for the big races
                                !(plan && r.cls > 2 && h.or >= CLASS_MIN[1] && h.seasonRuns >= 7 - plan) &&
                                (saved.get(h) || 0) <= r.prize * 2 &&
                                this.eligible(h, r) &&
                                fatigueTotal(h) * 0.5 < tol * (r.cls > 2 ? 1 : pass && plan ? 0.8 : 1.3),
                        )
                        .map((h) => ({
                            h,
                            s:
                                publicEst(h, r.d) -
                                condPen(h) +
                                this.R.n(0, 2) +
                                (r.cls > 2 && h.hist.length < 4 ? 3 : 0) -
                                (r.cls === 4 && h.or > 98 ? 4 : 0),
                        }))
                        .sort((a, b) => b.s - a.s)[0];
                    // a big race needs a horse with a chance, or the stable stays out of it
                    if (c && c.s > (r.cls < 3 ? (pass ? 80 : 72) : pass ? 70 : 0)) {
                        used.add(c.h);
                        out[r.i].push(c.h);
                    }
                }
            return out;
        }
        collect(override) {
            const e = [[], [], [], [], [], []];
            for (const p of this.players) {
                const x = override?.(p, this) || this.aiEntries(p);
                x.forEach((l, i) => e[i].push(...l));
            }
            // short fields are topped up from the computer stables, freshest suitable horses first
            const inn = new Set(e.flat()),
                ai = new Set(this.players.filter((p) => !p.human && !override?.(p, this)).map((p) => p.name));
            const kept = new Map(this.players.flatMap((p) => (ai.has(p.name) ? [...this.saving(p)] : [])));
            for (const r of this.races().sort((a, b) => b.prize - a.prize))
                while (e[r.i].length < 7) {
                    const short = e[r.i].length < 4; // better a tired or saved horse than no race
                    const c = this.horses
                        .filter(
                            (h) =>
                                ai.has(h.owner) &&
                                !inn.has(h) &&
                                (short || (kept.get(h) || 0) <= r.prize * 2) &&
                                this.eligible(h, r) &&
                                fatigueTotal(h) < (short ? 40 : r.cls < 3 ? 26 : 16) &&
                                e[r.i].filter((x) => x.owner === h.owner).length < 3,
                        )
                        .sort((a, b) => publicEst(b, r.d) - condPen(b) - publicEst(a, r.d) + condPen(a))[0];
                    if (!c) break;
                    inn.add(c);
                    e[r.i].push(c);
                }
            return e;
        }
        // The betting on a race. `open` and `book` are the chances behind the first and the latest odds.
        market(field, r) {
            const open = chances(
                this.R,
                field.map((h) => publicEst(h, r.d) - condPen(h)),
                field.map((h) => doubt(h, r.d)),
                field.map((h) => fallRisk(jumpEst(h), r.d)),
            );
            const odds = quote(open);
            return { open, book: open, first: odds, odds };
        }
        // A bet shortens the horse's odds by more the closer it is to the biggest bet allowed. The chances
        // still add up to 1, so the other horses drift and the bookmaker's margin stays the same.
        take(mk, r, i, stake) {
            const p = mk.book[i],
                up = (p / (1 - p)) * Math.exp((MOVE * stake) / STAKE[r.cls]),
                q = up / (1 + up);
            mk.book = mk.book.map((x, j) => (j === i ? q : (x * (1 - q)) / (1 - p)));
            mk.odds = quote(mk.book, mk.over);
        }
        // A forecast names the first two in order. With the winner out of the way, the others share the
        // chance of finishing second in proportion to their chances of winning.
        forecast(mk, i, j) {
            const p = (mk.book[i] * mk.book[j]) / (1 - mk.book[i]),
                k = Math.min(500, Math.max(0.5, 1 / (Math.pow(p, 0.87) * 0.8) - 1));
            const halves = Math.round(k * 2);
            return k < 10 && halves % 2 ? [halves, 2] : [Math.round(halves / 2), 1];
        }
        // Early prices for the Class 1 and 2 races at the next few meetings. They allow for how often a
        // computer stable leaves a horse out by then, which is more often for its lesser ones and for a longer
        // wait. A player decides, so gets no such allowance.
        earlyMarkets() {
            const out = [];
            for (let m = this.m + 1; m < 16 && m <= this.m + EARLY; m++)
                for (const r of this.races(m)) if (r.cls < 3) out.push(this.earlyMarket(m, r));
            return out.filter(Boolean);
        }
        earlyMarket(m, r) {
            const l = this.horses
                .filter((h) => h.or && this.eligible(h, r))
                .sort((a, b) => publicEst(b, r.d) - publicEst(a, r.d))
                .slice(0, 16);
            if (l.length < 4) return null;
            const human = (h) => this.players.find((p) => p.name === h.owner).human;
            const open = chances(
                this.R,
                l.map((h) => publicEst(h, r.d)),
                l.map((h) => doubt(h, r.d) * WIDE),
                l.map((h, i) => (human(h) ? 0 : 0.36 + i * 0.022 + (m - this.m) * 0.01)),
            );
            const odds = quote(open, EARLYOVER);
            return { over: EARLYOVER, m, r, ids: l.map((h) => h.id), open, book: open, first: odds, odds };
        }
        // An early bet is paid for now and is lost if the horse does not run
        betEarly(player, mk, k, stake) {
            const p = this.players.find((x) => x.name === player);
            p.balance -= stake;
            p.s.staked += stake;
            p.s.bets = (p.s.bets || 0) + 1;
            this.early.push({ player, id: mk.ids[k], m: mk.m, race: mk.r.i, stake, o: mk.odds[k] });
            this.take(mk, mk.r, k, stake);
        }
        settle(r, field, odds, bets = []) {
            const g = this.goings[this.m],
                res = runRace(this.R, field, r, g);
            const by = (n) => this.stable(n);
            for (const h of r.cls ? field : []) {
                const p = by(h.owner),
                    f = Math.round(r.prize * FEE);
                p.balance -= f;
                p.s.fees += f;
            }
            res.forEach((x, i) => {
                const h = x.h,
                    p = by(h.owner),
                    z = x.fell ? 0 : Math.round(r.prize * (SPLIT[i] || 0));
                p.balance += z;
                p.s.prize += z;
                h.money += z;
                h.seasonMoney += z;
                if (!i) {
                    p.s.wins++;
                    h.wins++;
                    h.seasonWins++;
                    if (r.cls === 1) h.big++;
                    if (!r.cls) {
                        h.abroad = (h.abroad || 0) + 1;
                        this.tour.wins.push({ id: h.id, name: h.name, owner: h.owner, race: r.name, z });
                    } else if (r.cls < 3)
                        this.winners.push([this.season, this.m, r.d, h.id, h.name, h.owner]);
                }
                const fig = x.fell ? null : Math.round(x.v + condPen(h) * 0.3);
                // the first run sets the rating, and it moves faster while little is known
                if (x.fell) h.falls++;
                else if (!h.or) h.or = fig;
                else h.or = Math.round(h.or + (fig > h.or ? (h.runs < 5 ? 0.6 : 0.35) : 0.15) * (fig - h.or));
                h.hist.push({
                    s: this.season,
                    m: this.m,
                    d: r.d,
                    g,
                    pos: i + 1,
                    n: field.length,
                    fig,
                    z,
                    c: r.cls,
                    a: h.age,
                });
                if (!x.fell) h.figs[r.d] = Math.max(h.figs[r.d] ?? 0, fig);
                if (r.d >= JUMPS) {
                    h.jumped++;
                    h.jmarks += h.jump + this.R.n(0, 0.6);
                }
                if (h.hist.length > KEEP_RUNS) h.hist.shift();
                afterRace(h, r.d);
            });
            // early bets on this race join the others, and are already paid for
            const due = (b) => b.m === this.m && b.race === r.i;
            for (const b of this.early.filter(due))
                bets.push({ ...b, kind: 'early', cost: b.stake, away: !field.some((h) => h.id === b.id) });
            this.early = this.early.filter((b) => !due(b));
            const [pl, fr] = places(field.length);
            for (const b of bets) {
                const p = by(b.player),
                    i = res.findIndex((x) => x.h.id === b.id),
                    k = b.o[0] / b.o[1];
                // a multiple is paid for at its first race, and an early bet when it was placed
                if (b.cost === undefined) {
                    b.cost = b.ew ? b.stake * 2 : b.stake;
                    p.balance -= b.cost;
                    p.s.staked += b.cost;
                    p.s.bets = (p.s.bets || 0) + 1;
                }
                let back = 0;
                if (b.kind === 'multiple') {
                    const leg = b.legs.find((x) => x.race === r.i);
                    leg.won = res[0].h.id === leg.id;
                    b.lost = !leg.won;
                    b.live = leg.won && b.legs.some((x) => x.won === undefined);
                    if (!b.lost && !b.live) back = multiple(b.stake, b.legs);
                } else if (b.kind === 'forecast') {
                    if (i === 0 && res[1].h.id === b.id2 && !res[1].fell)
                        back = Math.min(TOP, b.stake * (k + 1));
                } else {
                    if (i === 0) back = b.stake * (k + 1);
                    if (b.ew && i < pl && !res[i].fell) back += b.stake * (k / fr + 1);
                }
                b.back = Math.round(back);
                p.balance += b.back;
                p.s.back += b.back;
                if (b.back > b.cost) p.s.won = (p.s.won || 0) + 1;
            }
            return res;
        }
        // The form behind a big race, from public results only. Without a field it takes the best six by
        // form at the distance. `met` is the races where two or more of them ran, closest distance and
        // latest first. `links` joins two that have never met through a horse that has raced both.
        preview(r, field) {
            const runners = (field || this.horses.filter((h) => h.or && this.eligible(h, r) && h.age <= 10))
                .slice()
                .sort((a, b) => publicEst(b, r.d) - publicEst(a, r.d))
                .slice(0, field ? 20 : 6);
            const key = (x) => x.s + '-' + x.m + '-' + x.d,
                all = new Map();
            for (const h of [...this.horses, ...this.world])
                for (const x of h.hist) {
                    if (x.m > 16) continue; // runs at home in another country
                    if (!all.has(key(x))) all.set(key(x), []);
                    all.get(key(x)).push({ h, ...x });
                }
            const beat = new Map(); // winner id > loser id > the race
            const met = [];
            for (const l of all.values()) {
                l.sort((a, b) => a.pos - b.pos);
                const ours = l.filter((x) => runners.includes(x.h));
                if (ours.length > 1) met.push({ s: l[0].s, m: l[0].m, d: l[0].d, c: l[0].c, l: ours });
                if (Math.abs(l[0].d - r.d) > 1) continue;
                l.forEach((a, i) => {
                    if (!beat.has(a.h)) beat.set(a.h, new Map());
                    for (const b of l.slice(i + 1)) if (b.fig !== null) beat.get(a.h).set(b.h, a);
                });
            }
            const near = (x) => Math.min(2, Math.abs(x.d - r.d));
            met.sort((a, b) => near(a) - near(b) || b.s - a.s || b.m - a.m);
            const met2 = (a, b) => met.some((x) => x.l.some((y) => y.h === a) && x.l.some((y) => y.h === b));
            const links = [];
            runners.slice(0, 6).forEach((a) =>
                runners.slice(0, 6).forEach((b) => {
                    if (a === b || met2(a, b)) return;
                    for (const [via, won] of beat.get(a) || []) {
                        const lost = beat.get(via)?.get(b);
                        if (lost) return links.push({ a, via, b, won, lost });
                    }
                }),
            );
            // a line that also works the other way round proves nothing
            const clear = links.filter((x) => !links.some((y) => y.a === x.b && y.b === x.a));
            return { runners, met, links: clear };
        }
        // What a computer stable does when its turn to bet comes: a bet, or nothing
        aiBet(p, r, field, mk) {
            if (p.balance < 1000) return null;
            const R = this.R,
                style = bettorOf(p),
                all = field.map((h, i) => ({ h, i, k: mk.odds[i][0] / mk.odds[i][1] }));
            let x,
                second,
                size = 0.2 + 0.3 * R(); // the share of the biggest bet allowed
            // Stable money. A stable has an idea how its own horses really are, which the form cannot show,
            // and bets heavily when one looks better than its odds. It leaves alone one that looks worse.
            const going = this.goings[this.m];
            for (const y of all.filter((y) => y.h.owner === p.name)) {
                y.edge = trueRating(y.h, r.d, going) - publicEst(y.h, r.d) + condPen(y.h) + R.n(0, HUNCH);
                y.worth = Math.min(0.8, mk.open[y.i] * Math.exp(0.03 * y.edge)) * (y.k + 1);
            }
            const tip = all.filter((y) => y.worth > 1.35 && y.k <= 16).sort((a, b) => b.worth - a.worth)[0];
            if (tip && R() < 0.5) {
                x = tip;
                size = Math.min(1, 0.6 + (tip.worth - 1.35) * 0.5) * Math.min(1, 6 / x.k);
            } else if (style === 'favourites') {
                if (R() < 0.3) return null;
                all.sort((a, b) => a.k - b.k);
                x = all[R() < 0.65 ? 0 : 1];
                if (field.length > 3 && R() < 0.15) second = all[x === all[0] ? 1 : 0];
            } else if (style === 'own') {
                const own = all.filter((y) => y.edge > -5 && y.k <= 16);
                if (!own.length || R() < 0.15) return null;
                x = own.sort((a, b) => a.k - b.k)[0];
                if (x.k < 4) size += 0.5 * R();
            } else if (style === 'value') {
                const view = mk.open.map((c) => c * Math.exp(R.n(0, 0.25)));
                const t = view.reduce((a, b) => a + b);
                for (const y of all) y.worth = (view[y.i] / t) * (y.k + 1);
                x = all.filter((y) => y.k <= 20).sort((a, b) => b.worth - a.worth)[0];
                if (!x || x.worth < 1.1) return null;
                size = Math.min(1, 0.4 + (x.worth - 1.1) * 2);
            } else {
                const long = all.filter((y) => y.k >= 6 && y.k <= 33);
                if (!long.length || R() < 0.4) return null;
                x = long[R.i(long.length)];
                size *= 0.6;
                if (R() < 0.2) second = all.filter((y) => y !== x).sort((a, b) => a.k - b.k)[0];
            }
            if (second) size *= 0.5;
            const ew = !second && x.k >= 5 && field.length >= 5,
                most = (p.balance * 0.02) / (ew ? 2 : 1),
                stake = Math.max(10, Math.round(Math.min(STAKE[r.cls] * size, most) / 10) * 10);
            const bet = { player: p.name, id: x.h.id, k: x.i, stake, ew, o: mk.odds[x.i] };
            return second
                ? {
                      ...bet,
                      kind: 'forecast',
                      id2: second.h.id,
                      k2: second.i,
                      o: this.forecast(mk, x.i, second.i),
                  }
                : bet;
        }
        endMeeting() {
            // a big race that could not be run gives its early bets back
            for (const b of this.early.filter((x) => x.m === this.m)) {
                const p = this.players.find((x) => x.name === b.player);
                p.balance += b.stake;
                p.s.staked -= b.stake;
                p.s.bets--;
            }
            this.early = this.early.filter((x) => x.m !== this.m);
            this.horses.forEach(racePrep);
            this.m++;
            return this.m === 16;
        }
        // The Class 1 race at each distance: its meeting, and its winners with the latest first
        classics() {
            return DIST.map((_, d) => {
                for (let m = 0; m < 16; m++) {
                    const r = this.races(m).find((x) => x.cls === 1 && x.d === d);
                    if (r)
                        return {
                            d,
                            m,
                            r,
                            won: this.winners
                                .filter((w) => w[1] === m && w[2] === d)
                                .map(([season, , , id, name, owner]) => ({ season, id, name, owner }))
                                .reverse(),
                        };
                }
            });
        }
        /* ---------- the end of the season ---------- */
        // The first horses home in this season's Class 1 race at a distance
        placed(d) {
            return this.horses
                .flatMap((h) =>
                    h.hist
                        .filter((x) => x.s === this.season && x.c === 1 && x.d === d && x.fig !== null)
                        .map((x) => ({ h, pos: x.pos, z: x.z, m: x.m })),
                )
                .sort((a, b) => a.pos - b.pos);
        }
        // Settle the season's accounts, which decides the title, and get ready for the trip abroad
        closeSeason() {
            const best = [...this.horses].sort((a, b) => b.seasonMoney - a.seasonMoney)[0];
            for (const p of this.players) {
                p.past.push({ season: this.season, ...p.s, balance: p.balance });
                p.s = this.blank(); // from here it counts what happens abroad
            }
            this.tour = {
                best: {
                    id: best.id,
                    name: best.name,
                    owner: best.owner,
                    wins: best.seasonWins,
                    money: best.seasonMoney,
                },
                picks: {}, // the race chosen for a horse that qualifies for more than one
                wins: [],
            };
            const going = (this.goings[16] = [1, 2, 2, 3][this.R.i(4)]);
            // after a winter break every horse is fit
            const rested = (h) => {
                h.fatigue = h.wear = 0;
                h.rest = 3;
                h.seasonRuns = Math.min(5, h.seasonRuns || 1);
            };
            this.horses.forEach(rested);
            this.world.forEach((h) => {
                for (let k = 0; k < 2; k++) this.runAbroad(h);
            });
            for (let d = 0; d < 8; d++)
                for (let n = this.world.filter((h) => h.best === d).length; n < RIVALS; n++)
                    this.world.push(this.newRival(d, going));
            this.world.forEach(rested);
        }
        newRival(d, going) {
            const R = this.R,
                W = root.HRWorld,
                home = W.host(this.season),
                from = R() < 0.55 ? home : W.HOSTS[R.i(W.HOSTS.length)],
                used = new Set([...this.world, ...this.horses, ...this.retired].map((h) => h.name));
            let name;
            do name = from.first[R.i(from.first.length)] + ' ' + from.second[R.i(from.second.length)];
            while (used.has(name));
            const age = 4 + R.i(5),
                h = makeHorse(R, name, from.stables[R.i(from.stables.length)][0], age, this.nextId++);
            h.best = h.lo = h.hi = d;
            h.going = Math.max(0, Math.min(4, going + [-1, 0, 0, 1][R.i(4)]));
            h.ability = R.n(LEVEL + 1.5, 3.5) - AGE[age];
            h.jump = R.n(0.8, 0.5);
            for (let k = 0; k < 6; k++) this.runAbroad(h);
            h.or = Math.round(h.hist.reduce((a, x) => a + x.fig, 0) / 6);
            return h;
        }
        // a run in a horse's own country, which only matters as form
        runAbroad(h) {
            const R = this.R,
                d = h.best,
                due = h.ability + AGE[h.age] - 2.5, // like any horse, rarely quite at its peak
                fig = Math.round(R.n(due, 7)),
                pos = fig > due + 1 ? 1 : fig > due - 5 ? 2 : fig > due - 9 ? 3 : 4 + R.i(3),
                z = Math.round(150000 * (SPLIT[pos - 1] || 0));
            h.hist.push({ s: this.season, m: 17, d, g: 2, pos, n: 9 + R.i(5), fig, z, c: 0, a: h.age });
            if (h.hist.length > KEEP_RUNS) h.hist.shift();
            h.figs[d] = Math.max(h.figs[d] ?? 0, fig);
            h.runs++;
            h.money += z;
            if (pos === 1) h.wins++;
            if (d >= JUMPS) {
                h.jumped++;
                h.jmarks += h.jump + R.n(0, 0.6);
            }
        }
        // Who goes abroad: the first three in each Class 1 race. A horse in the first three twice runs once,
        // where its stable chooses, and the next horse home takes the other place.
        // `twice` lists those horses with the distances they can choose from.
        travellers() {
            const order = Array.from({ length: 8 }, (_, d) => this.placed(d).map((x) => x.h)),
                picks = new Map(),
                twice = new Map();
            for (;;) {
                const out = order.map((l, d) => l.filter((h) => (picks.get(h) ?? d) === d).slice(0, 3)),
                    seen = new Map();
                out.forEach((l, d) => l.forEach((h) => seen.set(h, [...(seen.get(h) || []), d])));
                const more = [...seen].filter(([, l]) => l.length > 1);
                if (!more.length) return { races: out, twice };
                for (const [h, l] of more) {
                    const chosen = this.tour.picks[h.id];
                    twice.set(h, l);
                    picks.set(
                        h,
                        l.includes(chosen)
                            ? chosen
                            : [...l].sort((a, b) => publicEst(h, b) - publicEst(h, a))[0],
                    );
                }
            }
        }
        tourFields() {
            return this.travellers().races.map((l, d) => [...l, ...this.world.filter((h) => h.best === d)]);
        }
        // The prizes went to each bank and horse as they were won. They are kept apart from the season's
        // accounts, and the best foreign horses come back next year.
        endTour() {
            for (const p of this.players) {
                const { wins, prize, back, staked } = p.s;
                p.past.at(-1).abroad = { wins, prize, betting: back - staked };
                p.s = this.blank();
            }
            const wins = Array(8).fill(null);
            for (const w of this.tour.wins)
                wins[this.races().findIndex((r) => r.name === w.race)] = {
                    ...w,
                    home: this.players.some((p) => p.name === w.owner),
                };
            this.honours.push({ season: this.season, best: this.tour.best, wins });
            const last = (h) => h.hist.at(-1);
            this.world = this.world.filter(
                (h) =>
                    h.age < 9 &&
                    last(h).m === 16 &&
                    last(h).fig !== null &&
                    this.world.filter((x) => x.best === h.best && last(x).pos < last(h).pos).length < 3,
            );
            this.tour = null;
        }
        // Horses of 8 and 9 that a stable can choose to retire. Those of 10 always go.
        canRetire(p) {
            return this.horses.filter((h) => h.owner === p.name && (h.age === 8 || h.age === 9));
        }
        // A computer stable lets one go when it is unlikely to win much at any distance
        aiRetires(p) {
            const worth = (h) =>
                    Math.max(...DIST.map((_, d) => publicEst(h, d))) + AGE[h.age + 1] - AGE[h.age],
                h = this.canRetire(p).sort((a, b) => worth(a) - worth(b))[0];
            return h && worth(h) < 84 ? h.id : null;
        }
        // `chosen` is the ids of the horses that the players retire, one each at most
        endSeason(chosen = []) {
            if (this.players[0].past.at(-1)?.season !== this.season) {
                this.closeSeason();
                this.endTour();
            }
            const out = [],
                going = new Set([
                    ...chosen,
                    ...this.players.map((p) => (p.human ? null : this.aiRetires(p))),
                ]);
            this.fresh = [];
            // Horses retire after their season at 10. Every stable gets at least three new ones, so if
            // fewer than that are due, its oldest and lowest rated go too.
            const leaving = new Set(
                this.players.flatMap((p) => {
                    const own = this.horses.filter((h) => h.owner === p.name),
                        due = (h) => h.age >= 10 || going.has(h.id);
                    return own
                        .sort((a, b) => due(b) - due(a) || b.age - a.age || a.or - b.or)
                        .slice(0, Math.max(3, own.filter(due).length));
                }),
            );
            this.horses = this.horses.map((h) => {
                h.age++;
                if (leaving.has(h)) {
                    out.push(h);
                    h.retired = this.season;
                    h.hist = [];
                    return this.newHorse(h.owner, 3);
                }
                h.rest = 0;
                h.fatigue = 0;
                h.wear = 0;
                h.seasonRuns = h.seasonWins = h.seasonMoney = 0;
                return h;
            });
            this.world.forEach((h) => h.age++);
            this.retired.push(...out);
            this.season++;
            this.m = 0;
            this.newGoing();
            return out;
        }
    }
    root.HR = {
        KEEP_RUNS,
        JUMPS,
        FENCES,
        jumping,
        profile: (p) => PROFILES[styleOf(p).plan],
        betting: (p) => BETTORS[bettorOf(p)],
        DIST,
        FUR,
        GOING,
        SPLIT,
        FEE,
        STAKE,
        TOP,
        multiple,
        CLASS_MAX,
        CLASS_MIN,
        Game,
        rng,
        condition,
        conditionPct,
        condPen,
        fatigueTotal,
        trueRating,
        publicEst,
        places,
        tripPen,
        racePrep,
        afterRace,
    };
})(typeof window !== 'undefined' ? window : globalThis);
