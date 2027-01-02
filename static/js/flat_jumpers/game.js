// Flat Jumpers screens. The rules are in engine.js and the drawing is in art.js.
{
    const { DIST, FUR, GOING, SPLIT, FEE, STAKE, Game, condition, conditionPct, places } = HR,
        { horse, fit, scene, fence, fallen, across, wing } = FJArt;
    const $ = (i) => document.getElementById(i),
        SAVED = JSON.parse($('saved').textContent),
        D = SAVED.data;
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';'),
        gbp = (n) => (n < 0 ? '-' : '') + '£' + Math.abs(Math.round(n)).toLocaleString('en-GB');
    const TIME = ['1:15', '1:50', '2:25', '3:00', '3:35', '4:10', '4:45', '5:20'],
        EMPTY = () => [[], [], [], [], [], []];
    FJArt.setSilks(SAVED.stables.map((s) => s.silks));
    // g is the game. ui is where you are in it: ui.v is the step of the meeting, ui.tab a page opened over it.
    let g, ui;
    const by = (n) => g.stable(n),
        silk = (n, s = 36) => FJArt.silk(by(n).silk, s);
    const people = () => g.players.filter((p) => p.human),
        human = (n) => by(n).human;
    const hs = (id) => g.horse(id),
        // once a season is settled its accounts are the last in `past`, and p.s counts the trip abroad
        settled = () => g.players[0].past.at(-1)?.season === g.season,
        acc = (p) => (p.past && settled() ? p.past.at(-1) : p.s),
        net = (p, s = acc(p)) => s.prize - s.fees + s.back - s.staked;
    const abroad = (s = g.season) => HRWorld.host(s),
        venue = (m, s) => (m < 16 ? D.meetings[m] : m === 16 ? abroad(s).city : 'At home abroad');
    const active = () => (ui.v === 'race' ? ui.better : ui.turn); // whose turn it is, as a position in people()
    const me = () => people()[active()] || people()[0],
        mine = () => (ui.ent[me().name] ??= EMPTY());
    const feeOf = (l) => {
        const rs = g.races();
        return l.reduce((a, x, i) => a + x.length * Math.round(rs[i].prize * FEE), 0);
    };
    const who = (attr, on, names = people().map((p) => p.name)) =>
        names.length < 2
            ? ''
            : `<div class="who">${names.map((n, i) => `<button ${attr}="${i}" aria-pressed="${i === on}">${silk(n, 28)}${esc(n)}</button>`).join('')}</div>`;
    const form = (h) => {
        const x = h.hist.slice(-6);
        let o = '',
            s = null;
        for (const r of x) {
            if (s && r.s !== s) o += '-';
            s = r.s;
            o += r.fig === null ? 'F' : r.pos > 9 ? 0 : r.pos;
        }
        return o || 'New';
    };
    const cond = (h) => {
        const c = condition(h),
            p = conditionPct(h);
        const ran = g.tour
            ? 'Winter break'
            : !h.seasonRuns
              ? 'Not run this season'
              : h.rest < 1
                ? 'Ran today'
                : h.rest < 2
                  ? 'Ran last meeting'
                  : `Ran ${h.rest} meetings ago`;
        return `<div class="cn ${c.replace(' ', '-')}"><span class="cl">${c}</span> ${g.tour ? '' : `<span class="mute">${h.seasonRuns} run${h.seasonRuns === 1 ? '' : 's'}</span>`}<div class="meter"><i style="width:${p}%"></i></div><small class="mute">${ran}</small></div>`;
    };
    // The order for choosing runners. Big races go by rating and form at the distance. Other races put
    // horses that are ready to run first. Horses already in another race, or not allowed in, go last.
    const READY = ['Peak', 'Off peak', 'Rusty', 'Building', 'Tired', 'Overraced'];
    const running = (h, r, at) => {
        const place = !g.eligible(h, r)
            ? 20
            : at >= 0 && at !== r.i
              ? 10
              : big(r)
                ? 0
                : READY.indexOf(condition(h));
        return place * 1000 - HR.publicEst(h, r.d);
    };
    const big = (r) => r.cls < 3;
    const trip = (h, now, soon = []) => {
        const best = h.figs,
            m = Math.max(...best.filter((x) => x !== null), 0);
        return `<div class="trip" aria-label="Best rating at each distance">${DIST.map((d, i) => {
            const b = best[i];
            return `<span class="${b !== null ? (b >= m - 4 ? 'a' : b >= m - 11 ? 'b' : '') : ''}${i === now ? ' now' : ''}${soon.includes(i) ? ' soon' : ''}"><small>${d}</small><b>${b ?? ''}</b></span>`;
        }).join('')}</div>`;
    };
    const price = (o) => (o[0] === o[1] ? 'Evens' : o.join('/'));
    // which way a horse's odds have gone since betting opened
    const ratio = (o) => o[0] / o[1];
    const move = (k) => {
        const was = ui.mk.first[k],
            d = ratio(ui.mk.odds[k]) - ratio(was);
        return d
            ? `<small class="${d < 0 ? 'in' : 'out'}"><i role="img" aria-label="${d < 0 ? 'Shortening' : 'Drifting'}">${d < 0 ? '&#9660;' : '&#9650;'}</i> was ${price(was)}</small>`
            : '';
    };
    /* ---------- bets ---------- */
    const KINDS = [
        ['win', 'Win'],
        ['ew', 'Each way'],
        ['forecast', 'Forecast'],
    ];
    const pick = (id, k) => `<b>${k + 1}. ${esc(hs(id).name)}</b>`;
    const bet = (b) => {
        const n = gbp(b.stake);
        if (b.kind === 'early') return `${n} placed early on <b>${esc(hs(b.id).name)}</b> at ${price(b.o)}`;
        if (b.kind === 'forecast')
            return `${n} forecast, ${pick(b.id, b.k)} to beat ${pick(b.id2, b.k2)} at ${price(b.o)}`;
        if (b.kind === 'multiple')
            return `${n} multiple on ${b.legs.length} races, returns ${gbp(HR.multiple(b.stake, b.legs))} if they all win`;
        return `${n} ${b.ew ? 'each way' : 'to win'} on ${pick(b.id, b.k)} at ${price(b.o)}`;
    };
    // the horses in a multiple. Until the race has been watched, nothing says how it went
    const legs = (b, over) =>
        b.kind !== 'multiple'
            ? ''
            : `<ul>${b.legs
                  .map((x) => {
                      const seen = x.race < ui.race || (over && x.race === ui.race);
                      return `<li>${TIME[x.race]} ${pick(x.id, x.k)} at ${price(x.o)}${seen && x.won !== undefined ? (x.won ? ', <b class="won">won</b>' : ', lost') : ''}</li>`;
                  })
                  .join('')}</ul>`;
    const outcome = (b) =>
        b.live
            ? `<span class="won">Still going</span>, next in the ${TIME[b.legs.find((x) => x.won === undefined).race]}`
            : b.back
              ? `<span class="${b.back > b.cost ? 'won' : ''}">Returned ${gbp(b.back)}</span> from ${gbp(b.cost)}`
              : `${b.away ? 'Did not run, so lost' : 'Lost'} ${gbp(b.cost)}`;
    // every bet on the race, biggest first
    const allBets = (l, over) =>
        `<h2>Bets on this race</h2>${
            l.length
                ? `<div class="bets">${[...l]
                      .sort((a, b) => b.cost - a.cost)
                      .map(
                          (b) =>
                              `<div>${silk(b.player, 30)}<div><b>${esc(b.player)}</b><div>${bet(b)}</div>${legs(b, over)}${over ? `<div>${outcome(b)}</div>` : ''}</div></div>`,
                      )
                      .join('')}</div>`
                : '<p>Nobody has bet on this race.</p>'
        }`;
    const mult = () => Object.keys(ui.legs).length > 0;
    // what the slip holds now, as a bet. Every kind of bet is built here
    function slipBet(stake) {
        const at = (i, k) => ({ race: i, id: ui.field[i][k], k, o: ui.mks[i].odds[k] }),
            { id, k, o } = at(ui.race, ui.pick),
            b = { player: me().name, id, k, o, stake, ew: ui.kind === 'ew' };
        if (mult()) {
            const l = Object.entries(ui.legs).map(([i, k]) => at(+i, k));
            return { ...b, ew: false, kind: 'multiple', legs: [at(ui.race, k), ...l] };
        }
        if (ui.kind !== 'forecast') return b;
        if (ui.pick2 == null) return null;
        return {
            ...b,
            kind: 'forecast',
            id2: ui.field[ui.race][ui.pick2],
            k2: ui.pick2,
            o: g.forecast(ui.mk, k, ui.pick2),
        };
    }
    const stakeBox = (max, button) =>
        `<label for="stake">Stake</label><input id="stake" type="number" inputmode="numeric" min="10" step="10" max="${max}" value="${Math.min(max, ui.stake || 100)}"><p id="ret" style="margin:10px 0"></p><button class="go" id="${button}" style="width:100%">Place bet</button><p class="msg" id="msg" role="status"></p>`;
    function slip(r, f) {
        const [pl, fr] = places(f.length),
            max = STAKE[r.cls],
            shut = ui.at >= ui.queue.length, // everyone has had their turn to bet
            own = shut && people().length < 2 && ui.bets.find((x) => x.player === me().name),
            s = ui.pick,
            on = [
                ...ui.live.filter((b) => b.legs.some((x) => x.race === ui.race)),
                ...g.early.filter((b) => b.m === g.m && b.race === ui.race),
            ],
            all = ui.bets.length,
            later = g.races().filter((x) => x.i > ui.race && ui.field[x.i].length > 1);
        const line = (i, k, drop) =>
            `<li><span>${TIME[i]} ${pick(ui.field[i][k], k)} at ${price(ui.mks[i].odds[k])}</span>${drop ? `<button class="link" data-leg="${i}-${k}">Remove</button>` : ''}</li>`;
        const choosing = () => {
            const many = mult(),
                mr = later.find((x) => x.i === ui.mr) || later[0];
            return `${
                many || ui.more
                    ? `<p style="margin-top:8px"><b>Multiple.</b> Every horse must win.</p><ul class="legs">${line(ui.race, s)}${Object.entries(
                          ui.legs,
                      )
                          .map(([i, k]) => line(+i, k, true))
                          .join('')}</ul>`
                    : `<p style="margin-top:8px"><b>${esc(f[s].name)}</b> at ${price(ui.mk.odds[s])}</p><div class="seg">${KINDS.map(([k, t]) => `<button data-kind="${k}" aria-pressed="${ui.kind === k}" ${(k === 'ew' && pl < 2) || (k === 'forecast' && f.length < 3) ? 'disabled' : ''}>${t}</button>`).join('')}</div>${ui.kind !== 'forecast' ? '' : ui.pick2 == null ? '<p style="margin-top:10px">Now pick the horse to finish second.</p>' : `<p style="margin-top:10px">${pick(f[s].id, s)} to win, with ${pick(f[ui.pick2].id, ui.pick2)} second, at <b>${price(g.forecast(ui.mk, s, ui.pick2))}</b>.</p>`}`
            }${
                ui.more
                    ? `<div class="who times">${later.map((x) => `<button data-mr="${x.i}" aria-pressed="${x === mr}">${TIME[x.i]}${x.i in ui.legs ? ' &#10003;' : ''}</button>`).join('')}</div><p><b>${esc(mr.name)}</b><br><span class="mute">${cls(mr.cls)}, ${DIST[mr.d]} ${kind(mr.d)}</span></p><div class="add">${ui.field[
                          mr.i
                      ]
                          .map((id, k) => ({ h: hs(id), k }))
                          .sort((a, b) => ratio(ui.mks[mr.i].odds[a.k]) - ratio(ui.mks[mr.i].odds[b.k]))
                          .map(
                              ({ h, k }) =>
                                  `<button data-leg="${mr.i}-${k}" aria-pressed="${ui.legs[mr.i] === k}"><span>${k + 1}. ${esc(h.name)} <small>${h.or || 'New'}, form ${form(h)}</small></span><b>${price(ui.mks[mr.i].odds[k])}</b></button>`,
                          )
                          .join('')}</div>`
                    : ''
            }${ui.kind === 'forecast' && ui.pick2 == null ? '' : stakeBox(max, 'bet')}${later.length && ui.kind !== 'forecast' ? `<button class="link" id="more">${ui.more ? (many ? 'Done adding' : 'Back to a single bet') : many ? 'Add or change races' : 'Add another race'}</button>` : ''}`;
        };
        return `<aside class="slip"><h2>Bet slip</h2>${people().length > 1 && !shut ? `<p class="line" style="margin:10px 0 0">${silk(me().name, 28)}<b>${esc(me().name)} to bet</b></p>` : ''}${on.map((b) => `<p style="margin-top:10px">${esc(b.player)}: ${b.kind === 'multiple' ? `multiple still going, needs ${pick(b.legs.find((x) => x.race === ui.race).id, b.legs.find((x) => x.race === ui.race).k)} to win this` : bet({ ...b, kind: 'early' }) + (f.some((h) => h.id === b.id) ? '' : ', which is not running, so the stake is lost')}.</p>`).join('')}${shut ? `<p style="margin-top:10px">${own ? bet(own) + '.' + legs(own) : 'Betting is closed.'}</p>` : s == null ? `<p style="margin-top:8px">Pick a horse's odds to bet. One bet a race, up to ${gbp(max)}. You keep the odds you take, and a bet can't be changed.</p><button class="alt" id="pass" style="margin-top:12px">No bet</button>` : choosing()}<p style="margin-top:12px"><b>${all} bet${all === 1 ? '' : 's'} placed${shut ? '' : ' so far'}.</b> ${all ? 'You can see who backed what once the race starts.' : ''}</p><p class="mute">The stables bet in a random order. Money on a horse shortens its odds (&#9660;) and the others drift (&#9650;). Stables know their own horses better than the form shows, so a big move can be a clue.</p><p class="mute" style="margin-top:12px">${pl < 2 ? 'No each way with this few runners.' : `Each way pays ${pl} places at 1/${fr} of the odds.`} A forecast or multiple can return up to ${gbp(HR.TOP)}.</p></aside>`;
    }
    // Early prices for the big races at the next few meetings, worked out once a meeting.
    // `on` is the race being bet on, and `pick` the horse
    function early() {
        const key = 'four-' + g.season + '-' + g.m;
        if (ui.em?.key !== key) ui.em = { key, mks: g.earlyMarkets(), on: null, pick: null, who: 0 };
        const { mks, on, pick: k, who: w } = ui.em,
            p = people()[w];
        const tile = (mk, j) => {
            const { r, m } = mk,
                bets = g.early.filter((b) => b.m === m && b.race === r.i),
                away = m - g.m;
            return `<details class="early" data-j="${j}" ${on === j ? 'open' : ''}><summary>${esc(r.name)} <small>${cls(r.cls)}, ${DIST[r.d]} at ${esc(D.meetings[m])}, ${away > 1 ? `in ${away} meetings` : 'next meeting'}${bets.length ? `, ${bets.length} early bet${bets.length > 1 ? 's' : ''}` : ''}</small></summary>${bets.map((b) => `<p><b>${esc(b.player)}:</b> ${bet({ ...b, kind: 'early' })}.</p>`).join('')}${who('data-ewho', w)}${
                bets.some((b) => b.player === p.name)
                    ? ''
                    : `<div class="add">${mk.ids
                          .map((id, i) => ({ h: hs(id), i }))
                          .sort((a, b) => ratio(mk.odds[a.i]) - ratio(mk.odds[b.i]))
                          .slice(0, 12)
                          .map(
                              ({ h, i }) =>
                                  `<button data-ep="${i}" aria-pressed="${on === j && i === k}"><span>${esc(h.name)} <small>${esc(h.owner)}, ${h.or}, form ${form(h)}</small></span><b>${price(mk.odds[i])}</b></button>`,
                          )
                          .join(
                              '',
                          )}</div>${on !== j || k == null ? '' : `<p><b>${esc(hs(mk.ids[k]).name)}</b> at ${price(mk.odds[k])}</p>${stakeBox(STAKE[r.cls], 'ebet')}`}`
            }</details>`;
        };
        return mks.length
            ? `<h2 style="margin-top:28px">Early prices</h2><p class="mute">Betting on Class 1 and 2 races opens four meetings ahead, with one bet on each, often at longer odds than on the day. If the horse doesn't run, the stake is lost. Open a race to see the odds.</p>${mks.map(tile).join('')}`
            : '';
    }
    const kind = (d) => (d >= HR.JUMPS ? 'jumps' : 'flat');
    // what is known of a horse's jumping, shown where a jump race is being chosen or run
    const leaps = (h, d) =>
        d < HR.JUMPS ? '' : `<div class="mute">${HR.jumping(h) || 'Not tried over jumps'}</div>`;
    const cls = (c) =>
        !c
            ? '<span class="g1">International</span>'
            : c < 3
              ? `<span class="g${c}">Class ${c}</span>`
              : 'Class ' + c;
    /* ---------- saving ---------- */
    // The game saves when it is made and at the end of every meeting. `waiting` is the game as it was
    // then, so a save that has to be tried again never picks up half a meeting.
    let revision = SAVED.revision,
        waiting = null,
        busy = false,
        timer = 0,
        stop = false;
    const keep = (html, bad) => {
        $('keep').innerHTML = html;
        $('keep').classList.toggle('bad', !!bad);
    };
    function save() {
        if (stop) return;
        waiting = JSON.stringify({ game: g, ui });
        clearTimeout(timer);
        send();
    }
    async function send() {
        if (busy || !waiting || stop) return;
        busy = true;
        const sent = waiting;
        waiting = null;
        keep('Saving');
        let wait = 0;
        try {
            const res = await fetch(FJ_URLS.save, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value,
                },
                body: `{"revision":${revision},"state":${sent}}`,
            });
            if (res.status === 409) {
                stop = true;
                keep('This game was played somewhere else. <a href="">Load the latest</a>', true);
            } else if (res.redirected || res.status === 403) {
                waiting ??= sent;
                wait = 8000;
                keep(
                    `Not saved, you are logged out. <a href="${FJ_URLS.login}" target="_blank">Log in</a> and it will try again`,
                    true,
                );
            } else if (!res.ok) throw 0;
            else {
                revision = (await res.json()).revision;
                keep('Saved');
            }
        } catch (e) {
            waiting ??= sent;
            wait = 5000;
            keep('Not saved, trying again', true);
        }
        busy = false;
        if (waiting && !stop) {
            clearTimeout(timer);
            timer = setTimeout(send, wait);
        }
    }
    addEventListener('beforeunload', (e) => {
        const midway = ui.field || Object.values(ui.ent).some((l) => l.flat().length);
        if ((waiting || busy || midway) && !stop) e.preventDefault();
    });
    function load() {
        if (SAVED.state) {
            g = Game.load(SAVED.state.game, D);
            ui = SAVED.state.ui;
            ui.tab = null;
            if (ui.v === 'run') ui.v = 'result';
            return;
        }
        g = new Game(crypto.getRandomValues(new Int32Array(1))[0], D, SAVED.stables);
        ui = { v: 'meeting', tab: null, sel: 0, turn: 0, better: 0, ent: {}, field: null, race: 0, bets: [] };
        save();
    }
    const going = () => GOING[g.goings[g.m]].replace('-', ' to ');
    /* ---------- views ---------- */
    const NAV = [
        ['meeting', 'Meeting'],
        ['stable', 'Stable'],
        ['table', 'Standings'],
        ['fame', 'Hall of fame'],
    ];
    function draw() {
        $('nav').innerHTML = NAV.map(
            ([k, t]) => `<button data-nav="${k}" aria-current="${(ui.tab || 'meeting') === k}">${t}</button>`,
        ).join('');
        const p = me();
        $('purse').textContent =
            (people().length > 1 ? p.name + ': ' : 'Bank ') + gbp(ui.v === 'run' ? ui.purse : p.balance);
        $('app').innerHTML = V[ui.tab || ui.v]();
        FJArt.setPlace(g.tour ? abroad().country : null);
        FJArt.hero($('hero'));
        if (!ui.tab && ui.v === 'run') run();
    }
    const show = () => {
            draw();
            scrollTo(0, 0);
        },
        go = (v) => {
            ui.v = v;
            ui.tab = null;
            show();
        };
    const stable = (p) =>
        `<button class="nm" data-own="${esc(p.name)}">${esc(p.name)}</button>${p.human ? '<div class="mute">Player</div>' : ''}`;
    const won = (s) => s.back - s.staked;
    // who made most from betting in a past season, for the line about its champion
    const topPunter = (i) => {
        const l = g.players.map((p) => ({ n: p.name, ...p.past[i] })).filter((x) => x.staked);
        if (!l.length) return '';
        const t = l.sort((a, b) => won(b) - won(a))[0];
        return `. Top punter: ${esc(t.n)}, ${gbp(won(t))}`;
    };
    const punters = () =>
        `<div class="scroll"><table><thead><tr><th></th><th>Stable</th><th class="r">Bets</th><th class="r">Won</th><th class="r">Staked</th><th class="r">Profit</th></tr></thead><tbody>${[
            ...g.players,
        ]
            .sort((a, b) => won(acc(b)) - won(acc(a)))
            .map(
                (p) =>
                    `<tr><td style="width:44px">${silk(p.name, 32)}</td><td>${stable(p)}</td><td class="r">${acc(p).bets || 0}</td><td class="r">${acc(p).won || 0}</td><td class="r">${gbp(acc(p).staked)}</td><td class="r"><b>${gbp(won(acc(p)))}</b></td></tr>`,
            )
            .join('')}</tbody></table></div>`;
    const standings = () => {
        const l = [...g.players].sort((a, b) => net(b) - net(a));
        return `<table><thead><tr><th></th><th>Stable</th><th class="r">Wins</th><th class="r">Season profit</th></tr></thead><tbody>${l.map((p) => `<tr><td style="width:44px">${silk(p.name, 32)}</td><td>${stable(p)}</td><td class="r">${acc(p).wins}</td><td class="r"><b>${gbp(net(p))}</b></td></tr>`).join('')}</tbody></table>`;
    };
    /* ---------- big races ---------- */
    const look = (m, r) => `<button class="nm" data-look="${m}-${r.i}">Preview</button>`;
    // Each distance's two big races, and the best race there that leaves a horse at its peak for Class 1
    function road() {
        const all = [...Array(16).keys()].flatMap((m) => g.races(m).map((r) => ({ ...r, m }))),
            cell = (r) =>
                `<td class="${r.m < g.m ? 'gone' : ''}"><b>${esc(D.meetings[r.m])}</b><div class="mute">Meeting ${r.m + 1}, ${gbp(r.prize)}${holder(r)}</div>${big(r) && r.m >= g.m ? look(r.m, r) : ''}</td>`;
        return `<h2 style="margin-top:28px">The big races this season</h2><p class="mute">The warm-up is three or four meetings before the Class 1 race, which gives a horse time to be back at its peak. Prizes for the big races change a little every season.</p><div class="scroll"><table class="road"><thead><tr><th></th><th>Class 2</th><th>Warm-up</th><th>Class 1</th></tr></thead><tbody>${DIST.map(
            (d, i) => {
                const l = all.filter((r) => r.d === i),
                    top = l.find((r) => r.cls === 1),
                    second = l.find((r) => r.cls === 2),
                    warm = l
                        .filter((r) => [3, 4].includes(top.m - r.m))
                        .sort((a, b) => a.cls - b.cls || b.prize - a.prize)[0];
                return `<tr><td><b>${d}</b><div class="mute">${kind(i)}</div></td>${cell(second)}${warm === second ? '<td class="mute">The Class 2 race</td>' : cell(warm)}${cell(top)}</tr>`;
            },
        ).join('')}</tbody></table></div>`;
    }
    const ORD = (n) => n + (['th', 'st', 'nd', 'rd'][n % 100 > 10 && n % 100 < 14 ? 0 : n % 10] || 'th');
    // The form behind a Class 1 race. Before the runners are known it covers the likeliest six.
    function preview(m, r, field) {
        const { runners, met, links } = g.preview(r, field),
            old = g.pastWinners(m, r);
        const past = `<h3>Previous winners</h3>${
            old
                .slice(0, 5)
                .map((w) => {
                    const back = runners.some((h) => h.id === w.id);
                    return `<div class="line met past">${silk(w.owner, 28)}<div><b>${esc(w.name)}</b><div class="mute">Season ${w.season}, ${esc(w.owner)}${back ? (field ? '. Runs again today' : '. A contender again') : ''}</div></div></div>`;
                })
                .join('') ||
            `<p>${g.season > 1 ? 'No earlier winner is on record.' : 'This is the first season, so there are none yet.'}</p>`
        }`;
        if (runners.length < 2)
            return `<p>Not enough horses have earned the rating for this race yet. Look again after a few meetings.</p>${past}`;
        const when = (x) =>
                x.s === g.season ? '' : x.s === g.season - 1 ? ' last season' : ` in season ${x.s}`,
            place = (x) => `${esc(venue(x.m, x.s))}${when(x)}`,
            nm = (h) => `<b>${esc(h.name)}</b>`,
            list = field ? runners : runners.slice(0, 6),
            line = (x) =>
                `<p class="met"><span class="mute">${DIST[x.d]} ${x.c ? 'Class ' + x.c : 'international'}, ${place(x)}</span><br>${x.l.map((y) => `${nm(y.h)} ${y.fig === null ? 'fell' : ORD(y.pos)}`).join(', ')}</p>`,
            rest = met.slice(5);
        const wins = (h) => {
            const w = h.hist.filter((x) => x.pos === 1 && x.fig !== null && x.d === r.d).length;
            return w
                ? `${w} win${w > 1 ? 's' : ''} at ${DIST[r.d]}`
                : h.figs[r.d] === null
                  ? `New to ${DIST[r.d]}`
                  : `No wins at ${DIST[r.d]} lately`;
        };
        return `<h3>${field ? 'The runners, best form first' : 'The likeliest contenders'}</h3><div class="scroll"><table><thead><tr><th></th><th>Horse</th>${field ? '' : '<th class="r">Rating</th>'}<th class="r">Best at ${DIST[r.d]}</th>${field ? '' : '<th>Fitness</th>'}</tr></thead><tbody>${list
            .map(
                (h) =>
                    `<tr><td>${silk(h.owner, 30)}</td><td>${nm(h)}<div class="mute">${field ? `Form <span class="form">${form(h)}</span>` : esc(h.owner)}. ${wins(h)}${r.d >= HR.JUMPS && h.jumped ? '. ' + HR.jumping(h) : ''}</div></td>${field ? '' : `<td class="r">${h.or}</td>`}<td class="r"><b>${h.figs[r.d] ?? ''}</b></td>${field ? '' : `<td class="${condition(h).replace(' ', '-')}"><span class="cl">${condition(h)}</span></td>`}</tr>`,
            )
            .join('')}</tbody></table></div>${past}<h3>Where they have met</h3>${
            met.slice(0, 5).map(line).join('') || '<p>None of these have raced each other yet.</p>'
        }${rest.length ? `<details><summary>Show ${rest.length} more</summary>${rest.map(line).join('')}</details>` : ''}${
            links.length
                ? `<h3>Links between horses that have not met</h3>${links
                      .slice(0, 3)
                      .map(
                          (x) =>
                              `<p class="met">${nm(x.a)} beat ${esc(x.via.name)} at ${place(x.won)}, and ${esc(x.via.name)} beat ${nm(x.b)} at ${place(x.lost)}.</p>`,
                      )
                      .join('')}`
                : ''
        }`;
    }
    function lookAt(m, i) {
        const r = g.races(m)[i];
        $('dlgb').innerHTML =
            `<div class="line sp" style="flex-wrap:nowrap"><div><h2>${esc(r.name)}</h2><p class="mute">${esc(D.meetings[m])}, meeting ${m + 1}. ${cls(r.cls)}, ${DIST[r.d]} ${kind(r.d)}, ${gbp(r.prize)}</p></div><button class="alt" id="x">Close</button></div><div class="pre">${preview(m, r)}</div>`;
        $('dlg').showModal();
    }
    // The big races still to come, in small quiet tiles so that today's races stand out
    function ahead() {
        if (g.m > 14)
            return '<p>This is the last meeting of the season. Every horse is rested before the next one.</p>';
        const at = (m) => esc(D.meetings[m]),
            bigs = (m) => g.races(m).filter(big),
            next = bigs(g.m + 1),
            // with none at the next meeting, name the first meeting that has some
            later = [...Array(16).keys()]
                .filter((m) => m > g.m + 1 && bigs(m).length)
                .slice(0, next.length ? 2 : 1),
            say = later.map(
                (m) =>
                    `${bigs(m)
                        .map((x) => `${DIST[x.d]} Class ${x.cls}`)
                        .join(' and ')} at ${at(m)}`,
            );
        return `<h3>Next meeting: ${at(g.m + 1)}</h3>${
            next.length
                ? `<div class="next">${next.map((x) => `<span><b>${DIST[x.d]}</b>Class ${x.cls}, ${gbp(x.prize)}<br>${look(g.m + 1, x)}</span>`).join('')}</div>`
                : '<p>No Class 1 or 2 races.</p>'
        }${say.length ? `<p>${next.length ? 'After that' : 'The next big races'}: ${say.join(', ')}.</p>` : ''}`;
    }
    /* ---------- champions, and the end of the season ---------- */
    const times = (n) => ['', 'once', 'twice'][n] || n + ' times';
    // what makes a winner of a Class 1 race worth remembering. `won` is the race's winners, latest first
    const story = (won) => {
        const [w] = won,
            n = won.filter((x) => x.id === w.id).length;
        let run = 1;
        while (won[run]?.id === w.id && won[run].season === w.season - run) run++;
        if (run > 1) return `${ORD(run)} year running`;
        if (n > 1) return `Has now won it ${times(n)}`;
        return won[1]?.owner === w.owner && won[1].season === w.season - 1 ? 'Same stable as last year' : '';
    };
    const holder = (r) => {
        if (r.cls !== 1) return '';
        const w = g.classics()[r.d].won.find((x) => x.season < g.season);
        return w
            ? `<br>Holder: ${hs(w.id) ? `<button class="nm" data-h="${w.id}">${esc(w.name)}</button>` : esc(w.name) + ', retired'}`
            : '';
    };
    // past glories, shown on the racecard of the same race or any big race
    const fameTag = (h, r) => {
        const last = (r.cls ? (r.cls === 1 ? g.classics()[r.d].won : []) : g.pastWinners(16, r)).find(
                (x) => x.season < g.season,
            ),
            l = [
                last?.id === h.id && `Won this race in season ${last.season}`,
                h.big && big(r) && `${h.big} Class 1 win${h.big > 1 ? 's' : ''}`,
                h.abroad && big(r) && `${h.abroad} international win${h.abroad > 1 ? 's' : ''}`,
            ].filter(Boolean);
        return l.length ? `<div class="fame">${l.join(', ')}</div>` : '';
    };
    const name = (w) =>
        hs(w.id) ? `<button class="nm" data-h="${w.id}">${esc(w.name)}</button>` : `<b>${esc(w.name)}</b>`;
    // Every international winner, and what each stable has won abroad
    function honours() {
        if (!g.honours.length) return '';
        const tally = g.players
            .map((p) => ({
                p,
                wins: p.past.reduce((a, x) => a + (x.abroad?.wins || 0), 0),
                prize: p.past.reduce((a, x) => a + (x.abroad?.prize || 0), 0),
            }))
            .sort((a, b) => b.wins - a.wins || b.prize - a.prize);
        return `<h2 style="margin:32px 0 4px">International winners</h2><p class="mute">Prize money won abroad goes to the bank and to the horse, but does not count towards the title.</p><div class="scroll"><table><thead><tr><th></th><th>Stable</th><th class="r">Wins abroad</th><th class="r">Prize money abroad</th></tr></thead><tbody>${tally.map((x) => `<tr><td style="width:44px">${silk(x.p.name, 32)}</td><td>${stable(x.p)}</td><td class="r">${x.wins}</td><td class="r"><b>${gbp(x.prize)}</b></td></tr>`).join('')}</tbody></table></div>${[
            ...g.honours,
        ]
            .reverse()
            .map(
                (x, i) =>
                    `<details class="early" ${i ? '' : 'open'}><summary>Season ${x.season}: ${esc(abroad(x.season).city)} <small>${x.wins.filter((w) => w?.home).length || 'No'} home win${x.wins.filter((w) => w?.home).length === 1 ? '' : 's'}</small></summary>${foreign(x.wins)}</details>`,
            )
            .join('')}`;
    }
    const foreign = (wins) =>
        `<div class="list">${wins
            .map((w, d) =>
                w
                    ? `<div class="line ${w.home ? 'homewin' : ''}" style="padding:8px 0;flex-wrap:nowrap">${silk(w.owner, 34)}<div>${name(w)}<div class="mute">${esc(w.race)}, ${DIST[d]}. ${esc(w.owner)}${w.home ? '' : ', ' + esc(by(w.owner).country)}</div></div></div>`
                    : '',
            )
            .join('')}</div>`;
    function awards() {
        const past = (f) =>
                g.players.map((p) => ({ n: p.name, s: p.past.at(-1) })).sort((a, b) => f(b.s) - f(a.s))[0],
            champ = past((s) => net(0, s)),
            punter = past((s) => s.back - s.staked),
            best = g.tour.best,
            titles = g.players[0].past.filter((_, i) => {
                const l = g.players.map((p) => net(0, p.past[i]));
                return Math.max(...l) === net(0, by(champ.n).past[i]);
            }).length;
        const stars = g.horses
            .filter((h) => h.seasonMoney)
            .sort((a, b) => b.seasonMoney - a.seasonMoney)
            .slice(0, 5);
        const host = abroad();
        return `<div class="w play"><div class="win">${silk(champ.n, 110)}<div><p class="mute">Season ${g.season} champion</p><h1>${esc(champ.n)}</h1><p>${gbp(net(0, champ.s))} profit from ${champ.s.wins} wins${titles > 1 ? `. Champion ${times(titles)}` : ''}</p></div></div>
 <div class="line sp" style="margin-top:20px"><div><h2>Next: the ${esc(host.meeting)}</h2><p>The first three in each Class 1 race go to ${esc(host.city)}, ${esc(host.country)}.</p></div><button class="go" data-go="trip">See who is going</button></div>
 <div class="prizes"><div>${silk(best.owner, 54)}<div><p class="mute">Horse of the year</p><h3>${name(best)}</h3><p>${best.wins} win${best.wins === 1 ? '' : 's'}, ${gbp(best.money)}</p></div></div><div>${silk(punter.n, 54)}<div><p class="mute">Top punter</p><h3>${esc(punter.n)}</h3><p>${gbp(won(punter.s))} from betting</p></div></div></div>
 <h2 style="margin-top:28px">Class 1 winners</h2><div class="classics">${g
     .classics()
     .map(({ d, r, won: l }) => {
         const now = l[0]?.season === g.season ? l[0] : null,
             old = l.filter((x) => x.season < g.season),
             tale = now ? story(l) : '',
             next = g.placed(d).slice(1, 3);
         return `<div><p class="mute">${esc(r.name)}, ${DIST[d]}</p>${now ? `<div class="line" style="flex-wrap:nowrap">${silk(now.owner, 44)}<div><h3>${name(now)}</h3><p>${esc(now.owner)}</p>${tale ? `<p class="fame">${tale}</p>` : ''}</div></div><p class="mute">${next.map((x) => `${ORD(x.pos)} ${esc(x.h.name)}`).join(', ')}</p>` : '<p>Not run this season.</p>'}${
             old.length
                 ? `<p class="mute">Earlier winners: ${old
                       .slice(0, 4)
                       .map((x) => `${esc(x.name)} (season ${x.season})`)
                       .join(', ')}</p>`
                 : ''
         }</div>`;
     })
     .join('')}</div>
 <h2 style="margin-top:28px">Stars of the season</h2><div class="list">${stars
     .map((h) => {
         const c = h.hist.filter((x) => x.s === g.season && x.c === 1 && x.pos === 1).length;
         return `<div class="h">${silk(h.owner, 34)}<div><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">${esc(h.owner)}, age ${h.age}, form <span class="form">${form(h)}</span></div></div><div class="yr"><b>${h.seasonWins} win${h.seasonWins === 1 ? '' : 's'}</b><div class="mute">${c ? `${c} in Class 1` : 'this season'}</div></div>${trip(h)}<div class="or r"><b>${h.or}</b><div class="mute">rating</div></div><div class="act r"><b>${gbp(h.seasonMoney)}</b><div class="mute">${h.age > 9 ? 'retiring' : 'this season'}</div></div></div>`;
     })
     .join('')}</div></div>`;
    }
    function tripPage() {
        const host = abroad(),
            { races, twice } = g.travellers(),
            pick = [...twice].filter(([h]) => human(h.owner)),
            at = (h) => races.findIndex((l) => l.includes(h)),
            ours = races.flat().filter((h) => human(h.owner)).length,
            last = g.honours.find((x) => x.season === g.season - HRWorld.HOSTS.length);
        return `<div class="hero"><canvas id="hero"></canvas><div class="w"><h1>${esc(host.city)}: ${esc(host.meeting)}</h1><p>${esc(host.country[0].toUpperCase() + host.country.slice(1))}, after season ${g.season}. Going: ${going()}</p></div></div><div class="w play"><div class="line sp headed"><div><h2>${ours ? `${ours} of ${people().length > 1 ? "the players'" : 'your'} horses ${ours === 1 ? 'is' : 'are'} going` : 'None of your horses qualified this year'}</h2><p>Eight races worth ${gbp(g.races()[0].prize)} each, against the best from four countries. Every horse is at its peak after the winter break. Prizes go to your bank and your horse, not the title.</p></div><button class="go" id="depart">Go to the races</button></div>${
            pick.length
                ? `<div class="slip" style="position:static;margin-top:16px"><h3>Choose a race</h3><p>These finished in the first three twice, and can only run once. The next horse home takes the other place.</p>${pick.map(([h, l]) => `<div class="line" style="margin-top:10px">${silk(h.owner, 30)}<button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="who" style="margin:0">${l.map((d) => `<button data-trip="${h.id}-${d}" aria-pressed="${at(h) === d}">${DIST[d]} ${kind(d)}${h.figs[d] ? `, best ${h.figs[d]}` : ''}</button>`).join('')}</div></div>`).join('')}</div>`
                : ''
        }<div class="list" style="margin-top:18px">${g
            .races()
            .map(
                (r) =>
                    `<div class="race"><b>${TIME[r.i]}</b><div><b>${esc(r.name)}</b><div class="mute">${DIST[r.d]} ${kind(r.d)}${last?.wins[r.d] ? `. Last winner here: ${esc(last.wins[r.d].name)}` : ''}</div>${races[r.i].map((h) => `<div class="line" style="gap:8px;margin-top:4px">${silk(h.owner, 24)}<button class="nm" data-h="${h.id}">${esc(h.name)}</button>${human(h.owner) ? `<b class="won">${people().length > 1 ? esc(h.owner) : 'Yours'}</b>` : ''}</div>`).join('') || '<div>No home runners</div>'}</div><b class="d r">${DIST[r.d]}</b><b class="r">${g.world.filter((h) => h.best === r.d).length} rivals</b></div>`,
            )
            .join('')}</div></div>`;
    }
    function abroadPage() {
        const x = g.honours.at(-1),
            n = x.wins.filter((w) => w?.home).length,
            l = g.players.map((p) => ({ p, a: p.past.at(-1).abroad })).sort((a, b) => b.a.prize - a.a.prize);
        return `<div class="w play"><div class="line sp"><div><p class="mute">${esc(abroad().meeting)}, ${esc(abroad().city)}</p><h1>${n ? `${n} home win${n > 1 ? 's' : ''} abroad` : 'No home wins abroad this year'}</h1></div><button class="go" data-go="retire">Next: retirements</button></div><div class="two" style="margin-top:18px"><section><h2>Winners</h2>${foreign(x.wins)}</section><section><h2>Won by each stable</h2><table><tbody>${l.map(({ p, a }) => `<tr><td style="width:44px">${silk(p.name, 32)}</td><td>${stable(p)}</td><td class="r">${a.wins} win${a.wins === 1 ? '' : 's'}</td><td class="r"><b>${gbp(a.prize)}</b></td></tr>`).join('')}</tbody></table></section></div></div>`;
    }
    function retirePage() {
        const p = people()[ui.turn],
            gone = ui.leave?.[p.name],
            old = g.horses.filter((h) => h.owner === p.name && h.age > 9);
        return `<div class="w play"><div class="line sp headed"><div><h1>Retire a horse?</h1><p>You can let one horse of 8 or 9 go and get an unraced 3-year-old in its place. It is up to you: to keep them all, just carry on. Horses lose some of their speed at 9, and more at 10.</p></div><button class="go" id="renew">${Object.values(ui.leave || {}).some(Boolean) ? 'Retire and carry on' : 'Keep them all'}</button></div>${who('data-rwho', ui.turn)}<div class="list">${
            g
                .canRetire(p)
                .sort((a, b) => a.or - b.or)
                .map(
                    (h) =>
                        `<div class="h ${gone === h.id ? 'in' : ''}">${silk(h.owner, 34)}<div><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">Age ${h.age}, ${h.wins} win${h.wins === 1 ? '' : 's'} from ${h.runs}, ${gbp(h.money)}</div></div><div class="yr"><b>${h.seasonWins} win${h.seasonWins === 1 ? '' : 's'}</b><div class="mute">${gbp(h.seasonMoney)} this season</div></div>${trip(h)}<div class="or r"><b>${h.or}</b><div class="mute">rating</div></div><div class="act"><button class="${gone === h.id ? 'go' : 'alt'}" style="width:100%;padding:8px" data-leave="${h.id}" aria-pressed="${gone === h.id}">${gone === h.id ? 'Retiring' : 'Retire'}</button></div></div>`,
                )
                .join('') || '<p style="padding:12px 0">You have no horses of 8 or 9.</p>'
        }</div>${old.length ? `<p class="mute" style="margin-top:14px">Retiring anyway at 10: ${old.map((h) => esc(h.name)).join(', ')}.</p>` : ''}</div>`;
    }
    // ways to order a stable, each starting from the end people look for first
    const SORTS = {
        rating: ['Rating', (a, b) => b.or - a.or],
        money: ['Winnings', (a, b) => b.money - a.money],
        age: ['Age', (a, b) => a.age - b.age],
        name: ['Name', (a, b) => a.name.localeCompare(b.name)],
    };
    const V = {
        awards,
        trip: tripPage,
        abroad: abroadPage,
        retire: retirePage,
        meeting() {
            const l = g.horses.filter((h) => h.owner === me().name),
                c = (k) => l.filter((h) => k.includes(condition(h))).length;
            return `<div class="hero"><canvas id="hero"></canvas><div class="w"><h1>${esc(venue(g.m))}</h1><p>Season ${g.season}, meeting ${g.m + 1} of 16. Going: ${going()}</p></div></div><div class="w play two"><section><div class="line sp"><h2>Today's races</h2><button class="go" data-go="entries">Choose runners</button></div><div class="list">${g
                .races()
                .map(
                    (r) =>
                        `<div class="race ${big(r) ? 'bigrace' : ''}"><b>${TIME[r.i]}</b><div><b>${esc(r.name)}</b><div class="mute">${cls(r.cls)}, ${DIST[r.d]} ${kind(r.d)}${r.young ? ', 3 and 4-year-olds' : ''}${big(r) ? `. ${look(g.m, r)}` : ''}</div></div><b class="d r">${DIST[r.d]}</b><b class="r">${gbp(r.prize)}</b></div>`,
                )
                .join(
                    '',
                )}</div>${early()}${road()}</section><section><h2>Standings</h2><div style="margin-top:8px">${standings()}</div><h2 style="margin-top:28px">${people().length > 1 ? esc(me().name) : 'Your horses'}</h2><div class="stat"><span><b class="Peak">${c(['Peak'])}</b>at their peak</span><span><b class="Building">${c(['Building', 'Rusty'])}</b>building fitness</span><span><b class="Off-peak">${c(['Off peak'])}</b>off their peak</span><span><b class="Tired">${c(['Tired', 'Overraced'])}</b>need a rest</span></div></section></div>`;
        },
        entries() {
            const soon =
                g.m < 15
                    ? g
                          .races(g.m + 1)
                          .filter(big)
                          .map((x) => x.d)
                    : [];
            const rs = g.races(),
                r = rs[ui.sel],
                E = mine(),
                inR = (n) => E.findIndex((l) => l.includes(n)),
                n = E.flat().length,
                fee = feeOf(E),
                all = people(),
                nxt = all[ui.turn + 1];
            const l = g.horses
                .filter((h) => h.owner === me().name)
                .sort((a, b) => running(a, r, inR(a.id)) - running(b, r, inR(b.id)));
            return `<div class="w play"><div class="line sp"><div><p class="mute">Season ${g.season}, meeting ${g.m + 1} of 16. Going: ${going()}</p><h1>${esc(venue(g.m))}: ${all.length > 1 ? esc(me().name) + ' to choose' : 'choose your runners'}</h1><p class="mute">Up to three in each race. A horse can run once at each meeting.</p></div><div class="line"><button class="alt" id="auto">Suggest runners</button><button class="alt" id="clear">Clear</button>${ui.turn ? '<button class="alt" id="prev">Back</button>' : ''}<button class="go" id="declare">${nxt ? 'Next: ' + esc(nxt.name) : 'Go racing'}</button></div></div>
 <div class="tabs">${rs.map((x) => `<button data-sel="${x.i}" class="${big(x) ? 'bigrace' : ''}" aria-pressed="${x.i === ui.sel}"><b>${TIME[x.i]} ${DIST[x.d]}</b>${cls(x.cls)}${big(x) ? '' : ','} ${gbp(x.prize)}${x.young ? '<br>Ages 3 and 4' : ''}<span class="pips">${[0, 1, 2].map((k) => `<i class="${E[x.i][k] ? 'on' : ''}"></i>`).join('')}</span></button>`).join('')}</div>
 <section class="ahead">${ahead()}</section>
 <div class="line sp ${big(r) ? 'bighead' : ''}"><div><h2>${esc(r.name)}</h2>${big(r) ? `<p>${cls(r.cls)} ${DIST[r.d]} ${kind(r.d)}, ${gbp(r.prize)}. ${look(g.m, r)}</p>` : ''}</div><span>${n} runner${n === 1 ? '' : 's'}, entry fees ${gbp(fee)}</span></div><p class="mute">${r.young ? 'For 3 and 4-year-olds only.' : r.cls === 4 ? `For horses rated ${HR.CLASS_MAX[4]} or lower.` : r.cls === 3 ? 'Open to every horse.' : `For horses rated ${HR.CLASS_MIN[r.cls]} or higher, or that have run to ${HR.CLASS_MIN[r.cls]} at ${DIST[r.d]} this season or last, or won a Class ${r.cls + 1} or ${r.cls + 2} race at ${DIST[r.d]} this season.`} ${big(r) ? 'Listed by rating and form at this distance.' : 'Listed with horses ready to run first.'} Dark green marks a horse's best distances so far.${soon.length ? ' A gold line under a distance marks a big race at the next meeting.' : ''}</p>${g.early
     .filter((b) => b.m === g.m && b.race === r.i)
     .map((b) => `<p><b>${esc(b.player)}:</b> ${bet({ ...b, kind: 'early' })}.</p>`)
     .join('')}<p class="msg" id="msg" role="status"></p>
 <div class="list" style="margin-top:0">${l
     .map((h) => {
         const at = inR(h.id),
             ok = g.eligible(h, r);
         return `<div class="h ${at === ui.sel ? 'in' : ''} ${ok ? '' : 'no'}">${silk(h.owner, 34)}<div><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">Age ${h.age}, form <span class="form">${form(h)}</span></div>${leaps(h, r.d)}</div>${cond(h)}${trip(h, r.d, soon)}<div class="or r"><b>${h.or}</b><div class="mute">rating</div></div><div class="act">${ok || at >= 0 ? `<button class="${at === ui.sel ? 'go' : 'alt'}" style="width:100%;padding:8px" data-e="${h.id}">${at < 0 ? 'Enter' : at === ui.sel ? 'Entered' : 'In ' + TIME[at]}</button>` : `<span class="mute">${r.young && h.age > 4 ? 'Too old' : h.or ? `Rated too ${r.cls === 4 ? 'high' : 'low'}` : 'Must race first'}</span>`}</div></div>`;
     })
     .join('')}</div></div>`;
        },
        race() {
            const r = g.races()[ui.race],
                f = ui.field[ui.race].map(hs),
                i = f.map((h, k) => k).sort((a, b) => ratio(ui.mk.odds[a]) - ratio(ui.mk.odds[b]));
            const shut = ui.at >= ui.queue.length;
            return `<div class="w play"><div class="line sp"><div><p class="mute">Race ${ui.race + 1} of ${ui.field.length}, ${esc(venue(g.m))}</p><h1>${TIME[ui.race]} ${esc(r.name)}</h1><p>${cls(r.cls)}, ${DIST[r.d]} ${kind(r.d)}, ${going()}. ${gbp(r.prize)} in prizes, ${gbp(r.prize * SPLIT[0])} to the winner.</p>${big(r) ? '<p class="jump"><a href="#preview">See the big race preview</a></p>' : ''}</div><button class="go" data-go="run">Start the race</button></div>
 <div class="two" style="margin-top:14px"><div class="list">${i
     .map((k) => {
         const h = f[k];
         return `<div class="runner"><span class="cloth">${k + 1}</span>${silk(h.owner, 36)}<div><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">${human(h.owner) ? '<b>' + esc(h.owner) + '</b>' : esc(h.owner)}, age ${h.age}, ${h.or ? 'rated ' + h.or : 'not rated yet'}, form <span class="form">${form(h)}</span></div>${leaps(h, r.d)}${fameTag(h, r)}</div>${cond(h)}<button class="odds" data-pick="${k}" aria-pressed="${k === ui.pick || k === ui.pick2}" ${shut ? 'disabled' : ''}>${price(ui.mk.odds[k])}${move(k)}</button></div>`;
     })
     .join('')}</div>
 <div>${slip(r, f)}${big(r) ? `<section class="pre beside" id="preview"><h2>Big race preview</h2>${preview(g.m, r, f)}</section>` : ''}</div></div></div>`;
        },
        run() {
            return `<div class="track"><canvas id="track"></canvas><div class="call" id="call"></div><div class="news" id="news" role="status"></div><i class="pr" id="pr"></i></div><div class="w play line sp"><div><h2>${TIME[ui.race]} ${esc(g.races()[ui.race].name)}</h2><p class="mute" id="togo" role="status"></p></div><button class="alt" id="skip">Skip to result</button></div><div class="w">${allBets(ui.settled)}</div>`;
        },
        result() {
            const R = ui.res,
                w = R[0],
                r = g.races()[ui.race],
                ours = ui.settled.filter((b) => human(b.player));
            return `<div class="w play"><div class="win">${silk(w.owner, 110)}<div><p class="mute">Winner, ${esc(r.name)}</p><h1>${esc(w.n)}</h1><p>${esc(w.owner)}, ${price(w.o)}, wins ${gbp(w.z)}</p></div></div><div class="line sp" style="margin:18px 0 6px"><div>${ours.length ? ours.map((b) => `<p>${people().length > 1 ? esc(b.player) + ': ' : ''}${bet(b)}. <b>${outcome(b)}.</b></p>`).join('') : `<p>${people().length > 1 ? 'No player' : 'You'} had ${people().length > 1 ? 'a' : 'no'} bet on this race.</p>`}${R.filter(
                (x) => x.fell,
            )
                .map((x) => `<p class="fell"><b>${esc(x.n)}</b> fell at fence ${x.at}.</p>`)
                .join(
                    '',
                )}</div><button class="go" id="next">${nextRace(ui.race + 1) < ui.field.length ? 'Next race' : 'Finish the meeting'}</button></div><div class="scroll"><table><thead><tr><th></th><th></th><th>Horse</th><th class="r">Behind</th><th class="r">Odds</th><th class="r">Rating earned</th><th class="r">Prize</th></tr></thead><tbody>${R.map((x, i) => `<tr><td><b>${x.fell ? 'F' : i + 1}</b></td><td>${silk(x.owner, 30)}</td><td><button class="nm" data-h="${x.id}">${esc(x.n)}</button><div class="mute">${esc(x.owner)}${x.note ? ', ' + x.note.toLowerCase() : ''}</div></td><td class="r">${i ? x.by : ''}</td><td class="r">${price(x.o)}</td><td class="r">${x.fig ?? ''}</td><td class="r"><b>${x.z ? gbp(x.z) : ''}</b></td></tr>`).join('')}</tbody></table></div><div style="margin-top:26px">${allBets(ui.settled, true)}</div></div>`;
        },
        stable() {
            // people first, then the computer stables. Only what racing has shown is on this page
            const all = [...people(), ...g.players.filter((p) => !p.human)],
                p = by(ui.own) || me(),
                yours = p.human && people().length < 2,
                [style, about] = HR.profile(p),
                [key, back] = ui.sort || ['rating', false];
            return `<div class="w play"><h1>${yours ? 'Your stable' : esc(p.name)}</h1>${all.length < 2 ? '' : `<div class="who">${all.map((x) => `<button data-own="${esc(x.name)}" aria-pressed="${x === p}">${silk(x.name, 28)}${esc(x.name)}</button>`).join('')}</div>`}${p.human ? '' : `<p><b>${style} stable.</b> ${about}</p><p><b>Betting.</b> ${HR.betting(p)}</p>`}<div class="stat"><span><b>${acc(p).wins}</b>wins this season</span><span><b>${gbp(net(p))}</b>season profit</span><span><b>${g.horses.filter((h) => h.owner === p.name).reduce((a, h) => a + h.big, 0)}</b>Class 1 wins by these horses</span></div><p class="mute">Numbers are the best rating a horse has earned at each distance. Dark green marks where it does its best work.</p><div class="who sorts" role="group" aria-label="Sort horses"><span>Sort by</span>${Object.entries(
                SORTS,
            )
                .map(
                    ([k, [t]]) =>
                        `<button data-sort="${k}" aria-pressed="${k === key}">${t}${k === key ? `<span aria-hidden="true">${(k === 'age' || k === 'name') !== back ? '&#9650;' : '&#9660;'}</span>` : ''}</button>`,
                )
                .join('')}</div><div class="list">${g.horses
                .filter((h) => h.owner === p.name)
                .sort((a, b) => (back ? SORTS[key][1](b, a) : SORTS[key][1](a, b)) || b.or - a.or)
                .map(
                    (h) =>
                        `<div class="h">${silk(h.owner, 34)}<div><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">Age ${h.age},<span class="rated"> rated ${h.or},</span> form <span class="form">${form(h)}</span></div></div>${cond(h)}${trip(h)}<div class="or r"><b>${h.or}</b><div class="mute">rating</div></div><div class="act r"><b>${gbp(h.money)}</b><div class="mute">${h.wins} win${h.wins === 1 ? '' : 's'}</div></div></div>`,
                )
                .join('')}</div></div>`;
        },
        table() {
            const past = g.players[0].past;
            return `<div class="w play"><h1>Season ${g.season} standings</h1><p class="mute">The title goes to the biggest profit in the season, so every season starts level.</p><div class="scroll" style="margin-top:14px"><table><thead><tr><th></th><th>Stable</th><th class="r">Wins</th><th class="r">Prizes</th><th class="r">Entry fees</th><th class="r">Betting</th><th class="r">Season profit</th><th class="r">Bank</th></tr></thead><tbody>${[
                ...g.players,
            ]
                .sort((a, b) => net(b) - net(a))
                .map(
                    (p) =>
                        `<tr><td>${silk(p.name, 34)}</td><td>${stable(p)}</td><td class="r">${acc(p).wins}</td><td class="r">${gbp(acc(p).prize)}</td><td class="r">${gbp(-acc(p).fees)}</td><td class="r">${gbp(acc(p).back - acc(p).staked)}</td><td class="r"><b>${gbp(net(p))}</b></td><td class="r">${gbp(p.balance)}</td></tr>`,
                )
                .join(
                    '',
                )}</tbody></table></div><h2 style="margin:32px 0 4px">Betting this season</h2><p class="mute">The season's best betting profit makes the top punter.</p>${punters()}${honours()}<h2 style="margin:32px 0 10px">Past champions</h2>${
                past
                    .map((x, i) => {
                        const l = g.players
                            .map((p) => ({ n: p.name, ...p.past[i] }))
                            .sort((a, b) => net(0, b) - net(0, a))[0];
                        return `<div class="line" style="padding:8px 0">${silk(l.n, 44)}<div><b>Season ${l.season}: ${esc(l.n)}</b><div class="mute">${l.wins} win${l.wins === 1 ? '' : 's'}, ${gbp(net(0, l))} profit${topPunter(i)}</div></div></div>`;
                    })
                    .join('') || '<p>The first season is still being run.</p>'
            }</div>`;
        },
        fame() {
            const a = [...g.horses, ...g.retired].sort((x, y) => y.money - x.money).slice(0, 15);
            return `<div class="w play"><h1>Hall of fame</h1><p class="mute">Every horse that has ever raced in this game, by career prize money, with what it won abroad.</p><div class="scroll" style="margin-top:14px"><table><thead><tr><th></th><th></th><th>Horse</th><th class="r">Runs</th><th class="r">Wins</th><th class="r">Class 1 wins</th><th class="r">Wins abroad</th><th class="r">Prize money</th><th>Status</th></tr></thead><tbody>${a.map((h, i) => `<tr><td><b>${i + 1}</b></td><td>${silk(h.owner, 32)}</td><td><button class="nm" data-h="${h.id}">${esc(h.name)}</button><div class="mute">${esc(h.owner)}</div></td><td class="r">${h.runs}</td><td class="r">${h.wins}</td><td class="r">${h.big}</td><td class="r">${h.abroad || ''}</td><td class="r"><b>${gbp(h.money)}</b></td><td>${g.horses.includes(h) ? 'Racing' : 'Retired'}</td></tr>`).join('')}</tbody></table></div></div>`;
        },
        end() {
            const e = ui.end;
            // a game saved before there were awards still shows its champion here
            return `<div class="w play">${e.champ ? `<div class="win">${silk(e.champ, 110)}<div><p class="mute">Season ${g.season - 1} champion</p><h1>${esc(e.champ)}</h1><p>${gbp(e.net)} profit from ${e.wins} wins${topPunter(g.players[0].past.length - 1)}</p></div></div>` : `<h1>Ready for season ${g.season}</h1>`}<div class="two" style="margin-top:24px"><section><h2>Retired</h2>${e.out.map((h) => `<p style="padding:8px 0"><b>${esc(h.name)}</b><br><span class="mute">${people().length > 1 ? esc(h.owner) + ', ' : ''}${h.runs} runs, ${h.wins} win${h.wins === 1 ? '' : 's'}, ${gbp(h.money)}</span></p>`).join('') || '<p>No retirements this year.</p>'}</section><section><h2>New three-year-olds</h2>${e.inn.map((id) => `<p style="padding:8px 0"><button class="nm" data-h="${id}">${esc(hs(id).name)}</button>${people().length > 1 ? `<br><span class="mute">${esc(hs(id).owner)}</span>` : ''}</p>`).join('') || '<p>None this year.</p>'}</section></div><button class="go" data-go="meeting" style="margin-top:22px">Start season ${g.season}</button></div>`;
        },
    };
    /* ---------- play ---------- */
    function clearSlip() {
        ui.pick = ui.pick2 = null;
        ui.kind = 'win';
        ui.legs = {}; // a multiple's horses in later races: race to runner
        ui.more = false;
        ui.mr = null;
    }
    function setup() {
        ui.mk = ui.mks[ui.race];
        ui.bets = [];
        clearSlip();
        // everyone bets in a random order, seeing the odds as they stand when their turn comes
        ui.queue = g.R.shuffle(g.players.map((p) => p.name));
        ui.at = 0;
        ui.res = null;
        ui.settled = [];
        betting();
    }
    function addBet(b) {
        ui.bets.push(b);
        const rs = g.races();
        // a forecast says less about a horse than a win bet, and a multiple counts in each of its races
        g.take(ui.mk, rs[ui.race], b.k, b.kind === 'forecast' ? b.stake / 2 : b.stake);
        for (const x of b.legs?.slice(1) || []) g.take(ui.mks[x.race], rs[x.race], x.k, b.stake);
    }
    // The computer stables bet until it is a player's turn, or to the end once the race is started
    function betting(toEnd) {
        const r = g.races()[ui.race],
            f = ui.field[ui.race].map(hs);
        for (; ui.at < ui.queue.length; ui.at++) {
            const p = by(ui.queue[ui.at]);
            if (p.human) {
                if (toEnd) continue;
                ui.better = people().indexOf(p);
                return;
            }
            const b = g.aiBet(p, r, f, ui.mk);
            if (b) addBet(b);
        }
        ui.better = 0;
    }
    // A race needs two runners. Only a game with no computer stables can fall short.
    const nextRace = (i) => {
        while (i < ui.field.length && ui.field[i].length < 2) i++;
        return i;
    };
    function startRace(i) {
        ui.race = nextRace(i);
        if (ui.race >= ui.field.length) return finishMeeting();
        setup();
        go('race');
    }
    function declare() {
        if (ui.turn < people().length - 1) {
            ui.turn++;
            ui.sel = 0;
            return go('entries');
        }
        const e = g.collect((p) => (p.human ? (ui.ent[p.name] || EMPTY()).map((l) => l.map(hs)) : null));
        open(e);
    }
    // the runners are known: open the betting and go to the first race
    function open(fields) {
        ui.field = fields.map((l) => g.R.shuffle(l.map((h) => h.id)));
        ui.turn = 0;
        // every race opens for betting, so that a multiple can take in the later ones
        ui.mks = ui.field.map((l, i) => (l.length > 1 ? g.market(l.map(hs), g.races()[i]) : null));
        ui.live = []; // multiples that are still going
        startRace(0);
    }
    const gap = (d) => {
        const l = d * 0.42;
        return l < 0.15
            ? 'nose'
            : l < 0.35
              ? 'head'
              : l < 0.8
                ? 'half a length'
                : Math.round(l * 2) / 2 + (l < 1.25 ? ' length' : ' lengths');
    };
    // The result is worked out before the race is shown
    function settle() {
        const r = g.races()[ui.race],
            f = ui.field[ui.race].map(hs),
            bets = [...ui.bets, ...ui.live.filter((b) => b.legs.some((x) => x.race === r.i))];
        const res = g.settle(r, f, ui.mk.odds, bets);
        ui.res = res.map((x, i) => ({
            id: x.h.id,
            n: x.h.name,
            owner: x.h.owner,
            v: x.v,
            at: x.at,
            fell: x.fell,
            k: f.indexOf(x.h),
            o: ui.mk.odds[f.indexOf(x.h)],
            note: x.note,
            z: x.fell ? 0 : Math.round(r.prize * (SPLIT[i] || 0)),
            fig: x.h.hist.at(-1).fig,
            by: x.fell ? '' : i ? gap(res[0].v - x.v) : '',
        }));
        ui.live = [...new Set([...ui.live, ...bets])].filter((b) => b.live);
        ui.settled = JSON.parse(JSON.stringify(bets));
    }
    let raf = 0;
    function run() {
        const R = ui.res,
            cv = $('track'),
            r = g.races()[ui.race],
            T = matchMedia('(prefers-reduced-motion:reduce)').matches ? 0 : 12 + r.d * 0.9;
        cancelAnimationFrame(raf);
        if (!T) return go('result');
        let [c, W, H] = fit(cv);
        const n = R.length,
            L = W * 5.5 + FUR[r.d] * 90,
            s = Math.min(1.15, H / 330, W / 620),
            // where the fences are, as distances along the course. None on the flat
            jumps = Array.from(
                { length: HR.FENCES[r.d - HR.JUMPS] || 0 },
                (_, i, k = HR.FENCES[r.d - HR.JUMPS]) => L * (0.1 + (0.8 * i) / (k - 1)),
            );
        const run = R.map((x, i) => ({
            ...x,
            gap: Math.max(0, Math.min(W * 0.85, (R[0].v - x.v) * 7 * s)),
            end: x.fell ? jumps[x.at - 1] + 115 * s : Infinity, // a horse that falls gets no further
            e: Math.sin(i * 12.9 + ui.race) * W * 0.16,
            p: i * 1.3,
            q: Math.cos(i * 7.3 + g.m) * W * 0.05,
        }));
        const lane = [...run].sort((a, b) => a.k - b.k);
        let t0;
        const done = () => {
            cancelAnimationFrame(raf);
            if (ui.v === 'run') go('result');
        };
        $('skip').onclick = done;
        const f = (t) => {
            t0 ??= t;
            const u = (t - t0) / 1000 / T;
            if (!$('track')) return;
            if (u > 1.16) return done();
            const k = Math.min(1, u),
                fade = 1 - Math.pow(k, 3);
            const go = (x) =>
                L * u -
                x.gap * Math.pow(Math.min(1.1, u), 2.5) +
                (x.e * Math.sin(Math.PI * Math.min(1, k * 1.05 + 0.05)) + x.q * Math.sin(u * 16 + x.p)) *
                    fade;
            const X = (x) => Math.min(go(x), x.end);
            const lead = Math.max(...run.map((x) => go(x) - (x.fell ? W : 0))),
                cam = Math.min(lead - W * 0.66, L - W * 0.72),
                hz = scene(c, W, H, cam + 900, L - cam),
                top = hz + H * 0.1,
                gapY = Math.min(H * 0.055, (H * 0.4) / n);
            const size = (i) => s * (0.62 + (0.3 * i) / n),
                ground = (i) => top + i * gapY + 43 * size(i),
                edge = (i) => (i ? (ground(i - 1) + ground(i)) / 2 : ground(0) - gapY * 0.6),
                front = ground(n - 1) + gapY * 0.8,
                near = jumps.map((x) => x - cam).filter((x) => x > -W * 0.4 && x < W * 1.4),
                fx = (f, y) => across(f, y, hz, H),
                tall = (i) => size(i) * 28;
            for (const q of near) wing(c, fx(q, edge(0)), edge(0), tall(0));
            lane.forEach((x, i) => {
                const y = edge(i),
                    y2 = i < n - 1 ? edge(i + 1) : front;
                for (const q of near) fence(c, fx(q, y), y, fx(q, y2), y2, tall(i), i === n - 1);
                const z = size(i),
                    // the fences and the finish slant, so each lane is shifted to meet them on time
                    hx = X(x) - cam - 60 * s + fx(0, ground(i));
                let lift = 0,
                    tilt = 0;
                jumps.forEach((q, k) => {
                    const o = (X(x) - 60 * s - q) / (120 * z);
                    if (Math.abs(o) >= 1) return;
                    const bad = x.at === k + 1;
                    lift = (bad ? 34 : 52) * (1 - o * o);
                    tilt = (bad && o > 0 ? 0.7 : 0.34) * o;
                });
                // A fall: the horse pitches forward and slides to a stop, and its jockey rolls on ahead
                const since = Math.max(0, go(x) - x.end) / (300 * s),
                    slide = 1 - (1 - Math.min(1, since)) ** 2,
                    down = Math.min(1, since * 2.2);
                if (since) {
                    lift *= 1 - down;
                    tilt = since < 0.45 ? 0.35 + since : Math.max(0.06, 0.8 - (since - 0.45) * 2);
                    if (!x.told) {
                        x.told = true;
                        $('news').innerHTML += `<div>${esc(x.n)} falls at fence ${x.at}</div>`;
                    }
                    fallen(
                        c,
                        hx + (70 + 75 * slide) * z,
                        ground(i) - (8 + 26 * (1 - down)) * z,
                        z,
                        slide * 9,
                        by(x.owner).silk,
                    );
                }
                horse(
                    c,
                    hx + 45 * slide * z * (since ? 1 : 0),
                    top + i * gapY,
                    z,
                    since ? 1.2 : lift ? 2.2 + 0.5 * Math.sign(tilt) : u * T * 9 + x.p,
                    by(x.owner).silk,
                    x.n.length + x.k,
                    x.k + 1,
                    lift,
                    tilt,
                    down,
                );
            });
            for (const q of near) wing(c, fx(q, front), front, tall(n));
            c.fillStyle = '#fff';
            c.fillRect(0, H - 20, W, 5);
            for (let x = -((cam * 1.3) % 130); x < W; x += 130) c.fillRect(x, H - 20, 6, 20);
            $('pr').style.width = k * 100 + '%';
            if (!f.l || t - f.l > 350) {
                f.l = t;
                $('call').innerHTML = run
                    .filter((x) => go(x) <= x.end)
                    .sort((a, b) => X(b) - X(a))
                    .slice(0, 5)
                    .map((x, i) => `<div>${i + 1} ${silk(x.owner, 20)} ${esc(x.n)}</div>`)
                    .join('');
                const left = FUR[r.d] * (1 - k);
                $('togo').textContent =
                    u >= 1
                        ? 'Past the post'
                        : left > 1
                          ? Math.ceil(left) + ' furlongs to go'
                          : 'Final furlong';
            }
            raf = requestAnimationFrame(f);
        };
        raf = requestAnimationFrame(f);
    }
    function next() {
        if (nextRace(ui.race + 1) < ui.field.length) return startRace(ui.race + 1);
        finishMeeting();
    }
    function finishMeeting() {
        ui.field = null;
        ui.mk = ui.mks = ui.em = null;
        ui.live = [];
        ui.bets = [];
        ui.settled = [];
        ui.res = null;
        ui.ent = {};
        ui.sel = 0;
        ui.turn = 0;
        ui.better = 0;
        if (g.tour) {
            g.endTour();
            go('abroad');
        } else if (g.endMeeting()) {
            g.closeSeason();
            go('awards');
        } else go('meeting');
        save();
    }
    // retirements are in, so bring on the new horses and the next season
    function renew() {
        const old = new Set(g.horses.map((h) => h.id)),
            out = g.endSeason(Object.values(ui.leave || {}));
        ui.leave = {};
        ui.turn = 0;
        ui.end = {
            out: out
                .filter((h) => human(h.owner))
                .map(({ name, owner, runs, wins, money }) => ({ name, owner, runs, wins, money })),
            inn: g.horses.filter((h) => human(h.owner) && !old.has(h.id)).map((h) => h.id),
        };
        go('end');
        save();
    }
    function sheet(n) {
        const h = hs(n) || g.retired.find((x) => x.id === n);
        if (!h) return;
        const l = h.hist.slice(-12).reverse();
        $('dlgb').innerHTML =
            `<div class="line sp" style="flex-wrap:nowrap"><div class="line" style="flex-wrap:nowrap">${silk(h.owner, 56)}<div><h2>${esc(h.name)}</h2><p class="mute">${esc(h.owner)}, age ${h.age}, ${h.or ? 'rated ' + h.or : 'not rated yet'}${h.jumped ? ', ' + HR.jumping(h).toLowerCase() : ''}</p></div></div><button class="alt" id="x">Close</button></div><div class="stat"><span><b>${h.runs}</b>runs</span><span><b>${h.wins}</b>wins</span><span><b>${h.big}</b>Class 1 wins</span>${h.abroad ? `<span><b>${h.abroad}</b>won abroad</span>` : ''}${h.jumped ? `<span><b>${h.falls}</b>fall${h.falls === 1 ? '' : 's'} in ${h.jumped} jump race${h.jumped === 1 ? '' : 's'}</span>` : ''}<span><b>${gbp(h.money)}</b>prize money</span></div>${h.retired ? '' : cond(h)}<h3 style="margin:18px 0 8px">Best rating at each distance</h3>${trip(h)}<h3 style="margin:20px 0 4px">Recent races</h3>${l.length ? `<div class="scroll"><table><thead><tr><th>Season</th><th>Course</th><th>Distance</th><th>Going</th><th class="r">Finish</th><th class="r">Rating</th></tr></thead><tbody>${l.map((r) => `<tr><td>${r.s}</td><td>${esc(venue(r.m, r.s))}</td><td>${DIST[r.d]}</td><td>${GOING[r.g]}</td><td class="r">${r.fig === null ? 'Fell' : `<b>${r.pos}</b> of ${r.n}`}</td><td class="r">${r.fig ?? ''}</td></tr>`).join('')}</tbody></table></div>` : `<p>${h.retired ? `Retired after season ${h.retired}.` : 'Has not raced yet.'}</p>`}`;
        $('dlg').showModal();
    }
    function ret() {
        const i = $('stake');
        if (!i) return;
        const s = +i.value || 0;
        if (ui.v === 'meeting') {
            $('ret').innerHTML =
                `Returns <b>${gbp(s * (ratio(ui.em.mks[ui.em.on].odds[ui.em.pick]) + 1))}</b> if it runs and wins.`;
            return;
        }
        const b = slipBet(s),
            k = ratio(b.o),
            [, fr] = places(ui.field[ui.race].length);
        $('ret').innerHTML = b.legs
            ? `Returns <b>${gbp(HR.multiple(s, b.legs))}</b> if ${b.legs.length > 2 ? 'all ' + b.legs.length : b.legs.length > 1 ? 'both' : 'it'} win.`
            : b.ew
              ? `Costs ${gbp(s * 2)}. Returns <b>${gbp(s * (k + 1) + s * (k / fr + 1))}</b> if it wins, ${gbp(s * (k / fr + 1))} if placed.`
              : `Returns <b>${gbp(b.kind ? Math.min(HR.TOP, s * (k + 1)) : s * (k + 1))}</b> if ${b.kind ? 'they finish first and second in that order' : 'it wins'}.`;
    }
    document.addEventListener('input', (e) => {
        if (e.target.id === 'stake') ret();
    });
    const enter = (id) => {
        const E = mine(),
            h = hs(id),
            at = E.findIndex((l) => l.includes(id)),
            r = g.races()[ui.sel];
        if (at === ui.sel) {
            E[at] = E[at].filter((x) => x !== id);
            return;
        }
        if (!g.eligible(h, r)) return 'This horse is not rated for this race.';
        if (E[ui.sel].length > 2) return 'There are already three runners from this stable in this race.';
        const next = E.map((l, i) => (i === ui.sel ? [...l, id] : l.filter((x) => x !== id)));
        if (feeOf(next) > me().balance) return 'Not enough in the bank for this entry fee.';
        ui.ent[me().name] = next;
        ui.sel = (ui.sel + 1) % 6; // on to the next race, so entering takes one click a race
    };
    // the stake in the box, or what is wrong with it
    const stakeFor = (p, max, twice) => {
        const s = Math.floor(+$('stake').value);
        if (!(s >= 10 && s <= max)) return `Stake between £10 and ${gbp(max)}.`;
        if (s * (twice ? 2 : 1) > p.balance) return 'Not enough in the bank.';
        return (ui.stake = s);
    };
    const pass = () => {
        clearSlip();
        ui.at++;
        betting();
    };
    const placeBet = () => {
        const s = stakeFor(me(), STAKE[g.races()[ui.race].cls], ui.kind === 'ew' && !mult());
        if (typeof s === 'string') return s;
        addBet(slipBet(s));
        pass();
    };
    const placeEarly = () => {
        const e = ui.em,
            p = people()[e.who],
            s = stakeFor(p, STAKE[e.mks[e.on].r.cls]);
        if (typeof s === 'string') return s;
        g.betEarly(p.name, e.mks[e.on], e.pick, s);
        e.pick = null;
        save();
    };
    // add a horse from a later race to the bet, or take it out, then move on to the next race
    const leg = (i, k) => {
        if (ui.legs[i] === k) delete ui.legs[i];
        else {
            ui.legs[i] = k;
            const next = [...ui.field.keys()].find((n) => n > i && ui.field[n].length > 1 && !(n in ui.legs));
            ui.mr = next ?? i;
        }
        ui.kind = 'win';
    };
    const keepStake = () => {
        if ($('stake')) ui.stake = +$('stake').value;
    };
    // Buttons by id. One that returns text shows it as the message on the redrawn screen.
    const ACT = {
        auto() {
            const p = me(),
                l = g.aiEntries(p, { tol: 7, vol: 1, plan: 2 }).map((x) => x.map((h) => h.id));
            ui.ent[p.name] = EMPTY();
            for (const i of [...l.keys()].sort((a, b) => g.races()[b].prize - g.races()[a].prize))
                for (const id of l[i]) {
                    ui.ent[p.name][i].push(id);
                    if (feeOf(mine()) > p.balance) ui.ent[p.name][i].pop();
                }
        },
        clear() {
            ui.ent[me().name] = EMPTY();
        },
        bet: placeBet,
        ebet: placeEarly,
        pass,
        more() {
            keepStake();
            ui.more = !ui.more;
            ui.kind = 'win';
        },
    };
    const STEP = {
        depart: () => open(g.tourFields()),
        renew,
        declare,
        next,
        prev() {
            ui.turn--;
            go('entries');
        },
        x() {
            $('dlg').close();
        },
    };
    document.addEventListener('click', (e) => {
        const b = e.target.closest('#fj button');
        if (!b) return;
        const d = b.dataset;
        let msg;
        if (d.nav) {
            cancelAnimationFrame(raf);
            if (d.nav === 'meeting') {
                if (ui.v === 'run') ui.v = 'result';
                else if (!ui.tab && ui.v === 'entries') ui.v = 'meeting';
                ui.tab = null;
            } else ui.tab = d.nav;
            ui.own = null; // the Stable link always opens your own
            return show();
        }
        if (d.go === 'run') {
            betting(true);
            ui.purse = people()[ui.turn].balance;
            settle();
            return go('run');
        }
        if (d.go) return go(d.go);
        if (d.h) return sheet(+d.h);
        if (d.look) return lookAt(...d.look.split('-').map(Number));
        if (STEP[b.id]) return STEP[b.id]();
        if (ACT[b.id]) msg = ACT[b.id]();
        else if (d.sel) ui.sel = +d.sel;
        else if (d.e) msg = enter(+d.e);
        else if (d.own) {
            ui.own = d.own;
            if (ui.tab !== 'stable') {
                ui.tab = 'stable';
                return show();
            }
        } else if (d.sort) {
            // the same button again turns the order round
            ui.sort = [
                d.sort,
                ui.sort?.[0] === d.sort || (!ui.sort && d.sort === 'rating') ? !ui.sort?.[1] : false,
            ];
        } else if (d.trip) {
            const [id, k] = d.trip.split('-').map(Number);
            g.tour.picks[id] = k;
        } else if (d.leave) {
            const h = hs(+d.leave);
            (ui.leave ??= {})[h.owner] = ui.leave?.[h.owner] === h.id ? null : h.id;
        } else if (d.rwho) {
            ui.turn = +d.rwho;
        } else if (d.pick) {
            keepStake();
            if (ui.kind === 'forecast' && ui.pick != null) {
                if (+d.pick !== ui.pick) ui.pick2 = +d.pick;
            } else ui.pick = +d.pick;
        } else if (d.kind) {
            keepStake();
            ui.kind = d.kind;
            ui.pick2 = null;
        } else if (d.leg) {
            keepStake();
            leg(...d.leg.split('-').map(Number));
        } else if (d.mr) {
            keepStake();
            ui.mr = +d.mr;
        } else if (d.ep) {
            keepStake();
            ui.em.on = +b.closest('details').dataset.j;
            ui.em.pick = +d.ep;
        } else if (d.ewho) {
            ui.em.on = +b.closest('details').dataset.j;
            ui.em.who = +d.ewho;
            ui.em.pick = null;
        } else return;
        const typed = $('stake')?.value;
        draw();
        if (msg) {
            if ($('msg')) $('msg').textContent = msg;
            if ($('stake') && typed) $('stake').value = typed;
        }
        ret();
    });
    $('dlg').addEventListener('click', (e) => {
        if (e.target === $('dlg')) $('dlg').close();
    });
    let rz;
    addEventListener('resize', () => {
        clearTimeout(rz);
        rz = setTimeout(() => FJArt.hero($('hero')), 120);
    });
    load();
    draw();
}
