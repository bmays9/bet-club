// The international meeting at the end of a season: where it is held, and the stables, races and horse
// names of the countries that send runners. Everything here is invented. engine.js holds the rules.
(function (root) {
    // A horse's name is one of `first` followed by one of `second`. The races run from 5f to 4m.
    const HOSTS = [
        {
            country: 'France',
            city: 'Paris',
            meeting: 'Grand Prix Weekend',
            races: [
                'Prix de la Flèche',
                'Prix du Pont Doré',
                'Prix des Tuileries',
                'Grand Prix de la Couronne',
                'Haies du Printemps',
                'Prix des Chevaliers',
                'Steeple-Chase de la Seine',
                'Grand Steeple-Chase du Roi',
            ],
            stables: [
                ['Écurie Beaumarais', ['#12306b', '#ffffff', 'stripe']],
                ['Haras de Valcourt', ['#8c1d40', '#f2d16b', 'sash']],
                ['Écurie Lavande', ['#b79ad9', '#3b2466', 'spots']],
            ],
            first: 'Étoile,Roi,Prince,Reine,Lumière,Chanson,Rêve,Cœur,Secret,Trésor,Fleur,Comte,Gloire,Vent,Danse,Légende,Orage,Baron',
            second: 'de Minuit,du Nord,d’Argent,de Provence,du Matin,de la Mer,des Champs,d’Automne,du Château,de Velours,des Alpes,d’Ivoire,de Bretagne,du Soleil,de Cristal,des Étoiles,d’Azur,du Lac',
        },
        {
            country: 'Japan',
            city: 'Tokyo',
            meeting: 'Rising Sun Festival',
            races: [
                'Swallow Sprint',
                'Cherry Blossom Mile',
                'Lantern Cup',
                'Emperor’s Crown',
                'Bamboo Hurdle',
                'Shogun Chase',
                'Pagoda Grand Jump',
                'Sacred Mountain Steeplechase',
            ],
            stables: [
                ['Aoyama Racing', ['#ffffff', '#c8102e', 'spots']],
                ['Kitano Stable', ['#111111', '#e8c547', 'hoops']],
                ['Minato Farm', ['#0f7c8a', '#f7c6d0', 'star']],
            ],
            first: 'Hoshi,Kaze,Yuki,Hikari,Tsuki,Arashi,Sora,Umi,Yama,Kumo,Hana,Inazuma,Asahi,Mori,Kawa,Taiyo,Kiri,Ryu',
            second: 'no Yume,no Uta,no Kokoro,no Tsubasa,no Oji,no Michi,no Hime,no Senshi,no Kage,no Niji,no Ken,no Chikara,no Hane,no Tabi,no Koe,no Kagayaki,no Mai,no Taki',
        },
        {
            country: 'the United States',
            city: 'Kentucky',
            meeting: 'Bluegrass Championships',
            races: [
                'Lightning Rod Sprint',
                'Silver Dollar Mile',
                'Bluegrass Gold Cup',
                'Liberty Turf',
                'Riverboat Hurdle',
                'Frontier Chase',
                'Old Hickory Steeplechase',
                'Great American Steeplechase',
            ],
            stables: [
                ['Copper Creek Farm', ['#b4562a', '#f4e3c1', 'quarters']],
                ['Lone Pine Stables', ['#14532d', '#f2f2f2', 'hoops']],
                ['Big Sky Racing', ['#5bb0e6', '#17375e', 'star']],
            ],
            first: 'Midnight,Canyon,Thunder,Whiskey,Prairie,Liberty,Silver,Desert,Bourbon,Cactus,Dakota,Harvest,Maverick,Delta,Rodeo,Tennessee,Copper,Frontier',
            second: 'Express,Outlaw,Serenade,Gambler,Sundown,Ranger,Parade,Revival,Showdown,Rambler,Anthem,Jubilee,Drifter,Crossing,Sheriff,Rhythm,Trailblazer,Encore',
        },
        {
            country: 'Australia',
            city: 'Melbourne',
            meeting: 'Southern Cross Carnival',
            races: [
                'Harbour Dash',
                'Golden Wattle Mile',
                'Eureka Cup',
                'Southern Cross Stakes',
                'Billabong Hurdle',
                'Bushranger Chase',
                'Great Ocean Steeplechase',
                'Never Never Steeplechase',
            ],
            stables: [
                ['Wattle Park', ['#f4c20d', '#0b5d3b', 'sash']],
                ['Redgum Racing', ['#a3262a', '#111111', 'stripe']],
                ['Coral Bay Lodge', ['#ff7f6b', '#0c4a6e', 'quarters']],
            ],
            first: 'Outback,Wattle,Billabong,Southern,Coral,Jackaroo,Eureka,Banksia,Boomerang,Nullarbor,Opal,Bushfire,Lyrebird,Kimberley,Tasman,Redgum,Dingo,Swagman',
            second: 'Thunder,Dreaming,Flyer,Legend,Skipper,Sunrise,Matilda,Drover,Warrior,Mirage,Anthem,Voyager,Larrikin,Chief,Lightning,Reef,Ballad,Comet',
        },
    ];
    for (const h of HOSTS) for (const k of ['first', 'second']) h[k] = h[k].split(',');
    root.HRWorld = {
        HOSTS,
        host: (season) => HOSTS[(season - 1) % HOSTS.length],
        // the foreign stables in the order of their silks, which follow the six in the game
        STABLES: HOSTS.flatMap((h) =>
            h.stables.map(([name, silks]) => ({ name, silks, country: h.country })),
        ),
    };
})(typeof window !== 'undefined' ? window : globalThis);
