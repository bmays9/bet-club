from django import template

register = template.Library()


@register.filter
def gbp(value):
    """12.5 -> £12.50, -4 -> -£4.00"""
    sign = "-" if value < 0 else ""
    return f"{sign}£{abs(value):.2f}"


@register.filter
def signed_gbp(value):
    """12.5 -> +£12.50, -4 -> -£4.00"""
    return f"+{gbp(value)}" if value > 0 else gbp(value)


@register.filter
def money_class(value):
    return "text-danger" if value < 0 else "text-success"
