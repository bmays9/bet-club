from django import forms
from django.core.validators import RegexValidator

DEFAULT_STABLES = [
    "Bet Club Racing", "Hartley Down", "Marsh End", "Kestrel Lodge", "Quarry House", "Saltmere",
]
# Main colour, second colour and pattern, in the same order as the names
DEFAULT_SILKS = [
    ("#1f4fa3", "#ffd23f", "hoops"), ("#d02732", "#ffffff", "sash"),
    ("#f3f0e6", "#16824d", "star"), ("#6a2c91", "#f7b7d2", "quarters"),
    ("#f08a1d", "#1c1c1c", "stripe"), ("#18a3b0", "#ffffff", "spots"),
]
# The patterns that art.js can draw
PATTERNS = [
    ("sash", "Sash"), ("hoops", "Hoops"), ("star", "Star"),
    ("quarters", "Quarters"), ("stripe", "Stripe"), ("spots", "Spots"),
]
colour = RegexValidator(r"\A#[0-9a-fA-F]{6}\Z", "Choose a colour.")


class NewGameForm(forms.Form):
    game_name = forms.CharField(max_length=40, label="Name this game")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for i, name in enumerate(DEFAULT_STABLES):
            self.fields[f"stable_{i}"] = forms.CharField(
                max_length=20, initial=name, label=f"Stable {i + 1}"
            )
            self.fields[f"human_{i}"] = forms.BooleanField(
                required=False, initial=i == 0, label="Played by a person"
            )
            main, second, pattern = DEFAULT_SILKS[i]
            self.fields[f"main_{i}"] = forms.CharField(initial=main, validators=[colour])
            self.fields[f"second_{i}"] = forms.CharField(initial=second, validators=[colour])
            self.fields[f"pattern_{i}"] = forms.ChoiceField(initial=pattern, choices=PATTERNS)

    def rows(self):
        parts = ("stable", "human", "main", "second", "pattern")
        return [
            {"number": i, **{part: self[f"{part}_{i}"] for part in parts}}
            for i in range(len(DEFAULT_STABLES))
        ]

    def silks(self, i):
        main, second = (self.cleaned_data.get(f"{part}_{i}", "") for part in ("main", "second"))
        return [main.lower(), second.lower(), self.cleaned_data.get(f"pattern_{i}")]

    def clean(self):
        data = super().clean()
        names = [data.get(f"stable_{i}", "").lower() for i in range(len(DEFAULT_STABLES))]
        if all(names) and len(set(names)) < len(names):
            raise forms.ValidationError("Give each stable a different name.")
        if not any(data.get(f"human_{i}") for i in range(len(DEFAULT_STABLES))):
            raise forms.ValidationError("At least one stable must be played by a person.")
        silks = [tuple(self.silks(i)) for i in range(len(DEFAULT_STABLES))]
        if len(set(silks)) < len(silks):
            raise forms.ValidationError("Two stables have the same silks. Change a colour or pattern.")
        if any(main and main == second for main, second, _ in silks):
            raise forms.ValidationError("Each stable needs two different colours.")
        return data

    def stables(self):
        return [
            {
                "name": self.cleaned_data[f"stable_{i}"],
                "human": self.cleaned_data[f"human_{i}"],
                "silks": self.silks(i),
            }
            for i in range(len(DEFAULT_STABLES))
        ]
