from django import forms

DEFAULT_STABLES = [
    "Your stable", "Hartley Down", "Marsh End", "Kestrel Lodge", "Quarry House", "Saltmere",
]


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

    def rows(self):
        return [(i, self[f"stable_{i}"], self[f"human_{i}"]) for i in range(len(DEFAULT_STABLES))]

    def clean(self):
        data = super().clean()
        names = [data.get(f"stable_{i}", "").lower() for i in range(len(DEFAULT_STABLES))]
        if all(names) and len(set(names)) < len(names):
            raise forms.ValidationError("Give each stable a different name.")
        if not any(data.get(f"human_{i}") for i in range(len(DEFAULT_STABLES))):
            raise forms.ValidationError("At least one stable must be played by a person.")
        return data

    def stables(self):
        return [
            {
                "name": self.cleaned_data[f"stable_{i}"],
                "human": self.cleaned_data[f"human_{i}"],
            }
            for i in range(len(DEFAULT_STABLES))
        ]
