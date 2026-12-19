"""Agent role and testing-persona prompts."""


def render(template, **values):
    """{placeholder}-ah real values-oda maathum."""
    for key, value in values.items():
        template = template.replace("{" + key + "}", str(value))
    return template
