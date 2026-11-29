from django import forms


class CheckoutForm(forms.Form):
    full_name = forms.CharField(
        max_length=120,
        label='Full name',
        widget=forms.TextInput(attrs={'placeholder': 'Your full name', 'autocomplete': 'name'}),
    )
    email = forms.EmailField(
        label='Email address',
        widget=forms.EmailInput(attrs={'placeholder': 'you@example.com', 'autocomplete': 'email'}),
    )
    phone = forms.CharField(
        max_length=40,
        label='Phone number',
        widget=forms.TextInput(attrs={'placeholder': '+91 98765 43210', 'autocomplete': 'tel'}),
    )
    notes = forms.CharField(
        required=False,
        label='Project requirements (optional)',
        widget=forms.Textarea(attrs={'rows': 4, 'placeholder': 'Tell us what you need setup or changed.'}),
    )

    def clean_phone(self):
        phone = self.cleaned_data['phone'].strip()
        if sum(character.isdigit() for character in phone) < 7:
            raise forms.ValidationError('Please enter a valid phone number with country code.')
        return phone
